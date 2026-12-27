"""`memanga edit --title` and the files already downloaded."""

from __future__ import annotations

import shutil
import sys

import pytest

from memanga import cli

URL = "https://mangadex.org/title/a/x"


@pytest.fixture
def run_cli(monkeypatch, isolated_home):
    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["memanga", *argv])
        try:
            cli.main()
        except SystemExit as stop:
            return stop.code
        return 0

    return run


@pytest.fixture
def downloads(config, tmp_path):
    """A library with one series, Old Name, and one downloaded chapter."""
    folder = tmp_path / "downloads"
    chapter = folder / "Old Name" / "Old Name - Chapter 1.cbz"
    chapter.parent.mkdir(parents=True)
    chapter.write_bytes(b"pages")
    config.set("delivery.download_dir", str(folder))
    config.set("manga", [{"title": "Old Name", "source": "mangadex.org", "url": URL}])
    config.save()
    return folder


def test_the_files_follow_the_new_name(run_cli, downloads, capsys):
    assert run_cli("edit", "Old Name", "--title", "New Name") == 0
    assert (downloads / "New Name" / "New Name - Chapter 1.cbz").read_bytes() == b"pages"
    assert "Could not move" not in capsys.readouterr().err


def test_files_that_stay_behind_are_reported(run_cli, downloads, capsys):
    (downloads / "New Name").write_text("a file where the folder should go")
    assert run_cli("edit", "Old Name", "--title", "New Name") == 0
    said = capsys.readouterr()
    shown = " ".join(said.err.split())
    assert "Could not move all downloaded files" in shown
    assert "Old Name" in shown and "New Name" in shown
    assert "New Name" in said.out
    assert (downloads / "Old Name" / "Old Name - Chapter 1.cbz").is_file()


def test_a_file_whose_new_name_is_taken_is_named(run_cli, downloads, capsys):
    (downloads / "Old Name" / "Old Name - Chapter 2.cbz").write_bytes(b"more")
    taken = downloads / "New Name" / "New Name - Chapter 1.cbz"
    taken.parent.mkdir()
    taken.write_bytes(b"another file")
    assert run_cli("edit", "Old Name", "--title", "New Name") == 0
    shown = " ".join(capsys.readouterr().err.split())
    assert "Old Name - Chapter 1.cbz" in shown and "Chapter 2" not in shown
    assert str(downloads / "Old Name") in shown and str(downloads / "New Name") in shown
    assert taken.read_bytes() == b"another file"
    assert (downloads / "Old Name" / "Old Name - Chapter 1.cbz").read_bytes() == b"pages"
    assert (downloads / "New Name" / "New Name - Chapter 2.cbz").read_bytes() == b"more"


def test_the_series_keeps_its_new_name(run_cli, downloads, isolated_home):
    (downloads / "New Name").write_text("a file where the folder should go")
    run_cli("edit", "Old Name", "--title", "New Name")
    saved = (isolated_home / ".config" / "memanga" / "config.yaml").read_text(encoding="utf-8")
    assert "title: New Name" in saved


def test_a_move_that_stops_halfway_can_be_tried_again(run_cli, downloads, capsys, monkeypatch):
    (downloads / "Old Name" / "Old Name - Chapter 2.cbz").write_bytes(b"more")
    real, moved = shutil.move, []

    def one_file_only(source, target):
        if moved:
            raise PermissionError(13, "in use", source)
        moved.append(real(source, target))

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "move", one_file_only)
        run_cli("edit", "Old Name", "--title", "New Name")
    assert "rename the series back and then to the new name" in " ".join(capsys.readouterr().err.split())
    assert len(list(downloads.glob("*/*.cbz"))) == 2

    run_cli("edit", "New Name", "--title", "Old Name")
    run_cli("edit", "Old Name", "--title", "New Name")
    assert len(list(downloads.glob("New Name/New Name - Chapter ?.cbz"))) == 2
