"""High-level wrapper around :mod:`pycdlib`.

This module is the bridge between the GUI and the pycdlib library.  It
exposes a single :class:`IsoHandler` that knows how to:

* create / open / save ISO images (ISO9660 levels 1-3 with optional
  Joliet, Rock Ridge and UDF extensions),
* list directory contents in any of the supported naming conventions,
* add files and directories from the host filesystem into the image
  (transparently writing them into every enabled convention),
* remove and rename entries,
* extract files and whole directory trees back to the host,
* inspect and edit volume-descriptor metadata (label, publisher, ...),
* inspect and configure El Torito boot records.

The handler is GUI-agnostic: it never imports PySide6, so it can be
unit-tested headlessly (and is, via the dev harness in ``tests``).
"""

# This file is part of ISO Scalpel.
# Copyright (C) 2025 Jeremy Anderson <info@dcos.net>
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>
# or write to the Free Software Foundation, Inc., 51 Franklin Street,
# Fifth Floor, Boston, MA  02110-1301 USA.


from __future__ import annotations

import contextlib
import os
import stat
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field

import pycdlib
from pycdlib import dr as _pycdlib_dr
from pycdlib.pycdlibexception import PyCdlibException

from .iso_record import IsoRecord, NameType, _decode

# Exception tuple covering every failure mode a pycdlib operation can raise
# that we treat as "the image is malformed / the entry is missing" rather
# than a programming error.  Used by the defensive wrappers below so we
# never silence a real bug (e.g. AttributeError, TypeError) along with the
# expected I/O and parse errors.
_PYCDLIB_ERRORS: tuple[type[BaseException], ...] = (
    PyCdlibException,
    OSError,
    ValueError,
    KeyError,
)

# Field widths of the primary volume descriptor identifiers (ECMA-119 8.4).
_PVD_FIELD_WIDTHS: dict[str, int] = {
    "volume_label": 32,
    "system_id": 32,
    "volume_set_id": 128,
    "publisher": 128,
    "preparer": 128,
    "application": 128,
}

# Joliet escape sequences (ECMA-119 supplementary descriptor) -> level.
_JOLIET_ESCAPES: dict[bytes, int] = {b"%/@": 1, b"%/C": 2, b"%/E": 3}

class SaveCancelled(Exception):
    """Raised out of :meth:`IsoHandler.save` when :meth:`cancel` was called."""


# El Torito boot media type byte -> pycdlib media_name.
_MEDIA_NAMES: dict[int, str] = {0: "noemul", 1: "floppy", 2: "floppy",
                                3: "floppy", 4: "hdemul"}


# --------------------------------------------------------------------------
# Public dataclasses describing image metadata
# --------------------------------------------------------------------------
@dataclass
class NewIsoOptions:
    """Options for :meth:`IsoHandler.new`."""

    volume_label: str = "CDROM"
    interchange_level: int = 1            # 1, 2 or 3
    block_size: int = 2048
    joliet: int | None = None          # None / 1 / 2 / 3
    rock_ridge: str | None = None       # None / '1.09' / '1.10' / '1.12'
    udf: str | None = None             # None / '2.60' (pycdlib's only UDF option)
    publisher: str = ""
    preparer: str = ""
    application: str = "ISO Scalpel"
    system_id: str = ""
    volume_set_id: str = " "
    copyright_file: str = ""
    abstract_file: str = ""
    bibliographic_file: str = ""
    xa: bool = False


@dataclass
class VolumeProperties:
    """Snapshot of the volume descriptors for the properties dialog."""

    volume_label: str = ""
    system_id: str = ""
    volume_set_id: str = ""
    publisher: str = ""
    preparer: str = ""
    application: str = ""
    copyright_file: str = ""
    abstract_file: str = ""
    bibliographic_file: str = ""
    interchange_level: int = 1
    block_size: int = 2048
    has_joliet: bool = False
    has_rock_ridge: bool = False
    has_udf: bool = False
    joliet_level: int | None = None
    rock_ridge_version: str | None = None
    udf_version: str | None = None
    total_size: int = 0

    @property
    def extensions(self) -> list[str]:
        """Human-readable extension labels (e.g. ``["Joliet 3", "UDF 2.60"]``).

        Centralised so the CLI, the Properties dialog, and the status bar all
        report the same string instead of each re-implementing the if-chain.
        """
        rows = (
            (self.has_joliet, f"Joliet {self.joliet_level or ''}".strip()),
            (self.has_rock_ridge, f"Rock Ridge {self.rock_ridge_version or ''}".strip()),
            (self.has_udf, f"UDF {self.udf_version or ''}".strip()),
        )
        return [label for enabled, label in rows if enabled]


@dataclass
class BootInfo:
    """El Torito boot configuration."""

    bootable: bool = True
    boot_image_path: str = ""        # path inside the ISO of the boot file
    boot_catalog_path: str = "BOOT.CAT;1"
    platform_id: int = 0             # 0=x86, 1=PowerPC, 2=Mac, 0xEF=EFI
    media_name: str = "noemul"       # noemul / floppy / hdemul
    load_size: int | None = None  # sectors; None = auto (whole file)
    load_segment: int = 0x07C0
    boot_info_table: bool = False
    efi: bool = False
    enabled: bool = False


