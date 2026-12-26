# ISO Scalpel 1.2.0

ISO Scalpel is a disc-image editor I wrote in Python on top of pycdlib. It
edits ISO 9660 images with Joliet, Rock Ridge and UDF, and El Torito boot
records, from a Qt window or from the command line.

## What 1.2.0 fixes

The biggest fix is in saving. pycdlib does not load an image into
memory; when it writes, it copies the unchanged files out of the image it
opened. ISO Scalpel 1.1 wrote straight over that same file, so adding one
file to an existing image and saving in place truncated the source while
pycdlib was still reading it, and the older files came out as garbage.
The CLI `add`, `rm` and `boot` commands always saved in place, so they
were the easiest way to hit it. 1.2.0 writes to a scratch file beside
the target and renames it over the original. The open handle still
points at the old data, so later saves in the same session read correct
bytes, and a failed or cancelled save leaves the original untouched.

The rest of the fixes come from treating the four naming conventions as
what they are: separate directory trees.

- **Rock Ridge names.** pycdlib keeps Rock Ridge names on the ISO 9660
  records and reaches them through `rr_path`. 1.1 listed the Rock Ridge
  view through `iso_path`, so it showed `BIG.BIN;1` where it should show
  `big.bin`, and `extract /big.bin` failed.
- **Folder delete.** pycdlib removes a file from every tree given any one
  path, but a folder only from the trees you name, and only when it is
  empty. 1.2.0 empties the folder first and names it in the
  ISO 9660, Joliet and UDF trees together.
- **Finding the same folder in another tree.** A folder called `My Docs`
  is `MY_DOCS` in ISO 9660 and `My Docs` in Joliet. Instead of guessing
  the mangled name, the handler matches the folder by name among the
  parent's subfolders in each tree, so adds land in the right place on
  images other tools wrote.
- **Rename.** pycdlib reads added files when it writes, not when you add
  them. Rename copied the entry to a scratch folder, re-added it and
  deleted the folder, so the next save failed. The copy stays until the
  image is closed.

Opened images also report what is really in them: interchange level,
block size, Joliet level, Rock Ridge version, UDF revision, and the boot
image, catalog, platform, media and load size of the El Torito record.
In 1.1 those fields showed defaults. Dates are decoded too (ISO 9660
stores years since 1900 and a zone offset in 15-minute steps), so the
Date column fills in and the diff can see date changes.

## New in the CLI

`label`, `mkdir` and `mv` join `new`, `list`, `info`, `add`, `extract`,
`rm`, `boot` and `diff`, so everything the GUI does to an image can be
scripted. The CLI moved into the package (`iso_scalpel.cli`), and
`pip install .` or `pipx install .` gives you `iso-scalpel-cli` next to
the `iso-scalpel` GUI command.

```
$ iso-scalpel-cli new disc.iso --joliet 3 --rock-ridge 1.09 --add ./docs
$ iso-scalpel-cli mv disc.iso /docs papers
$ iso-scalpel-cli label disc.iso --volume ARCHIVE --publisher "Me"
$ iso-scalpel-cli diff old.iso disc.iso
```

## What it does not do

Deleting a folder from an image built by xorriso or mkisofs trips a
pycdlib 1.22 path-table check and fails; the image stays as it was. The
diff compares names, sizes and dates, not contents. Rename gives the
entry new timestamps. These are listed under Known issues in the README.

## Get it

```sh
tar xzf iso-scalpel-1.2.0.tar.gz
cd iso-scalpel
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python main.py              # GUI
python cli.py --help        # CLI
```

Source: <https://github.com/dcosnet/iso-scalpel>. GPL-2.0-or-later.
