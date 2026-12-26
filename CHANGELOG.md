# Changelog

## 1.2.0 — 2026-12-26

### Fixed
- Saving over the opened image (`add`, `rm`, `boot`, the GUI Save)
  corrupted files that were already in it, because pycdlib copies
  unchanged data out of the source image while it writes. The image is
  written to a scratch file in the same folder and renamed into place.
- Rock Ridge view lists Rock Ridge names (`big.bin`, `My Docs`) instead
  of ISO 9660 identifiers, and extract/remove/stat work on those paths.
- Deleting a folder removes everything inside it and removes the folder
  from every naming convention (ISO 9660, Joliet, UDF), not only the one
  being viewed.
- Zero-byte files are removed from every naming convention.
- Renamed entries survive the next save (the host copy used for the
  re-add is kept until the image is closed).
- Folder counterparts across conventions are found by name, so adding
  into a folder chosen in the Joliet or UDF view writes to the matching
  ISO 9660 folder on images made by other tools.
- Opened images report their real interchange level, block size, Joliet
  level, Rock Ridge version and UDF revision, and their real El Torito
  boot image, catalog, platform, media, load segment and sector count.
- Entry dates are decoded (ISO 9660 years-since-1900 with zone offset),
  so the Date column and date-based diff work.
- The boot file path follows the name the file actually got in the image.
- Properties dialog applies every identifier field, not only the label.
- The image pane's model follows the View selector when an image is
  opened; Back, Forward, Up, Go To and the breadcrumbs move the tree view.
- The Save progress Cancel button stops the write; the file on disk is
  left as it was.
- `diff` exits `2` on errors, as documented.
- Extraction skips entries whose names are not a single safe path
  component, skips Rock Ridge symlinks, and never writes through an
  existing symlink.
- Breadcrumb widgets are hidden before deletion, so stale crumbs do not
  draw under the new ones.
- The guided venv install quotes the interpreter and venv paths.

### Added
- CLI commands `label`, `mkdir` and `mv`; `boot --load-size`; `boot`
  shows the catalog path, load segment and sector count.
- `iso-scalpel-cli` console script; the CLI lives in `iso_scalpel.cli`.
- Errors for missing paths name the path and view.
- `tests/test_iso_handler.py`: 13 tests on real images.
- `tests/test_cli.py`: 5 tests driving the CLI on real images.
- `mkdir` creates missing parent folders.

### Changed
- UDF option list matches pycdlib (2.60 only); Rock Ridge adds 1.10.
  UDF locks the block size to 2048 in the New Image dialog.
- Boot media choices are noemul, floppy (size from the image) and hdemul.
- `list -r` prints full paths.

### Removed
- Committed `__pycache__` bytecode; `.gitignore` added.
- `resources/` (a README for icons that were never added; the app uses
  Qt standard icons).

## 1.1.0

- Command-line interface (`new`, `list`, `info`, `add`, `extract`, `rm`,
  `boot`, `diff`, `gui`).
- Filesystem diff between two images, in the CLI and under
  Tools → Compare Images.

## 1.0.0

- First release: PySide6 GUI over pycdlib with ISO 9660, Rock Ridge,
  Joliet, UDF and El Torito support.