# --------------------------------------------------------------------------
# Internal directory tree
# --------------------------------------------------------------------------
@dataclass
class _DirNode:
    """An in-memory directory node tracking its path in every convention.

    pycdlib requires the *full path* in each enabled convention when adding
    an entry (e.g. both ``iso_path`` and ``joliet_path``).  Because the
    spelling of a directory name differs between conventions (ISO9660 is
    upper-case 8.3, Joliet/UDF preserve case), the counterpart of a
    directory in another convention is found by matching names among the
    parent's children there, and remembered here so that subsequent add
    and remove operations name the exact same directory in every tree.
    """

    name: str                         # display name in the tree's convention
    iso_path: str | None              # ISO9660 path (None: no counterpart)
    rr_path: str | None = None
    joliet_path: str | None = None
    udf_path: str | None = None
    children: dict = field(default_factory=dict)   # name -> _DirNode
    loaded: bool = False


# --------------------------------------------------------------------------
# Name mangling helpers
# --------------------------------------------------------------------------
_ISO9660_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")

# Map a NameType to the pycdlib keyword that selects its directory tree.
# Rock Ridge names live on the ISO9660 records; pycdlib addresses them
# through ``rr_path`` for lookups and ``rr_name`` (the leaf) for adds.
_PATH_KWARG: dict[NameType, str] = {
    NameType.ISO9660: "iso_path",
    NameType.JOLIET: "joliet_path",
    NameType.UDF: "udf_path",
    NameType.ROCK_RIDGE: "rr_path",
}

# _DirNode attribute holding the path for each convention.
_NODE_ATTR: dict[NameType, str] = {
    NameType.ISO9660: "iso_path",
    NameType.ROCK_RIDGE: "rr_path",
    NameType.JOLIET: "joliet_path",
    NameType.UDF: "udf_path",
}


def mangle_iso9660_name(name: str, is_dir: bool = False, interchange_level: int = 1) -> str:
    """Convert an arbitrary filename into a valid ISO9660 identifier.

    Level 1 enforces 8.3 with a restricted character set; levels 2 and 3
    allow longer names (30 chars) but keep the same charset and upper case.
    A ``;1`` version suffix is appended to file identifiers.
    """
    base, ext = os.path.splitext(name)
    base = base.upper()
    ext = ext.upper().lstrip(".")

    # sanitise charset
    base = "".join(c if c in _ISO9660_CHARS else "_" for c in base)
    ext = "".join(c if c in _ISO9660_CHARS else "_" for c in ext)

    if interchange_level <= 1:
        base = base[:8] or "_"
        ext = ext[:3]
    else:
        base = base[:30] or "_"
        ext = ext[:30]

    if is_dir:
        return base
    if ext:
        return f"{base}.{ext};1"
    return f"{base};1"


def _safe_join(parent: str, child: str) -> str:
    """Join an ISO-style path (always absolute, '/' separated)."""
    if parent == "/":
        return f"/{child}"
    return f"{parent}/{child}"


def _is_safe_component(name: str) -> bool:
    """True when ``name`` is usable as a single host path component.

    Names come from the image, which may be hostile: a Rock Ridge, Joliet
    or UDF name can carry ``/``, ``..`` or NUL bytes that would otherwise
    steer an extraction outside the destination directory.
    """
    return bool(name) and name not in (".", "..") and not any(
        c in name for c in ("/", "\\", "\x00"))


def _default_file_mode() -> int:
    """Mode a newly created file gets under the current umask."""
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


def _record_names(rec) -> set[str]:
    """Casefolded names a pycdlib directory record answers to.

    Covers the identifier in the record's own convention (version suffix
    stripped) plus the Rock Ridge name when the record carries one.
    """
    names = {_decode(rec.file_identifier()).split(";", 1)[0].casefold()}
    rr = getattr(rec, "rock_ridge", None)
    if rr is not None:
        with contextlib.suppress(*_PYCDLIB_ERRORS):
            names.add(_decode(rr.name()).casefold())
    return names


