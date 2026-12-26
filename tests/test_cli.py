"""Tests for :mod:`iso_scalpel.cli` run against real images."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("pycdlib")

from iso_scalpel.cli import main  # noqa: E402 -- after importorskip


@pytest.fixture
def disc(tmp_path):
    src = tmp_path / "docs"
    src.mkdir()
    (src / "a.txt").write_text("alpha\n")
    (tmp_path / "big.bin").write_bytes(os.urandom(200_000))
    img = tmp_path / "disc.iso"
    assert main(["new", str(img), "--joliet", "3", "--rock-ridge", "1.09",
                 "--add", str(tmp_path / "big.bin"), "--add", str(src)]) == 0
    return img


def test_add_in_place_then_extract(disc, tmp_path):
    extra = tmp_path / "extra.txt"
    extra.write_text("extra\n")
    assert main(["add", str(disc), str(extra), "/docs"]) == 0
    out = tmp_path / "out.bin"
    assert main(["extract", str(disc), "/big.bin", str(out)]) == 0
    assert out.read_bytes() == (tmp_path / "big.bin").read_bytes()
    out_dir = tmp_path / "docs-copy"
    assert main(["extract", str(disc), "/docs", str(out_dir)]) == 0
    assert (out_dir / "extra.txt").read_text() == "extra\n"


def test_mkdir_creates_parents_and_refuses_existing(disc, capsys):
    assert main(["mkdir", str(disc), "/boot/grub"]) == 0
    assert "/boot, /boot/grub" in capsys.readouterr().out
    assert main(["mkdir", str(disc), "/boot/grub"]) == 1
    assert main(["mkdir", str(disc), "/big.bin/x"]) == 1


def test_mv_and_rm(disc, capsys):
    assert main(["mv", str(disc), "/docs", "papers"]) == 0
    assert main(["rm", str(disc), "/papers"]) == 0
    capsys.readouterr()
    assert main(["list", str(disc)]) == 0
    listing = capsys.readouterr().out
    assert "big.bin" in listing and "papers" not in listing and "docs" not in listing


def test_diff_exit_codes(disc, tmp_path):
    other = tmp_path / "other.iso"
    other.write_bytes(disc.read_bytes())
    assert main(["diff", str(disc), str(other)]) == 0
    assert main(["mkdir", str(other), "/new"]) == 0
    assert main(["diff", str(disc), str(other)]) == 1
    assert main(["diff", str(disc), str(tmp_path / "missing.iso")]) == 2


def test_label_requires_a_field(disc):
    assert main(["label", str(disc)]) == 2
    assert main(["label", str(disc), "--volume", "archive"]) == 0
