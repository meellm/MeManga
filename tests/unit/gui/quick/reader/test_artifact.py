"""Finding a chapter's file or image folder: the widget reader's rules
(sanitised title folder, sort-formatted labels, older forms kept, nothing
outside the download directory)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from memanga.downloader import _sanitize_filename
from memanga.downloader.naming import DEFAULT_NAMING_TEMPLATE, _chapter_base_name
from memanga.gui.quick.reader.artifact import (ARCHIVE_SUFFIXES, is_inside, looked_in,
                                               resolve, series_dirs)

TITLE = "Test Manga"


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "downloads"
    folder.mkdir()
    return folder


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def _current(title: str, label: str) -> str:
    return _chapter_base_name(DEFAULT_NAMING_TEMPLATE, title, label)


# 1
@pytest.mark.parametrize("suffix", ARCHIVE_SUFFIXES)
def test_the_current_name_is_found_for_each_suffix(root, suffix):
    path = _touch(root / TITLE / f"{TITLE} - Chapter 0002.000{suffix}")
    assert resolve(root, TITLE, "2") == (path, False)


def test_the_suffixes_go_pdf_epub_cbz_zip(root):
    assert ARCHIVE_SUFFIXES == (".pdf", ".epub", ".cbz", ".zip")
    files = {suffix: root / TITLE / f"{TITLE} - Chapter 0002.000{suffix}"
             for suffix in ARCHIVE_SUFFIXES}
    for path in files.values():
        _touch(path)
    for suffix in ARCHIVE_SUFFIXES:
        assert resolve(root, TITLE, "2") == (files[suffix], False)
        files[suffix].unlink()
    assert resolve(root, TITLE, "2") is None


# 2
def test_a_title_that_needs_sanitising_uses_the_sanitised_folder(root):
    title = "Dr. Who?"
    folder = root / _sanitize_filename(title)
    assert folder.name == "Dr. Who"
    path = _touch(folder / f"{_current(title, '0001.000')}.cbz")
    assert resolve(root, title, "1") == (path, False)
    assert series_dirs(root, title)[0] == folder


def test_the_raw_title_folder_is_a_fallback(root):
    # Longer than the sanitised name's cap: the raw folder name differs.
    title = "Long " * 25
    title = title.strip()
    assert _sanitize_filename(title) != title
    path = _touch(root / title / f"{_current(title, '0001.000')}.cbz")
    assert series_dirs(root, title) == [root / title]
    assert resolve(root, title, "1") == (path, False)


def test_the_sanitised_folder_comes_first(root):
    title = "Long " * 25
    title = title.strip()
    first = _touch(root / _sanitize_filename(title) / f"{_current(title, '0001.000')}.cbz")
    _touch(root / title / f"{_current(title, '0001.000')}.cbz")
    assert series_dirs(root, title) == [root / _sanitize_filename(title), root / title]
    assert resolve(root, title, "1") == (first, False)


# 3
def test_the_older_label_forms_are_found(root):
    plain = _touch(root / TITLE / f"{TITLE} - Chapter 2.cbz")
    assert resolve(root, TITLE, "2") == (plain, False)
    part = _touch(root / TITLE / f"{TITLE} - Chapter 2.01.cbz")
    assert resolve(root, TITLE, "2 Part 1") == (part, False)


def test_the_current_label_wins_over_older_forms(root):
    _touch(root / TITLE / f"{TITLE} - Chapter 2.cbz")
    current = _touch(root / TITLE / f"{TITLE} - Chapter 0002.000.cbz")
    assert resolve(root, TITLE, "2") == (current, False)


def test_a_long_title_uses_the_shortened_current_name(root):
    title = "A" * 120
    base = _current(title, "0002.000")
    assert base.endswith(" - Chapter 0002.000") and len(base) <= 100
    path = _touch(root / _sanitize_filename(title) / f"{base}.cbz")
    assert resolve(root, title, "2") == (path, False)


# 4
def test_the_chapter_image_folder_is_a_folder(root):
    folder = root / TITLE / "Chapter 2.01"
    folder.mkdir(parents=True)
    _touch(folder / "p000.jpg")
    assert resolve(root, TITLE, "2 Part 1") == (folder, True)


def test_an_invalid_chapter_label_folder_is_ignored(root):
    # The widget reader's test_invalid_chapter_label_folder_is_ignored.
    (root / TITLE / "Chapter ..").mkdir(parents=True)
    sibling = root / "Sibling Manga" / "Chapter 1"
    sibling.mkdir(parents=True)
    _touch(sibling / "p000.jpg")
    assert resolve(root, TITLE, "../../../Sibling Manga/Chapter 1") is None
    assert sibling.is_dir()


# 5
def test_the_fallback_finds_a_chapter_shaped_file(root):
    path = _touch(root / TITLE / "Scan - CHAPTER 5 (fixed).cbz")
    assert resolve(root, TITLE, "5") == (path, False)


def test_the_fallback_finds_a_folder_naming_the_label(root):
    folder = root / TITLE / "vol1-ch5-images"
    folder.mkdir(parents=True)
    assert resolve(root, TITLE, "5") == (folder, True)


# 6
def test_a_series_link_leaving_the_download_directory_is_ignored(root, tmp_path):
    outside = tmp_path / "outside"
    _touch(outside / f"{TITLE} - Chapter 0001.000.cbz")
    try:
        os.symlink(outside, root / TITLE, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    assert series_dirs(root, TITLE) == []
    assert resolve(root, TITLE, "1") is None


def test_containment(root, tmp_path):
    # The widget reader's test_legacy_title_folder_stays_contained.
    (root / "Some Manga").mkdir()
    (tmp_path / "sibling").mkdir()
    assert is_inside(root / "Some Manga", root)
    assert is_inside(root / "Dr. Who?", root)
    assert not is_inside(root / ".." / "sibling", root)
    assert not is_inside(root / "../sibling", root)
    assert not is_inside(root / str(tmp_path / "sibling"), root)
    assert not is_inside(root, root)
    assert not is_inside(root / ".", root)


# 7
def test_nothing_found(root, tmp_path):
    (root / TITLE).mkdir()
    assert resolve(root, TITLE, "1") is None
    assert resolve(root, "Not Downloaded", "1") is None
    assert resolve(tmp_path / "missing", TITLE, "1") is None


def test_looked_in_names_the_sanitised_folder(root):
    assert looked_in(root, "Dr. Who?") == root / "Dr. Who"