# --------------------------------------------------------------------------
# Main handler
# --------------------------------------------------------------------------
class IsoHandler:
    """Stateful wrapper around a single :class:`pycdlib.PyCdlib` instance."""

    def __init__(self) -> None:
        self._iso: pycdlib.PyCdlib | None = None
        self._path: str | None = None          # on-disk filename
        self._dirty: bool = False
        self._options: NewIsoOptions = NewIsoOptions()
        self._boot: BootInfo = BootInfo()
        self._trees: dict[NameType, _DirNode] = {}
        # Host copies of entries being renamed.  pycdlib reads added files
        # lazily at write time, so they must outlive the rename call; the
        # directory is removed when the image is closed.
        self._scratch: tempfile.TemporaryDirectory | None = None
        # progress callback: (op:str, current:int, total:int) -> None
        self.progress_cb: Callable[[str, int, int], None] | None = None
        self._cancel = False

    # ------------------------------------------------------------------ state
    @property
    def is_open(self) -> bool:
        return self._iso is not None

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    @property
    def filename(self) -> str | None:
        return self._path

    @property
    def has_joliet(self) -> bool:
        return bool(self._iso and self._iso.has_joliet())

    @property
    def has_rock_ridge(self) -> bool:
        return bool(self._iso and self._iso.has_rock_ridge())

    @property
    def has_udf(self) -> bool:
        return bool(self._iso and self._iso.has_udf())

    def cancel(self) -> None:
        """Abort a running :meth:`save` at its next progress step."""
        self._cancel = True

    def reset_cancel(self) -> None:
        self._cancel = False

    # ------------------------------------------------------------------ create
    def new(self, options: NewIsoOptions) -> None:
        """Create a fresh, empty ISO image."""
        if self._iso is not None:
            self.close()
        iso = pycdlib.PyCdlib()
        iso.new(
            interchange_level=options.interchange_level,
            sys_ident=options.system_id,
            vol_ident=options.volume_label or "CDROM",
            set_size=1,
            seqnum=1,
            log_block_size=options.block_size,
            vol_set_ident=options.volume_set_id or " ",
            pub_ident_str=options.publisher,
            preparer_ident_str=options.preparer,
            app_ident_str=options.application or "ISO Scalpel",
            copyright_file=options.copyright_file,
            abstract_file=options.abstract_file,
            bibli_file=options.bibliographic_file,
            vol_expire_date=None,
            app_use="",
            joliet=options.joliet,
            rock_ridge=options.rock_ridge,
            xa=options.xa,
            udf=options.udf,
        )
        self._iso = iso
        self._options = options
        self._path = None
        self._dirty = True
        self._boot = BootInfo()
        self._trees = {}

    # ------------------------------------------------------------------ open
    def open(self, filename: str) -> None:
        """Open an existing ISO image from ``filename``."""
        if self._iso is not None:
            self.close()
        iso = pycdlib.PyCdlib()
        iso.open(filename, mode="rb")
        self._iso = iso
        self._path = os.path.abspath(filename)
        self._dirty = False
        self._options = NewIsoOptions(
            volume_label=self._read_vol_ident() or "CDROM",
            interchange_level=int(getattr(iso, "interchange_level", 1) or 1),
            block_size=self._block_size(),
            rock_ridge=iso.rock_ridge or None,
        )
        self._boot = self._read_boot_info()
        self._trees = {}

    # ------------------------------------------------------------------ save
    def save(self, filename: str | None = None) -> None:
        """Write the image to ``filename`` (default: the file it was opened from).

        pycdlib copies unchanged file data out of the image it opened while
        it writes.  Writing straight over that file would truncate the
        source under its own reader, so the image is written to a scratch
        file in the destination directory and renamed over the target.  The
        open handle keeps the original data readable for later saves, and a
        failed write leaves the target untouched.
        """
        if self._iso is None:
            raise RuntimeError("No image is open")
        target = filename or self._path
        if not target:
            raise ValueError("No filename supplied")
        target = os.path.abspath(target)
        try:
            mode = stat.S_IMODE(os.stat(target).st_mode)
        except FileNotFoundError:
            mode = _default_file_mode()
        self._cancel = False
        fd, tmp = tempfile.mkstemp(prefix=".iso-scalpel-", suffix=".part",
                                   dir=os.path.dirname(target))
        os.close(fd)
        try:
            self._iso.write(tmp, progress_cb=self._pycdlib_progress)
            os.chmod(tmp, mode)
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        self._path = target
        self._dirty = False

    # ------------------------------------------------------------------ close
    def close(self) -> None:
        if self._iso is not None:
            try:
                self._iso.close()
            except _PYCDLIB_ERRORS as exc:
                # The image handle is discarded regardless; log the close
                # failure so a corrupt write surfaces instead of vanishing.
                sys.stderr.write(f"warning: pycdlib close failed: {exc}\n")
        if self._scratch is not None:
            self._scratch.cleanup()
            self._scratch = None
        self._iso = None
        self._path = None
        self._dirty = False
        self._trees = {}
        self._boot = BootInfo()

    # ------------------------------------------------------------------ nav
    # Conventions are always probed richest-first so the UI lists UDF before
    # Rock Ridge before Joliet before plain ISO9660.  A single ordered table
    # drives both available_name_types() and default_name_type().
    _NAME_TYPE_PROBES: tuple[tuple[NameType, str], ...] = (
        (NameType.UDF, "has_udf"),
        (NameType.ROCK_RIDGE, "has_rock_ridge"),
        (NameType.JOLIET, "has_joliet"),
    )

    def available_name_types(self) -> list[NameType]:
        """Naming conventions present in this image (ISO9660 always first)."""
        extras = [nt for nt, attr in self._NAME_TYPE_PROBES if getattr(self, attr)]
        return [NameType.ISO9660, *extras]

    def default_name_type(self) -> NameType:
        """Preferred convention for display (richest available first)."""
        for nt, attr in self._NAME_TYPE_PROBES:
            if getattr(self, attr):
                return nt
        return NameType.ISO9660

    def list_dir(self, path: str, name_type: NameType) -> list[IsoRecord]:
        """Return the (sorted) children of ``path`` in the given convention."""
        if self._iso is None:
            return []
        kw = self._path_kwarg(path, name_type)
        try:
            children = list(self._iso.list_children(**kw))
        except PyCdlibException as exc:
            raise FileNotFoundError(f"{path}: no such directory in the "
                                    f"{name_type.value} view ({exc})") from exc
        records = []
        for child in children:
            if child is None or child.file_identifier() in (b".", b".."):
                continue
            rec = IsoRecord.from_pycdlib(child, path, name_type)
            if rec.name in (".", ".."):
                continue
            rec.path = _safe_join(path, rec.name if name_type != NameType.ISO9660
                                  else rec.raw_name)
            records.append(rec)
        # Directories first, then alphabetical (case-insensitive).
        records.sort(key=lambda r: (not r.is_dir, r.name.lower()))
        return records

    def stat(self, path: str, name_type: NameType) -> IsoRecord:
        """Return the record at ``path``; raises if it does not exist."""
        if self._iso is None:
            raise RuntimeError("No image is open")
        if path in ("", "/"):
            return IsoRecord(name="/", raw_name="/", is_dir=True, is_file=False,
                             size=0, path="/", name_type=name_type)
        try:
            rec = self._iso.get_record(**self._path_kwarg(path, name_type))
        except PyCdlibException as exc:
            raise FileNotFoundError(f"{path}: not found in the {name_type.value} "
                                    f"view ({exc})") from exc
        out = IsoRecord.from_pycdlib(rec, path, name_type)
        out.path = path
        return out

    # ------------------------------------------------------------------ add
    def add_file(self, local_path: str, dest_dir: str, name_type: NameType,
                 nice_name: str | None = None) -> str:
        """Add a host file into ``dest_dir`` of the image.

        Returns the ISO9660 path the file was stored under.
        """
        if self._iso is None:
            raise RuntimeError("No image is open")
        nice_name = nice_name or os.path.basename(local_path)
        if not _is_safe_component(nice_name):
            raise ValueError(f"Invalid file name: {nice_name!r}")
        node = self._ensure_node(dest_dir, name_type)
        if node.iso_path is None:
            raise ValueError(f"'{dest_dir}' has no ISO9660 directory to add into")
        iso_name = self._unique_iso9660_name(nice_name, node, is_dir=False)

        iso_path = _safe_join(node.iso_path, iso_name)
        kwargs = {"filename": local_path, "iso_path": iso_path}
        kwargs.update(self._extension_kwargs(node, nice_name))
        self._iso.add_file(**kwargs)
        self._mark_dirty()
        return iso_path

    def add_directory(self, dest_dir: str, name_type: NameType,
                      nice_name: str) -> str:
        """Create a new directory inside ``dest_dir``; returns its name.

        The returned name is the one used in ``name_type`` (it differs from
        ``nice_name`` when a numbered suffix was needed to avoid a clash).
        """
        if self._iso is None:
            raise RuntimeError("No image is open")
        if not _is_safe_component(nice_name):
            raise ValueError(f"Invalid folder name: {nice_name!r}")
        node = self._ensure_node(dest_dir, name_type)
        if node.iso_path is None:
            raise ValueError(f"'{dest_dir}' has no ISO9660 directory to add into")
        nice_name = self._unique_nice_name(nice_name, node)
        iso_name = self._unique_iso9660_name(nice_name, node, is_dir=True)

        kwargs = {"iso_path": _safe_join(node.iso_path, iso_name)}
        kwargs.update(self._extension_kwargs(node, nice_name))
        self._iso.add_directory(**kwargs)
        self._trees = {}
        self._mark_dirty()
        return iso_name if name_type == NameType.ISO9660 else nice_name

    def import_tree(self, local_dir: str, iso_dir: str,
                    name_type: NameType) -> None:
        """Recursively import the contents of host ``local_dir`` into ``iso_dir``."""
        for entry in sorted(os.listdir(local_dir)):
            full = os.path.join(local_dir, entry)
            if os.path.isdir(full) and not os.path.islink(full):
                new_dir = self.add_directory(iso_dir, name_type, entry)
                self.import_tree(full, _safe_join(iso_dir, new_dir), name_type)
            elif os.path.isfile(full):
                self.add_file(full, iso_dir, name_type, nice_name=entry)
            else:
                sys.stderr.write(f"warning: skipped {full} (not a regular file "
                                 "or directory)\n")

    def add_path(self, local_path: str, dest_dir: str, name_type: NameType) -> str:
        """Add a host file or a whole host directory into ``dest_dir``.

        Returns the name the new top-level entry got in ``name_type``.
        """
        name = os.path.basename(os.path.normpath(local_path))
        if os.path.isdir(local_path):
            new_dir = self.add_directory(dest_dir, name_type, name)
            self.import_tree(local_path, _safe_join(dest_dir.rstrip("/") or "/",
                                                    new_dir), name_type)
            return new_dir
        iso_path = self.add_file(local_path, dest_dir, name_type, nice_name=name)
        return iso_path.rpartition("/")[2] if name_type == NameType.ISO9660 else name

    # ------------------------------------------------------------------ remove
    def remove(self, path: str, name_type: NameType, is_dir: bool) -> None:
        """Remove a file, or a directory and everything below it.

        Directories are removed from every naming convention in the image,
        so the ISO9660, Rock Ridge, Joliet and UDF trees stay in step.
        """
        if self._iso is None:
            raise RuntimeError("No image is open")
        if path in ("", "/"):
            raise ValueError("The root directory cannot be removed")
        if is_dir:
            self._remove_tree(path, name_type)
        else:
            self._remove_file(path, name_type)
        self._trees = {}
        self._mark_dirty()

    def _remove_file(self, path: str, name_type: NameType) -> None:
        rec = self.stat(path, name_type)
        if rec.is_dir:
            raise ValueError(f"'{path}' is a directory")
        # pycdlib removes a file from every convention given any one path;
        # Rock Ridge is addressed through the ISO9660 record it lives on.
        if name_type == NameType.ROCK_RIDGE:
            kw = {"iso_path": self._iso.full_path_from_dirrecord(rec.record)}
        else:
            kw = self._path_kwarg(path, name_type)
        self._iso.rm_file(**kw)
        if rec.size == 0:
            self._remove_empty_file_links(path, name_type, rec)

    def _remove_empty_file_links(self, path: str, name_type: NameType,
                                 rec: IsoRecord) -> None:
        """Remove the other-convention entries of a zero-byte file.

        Zero-byte files have no shared data extent, so pycdlib cannot follow
        the link between their ISO9660, Joliet and UDF entries and removes
        only the one that was named.  The rest are matched by name in the
        same parent directory.
        """
        names = _record_names(rec.record) if rec.record is not None else set()
        names.add(rec.name.casefold())
        parent = self._ensure_node(path.rpartition("/")[0] or "/", name_type)
        for nt in self.available_name_types():
            if nt in (name_type, NameType.ROCK_RIDGE) or (
                    nt == NameType.ISO9660 and name_type == NameType.ROCK_RIDGE):
                continue
            parent_path = getattr(parent, _NODE_ATTR[nt])
            if parent_path is None:
                continue
            for other in self.list_dir(parent_path, nt):
                if other.is_dir or other.size != 0:
                    continue
                if other.record is not None and _record_names(other.record) & names:
                    self._iso.rm_file(**self._path_kwarg(other.path, nt))
                    break

    def _remove_tree(self, path: str, name_type: NameType) -> None:
        node = self._ensure_node(path, name_type)
        kwargs = {key: getattr(node, attr) for key, attr in (
            ("iso_path", "iso_path"), ("joliet_path", "joliet_path"),
            ("udf_path", "udf_path")) if getattr(node, attr)}
        if not kwargs:
            raise ValueError(f"'{path}' was not found in any naming convention")
        for rec in self.list_dir(path, name_type):
            if rec.is_dir:
                self._remove_tree(rec.path, name_type)
            else:
                self._remove_file(rec.path, name_type)
        self._iso.rm_directory(**kwargs)
        self._trees = {}

    # ------------------------------------------------------------------ rename
    def rename(self, path: str, name_type: NameType, new_name: str,
               is_dir: bool) -> str:
        """Rename an entry; returns the name it got in ``name_type``.

        pycdlib has no rename, so the entry is copied out to a scratch
        directory, removed, and added back under the new name (directories
        recursively).  The scratch copy stays until the image is closed,
        because pycdlib reads added files when the image is written.
        Timestamps and permissions of the entry are those of the copies.
        """
        if self._iso is None:
            raise RuntimeError("No image is open")
        if not _is_safe_component(new_name):
            raise ValueError(f"Invalid name: {new_name!r}")
        parent_path = path.rpartition("/")[0] or "/"
        if self._scratch is None:
            self._scratch = tempfile.TemporaryDirectory(prefix="iso-scalpel-")
        hold = tempfile.mkdtemp(dir=self._scratch.name)
        local = os.path.join(hold, new_name)
        if is_dir:
            self.extract_dir(path, name_type, local)
        else:
            self.extract_file(path, name_type, local)
        self.remove(path, name_type, is_dir=is_dir)
        result = self.add_path(local, parent_path, name_type)
        self._mark_dirty()
        return result

    # ------------------------------------------------------------------ extract
    def extract_file(self, iso_path: str, name_type: NameType,
                     local_path: str) -> None:
        """Extract a single file to ``local_path``."""
        if self._iso is None:
            raise RuntimeError("No image is open")
        kw = self._path_kwarg(iso_path, name_type)
        os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
        self._iso.get_file_from_iso(local_path, **kw)

    def extract_dir(self, iso_path: str, name_type: NameType,
                    local_dir: str) -> None:
        """Recursively extract a directory tree to ``local_dir``.

        Entries whose names cannot be a single host path component, and
        Rock Ridge symbolic links, are skipped with a warning, and nothing
        is written through a symlink that already exists in the destination.
        """
        if self._iso is None:
            raise RuntimeError("No image is open")
        os.makedirs(local_dir, exist_ok=True)
        for rec in self.list_dir(iso_path, name_type):
            if not _is_safe_component(rec.name):
                sys.stderr.write(f"warning: skipped unsafe name {rec.name!r} "
                                 f"in {iso_path}\n")
                continue
            if rec.is_symlink:
                sys.stderr.write(f"warning: skipped symbolic link {rec.path}\n")
                continue
            dest = os.path.join(local_dir, rec.name)
            if os.path.islink(dest):
                raise OSError(f"Refusing to write through symbolic link {dest}")
            if rec.is_dir:
                self.extract_dir(rec.path, name_type, dest)
            else:
                self.extract_file(rec.path, name_type, dest)

    # ------------------------------------------------------------------ props
    def get_properties(self) -> VolumeProperties:
        """Read the current volume descriptors into a snapshot."""
        if self._iso is None:
            return VolumeProperties()
        p = VolumeProperties(
            has_joliet=self.has_joliet,
            has_rock_ridge=self.has_rock_ridge,
            has_udf=self.has_udf,
            interchange_level=int(getattr(self._iso, "interchange_level", 0)
                                  or self._options.interchange_level),
            block_size=self._block_size(),
            total_size=self._image_size(),
        )
        # pycdlib exposes the primary volume descriptor (PVD).  Some
        # identifier fields are ``FileOrTextIdentifier`` objects (which
        # expose ``.text`` -> bytes); others are plain bytes.
        def _id(val) -> str:
            if val is None:
                return ""
            if hasattr(val, "text"):
                val = val.text
            return _decode(val).strip()

        try:
            pvd = self._iso.pvd
            p.volume_label = _id(getattr(pvd, "volume_identifier", b""))
            p.system_id = _id(getattr(pvd, "system_identifier", b""))
            p.volume_set_id = _id(getattr(pvd, "volume_set_identifier", b""))
            p.publisher = _id(getattr(pvd, "publisher_identifier", b""))
            p.preparer = _id(getattr(pvd, "preparer_identifier", b""))
            p.application = _id(getattr(pvd, "application_identifier", b""))
            p.copyright_file = _id(getattr(pvd, "copyright_file_identifier", b""))
            p.abstract_file = _id(getattr(pvd, "abstract_file_identifier", b""))
            p.bibliographic_file = _id(getattr(pvd, "bibliographic_file_identifier", b""))
        except _PYCDLIB_ERRORS:
            # A minimal or damaged image may have no readable PVD; the
            # default empty strings remain.
            pass
        if self.has_joliet:
            p.joliet_level = self._joliet_level()
        if self.has_rock_ridge:
            p.rock_ridge_version = self._iso.rock_ridge or None
        if self.has_udf:
            p.udf_version = self._udf_revision()
        return p

    def set_identifiers(self, **fields: str) -> None:
        """Update primary volume descriptor identifiers.

        Accepted keys: ``volume_label``, ``system_id``, ``volume_set_id``,
        ``publisher``, ``preparer`` and ``application``.  Values are stored
        as ASCII (other characters become ``?``), space padded and cut to
        the field width; the volume label is upper-cased and also written
        to the Joliet descriptor when the image has one.
        """
        if self._iso is None:
            raise RuntimeError("No image is open")
        unknown = set(fields) - set(_PVD_FIELD_WIDTHS)
        if unknown:
            raise ValueError(f"Unknown identifier field(s): {', '.join(sorted(unknown))}")
        pvd = self._iso.pvd
        for key, value in fields.items():
            width = _PVD_FIELD_WIDTHS[key]
            text = (value or "").strip()
            if key == "volume_label":
                text = text.upper()
            raw = text.encode("ascii", "replace")[:width].ljust(width, b" ")
            if key == "volume_label":
                pvd.volume_identifier = raw
                if self._iso.joliet_vd is not None:
                    enc = text[:16].encode("utf-16-be")
                    self._iso.joliet_vd.volume_identifier = (
                        enc + b"\x00 " * ((32 - len(enc)) // 2))
                self._options.volume_label = text
            elif key == "system_id":
                pvd.system_identifier = raw
            elif key == "volume_set_id":
                pvd.volume_set_identifier = raw
            else:
                attr = {"publisher": "publisher_identifier",
                        "preparer": "preparer_identifier",
                        "application": "application_identifier"}[key]
                getattr(pvd, attr).text = raw
        self._mark_dirty()

    def set_volume_label(self, label: str) -> None:
        """Update the volume identifier (see :meth:`set_identifiers`)."""
        self.set_identifiers(volume_label=label)

    # ------------------------------------------------------------------ boot
    def get_boot_info(self) -> BootInfo:
        return self._boot

    def set_boot(self, info: BootInfo, boot_file_local: str | None) -> None:
        """Configure El Torito boot.

        ``boot_file_local`` is a host path to the boot image; it will be
        added into the ISO first, then referenced by the boot catalog.
        """
        if self._iso is None:
            raise RuntimeError("No image is open")
        if not boot_file_local and not info.boot_image_path:
            raise ValueError("A boot image is required")
        # add the boot file into the image if a local file was given
        if boot_file_local:
            info.boot_image_path = self.add_file(
                boot_file_local, "/", self.default_name_type(),
                nice_name=os.path.basename(boot_file_local))
        kwargs = {
            "bootfile_path": info.boot_image_path,
            "bootcatfile": self._ensure_abs(info.boot_catalog_path or "BOOT.CAT;1"),
            "platform_id": info.platform_id,
            "boot_info_table": info.boot_info_table,
            "efi": info.efi,
            "media_name": info.media_name,
            "bootable": info.bootable,
            "boot_load_seg": info.load_segment,
        }
        if info.load_size is not None:
            kwargs["boot_load_size"] = info.load_size
        # Joliet / UDF / Rock-Ridge boot-catalog names derive from the ISO
        # catalog name, lower-cased and stripped of version suffix.
        cat_iso = info.boot_catalog_path or "BOOT.CAT;1"
        cat_stem = cat_iso.lstrip("/").split(";")[0] or "boot.cat"
        bootcat = cat_stem.lower()
        # Dispatch table: each enabled extension gets its convention-specific
        # catalog path key.
        ext_cat_keys = (
            (self.has_rock_ridge, "rr_bootcatname", bootcat),
            (self.has_joliet, "joliet_bootcatfile", "/" + bootcat),
            (self.has_udf, "udf_bootcatfile", "/" + bootcat),
        )
        for enabled, key, value in ext_cat_keys:
            if enabled:
                kwargs[key] = value
        self._iso.add_eltorito(**kwargs)
        self._boot = self._read_boot_info()
        self._boot.boot_info_table = info.boot_info_table
        self._mark_dirty()

    def clear_boot(self) -> None:
        """Remove an existing El Torito boot configuration."""
        if self._iso is None:
            return
        try:
            self._iso.rm_eltorito()
        except _PYCDLIB_ERRORS as exc:
            # No boot record present, or pycdlib refused -- either way the
            # caller wants a clean slate; surface the reason on stderr.
            sys.stderr.write(f"warning: rm_eltorito failed: {exc}\n")
        self._boot = BootInfo()
        self._mark_dirty()

    # ------------------------------------------------------------------ internals
    def _path_kwarg(self, path: str, name_type: NameType) -> dict[str, str]:
        """Translate (path, name_type) into the right pycdlib keyword."""
        return {_PATH_KWARG[name_type]: path}

    def _extension_kwargs(self, node: _DirNode, nice_name: str) -> dict[str, str]:
        """Rock Ridge / Joliet / UDF keywords for a new entry in ``node``."""
        kwargs: dict[str, str] = {}
        if self.has_rock_ridge:
            kwargs["rr_name"] = nice_name
        if self.has_joliet and node.joliet_path is not None:
            kwargs["joliet_path"] = _safe_join(node.joliet_path, nice_name)
        if self.has_udf and node.udf_path is not None:
            kwargs["udf_path"] = _safe_join(node.udf_path, nice_name)
        return kwargs

    def _root(self, name_type: NameType) -> _DirNode:
        root = self._trees.get(name_type)
        if root is None:
            root = _DirNode(
                name="/",
                iso_path="/",
                rr_path="/" if self.has_rock_ridge else None,
                joliet_path="/" if self.has_joliet else None,
                udf_path="/" if self.has_udf else None,
            )
            self._trees[name_type] = root
        return root

    def _ensure_node(self, dir_path: str, name_type: NameType) -> _DirNode:
        """Return the :class:`_DirNode` for ``dir_path``, loading if needed."""
        if self._iso is None:
            raise RuntimeError("No image is open")
        node = self._root(name_type)
        for part in (p for p in dir_path.split("/") if p):
            self._load_node(node, name_type)
            if part not in node.children:
                raise KeyError(f"Directory '{part}' not found in '{node.name}'")
            node = node.children[part]
        return node

    def _load_node(self, node: _DirNode, name_type: NameType) -> None:
        """Populate ``node.children`` from the image (once)."""
        if node.loaded:
            return
        path = getattr(node, _NODE_ATTR[name_type])
        if path is None:
            raise KeyError(f"'{node.name}' has no {name_type.value} directory")
        for rec in self.list_dir(path, name_type):
            if rec.is_dir:
                node.children[rec.name] = self._child_node(node, rec)
        node.loaded = True

    def _child_node(self, parent: _DirNode, rec: IsoRecord) -> _DirNode:
        """Build the node for directory ``rec`` listed under ``parent``.

        The record names the directory in its own convention; its
        counterparts in the other conventions are found by name among the
        parent's subdirectories there.
        """
        nt = rec.name_type
        names = _record_names(rec.record) if rec.record is not None else set()
        names.add(rec.name.casefold())

        if nt in (NameType.ISO9660, NameType.ROCK_RIDGE):
            iso_rec = rec.record
        else:
            mangled = mangle_iso9660_name(
                rec.name, is_dir=True,
                interchange_level=self._options.interchange_level).casefold()
            iso_rec = self._match_child_dir(parent.iso_path, NameType.ISO9660,
                                            names | {mangled})
        iso_path = None
        rr_path = None
        if iso_rec is not None:
            names |= _record_names(iso_rec)
            iso_path = _safe_join(parent.iso_path, _decode(iso_rec.file_identifier()))
            rr = getattr(iso_rec, "rock_ridge", None)
            if parent.rr_path is not None and rr is not None:
                rr_path = _safe_join(parent.rr_path, _decode(rr.name()))

        def _other(conv: NameType, parent_path: str | None) -> str | None:
            if parent_path is None:
                return None
            if nt == conv:
                return rec.path
            match = self._match_child_dir(parent_path, conv, names)
            if match is None:
                return None
            return _safe_join(parent_path, _decode(match.file_identifier()))

        return _DirNode(
            name=rec.name,
            iso_path=iso_path,
            rr_path=rr_path,
            joliet_path=_other(NameType.JOLIET, parent.joliet_path),
            udf_path=_other(NameType.UDF, parent.udf_path),
        )

    def _match_child_dir(self, parent_path: str | None, name_type: NameType,
                         names: set[str]):
        """First subdirectory of ``parent_path`` whose name is in ``names``."""
        if parent_path is None or self._iso is None:
            return None
        try:
            children = list(self._iso.list_children(**self._path_kwarg(parent_path, name_type)))
        except _PYCDLIB_ERRORS:
            return None
        for child in children:
            if child is None or not child.is_dir():
                continue
            if child.file_identifier() in (b".", b".."):
                continue
            if _record_names(child) & names:
                return child
        return None

    def _unique_iso9660_name(self, nice_name: str, node: _DirNode,
                             is_dir: bool) -> str:
        """Generate a collision-free ISO9660 identifier for a new entry."""
        base = mangle_iso9660_name(nice_name, is_dir=is_dir,
                                   interchange_level=self._options.interchange_level)
        # Collect existing ISO9660 names so the new one does not collide.
        try:
            existing = {rec.raw_name.split(";")[0]
                        for rec in self.list_dir(node.iso_path, NameType.ISO9660)}
        except _PYCDLIB_ERRORS:
            existing = set()
        candidate = base
        cand_base = candidate.split(";")[0]
        n = 1
        while cand_base in existing:
            n += 1
            if is_dir:
                candidate = f"{base[:7]}_{n}"
            else:
                stem = base.split(";")[0]
                if "." in stem:
                    s, e = stem.rsplit(".", 1)
                    candidate = f"{s[:6]}_{n}.{e};1"
                else:
                    candidate = f"{stem[:7]}_{n};1"
            cand_base = candidate.split(";")[0]
        return candidate

    def _unique_nice_name(self, nice_name: str, node: _DirNode) -> str:
        """``nice_name``, numbered if a sibling already uses it."""
        existing: set[str] = set()
        for nt in self.available_name_types():
            if nt == NameType.ISO9660:
                continue
            parent_path = getattr(node, _NODE_ATTR[nt])
            if parent_path is None:
                continue
            with contextlib.suppress(*_PYCDLIB_ERRORS):
                existing |= {rec.name.casefold()
                             for rec in self.list_dir(parent_path, nt)}
        candidate = nice_name
        n = 1
        stem, ext = os.path.splitext(nice_name)
        while candidate.casefold() in existing:
            n += 1
            candidate = f"{stem}_{n}{ext}"
        return candidate

    def _read_vol_ident(self) -> str:
        try:
            return _decode(self._iso.pvd.volume_identifier).strip()
        except _PYCDLIB_ERRORS:
            return ""

    def _block_size(self) -> int:
        try:
            return int(self._iso.pvd.logical_block_size())
        except _PYCDLIB_ERRORS:
            return self._options.block_size

    def _joliet_level(self) -> int | None:
        vd = getattr(self._iso, "joliet_vd", None)
        if vd is None:
            return None
        return _JOLIET_ESCAPES.get(bytes(vd.escape_sequences[:3]))

    def _udf_revision(self) -> str | None:
        """UDF revision from the logical volume's domain identifier suffix.

        The first two suffix bytes hold the revision as little-endian BCD
        (``0x0102`` is UDF 1.02, ``0x0260`` is UDF 2.60).
        """
        try:
            suffix = self._iso.udf_main_descs.logical_volumes[0].domain_ident.suffix
            rev = suffix[0] | (suffix[1] << 8)
        except (*_PYCDLIB_ERRORS, AttributeError, IndexError, TypeError):
            return None
        return f"{rev >> 8:x}.{rev & 0xFF:02x}"

    def _iso_path_of(self, linked_records) -> str:
        """ISO9660 path among an inode's linked directory records."""
        paths = []
        for rec, _is_pvd in linked_records:
            if isinstance(rec, _pycdlib_dr.DirectoryRecord):
                with contextlib.suppress(*_PYCDLIB_ERRORS):
                    paths.append(self._iso.full_path_from_dirrecord(rec))
        for path in paths:
            if ";" in path:
                return path
        return paths[0] if paths else ""

    def _read_boot_info(self) -> BootInfo:
        """Read the El Torito boot catalog of the image, if it has one."""
        info = BootInfo()
        try:
            cat = self._iso.eltorito_boot_catalog
        except _PYCDLIB_ERRORS:
            cat = None
        if cat is None:
            return info
        entry = cat.initial_entry
        info.enabled = True
        info.bootable = entry.boot_indicator == 0x88
        info.platform_id = int(cat.validation_entry.platform_id)
        info.efi = info.platform_id == 0xEF
        info.media_name = _MEDIA_NAMES.get(int(entry.boot_media_type), "noemul")
        info.load_segment = int(entry.load_segment)
        info.load_size = int(entry.sector_count)
        if entry.inode is not None:
            info.boot_image_path = self._iso_path_of(entry.inode.linked_records)
        cat_paths = [self._iso.full_path_from_dirrecord(rec) for rec in cat.dirrecords
                     if isinstance(rec, _pycdlib_dr.DirectoryRecord)]
        info.boot_catalog_path = next((p for p in cat_paths if ";" in p),
                                      cat_paths[0] if cat_paths else "")
        return info

    def _image_size(self) -> int:
        """Total image size in bytes = ``space_size`` blocks * block size."""
        try:
            return int(self._iso.pvd.space_size) * self._block_size()
        except _PYCDLIB_ERRORS:
            return 0

    def _mark_dirty(self) -> None:
        self._dirty = True

    @staticmethod
    def _ensure_abs(path: str) -> str:
        """Ensure an ISO-style path starts with '/'."""
        if not path:
            return "/"
        return path if path.startswith("/") else "/" + path

    def _pycdlib_progress(self, done, total, *args) -> None:
        if self._cancel:
            raise SaveCancelled("Save cancelled")
        if self.progress_cb:
            # A non-numeric or missing progress value is not fatal; suppress
            # the conversion error so the write continues uninterrupted.
            with contextlib.suppress(TypeError, ValueError):
                self.progress_cb("write", int(done), int(total))
