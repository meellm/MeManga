"""The shelf's rows: card texts, badge, progress, and the widget page's
filter and sort rules."""

from __future__ import annotations

import pytest
from quick_fakes import count_new

from memanga.gui.quick.models.library import (LibraryModel, a11y_name, badge_text, build_row,
                                              filter_and_sort, read_text, status_counts,
                                              sub_line)

pytestmark = pytest.mark.usefixtures("qapp_session")


def _chapters(*numbers):
    return [{"number": str(n), "title": "", "source": "mangadex.org",
             "source_url": "https://mangadex.org/title/abc",
             "url": f"https://mangadex.org/chapter/{n}"} for n in numbers]


def _titles(manga_list):
    return [m["title"] for m in manga_list]


def _with_state(state, field, values):
    """Write ``field`` of each title's entry as a state file would hold it."""
    with state._locked() as data:
        for title, value in values.items():
            state._ensure_manga_entry(title)
            data["manga"][title][field] = value


def _row(manga, state):
    return dict(zip(LibraryModel.ROLES, build_row(manga, state)))


# 1
@pytest.mark.parametrize(("last", "total", "expected"), [
    ("42", 12, "Reading · Ch. 42"),
    ("42", 0, "Reading · Ch. 42"),
    (None, 12, "Reading · 12 chapters"),
    (None, 1, "Reading · 1 chapter"),
    (None, 0, "Reading"),
    ("", 0, "Reading"),
])
def test_sub_line(last, total, expected):
    assert sub_line("Reading", last, total) == expected


# 2
@pytest.mark.parametrize(("new", "read", "last", "expected"), [
    (0, 0, None, ""),
    (-1, 0, None, ""),
    (3, 4, "4", "3"),
    (3, 0, "4", "3"),
    (3, 2, None, "3"),
    (3, 0, None, "New"),
    (99, 1, None, "99"),
    (150, 1, None, "99+"),
])
def test_badge_text(new, read, last, expected):
    assert badge_text(new, read, last) == expected


# 3
def test_build_row_fills_every_role(state):
    title = "Paused One"
    state.set_available_chapters(title, _chapters(*range(1, 13)))
    for chapter in ("1", "2", "3"):
        state.mark_chapter_read(title, chapter)
    count_new(state, title, 2)
    state.set_reading_progress(title, "3")
    manga = {"title": title, "status": "paused", "cover_url": "https://covers.test/p.jpg"}

    row = _row(manga, state)

    assert row.pop("progress") == pytest.approx(0.25)
    assert row == {
        "key": title, "title": title, "coverUrl": "https://covers.test/p.jpg",
        "status": "on-hold", "statusLabel": "On hold", "statusTone": "amber",
        "subLine": "On hold · Ch. 3", "badge": "2", "hasProgress": True,
        "a11yName": "Paused One, On hold, read 3 of 12 chapters, 2 new", "source": "",
        "readText": "3/12 read", "continueChapter": "3",
    }


def test_build_row_counts_chapters_read_elsewhere(state):
    title = "Imported"
    state.set_available_chapters(title, _chapters(*range(1, 21)))
    state.library.raise_read_elsewhere_upto(title, 12)
    count_new(state, title, 8)

    row = _row({"title": title, "status": "reading"}, state)

    assert (row["readText"], row["badge"]) == ("12/20 read", "8")
    assert row["progress"] == pytest.approx(12 / 20)
    assert row["a11yName"] == "Imported, Reading, read 12 of 20 chapters, 8 new"


@pytest.mark.parametrize("upto, text, spoken", [
    (12, "12 read", "Imported, Reading, read 12 chapters"),
    (1, "1 read", "Imported, Reading, read 1 chapter"),
    (0, "", "Imported, Reading"),
])
def test_build_row_read_elsewhere_without_a_list(state, upto, text, spoken):
    state.library.raise_read_elsewhere_upto("Imported", upto)
    row = _row({"title": "Imported", "status": "reading"}, state)
    assert (row["readText"], row["a11yName"], row["hasProgress"]) == (text, spoken, False)


