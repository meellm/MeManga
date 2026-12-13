"""The rules of which import rows show and in what order (S37: TR07, D5,
D6): each "Show" and "Status" choice, the text over the title and the
list titles, what the filter hides, each sort choice and the plan order
among equal rows. Ports the filter and sort cases of
``components/test_tracker_import_model.py`` without Qt. Rows are made
here; titles are invented."""

from __future__ import annotations

import pytest

from memanga.gui import tracker_import as ti
from memanga.gui import tracker_import_texts as IT
from memanga.gui.quick.core import import_filter as F


def row(index, /, **fields):
    """A row view: a new series being read, selected, unless ``fields``
    say otherwise."""
    title = fields.pop("title", f"Series {index}")
    values = dict(
        key=f"anilist:{index}", index=index, title=title, titles=(title,), novel=False,
        lists=(("anilist", "CURRENT", False, 3, None, None),), match="new", skip=None,
        candidates=(), conflict=False, follow="anilist", follow_basis="single",
        status="reading", dropped=False, progress=3, select=True, select_issue=None,
        creates=True, links=False, link_to=None, here=None, source_url=None,
        source_host=None, can_source=True, auto_download=False, auto="off",
        auto_issue=None)
    values.update(fields)
    return ti.RowView(**values)


@pytest.fixture
def views():
    return [
        row(0, title="Blue Lock"),
        row(1, title="Bound", match="linked", select=False, creates=False,
            candidates=("Bound",), can_source=False, auto="absent"),
        row(2, title="Odd", match="skipped", skip="status_unknown", select=False,
            creates=False, can_source=False, auto="absent", status=None),
        row(3, title="Twice A", match="needs_choice", select=False,
            select_issue="unresolved", creates=False, candidates=("Twice A", "twice-a")),
        row(4, title="Gone", dropped=True, status="plan", auto="manual_only"),
        row(5, title="Merged", conflict=True, titles=("Merged", "Gattai"),
            status="on-hold", auto="absent"),
        row(6, title="Kagurabachi", status="plan", progress=0, select=False, creates=False,
            auto="absent"),
        row(7, title="Auto One", auto="on", auto_download=True,
            source_url="https://mangadex.org/title/x", source_host="mangadex.org"),
    ]


def keys(found):
    return [view.key if hasattr(view, "key") else view for view in found]


# 1
@pytest.mark.parametrize(("show", "expected"), [
    ("all", [0, 1, 2, 3, 4, 5, 6, 7]),
    ("selected", [0, 4, 5, 7]),
    ("not_selected", [3, 6]),
    ("needs_choice", [3]),
    ("disagree", [5]),
    ("in_library", [1]),
    ("skipped", [2]),
])
def test_each_show_choice(views, show, expected):
    assert F.shown_keys(views, "", show, "any") == [f"anilist:{i}" for i in expected]


@pytest.mark.parametrize(("status", "expected"), [
    ("any", [0, 1, 2, 3, 4, 5, 6, 7]),
    ("reading", [0, 1, 3, 7]),
    ("plan", [6]),
    ("on-hold", [5]),
    ("completed", []),
    ("dropped", [4]),
])
def test_each_status_choice(views, status, expected):
    assert F.shown_keys(views, "", "all", status) == [f"anilist:{i}" for i in expected]


def test_the_text_looks_at_the_title_and_every_list_title(views):
    assert F.shown_keys(views, "  gatt ") == ["anilist:5"]
    assert F.shown_keys(views, "BLUE") == ["anilist:0"]
    assert F.shown_keys(views, "blue", "not_selected") == []
    assert F.shown_keys(views, "") == [view.key for view in views]


def test_an_unknown_choice_is_refused(views):
    with pytest.raises(ValueError):
        F.shown_keys(views, "", "everything", "any")
    with pytest.raises(ValueError):
        F.shown_keys(views, "", "all", "paused")


def test_needs_choice_is_an_unticked_row_with_an_open_question(views):
    assert [F.needs_choice(view) for view in views] == [False] * 3 + [True] + [False] * 4
    assert F.needs_choice(row(9, select=False, select_issue="link_needed")) is True
    assert F.needs_choice(row(9, select=True, select_issue="link_needed")) is False


# 2
def test_what_the_filter_hides(views):
    shown = F.shown_keys(views, "", "in_library", "any")
    assert F.hidden_counts(views, shown) == {"rows": 7, "selected": 4, "auto_download": 1,
                                             "needs_choice": 1}
    assert F.hidden_counts(views, [view.key for view in views]) == {
        "rows": 0, "selected": 0, "auto_download": 0, "needs_choice": 0}


# 3
def test_list_order_is_the_plan_order(views):
    assert keys(F.ordered(list(reversed(views)), 0)) == keys(views)
    assert keys(F.ordered(views, 99)) == keys(views)


@pytest.mark.parametrize("choice", range(len(IT.SORT_CHOICES)))
def test_each_sort_choice_sorts_by_its_column(views, choice):
    _words, column, descending = IT.SORT_CHOICES[choice]
    found = F.ordered(views, choice)
    assert sorted(keys(found)) == sorted(keys(views))
    if column is None:
        assert keys(found) == keys(views)
        return
    values = [F.sort_value(view, column) for view in found]
    assert values == sorted(values, reverse=descending)


def test_titles_sort_both_ways_and_equal_rows_keep_the_plan_order(views):
    names = [view.title for view in F.ordered(views, 1)]
    assert names == sorted(names, key=str.casefold)
    names = [view.title for view in F.ordered(views, 2)]
    assert names == sorted(names, key=str.casefold, reverse=True)
    ticked_first = F.ordered(views, 5)  # "Import ticked first"
    ticked = [view.index for view in ticked_first if view.select]
    assert ticked == [0, 4, 5, 7]  # ties: plan order, also when descending
    assert [view.index for view in ticked_first][-2:] == [1, 2]  # no box: last


def test_sort_values_of_the_import_and_auto_columns(views):
    assert [F.sort_value(view, F.COL_IMPORT) for view in views] == [1, -1, -1, 0, 1, 1, 0, 1]
    assert [F.sort_value(view, F.COL_AUTO) for view in views] == [3, 0, 0, 3, 1, 0, 0, 4]
    assert F.sort_value(views[0], F.COL_SOURCE) == IT.source_text(views[0]).casefold()
    assert F.sort_value(views[1], F.COL_RESULT) == IT.result_text(views[1]).casefold()
