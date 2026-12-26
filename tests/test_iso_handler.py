"""Tests for :mod:`iso_scalpel.iso_handler` against real images on disk."""

from __future__ import annotations

import hashlib
import os

import pytest

pytest.importorskip("pycdlib")

from iso_scalpel.iso_handler import (  # noqa: E402 -- after importorskip
    BootInfo,
    IsoHandler,
    NewIsoOptions,
    SaveCancelled,
)
from iso_scalpel.iso_record import NameType  # noqa: E402


def _digest(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


@pytest.fixture
def tree(tmp_path):
    """A host tree with random data, a nested folder and an empty file."""
    src = tmp_path / "src"
    (src / "docs" / "sub").mkdir(parents=True)
    (src / "big.bin").write_bytes(os.urandom(300_000))
    (src / "docs" / "Readme.txt").write_text("hello scalpel\n")
    (src / "docs" / "sub" / "data.bin").write_bytes(os.urandom(5_000))
    (src / "docs" / "empty.txt").write_bytes(b"")
    return src


def _make(tmp_path, tree, **opts) -> str:
    out = str(tmp_path / "img.iso")
    h = IsoHandler()
    h.new(NewIsoOptions(volume_label="TESTVOL", **opts))
    nt = h.default_name_type()
    h.add_path(str(tree / "big.bin"), "/", nt)
    h.add_path(str(tree / "docs"), "/", nt)
    h.save(out)
    h.close()
    return out


FULL = {"joliet": 3, "rock_ridge": "1.09", "udf": "2.60"}


def test_in_place_save_keeps_existing_data(tmp_path, tree):
    """Adding to an image and saving over it must not corrupt old files."""
    img = _make(tmp_path, tree, joliet=3, rock_ridge="1.09")
    extra = tmp_path / "extra.bin"
    extra.write_bytes(os.urandom(70_000))

    h = IsoHandler()
    h.open(img)
    h.add_path(str(extra), "/", NameType.ROCK_RIDGE)
    h.save(img)
    h.close()

    h.open(img)
    out = tmp_path / "out"
    h.extract_file("/big.bin", NameType.ROCK_RIDGE, str(out / "big.bin"))
    h.extract_file("/extra.bin", NameType.ROCK_RIDGE, str(out / "extra.bin"))
    h.extract_dir("/docs", NameType.ROCK_RIDGE, str(out / "docs"))
    h.close()
    assert _digest(out / "big.bin") == _digest(tree / "big.bin")
    assert _digest(out / "extra.bin") == _digest(extra)
    assert _digest(out / "docs" / "sub" / "data.bin") == \
        _digest(tree / "docs" / "sub" / "data.bin")
    assert not [n for n in os.listdir(tmp_path) if n.endswith(".part")]


def test_rock_ridge_view_uses_rock_ridge_names(tmp_path, tree):
    img = _make(tmp_path, tree, rock_ridge="1.09")
    h = IsoHandler()
    h.open(img)
    assert [r.path for r in h.list_dir("/", NameType.ROCK_RIDGE)] == ["/docs", "/big.bin"]
    assert [r.path for r in h.list_dir("/", NameType.ISO9660)] == ["/DOCS", "/BIG.BIN;1"]
    assert h.stat("/docs/Readme.txt", NameType.ROCK_RIDGE).size == 14
    h.close()


@pytest.mark.parametrize("view", [NameType.ISO9660, NameType.ROCK_RIDGE,
                                  NameType.JOLIET, NameType.UDF])
def test_remove_directory_clears_every_convention(tmp_path, tree, view):
    img = _make(tmp_path, tree, **FULL)
    h = IsoHandler()
    h.open(img)
    path = "/DOCS" if view == NameType.ISO9660 else "/docs"
    h.remove(path, view, is_dir=True)
    h.save(img)
    h.close()

    h.open(img)
    for nt in h.available_name_types():
        names = [r.name.casefold() for r in h.list_dir("/", nt)]
        assert names == ["big.bin"], (nt, names)
    h.close()


def test_rename_survives_save(tmp_path, tree):
    img = _make(tmp_path, tree, joliet=3, rock_ridge="1.09")
    h = IsoHandler()
    h.open(img)
    h.rename("/docs", NameType.ROCK_RIDGE, "papers", is_dir=True)
    h.rename("/big.bin", NameType.ROCK_RIDGE, "large.bin", is_dir=False)
    h.save(img)
    h.close()

    h.open(img)
    names = sorted(r.name for r in h.list_dir("/", NameType.ROCK_RIDGE))
    assert names == ["large.bin", "papers"]
    out = tmp_path / "large.bin"
    h.extract_file("/large.bin", NameType.ROCK_RIDGE, str(out))
    assert _digest(out) == _digest(tree / "big.bin")
    assert h.stat("/papers/sub/data.bin", NameType.JOLIET).size == 5_000
    h.close()


def test_properties_read_from_image(tmp_path, tree):
    img = _make(tmp_path, tree, interchange_level=3, **FULL)
    h = IsoHandler()
    h.open(img)
    p = h.get_properties()
    assert p.volume_label == "TESTVOL"
    assert p.block_size == 2048
    assert p.interchange_level == 3
    assert p.joliet_level == 3
    assert p.rock_ridge_version == "1.09"
    assert p.udf_version and p.udf_version[0].isdigit()
    h.close()


def test_set_identifiers_persist(tmp_path, tree):
    img = _make(tmp_path, tree, joliet=3)
    h = IsoHandler()
    h.open(img)
    h.set_identifiers(volume_label="new label", publisher="Pub", preparer="Prep",
                      application="App", system_id="LINUX", volume_set_id="SET")
    h.save(img)
    h.close()
    h.open(img)
    p = h.get_properties()
    assert (p.volume_label, p.publisher, p.preparer, p.application,
            p.system_id, p.volume_set_id) == ("NEW LABEL", "Pub", "Prep", "App",
                                              "LINUX", "SET")
    h.close()
    h.new(NewIsoOptions())
    with pytest.raises(ValueError):
        h.set_identifiers(colour="red")
    h.close()


def test_boot_record_reads_back(tmp_path, tree):
    img = _make(tmp_path, tree, rock_ridge="1.09")
    boot = tmp_path / "boot.img"
    boot.write_bytes(os.urandom(4 * 2048))
    h = IsoHandler()
    h.open(img)
    h.set_boot(BootInfo(platform_id=0, media_name="noemul", load_size=4),
               boot_file_local=str(boot))
    h.save(img)
    h.close()

    h.open(img)
    info = h.get_boot_info()
    assert info.enabled and info.bootable
    assert info.boot_image_path == "/BOOT.IMG;1"
    assert info.boot_catalog_path == "/BOOT.CAT;1"
    assert info.load_size == 4
    assert info.media_name == "noemul"
    h.close()


def test_extract_skips_unsafe_names(tmp_path, tree, monkeypatch):
    img = _make(tmp_path, tree, rock_ridge="1.09")
    h = IsoHandler()
    h.open(img)
    real = h.list_dir

    def hostile(path, nt):
        recs = real(path, nt)
        for r in recs:
            if r.name == "big.bin":
                r.name = "../escape.bin"
        return recs

    monkeypatch.setattr(h, "list_dir", hostile)
    dest = tmp_path / "x" / "dest"
    h.extract_dir("/", NameType.ROCK_RIDGE, str(dest))
    h.close()
    assert not (tmp_path / "x" / "escape.bin").exists()
    assert (dest / "docs" / "Readme.txt").read_text() == "hello scalpel\n"


def test_cancelled_save_leaves_target(tmp_path, tree):
    img = _make(tmp_path, tree)
    before = _digest(img)
    h = IsoHandler()
    h.open(img)
    h.add_path(str(tree / "docs"), "/", h.default_name_type())
    h.progress_cb = lambda *_a: h.cancel()
    with pytest.raises(SaveCancelled):
        h.save(img)
    h.close()
    assert _digest(img) == before
    assert not [n for n in os.listdir(tmp_path) if n.endswith(".part")]


def test_zero_byte_file_removed_everywhere(tmp_path, tree):
    img = _make(tmp_path, tree, joliet=3, rock_ridge="1.09")
    h = IsoHandler()
    h.open(img)
    h.remove("/docs/empty.txt", NameType.ROCK_RIDGE, is_dir=False)
    h.save(img)
    h.close()
    h.open(img)
    for nt in h.available_name_types():
        names = [r.name.casefold() for r in h.list_dir(
            "/DOCS" if nt == NameType.ISO9660 else "/docs", nt)]
        assert "empty.txt" not in names and "empty" not in names, (nt, names)
    h.close()