def test_build_row_without_state(state):
    row = _row({"title": "Bare"}, state)
    assert row == {
        "key": "Bare", "title": "Bare", "coverUrl": "", "status": "reading",
        "statusLabel": "Reading", "statusTone": "accent", "subLine": "Reading", "badge": "",
        "hasProgress": False, "progress": 0.0, "a11yName": "Bare, Reading", "source": "",
        "readText": "", "continueChapter": "",
    }


def test_build_row_caps_progress_and_formats_a_numeric_cursor(state):
    title = "Over"
    state.set_available_chapters(title, _chapters(1, 2))
    for chapter in ("1", "2", "3"):
        state.mark_chapter_read(title, chapter)
    # A cursor stored as a number (older state files) shows without ".0".
    _with_state(state, "reading_progress", {title: {"last_chapter": 7.0}})

    row = _row({"title": title, "status": "completed"}, state)

    assert row["progress"] == 1.0
    assert row["subLine"] == "Completed · Ch. 7"
    assert row["statusTone"] == "teal"


def test_build_row_new_series_shows_new(state):
    count_new(state, "Fresh", 5)
    row = _row({"title": "Fresh", "status": "plan"}, state)
    assert (row["badge"], row["statusTone"]) == ("New", "lilac")
    assert row["a11yName"] == "Fresh, Plan to read, read 0 of 5 chapters, 5 new"


# 4
@pytest.mark.parametrize(("read", "total", "new", "expected"), [
    (0, 0, 0, "T, Reading"),
    (2, 10, 0, "T, Reading, read 2 of 10 chapters"),
    (0, 0, 4, "T, Reading, 4 new"),
    (2, 10, 4, "T, Reading, read 2 of 10 chapters, 4 new"),
])
def test_a11y_name(read, total, new, expected):
    assert a11y_name("T", "Reading", read, total, new) == expected


# 5: the widget page's assertions on _get_filtered_manga
def test_status_sort_follows_the_status_order(state):
    statuses = ["dropped", "completed", "plan", "on-hold", "reading"]
    manga = [{"title": status, "status": status} for status in statuses]
    assert [m["status"] for m in filter_and_sort(manga, state, "all", "", "status")] == [
        "reading", "plan", "on-hold", "completed", "dropped"]


def test_dropped_manga_can_be_filtered(state):
    manga = [{"title": "Test Manga", "status": "reading"},
             {"title": "Gave Up", "status": "dropped"}]
    assert _titles(filter_and_sort(manga, state, "dropped", "", "title")) == ["Gave Up"]


def test_status_filter_without_matches_is_empty(state):
    manga = [{"title": "Test Manga", "status": "reading"}]
    assert filter_and_sort(manga, state, "dropped", "", "title") == []


def test_on_hold_filter_matches_the_older_spelling(state):
    manga = [{"title": "A", "status": "paused"}, {"title": "B", "status": "on-hold"},
             {"title": "C", "status": "reading"}]
    assert _titles(filter_and_sort(manga, state, "on-hold", "", "title")) == ["A", "B"]


def test_status_sort_puts_paused_with_on_hold_and_unknown_last(state):
    manga = [{"title": "U", "status": "someday"}, {"title": "P", "status": "paused"},
             {"title": "R"}]
    assert _titles(filter_and_sort(manga, state, "all", "", "status")) == ["R", "P", "U"]


def test_query_is_case_insensitive_and_trimmed(state):
    manga = [{"title": "One Piece"}, {"title": "Berserk"}, {"title": "Piece of Cake"}]
    assert _titles(filter_and_sort(manga, state, "all", "  PIECE ", "title")) == [
        "One Piece", "Piece of Cake"]
    assert filter_and_sort(manga, state, "all", "no such title", "title") == []
    assert len(filter_and_sort(manga, state, "all", "   ", "title")) == 3


