"""The Search page's result rows (S17): their order, single inserts, the
chapter count and the accessible names."""

from __future__ import annotations

from memanga.gui.quick.models.search import (SearchModel, build_row, insert_index, meta_text,
                                             row_key)
from memanga.scrapers import POPULAR_SOURCES


def _result(title, source, url=None):
    return {"title": title, "source": source, "url": url or f"https://{source}/{title}",
            "cover_url": "", "seq": 1}


def _row(title, source, **kw):
    return build_row(_result(title, source), in_library=False, **kw)


def _titles(model):
    return [row[1] for row in model.rows()]


# 1
def test_rows_keep_the_popularity_order_of_their_sources(qapp):
    first, second = POPULAR_SOURCES[0], POPULAR_SOURCES[1]
    model = SearchModel()
    model.add(_row("Unranked A", "unranked.example"))
    model.add(_row("Second", second))
    model.add(_row("Unranked B", "other.example"))
    model.add(_row("First", first))
    model.add(_row("Second again", second))
    assert _titles(model) == ["First", "Second", "Second again", "Unranked A", "Unranked B"]
    assert insert_index([first, second], first) == 1
    assert insert_index([], second) == 0


# 2
def test_a_row_is_inserted_not_reset(qapp):
    model = SearchModel()
    model.add(_row("B", POPULAR_SOURCES[1]))
    inserted, resets = [], []
    model.rowsInserted.connect(lambda _parent, first, last: inserted.append((first, last)))
    model.modelReset.connect(lambda: resets.append(True))
    model.add(_row("A", POPULAR_SOURCES[0]))
    assert inserted == [(0, 0)] and resets == []
    assert model.property("count") == 2


# 3
def test_meta_text():
    assert meta_text(None) == "" and meta_text(0) == "" and meta_text(-1) == ""
    assert meta_text(True) == ""
    assert meta_text(1) == "1 chapter"
    assert meta_text(290) == "290 chapters"


# S18 25 (the row's part)
def test_the_meta_names_the_language():
    assert meta_text(None, "English") == "English"
    assert meta_text(290, "English") == "290 chapters · English"
    row = dict(zip(SearchModel.ROLES, build_row(_result("A", "s.com"), in_library=False,
                                                count=3, language="Spanish")))
    assert row["meta"] == "3 chapters · Spanish"
    assert row["a11yName"] == "A, s.com, 3 chapters · Spanish"


# 4 (test_accessibility_names.py::test_search_result_add_says_what_it_adds)
def test_names():
    roles = SearchModel.ROLES
    row = dict(zip(roles, _row("Berserk", "mangadex.org")))
    assert row["a11yName"] == "Berserk, mangadex.org"
    assert row["addName"] == "Add Berserk from mangadex.org to the library"
    row = dict(zip(roles, build_row(_result("Berserk", "mangadex.org"), in_library=True,
                                    count=12)))
    assert row["a11yName"] == "Berserk, mangadex.org, 12 chapters, in your library"
    assert row["meta"] == "12 chapters" and row["inLibrary"] is True
    row = dict(zip(roles, build_row({"title": "Berserk", "url": "u"}, in_library=False)))
    assert row["addName"] == "Add Berserk from unknown source to the library"


# 5
def test_a_result_without_a_title_is_unknown():
    row = dict(zip(SearchModel.ROLES, build_row({"source": "s", "url": "u"}, in_library=False)))
    assert row["title"] == "Unknown"
    assert row["key"] == row_key("s", "u")
    assert row["letter"] == ord("U") and 0 <= row["hue"] < 360


def test_the_same_result_twice_is_one_row(qapp):
    model = SearchModel()
    assert model.add(_row("A", "mangadex.org")) is True
    assert model.add(_row("A", "mangadex.org")) is False
    assert model.rowCount() == 1


# 6
def test_insert_row_keeps_keys_findable(qapp):
    model = SearchModel()
    model.add(_row("Middle", "unranked.example"))
    model.insert_row(0, _row("Start", "a.example"))
    model.insert_row(1, _row("Second", "b.example"))
    model.insert_row(99, _row("End", "c.example"))
    for index, row in enumerate(model.rows()):
        assert model.row_of(row[0]) == index
    assert _titles(model) == ["Start", "Second", "Middle", "End"]
    model.clear()
    assert model.rowCount() == 0 and model.row_of(row_key("a.example", "x")) == -1
