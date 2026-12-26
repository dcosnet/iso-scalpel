# Quick Start

> **Prerequisite:** Python 3.10 or newer (`python3 --version`).

## Install

```bash
tar xzf iso-scalpel-1.2.0.tar.gz
cd iso-scalpel

python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

On PEP 668 distributions (Arch, Fedora, Debian 12+) `pip install` against
the system Python is refused, so use the venv above or the distro
packages (for example `sudo pacman -S python-pyside6 python-pycdlib`).
Run `python main.py --check-deps` to see what is missing.

To install commands on your PATH instead: `pip install .` in a venv, or
`pipx install .`. That gives `iso-scalpel` (GUI) and `iso-scalpel-cli`.

On a minimal Debian or Ubuntu system, also install the Qt runtime:

```bash
sudo apt install libegl1 libgl1 libglib2.0-0 libfontconfig1 \
                 libdbus-1-3 libxkbcommon0 libxcb-cursor0
```

## GUI

```bash
python main.py                     # empty window
python main.py my_image.iso        # open an image
```

Left pane: your filesystem. Right pane: the image. `Ctrl+Shift+X` swaps
them. The **View** box on the image pane picks the naming convention
(UDF, Rock Ridge, Joliet, ISO 9660) the image is shown and edited in.

### Create an image

1. **Image → New…** (`Ctrl+N`).
2. Set the volume label and the ISO 9660 interchange level.
3. Tick Joliet, Rock Ridge and/or UDF (UDF fixes the block size at 2048).
4. **OK**, then add files and **Save** (`Ctrl+S`).

### Add, rename, delete

Drag files from the filesystem pane onto a folder in the image pane, or
select them and press `Insert`. `Ctrl+Shift+N` makes a folder, `F2`
renames, `Delete` deletes (folders with everything in them). Changes are
written to every naming convention and kept in memory until you save.

### Extract

Select entries in the image pane and press `Ctrl+E`.

### Volume identifiers

**Image → Properties…** (`Alt+Enter`): edit the label, publisher,
preparer, application, system and volume-set identifiers, then **Apply**
and save.

### Make it bootable

**Tools → Boot Image…** (`Ctrl+B`): pick the boot file on disk, the
platform (x86 or EFI), the media type and the load size. The file is
added to the image root and the boot catalog is created as `BOOT.CAT`.

### Compare two images

**Tools → Compare Images…** (`Ctrl+D`): pick image A and image B and
**Compare**. Entries are matched by path and marked added (`+`), removed
(`-`), modified (`M`, size or date differs) or unchanged (`=`). File
contents are not read.

## CLI

```bash
python cli.py --help               # or iso-scalpel-cli --help when installed
```

```bash
# create, with Joliet + Rock Ridge + UDF, adding a file and a folder
python cli.py new disc.iso -l MYDISC --joliet 3 --rock-ridge 1.09 --udf 2.60 \
    --add readme.txt --add ./docs

# look inside
python cli.py list disc.iso -r
python cli.py list disc.iso /docs --view joliet
python cli.py info disc.iso

# change it (each command saves the image)
python cli.py add disc.iso ./more.txt /docs
python cli.py mkdir disc.iso /boot
python cli.py mv disc.iso /docs/more.txt notes.txt
python cli.py rm disc.iso /docs/notes.txt
python cli.py label disc.iso --volume MYDISC2 --publisher "Me"

# get files out
python cli.py extract disc.iso /readme.txt ./readme-copy.txt
python cli.py extract disc.iso /docs ./docs-copy

# boot record
python cli.py boot disc.iso --set isolinux.bin --info-table --load-size 4
python cli.py boot disc.iso --set efiboot.img --platform 0xEF
python cli.py boot disc.iso
python cli.py boot disc.iso --clear

# compare (exit 0 same, 1 different, 2 error)
python cli.py diff old.iso new.iso
python cli.py diff old.iso new.iso --all
```

Paths inside the image follow the view (`-v iso9660|rr|joliet|udf`,
default: the richest one in the image). In the `iso9660` view file names
end in `;1`, for example `/README.TXT;1`.

## Scripting

The engine does not import Qt:

```python
from iso_scalpel.iso_handler import IsoHandler, NewIsoOptions
from iso_scalpel.diff import diff_images, format_diff_text

iso = IsoHandler()
iso.new(NewIsoOptions(volume_label="BACKUP", joliet=3, rock_ridge="1.09"))
nt = iso.default_name_type()
iso.add_path("readme.txt", "/", nt)      # a file
iso.add_path("photos", "/", nt)          # a folder, recursively
iso.save("backup.iso")
iso.close()

a = IsoHandler(); a.open("old.iso")
b = IsoHandler(); b.open("new.iso")
print(format_diff_text(diff_images(a, b)))
a.close(); b.close()
```

## Tests

```bash
pip install -e '.[dev]'
QT_QPA_PLATFORM=offscreen python -m pytest
```

## More

- [README.md](README.md): features, CLI reference, known issues
- [CHANGELOG.md](CHANGELOG.md): what changed in each release
- [BLOG.md](BLOG.md): notes on this release