def test_query_ignores_accents_and_the_dotted_i(state):
    manga = [{"title": "İstanbul Diaries"}, {"title": "ISTANBUL NIGHTS"}, {"title": "ISI"},
             {"title": "Café Latte"}, {"title": "Berserk"}]
    # Which titles match; their order is the title sort's (not folded).
    assert set(_titles(filter_and_sort(manga, state, "all", "istanbul", "title"))) == {
        "İstanbul Diaries", "ISTANBUL NIGHTS"}
    assert _titles(filter_and_sort(manga, state, "all", "ısı", "title")) == ["ISI"]
    assert _titles(filter_and_sort(manga, state, "all", "cafe", "title")) == ["Café Latte"]
    assert _titles(filter_and_sort(manga, state, "all", "CAFÉ", "title")) == ["Café Latte"]


def test_sort_by_title_ignores_case(state):
    manga = [{"title": "beta"}, {"title": "Alpha"}, {"title": "Gamma"}]
    assert _titles(filter_and_sort(manga, state, "all", "", "title")) == [
        "Alpha", "beta", "Gamma"]


def test_unknown_sort_key_sorts_by_title(state):
    manga = [{"title": "beta"}, {"title": "Alpha"}]
    assert _titles(filter_and_sort(manga, state, "all", "", "no-such-key")) == [
        "Alpha", "beta"]


@pytest.mark.parametrize(("sort_by", "field", "values", "expected"), [
    ("last_updated", "last_updated",
     {"A": "2026-01-01T00:00:00", "B": "2026-03-01T00:00:00", "C": None},
     ["B", "A", "C"]),
    ("recently_added", "created",
     {"A": "2026-05-01T00:00:00", "B": "2026-02-01T00:00:00", "C": "2026-07-01T00:00:00"},
     ["C", "A", "B"]),
    ("chapter_count", "downloaded", {"A": ["1"], "B": ["1", "2", "3"], "C": []},
     ["B", "A", "C"]),
])
def test_state_sort_keys(state, sort_by, field, values, expected):
    _with_state(state, field, values)
    manga = [{"title": "A"}, {"title": "B"}, {"title": "C"}]
    assert _titles(filter_and_sort(manga, state, "all", "", sort_by)) == expected


# 6
def test_status_counts_cover_the_whole_library():
    manga = [{"title": "1", "status": "reading"}, {"title": "2"},
             {"title": "3", "status": "paused"}, {"title": "4", "status": "dropped"},
             {"title": "5", "status": "someday"}]
    assert status_counts(manga) == {"all": 5, "reading": 2, "plan": 0, "on-hold": 1,
                                    "completed": 0, "dropped": 1}


def test_status_counts_of_nothing():
    assert status_counts([]) == {"all": 0, "reading": 0, "plan": 0, "on-hold": 0,
                                 "completed": 0, "dropped": 0}


def test_source_role_is_the_first_source_then_the_single_one(state):
    sourced = {"title": "A", "source": "old.test",
               "sources": [{"source": "mangapill.com"}, {"source": "mangadex.org"}]}
    assert _row(sourced, state)["source"] == "mangapill.com"
    assert _row({"title": "B", "source": "mangadex.org"}, state)["source"] == "mangadex.org"
    assert _row({"title": "C", "sources": []}, state)["source"] == ""
    added = {"title": "D", "sources": [{"url": "https://www.a.org/x"}, {"url": "https://b.org/x"}]}
    assert _row(added, state)["source"] == "a.org"


@pytest.mark.parametrize("status, chapter", [("reading", "7"), ("plan", "7"),
                                             ("paused", "7"), ("completed", ""),
                                             ("dropped", "")])
def test_continue_chapter_role(state, status, chapter):
    state.set_reading_progress("A", "7")
    assert _row({"title": "A", "status": status}, state)["continueChapter"] == chapter


def test_read_text(state):
    assert read_text(3, 12) == "3/12 read"
    assert read_text(0, 12) == "0/12 read"
    assert read_text(3, 0) == "3 read"
    assert read_text(0, 0) == ""
