"""What a series has on this device (S102): the chapter files and image
folders in its folders, their formats in label order, their size, and
the recorded chapters not found."""

from __future__ import annotations

from memanga.gui.quick.core import device_files as dfs
from memanga.gui.quick.core.device_files import OnDevice


def _sized(path, size):
    with open(path, "wb") as handle:
        handle.truncate(size)
    return path


def _series(tmp_path):
    """A series folder with a CBZ, a PDF, an image folder and other files."""
    folder = tmp_path / "Berserk"
    folder.mkdir()
    _sized(folder / "Berserk - Chapter 0001.000.cbz", 2 * dfs.MB)
    _sized(folder / "Berserk - Chapter 0002.000.pdf", dfs.MB)
    images = folder / "Chapter 0003.000"
    images.mkdir()
    _sized(images / "001.jpg", dfs.MB // 2)
    _sized(images / "002.jpg", dfs.MB // 2)
    _sized(folder / "cover.jpg", 5000)
    (folder / "Other").mkdir()
    return folder


def test_look_finds_the_chapters_their_formats_and_size(tmp_path):
    found = dfs.look([_series(tmp_path)])
    assert found == OnDevice(folders=1, found=3, size=4 * dfs.MB, kinds=("PDF", "CBZ", "Images"))


def test_the_label_names_size_formats_and_what_is_missing(tmp_path):
    found = dfs.look([_series(tmp_path)])
    assert dfs.label(found, 5) == "4 MB · PDF, CBZ, Images · 2 not found"
    assert dfs.label(found, 3) == "4 MB · PDF, CBZ, Images"
    assert dfs.label(found, 2) == "4 MB · PDF, CBZ, Images"


def test_no_look_or_no_folder_gives_no_label(tmp_path):
    assert dfs.label(None, 3) == ""
    assert dfs.look([]) == OnDevice()
    assert dfs.label(dfs.look([]), 3) == ""
    empty = tmp_path / "Empty"
    empty.mkdir()
    assert dfs.label(dfs.look([empty]), 3) == "3 not found"
    gone = dfs.look([tmp_path / "Gone"])
    assert gone == OnDevice(folders=1) and dfs.label(gone, 2) == "2 not found"


def test_size_text():
    assert dfs.size_text(0) == "0 KB"
    assert dfs.size_text(300) == "1 KB"
    assert dfs.size_text(640 * 1024) == "640 KB"
    assert dfs.size_text(126 * dfs.MB) == "126 MB"
    assert dfs.size_text(1536 * dfs.MB) == "1.5 GB"
