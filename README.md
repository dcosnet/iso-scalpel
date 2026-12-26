# ISO Scalpel

A disc-image editor for ISO 9660, Rock Ridge, Joliet and UDF images,
built with PySide6 (Qt 6) and [pycdlib](https://github.com/clalancette/pycdlib).
It runs as a desktop application or from the command line.

**Author:** Jeremy Anderson · <info@dcos.net> · <https://dcos.net>
**License:** GPL-2.0-or-later
**Version:** 1.2.0

---

## Features

- Create images at ISO 9660 interchange level 1, 2 or 3, with any mix of
  Joliet (level 1/2/3), Rock Ridge (1.09/1.10/1.12) and UDF
- Open existing images and browse them in each naming convention
- Add files and folders, create folders, rename, delete; every change is
  written to all naming conventions in the image
- Extract files and folder trees back to disk
- Edit the volume label, publisher, preparer, application, system and
  volume-set identifiers
- Read and write El Torito boot records (BIOS and EFI)
- Compare the filesystems of two images
- Command-line interface with the same operations

Saving writes the new image beside the target and renames it into place,
so a failed or cancelled save leaves the file on disk as it was.

## Requirements

- Python 3.10 or newer
- PySide6 6.6 or newer (GUI only; the CLI does not import Qt)
- pycdlib 1.13 or newer

On a minimal Debian or Ubuntu system the Qt runtime also needs:

```bash
sudo apt install libegl1 libgl1 libglib2.0-0 libfontconfig1 \
                 libdbus-1-3 libxkbcommon0 libxcb-cursor0
```

## Install

From the release tarball:

```bash
tar xzf iso-scalpel-1.2.0.tar.gz
cd iso-scalpel
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

To get `iso-scalpel` (GUI) and `iso-scalpel-cli` commands on your PATH,
install the folder as a package instead: `pip install .` inside a venv,
or `pipx install .`.

## Running the GUI

```bash
python main.py                     # empty window
python main.py my_image.iso        # open an image
python main.py --check-deps        # report missing packages and exit
python main.py --no-install-deps   # report missing packages, never offer to install
python main.py --reset-layout      # delete saved settings and exit
```

When PySide6 or pycdlib is missing, `main.py` names what is missing and
the install command for the detected distribution. In an interactive
terminal it offers, in order: a project `.venv`, the distro package
manager (with `sudo`, only after you confirm), and
`pip install --user --break-system-packages` as the last choice.

The window has two panes: the host filesystem and the open image. Each has
back/forward/up history, a breadcrumb bar and a filter box; the filesystem
side takes extra tabs (`Ctrl+T`). `Ctrl+Shift+X` swaps the panes. The
**View** selector on the image pane switches between the naming
conventions the image carries (it starts on the richest one: UDF, then
Rock Ridge, then Joliet, then ISO 9660).

Files can be dragged from the filesystem pane onto the image pane, or
added with `Insert`.

## Running the CLI

```bash
python cli.py --help               # from the source folder
iso-scalpel-cli --help             # after pip/pipx install
```

| Command | Description |
|---------|-------------|
| `new` | Create a new image, optionally adding files (`--add PATH[:ISO_DIR]`, repeatable) |
| `list` | List a directory (`-r` for the whole tree) |
| `info` | Show volume metadata |
| `label` | Change volume identifiers (`--volume`, `--publisher`, `--preparer`, `--application`, `--system-id`, `--volume-set`) |
| `add` | Add a file or folder |
| `mkdir` | Create a folder, with any missing parent folders |
| `mv` | Rename an entry within its folder |
| `extract` | Extract a file or folder |
| `rm` | Remove a file, or a folder and everything in it |
| `boot` | Show, set (`--set FILE`) or remove (`--clear`) the El Torito boot record |
| `diff` | Compare the filesystems of two images |
| `gui` | Launch the graphical interface |

Commands that take paths inside the image accept `-v/--view` with
`iso9660`, `rr`, `joliet` or `udf`; the default is the richest convention
in the image. In the `iso9660` view, file names carry their `;1` version
suffix (`/README.TXT;1`).

Examples:

```bash
# create an image with Joliet, Rock Ridge and UDF, adding a file and a folder
python cli.py new disc.iso -l MYDISC --joliet 3 --rock-ridge 1.09 --udf 2.60 \
    --add readme.txt --add ./docs

python cli.py list disc.iso -r
python cli.py list disc.iso /docs --view joliet
python cli.py info disc.iso

python cli.py add disc.iso ./photos /docs
python cli.py mkdir disc.iso /boot/grub
python cli.py mv disc.iso /readme.txt README
python cli.py label disc.iso --volume BACKUP_2026 --publisher "Me"

python cli.py extract disc.iso /README ./out.txt
python cli.py extract disc.iso /docs ./docs-copy
python cli.py rm disc.iso /docs

python cli.py boot disc.iso --set isolinux.bin --info-table --load-size 4
python cli.py boot disc.iso                 # show the boot record
python cli.py boot disc.iso --clear

python cli.py diff old.iso new.iso
python cli.py diff old.iso new.iso --all --view joliet
```

`diff` exits `0` when the images match, `1` when they differ and `2` on
an error, like `diff(1)`. Every other command exits `0` on success and
`1` on an error.

## Comparing images

`diff` (and **Tools → Compare Images…**, `Ctrl+D`) walks both images in
one naming convention, matches entries by path and reports:

- `+` added (only in the second image)
- `-` removed (only in the first image)
- `M` modified (in both, with a different size or date)
- `=` unchanged

File contents are not read; two files of equal size and date count as
unchanged.

```
--- old.iso
+++ new.iso

2 added, 1 removed, 1 modified, 14 unchanged

 + /newfile.txt  (2048 bytes)
 - /oldfile.txt  (1024 bytes)
 M /readme.txt  (12 -> 48 bytes)

(14 entries unchanged)
```

## Keyboard shortcuts

| Shortcut | Action |
|----------|--------|
| `Ctrl+N` | New image |
| `Ctrl+O` | Open image |
| `Ctrl+S` | Save |
| `Ctrl+Shift+S` | Save As… |
| `Ctrl+W` | Close image |
| `Ctrl+Q` | Quit |
| `Alt+←` / `Alt+→` | Back / forward |
| `Alt+↑` | Up to parent |
| `Ctrl+L` | Go to location |
| `Ctrl+Shift+X` | Swap panes |
| `Ctrl+T` | New filesystem tab |
| `Insert` | Add to image |
| `Ctrl+E` | Extract |
| `Ctrl+Shift+N` | New folder |
| `F2` | Rename |
| `Delete` | Delete |
| `Ctrl+F` | Filter |
| `Ctrl+A` | Select all |
| `Ctrl+Shift+I` | Invert selection |
| `Alt+Enter` | Properties |
| `Ctrl+B` | Boot image |
| `Ctrl+D` | Compare images |
| `F5` | Refresh |
| `Ctrl+,` | Preferences |

## Known issues

1. Deleting a folder from an image written by xorriso, mkisofs or
   genisoimage fails inside pycdlib 1.22 ("Extent number should never grow
   when removing PTR"). The image on disk is left unchanged. Folders in
   images written by ISO Scalpel delete normally, as do files in any image.
2. Rename is a copy-out, delete and add-back: the renamed entry gets the
   timestamps and permissions of the copy, not the originals.
3. pycdlib reports Rock Ridge 1.10 images as 1.09 when it opens them
   (both use the same identifier). The UDF option is named 2.60 in
   pycdlib, but the descriptors it writes declare UDF revision 1.02,
   which is what `info` and Properties show.
4. UDF needs 2048-byte logical blocks; the New Image dialog locks the
   block size when UDF is ticked.
5. Rock Ridge symbolic links are listed as `link` and skipped on
   extraction.
6. The image pane holds one image at a time; only the filesystem side
   takes extra tabs.

## Project layout

```
iso-scalpel/
├── main.py                 # GUI entry point (dependency check first)
├── cli.py                  # CLI entry point from the source folder
├── requirements.txt
├── pyproject.toml
├── README.md  QUICKSTART.md  BLOG.md  CHANGELOG.md  LICENSE
├── iso_scalpel/
│   ├── __init__.py         # version metadata
│   ├── _deps.py            # dependency check and guided install
│   ├── app.py              # QApplication, stylesheet
│   ├── cli.py              # command-line interface
│   ├── config.py           # settings file
│   ├── diff.py             # filesystem diff (no Qt)
│   ├── iso_handler.py      # pycdlib wrapper (no Qt)
│   ├── iso_record.py       # entry records, name and date decoding
│   ├── iso_model.py        # Qt tree model for the image pane
│   ├── main_window.py      # window, menus, toolbar, actions
│   ├── dialogs/            # New, Properties, Boot, Extract, Diff, Settings, About
│   └── widgets/            # filesystem and image panes
└── tests/
```

`iso_handler.py`, `iso_record.py`, `diff.py` and `cli.py` never import
PySide6, so the engine and the CLI run without a display.

## Configuration

Settings are stored as JSON in `$XDG_CONFIG_HOME/iso-scalpel/settings.json`
(`~/.config/iso-scalpel/settings.json` when `XDG_CONFIG_HOME` is unset).
`python main.py --reset-layout` deletes the file.

## Development

```bash
pip install -e '.[dev]'                      # pytest and ruff
QT_QPA_PLATFORM=offscreen python -m pytest   # 111 tests
ruff check .
```

The tests build real images in a scratch folder, including the
in-place save, rename, boot and folder-delete paths. The GUI tests skip
themselves when PySide6 is missing.

## License

Copyright © 2025–2026 Jeremy Anderson <info@dcos.net>.

GPL-2.0-or-later. See [LICENSE](LICENSE) for the full text. This program
comes with ABSOLUTELY NO WARRANTY.

ISO Scalpel is an independent project. No source code from any other ISO
editing tool was used.
