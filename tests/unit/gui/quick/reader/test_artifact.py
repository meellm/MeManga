"""Finding a chapter's file or image folder: the widget reader's rules
(sanitised title folder, sort-formatted labels, older forms kept, nothing
outside the download directory)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from memanga.downloader import _sanitize_filename
from memanga.downloader.naming import (DEFAULT_NAMING_TEMPLATE, _chapter_base_name,
                                      _chapter_filename_labels)
from memanga.gui.quick.reader.artifact import (ARCHIVE_SUFFIXES, is_inside, known_for,
                                               looked_in, resolve, series_dirs)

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


def test_a_label_folder_with_unsafe_characters_uses_the_safe_name(root):
    folder = root / TITLE / "Chapter Extra A"
    folder.mkdir(parents=True)
    _touch(folder / "p000.jpg")
    assert resolve(root, TITLE, "Extra: A?") == (folder, True)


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
    assert resolve(root, TITLE, "5", downloaded=True) == (path, False)


def test_the_fallback_finds_a_folder_naming_the_label(root):
    folder = root / TITLE / "vol1-ch5-images"
    folder.mkdir(parents=True)
    assert resolve(root, TITLE, "5", downloaded=True) == (folder, True)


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


# ── A chapter's own file only: never a neighbour's ─────────────────

def _forms(label: str) -> list[tuple[str, bool]]:
    """Names the downloader writes or wrote for ``label``: the current
    name with each suffix, the older plain form and the image folder."""
    key = _chapter_filename_labels(label)[0]
    names = [(f"{_current(TITLE, key)}{suffix}", False) for suffix in ARCHIVE_SUFFIXES]
    names.append((f"{TITLE} - Chapter {label}.cbz", False))
    names.append((f"Chapter {key}", True))
    return names


def _place(root: Path, name: str, is_folder: bool) -> Path:
    path = root / TITLE / name
    if is_folder:
        path.mkdir(parents=True)
        _touch(path / "p000.jpg")
    else:
        _touch(path)
    return path


def _clear(root: Path) -> None:
    import shutil

    shutil.rmtree(root / TITLE, ignore_errors=True)


@pytest.mark.parametrize("downloaded", [False, True])
@pytest.mark.parametrize("neighbour", ["10", "11", "21", "100", "1.5", "1 Part 2"])
def test_a_missing_chapter_never_opens_a_neighbour(root, neighbour, downloaded):
    others = ["1", neighbour] if downloaded else [neighbour]
    for name, is_folder in _forms(neighbour):
        _place(root, name, is_folder)
        assert resolve(root, TITLE, "1", others=others, downloaded=downloaded) is None, name
        _clear(root)


@pytest.mark.parametrize("downloaded", [False, True])
def test_the_reverse_neighbour(root, downloaded):
    others = ["1", "10"] if downloaded else ["1"]
    for name, is_folder in [*_forms("1"), ("Chapter 1", True)]:
        _place(root, name, is_folder)
        assert resolve(root, TITLE, "10", others=others, downloaded=downloaded) is None, name
        _clear(root)


@pytest.mark.parametrize("downloaded", [False, True])
def test_a_shared_older_name_needs_the_history(root, downloaded):
    shared = _touch(root / TITLE / f"{TITLE} - Chapter 2.0.cbz")
    others = ["2", "2.0"]
    assert resolve(root, TITLE, "2", others=others, downloaded=downloaded) is None
    assert resolve(root, TITLE, "2.0", others=others, downloaded=downloaded) is None
    assert resolve(root, TITLE, "2", others=others, recorded=[str(shared)],
                   downloaded=downloaded) == (shared, False)
    assert resolve(root, TITLE, "2.0", others=others, claimed=[str(shared)],
                   downloaded=downloaded) is None
    assert resolve(root, TITLE, "2", others=others, recorded=[str(shared)],
                   claimed=[str(shared)], downloaded=downloaded) is None


def test_a_configured_template_name_is_found(root):
    path = _touch(root / TITLE / "0012.000 [mangadex.org].cbz")
    assert resolve(root, TITLE, "12") is None
    assert resolve(root, TITLE, "12", templates=["{chapter} [{source}]"],
                   sources=["mangadex.org"]) == (path, False)


def test_a_history_path_is_found_first(root):
    renamed = _touch(root / TITLE / "renamed.cbz")
    current = _touch(root / TITLE / f"{TITLE} - Chapter 0005.000.cbz")
    elsewhere = _touch(root / "Other" / "elsewhere.cbz")
    notes = _touch(root / TITLE / "notes.txt")
    assert resolve(root, TITLE, "5", recorded=[str(notes), str(renamed)]) == (renamed, False)
    assert resolve(root, TITLE, "5", recorded=[str(elsewhere), str(notes)]) == (current, False)
    current.unlink()
    assert resolve(root, TITLE, "5", recorded=[str(elsewhere), str(notes)]) is None


def test_a_linked_chapter_file_is_ignored(root, tmp_path):
    outside = _touch(tmp_path / "outside" / "secret.cbz")
    link = root / TITLE / f"{TITLE} - Chapter 0001.000.cbz"
    link.parent.mkdir(parents=True)
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    assert resolve(root, TITLE, "1") is None
    assert resolve(root, TITLE, "1", recorded=[str(link)]) is None
    assert resolve(root, TITLE, "1", others=["1"], downloaded=True) is None


def test_a_linked_chapter_folder_is_ignored(root, tmp_path):
    outside = tmp_path / "outside" / "pages"
    _touch(outside / "p000.jpg")
    link = root / TITLE / "Chapter 0001.000"
    link.parent.mkdir(parents=True)
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    assert resolve(root, TITLE, "1") is None
    assert resolve(root, TITLE, "1", others=["1"], downloaded=True) is None


def test_the_bounded_lookup_needs_a_downloaded_chapter(root):
    path = _touch(root / TITLE / "Scan - CHAPTER 5 (fixed).cbz")
    assert resolve(root, TITLE, "5", downloaded=False) is None
    assert resolve(root, TITLE, "5", others=["5"], downloaded=True) == (path, False)


@pytest.mark.parametrize("name, is_folder", [
    ("X - Chapter 005.cbz", False),
    ("ch5.cbz", False),
    ("ch.5.zip", False),
    ("Scan - CHAPTER 5 (fixed).cbz", False),
    ("vol1-ch5-images", True),
    ("Chapter 5 v2.cbz", False),
    ("Chapter 5 partial.cbz", False),
    ("Chapter 5 scan.cbz", False),
    ("Chapter 5 tome.cbz", False),
])
def test_the_bounded_lookup_finds_the_number(root, name, is_folder):
    path = _place(root, name, is_folder)
    assert resolve(root, TITLE, "5", others=["5"], downloaded=True) == (path, is_folder)


@pytest.mark.parametrize("name, is_folder", [
    ("Chapter 50.cbz", False),
    ("Chapter 15.cbz", False),
    ("Chapter 5.5.cbz", False),
    ("Chapter 5.5.1.cbz", False),
    ("Chapter 5 Part 2.cbz", False),
    ("Chapter 5-8.cbz", False),
    ("March 5.cbz", False),
    ("Chapter 3 (was ch 5).cbz", False),
    ("Chapter 0050.000.cbz", False),
    ("5.cbz", False),
    ("5", True),
    ("._Chapter 5.cbz", False),
    ("Chapter 5.txt", False),
    ("Chapter 5a.cbz", False),
    ("Scan Chapter 5a.cbz", False),
    ("ch5v2.cbz", False),
    ("Chapter 5 (Part 2).cbz", False),
    ("Chapter 5 [Part 2].cbz", False),
    ("Chapter 5 Part II.cbz", False),
    ("Chapter 5 pt2.cbz", False),
    ("Chapter 5\u20138.cbz", False),
    ("Chapter 5 \u2014 8.cbz", False),
    ("Chapter 5 to 8.cbz", False),
    ("Chapter 5 & 6.cbz", False),
    ("Chapter 5+6.cbz", False),
    ("Chapter 5, 6.cbz", False),
    ("Chapter 5 and 6.cbz", False),
    ("Chapter_5_to_8.cbz", False),
    ("ch5a-images", True),
    (f"{TITLE} - Chapter 0005.000 (5.0001).cbz", False),
    ("Chapter 5 (5.0001).cbz", False),
    ("Chapter 5 (2 of 2).cbz", False),
    ("Chapter 5 \u2013 Part 2.cbz", False),
    ("Chapter 5 \u2014 Part II.cbz", False),
    ("Chapter 5 [1080p].cbz", False),
    ("Chapter 5 (2026).cbz", False),
    ("Chapter 5 to8.cbz", False),
    ("Chapter 5 and6.cbz", False),
])
def test_the_bounded_lookup_compares_the_number(root, name, is_folder):
    _place(root, name, is_folder)
    assert resolve(root, TITLE, "5", others=["5"], downloaded=True) is None


def test_the_bounded_lookup_tells_a_fraction_apart(root):
    half = _touch(root / TITLE / "Chapter 5.5.cbz")
    _touch(root / TITLE / "Chapter 5.cbz")
    assert resolve(root, TITLE, "5.5", others=["5.5"], downloaded=True) == (half, False)
    half.unlink()
    assert resolve(root, TITLE, "5.5", others=["5.5"], downloaded=True) is None


def test_two_candidates_give_nothing(root):
    _touch(root / TITLE / "Chapter 5.cbz")
    _touch(root / TITLE / "Chapter 5 v2.cbz")
    assert resolve(root, TITLE, "5", others=["5"], downloaded=True) is None


def test_the_bounded_lookup_leaves_other_chapters_names(root):
    fifty = _touch(root / TITLE / f"{_current(TITLE, '0050.000')}.cbz")
    assert resolve(root, TITLE, "5", others=["5", "50"], downloaded=True) is None
    fifty.unlink()
    other = _touch(root / TITLE / f"{TITLE} - Chapter 5a.cbz")
    assert resolve(root, TITLE, "5", others=["5"], downloaded=True) is None
    assert resolve(root, TITLE, "5", others=["5", "5a"], downloaded=True) is None
    other.unlink()
    claimed = _touch(root / TITLE / "old ch 5.cbz")
    assert resolve(root, TITLE, "5", others=["5"], downloaded=True) == (claimed, False)
    assert resolve(root, TITLE, "5", others=["5", "6"], claimed=[str(claimed)],
                   downloaded=True) is None


def test_the_same_number_twice_gives_nothing(root):
    path = _touch(root / TITLE / "Scan Chapter 5.cbz")
    assert resolve(root, TITLE, "5", others=["5"], downloaded=True) == (path, False)
    assert resolve(root, TITLE, "5", others=["5", "5.0"], downloaded=True) is None
    assert resolve(root, TITLE, "5", others=["5", "05"], downloaded=True) is None


def test_a_renamed_file_of_a_lettered_chapter_is_not_taken(root):
    _touch(root / TITLE / "Scan Chapter 5a.cbz")
    assert resolve(root, TITLE, "5", others=["5", "5a"], downloaded=True) is None


@pytest.mark.parametrize("other", ["5a", "5 Part 2", "5 (Extra)", "Vol.2 Ch.5"])
def test_the_same_number_in_another_label_gives_nothing(root, other):
    _touch(root / TITLE / "Scan Chapter 5.cbz")
    assert resolve(root, TITLE, "5", others=["5", other], downloaded=True) is None


@pytest.mark.parametrize("other", ["50", "15", "5.5", "Extra"])
def test_another_number_in_another_label_keeps_the_lookup(root, other):
    path = _touch(root / TITLE / "Scan Chapter 5.cbz")
    assert resolve(root, TITLE, "5", others=["5", other], downloaded=True) == (path, False)


@pytest.mark.parametrize("how", ["hard link", "letter case"])
def test_a_claimed_file_is_known_under_another_name(root, how):
    first = _touch(root / TITLE / "old ch 5.cbz")
    second = root / TITLE / "OLD ch 5.cbz"
    if how == "hard link":
        try:
            os.link(first, second)
        except (OSError, NotImplementedError):
            pytest.skip("hard links under another name are not available here")
    else:
        if not (root / TITLE / "OLD CH 5.CBZ").exists():
            pytest.skip("file names are case-sensitive here")
        first.rename(second)
    assert resolve(root, TITLE, "5", others=["5", "6"], claimed=[str(first)],
                   downloaded=True) is None


@pytest.mark.parametrize("how", ["hard link", "letter case"])
def test_a_claimed_file_is_not_opened_by_its_own_name(root, how):
    folder = root / TITLE
    own = _touch(folder / f"{TITLE} - Chapter 0005.000.cbz")
    if how == "hard link":
        claim = folder / "six.cbz"
        try:
            os.link(own, claim)
        except (OSError, NotImplementedError):
            pytest.skip("hard links are not available here")
    else:
        claim = folder / own.name.upper()
        if not claim.exists():
            pytest.skip("file names are case-sensitive here")
    assert resolve(root, TITLE, "5", others=["5", "6"], downloaded=True) == (own, False)
    assert resolve(root, TITLE, "5", others=["5", "6"], claimed=[str(claim)],
                   downloaded=True) is None


def test_a_claimed_file_is_not_opened_by_its_recorded_path(root):
    mine = _touch(root / TITLE / "mine.cbz")
    six = root / TITLE / "six.cbz"
    try:
        os.link(mine, six)
    except (OSError, NotImplementedError):
        pytest.skip("hard links are not available here")
    assert resolve(root, TITLE, "5", recorded=[str(mine)],
                   others=["5", "6"]) == (mine, False)
    assert resolve(root, TITLE, "5", recorded=[str(mine)], others=["5", "6"],
                   claimed=[str(six)]) is None


def test_a_label_in_another_letter_case_is_not_taken(root):
    upper = _touch(root / TITLE / f"{TITLE} - Chapter 5A.cbz")
    lower = root / TITLE / f"{TITLE} - Chapter 5a.cbz"
    try:
        os.link(upper, lower)
    except FileExistsError:
        pass  # names ignore letter case here: the two already are one file
    except (OSError, NotImplementedError):
        pytest.skip("hard links are not available here")
    assert resolve(root, TITLE, "5a", others=["5a", "5A"]) is None
    assert resolve(root, TITLE, "5a", others=["5a", "5A"],
                   recorded=[str(lower)]) == (lower, False)
    assert resolve(root, TITLE, "5a", others=["5a"]) == (lower, False)


def test_two_files_in_two_letter_cases_are_two_chapters(root):
    lower = _touch(root / TITLE / f"{TITLE} - Chapter 5a.cbz")
    upper = _touch(root / TITLE / f"{TITLE} - Chapter 5A.cbz")
    if os.path.samefile(lower, upper):
        pytest.skip("file names ignore letter case here")
    assert resolve(root, TITLE, "5a", others=["5a", "5A"]) == (lower, False)
    assert resolve(root, TITLE, "5A", others=["5a", "5A"]) == (upper, False)


def test_a_series_folder_under_two_names_is_one_folder(root):
    title = "Dr. Who?"
    sanitised = root / _sanitize_filename(title)
    path = _touch(sanitised / "Scan Chapter 5.cbz")
    try:
        os.symlink(sanitised, root / title, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    assert series_dirs(root, title) == [sanitised]
    assert resolve(root, title, "5", others=["5"], downloaded=True) == (path, False)


@pytest.mark.parametrize("title", ["Ch 5 Squad", "C?h 5 Squad"])
def test_a_title_marking_a_number_has_no_bounded_lookup(root, title):
    # The sanitised title of "C?h 5 Squad" is "Ch 5 Squad": both names count.
    folder = root / _sanitize_filename(title)
    _touch(folder / "Ch 5 Squad - Omake.cbz")
    others = ["5", "Omake"]
    assert resolve(root, title, "5", others=others, downloaded=True) is None
    own = _touch(folder / f"{_current(title, '0005.000')}.cbz")
    assert resolve(root, title, "5", others=others, downloaded=True) == (own, False)


def test_a_title_without_a_marker_keeps_the_bounded_lookup(root):
    path = _touch(root / TITLE / "Chapter 5 scan.cbz")
    assert resolve(root, TITLE, "5", others=["5", "Omake"], downloaded=True) == (path, False)


def test_a_non_numeric_label_has_no_bounded_lookup(root):
    _touch(root / TITLE / "Scan chapter Extra.cbz")
    assert resolve(root, TITLE, "Extra", others=["Extra"], downloaded=True) is None


def test_known_for(root, config, state):
    manga = {"title": TITLE, "sources": [
        {"source": "mangadex.org", "url": "https://mangadex.org/title/a"},
        {"source": "comick.io", "url": "https://comick.io/comic/a"},
        {"source": "skipped.test", "url": ""},
    ]}
    known = known_for(config, state, manga, "5")
    assert known["templates"] == [config.delivery.naming_template]
    assert known["sources"] == ["mangadex.org", "comick.io"]
    assert (known["recorded"], known["claimed"], known["others"]) == ([], [], [])
    assert known["downloaded"] is False

    config.set("delivery.naming_template", "{chapter} [{source}]")
    old, six, new = (str(root / TITLE / name) for name in ("old.cbz", "six.cbz", "new.cbz"))
    state.add_download_history(TITLE, "5", "cbz", old)
    state.add_download_history(TITLE, "6", "cbz", six)
    state.add_download_history("Other Series", "5", "cbz", str(root / "Other" / "x.cbz"))
    state.add_download_history(TITLE.upper(), "5", "cbz", new)
    state.add_download_history(TITLE, "5", "cbz", "")
    state.add_downloaded_chapter(TITLE, "5")
    state.add_downloaded_chapter(TITLE, "6")
    single = {"title": TITLE, "source": "mock.test", "url": "https://mock.test/m/1"}
    known = known_for(config, state, single, "5")
    assert known["templates"] == ["{chapter} [{source}]"]
    assert list(dict.fromkeys(known["sources"])) == ["mock.test"]
    assert known["recorded"] == [new, old]
    assert known["claimed"] == [six]
    assert sorted(known["others"]) == ["5", "6"]
    assert known["downloaded"] is True
    assert known_for(config, state, single, "7")["downloaded"] is False
