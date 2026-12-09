"""The rows of an import from the trackers (S37: TR07, D5, D7, D8): role
values of a new, a linked, a skipped, a suggested and a merged row, the
source cell while a row is looked up, a refresh that draws shown rows
only, an edit that never adds, removes or moves a row, and a filter or
sort that does. The session is the engine's, over lists made in memory
(no request); titles are invented."""

from __future__ import annotations

import pytest

from memanga.gui import tracker_import as ti
from memanga.gui import tracker_import_texts as IT
from memanga.gui.quick.core import import_filter as F
from memanga.gui.quick.models.import_rows import (FINDING, NO_SOURCE_FOUND, ImportRowsModel,
                                                  meta_text)
from memanga.trackers.model import ANILIST, MAL

from test_trackers_importer import NOW, SOURCE, Library, fetched, item
from test_trackers_importer import _guards  # noqa: F401  (autouse fixture)

LOCAL = (
    {"title": "Bound", "sources": [], "trackers": {"anilist": {"id": 1}}},
    {"title": "Match Me", "status": "on-hold", "mode": "auto",
     "sources": [{"url": SOURCE, "source": "mangadex.org"}]},
    {"title": "Twice A", "sources": []},
    {"title": "twice-a", "sources": []},
)
REMOTE = (
    item(ANILIST, 1, titles=("Bound",)),
    item(ANILIST, 2, progress=50, titles=("Match me!",)),
    item(ANILIST, 3, titles=("Twice A",)),
    item(ANILIST, 4, progress=7, total=120, titles=("Blue Lock",)),
    item(ANILIST, 5, status="HIATUS", titles=("Odd",)),
    item(ANILIST, 6, status="PLANNING", titles=("Kagurabachi",)),
    item(ANILIST, 7, status="DROPPED", progress=4, titles=("Gone",)),
    item(ANILIST, 10, progress=3, titles=("Merged",), mal_id=700),
    item(MAL, 700, status="reading", progress=5, titles=("Merged",)),
)
LINKED, SUGGESTED, CHOICE, NEW = "anilist:1", "anilist:2", "anilist:3", "anilist:4"
SKIPPED, PLANNED, DROPPED, MERGED = "anilist:5", "anilist:6", "anilist:7", "anilist:10+mal:700"
# Nine list entries, eight rows: AniList 10 names MyAnimeList 700 as its
# MyAnimeList id, so the engine pairs the two into one row (MERGED).
ROWS = 8


def make_session(root):
    """The engine's session over :data:`LOCAL` and :data:`REMOTE`."""
    lib = Library(root, LOCAL)
    return lib, ti.make_session(lib.config, lib.state, fetched(*REMOTE), NOW)


@pytest.fixture
def world(qapp, tmp_path):
    lib, session = make_session(tmp_path)
    model = ImportRowsModel()
    model.set_session(session)
    changes = []

    def changed(top, bottom, _roles=()):
        changes.extend(range(top.row(), bottom.row() + 1))

    model.dataChanged.connect(changed)
    return lib, session, model, changes


def roles(model, key):
    return model.byKey(key)


# 2
def test_every_row_shows_in_list_order(world):
    _lib, session, model, _changes = world
    assert model.count == session.size == ROWS
    assert model.shown_keys() == list(session.keys())
    assert [model.key_at(i) for i in range(model.count)] == list(session.keys())
    assert model.key_at(99) == ""
    assert set(model.roleNames().values()) == {name.encode() for name in ImportRowsModel.ROLES}


def test_a_new_series_row(world):
    _lib, session, model, _changes = world
    view = session.view(NEW)
    assert view.match == "new" and view.select is True
    row = roles(model, NEW)
    assert row["rowKey"] == NEW
    assert row["name"] == "Blue Lock"
    assert row["meta"] == "Reading · chapter 7 of 120"
    assert (row["sourceText"], row["sourceTone"]) == (NO_SOURCE_FOUND, "amber")
    assert (row["hasBox"], row["ticked"], row["dimmed"]) == (True, True, False)
    assert row["autoShown"] == (view.auto in F.AUTO_BOX)
    assert row["autoOn"] is False
    assert row["hueTitle"] == "Blue Lock"
    assert row["sentence"].startswith(IT.cell_sentence(0, view).rstrip("."))
    for column in range(6):
        assert IT.cell_sentence(column, view).rstrip(".") in row["sentence"]


def test_a_planned_row_at_progress_zero_shows_its_status_alone(world):
    _lib, session, model, _changes = world
    assert session.view(PLANNED).progress == 0
    assert roles(model, PLANNED)["meta"] == "Plan to read"


def test_a_dropped_row_says_where_it_was_dropped(world):
    _lib, session, model, _changes = world
    assert roles(model, DROPPED)["meta"].startswith("Plan to read (dropped on AniList)")
    assert meta_text(session.view(DROPPED)) == roles(model, DROPPED)["meta"]


def test_a_linked_row_keeps_its_series(world):
    _lib, session, model, _changes = world
    view = session.view(LINKED)
    assert view.match == "linked"
    row = roles(model, LINKED)
    assert row["meta"] == IT.result_text(view)
    assert (row["sourceText"], row["sourceTone"]) == (IT.KEPT, "ink3")
    assert (row["hasBox"], row["dimmed"], row["autoShown"]) == (False, True, False)


def test_a_skipped_row_has_no_box_and_no_source(world):
    _lib, session, model, _changes = world
    view = session.view(SKIPPED)
    assert view.match == "skipped"
    row = roles(model, SKIPPED)
    assert row["meta"] == IT.skip_text(view)
    assert (row["sourceText"], row["hasBox"], row["dimmed"]) == ("", False, True)


def test_a_suggested_row_and_a_row_on_both_lists(world):
    _lib, session, model, _changes = world
    view = session.view(SUGGESTED)
    assert view.match == "suggested"
    row = roles(model, SUGGESTED)
    assert row["meta"] == IT.result_text(view)
    assert row["sourceText"] == IT.KEPT  # it links to a series
    merged = session.view(MERGED)
    assert len(merged.lists) == 2
    assert roles(model, MERGED)["meta"] == meta_text(merged)


def test_needs_choice_and_its_tone_follow_the_row(world):
    _lib, session, model, _changes = world
    for key in session.keys():
        view, row = session.view(key), roles(model, key)
        assert row["needsChoice"] == F.needs_choice(view)
        assert row["metaTone"] == ("amber" if F.needs_choice(view) else "ink3")
        assert row["ticked"] == bool(view.select)


def test_the_source_cell_while_a_row_is_looked_up(world):
    _lib, session, model, _changes = world
    finding = {NEW}
    model.set_session(session, finding.__contains__)
    assert (roles(model, NEW)["sourceText"], roles(model, NEW)["sourceTone"]) == (FINDING,
                                                                                  "ink3")
    finding.clear()
    model.refresh([NEW])
    assert roles(model, NEW)["sourceText"] == NO_SOURCE_FOUND
    assert session.set_source(NEW, "https://mangadex.org/title/blue-lock").ok
    model.refresh([NEW])
    assert (roles(model, NEW)["sourceText"], roles(model, NEW)["sourceTone"]) == (
        "mangadex.org", "ink2")


# D5
def test_an_edit_redraws_its_row_and_never_moves_one(world):
    _lib, session, model, changes = world
    model.set_filter("", "selected", "any")
    shown = model.shown_keys()
    assert NEW in shown
    result = session.set_selected(NEW, False)
    assert result.ok and result.changed == (NEW,)
    model.refresh(result.changed)
    assert model.shown_keys() == shown  # still there, though no longer selected
    assert roles(model, NEW)["ticked"] is False
    assert changes == [model.row_of(NEW)]


def test_refresh_draws_shown_rows_only(world):
    _lib, session, model, changes = world
    model.set_filter("blue", "all", "any")
    assert model.shown_keys() == [NEW]
    assert session.set_selected(PLANNED, False).changed == (PLANNED,)
    model.refresh([PLANNED])
    assert changes == []
    model.refresh([NEW])  # nothing changed in it
    assert changes == []


def test_a_filter_or_a_sort_changes_the_rows(world):
    _lib, session, model, _changes = world
    model.set_filter("", "in_library", "any")
    assert model.shown_keys() == [LINKED]
    assert model.count == 1
    assert model.hidden() == F.hidden_counts([session.view(k) for k in session.keys()],
                                             [LINKED])
    model.set_filter()
    model.set_sort(2)  # Title Z–A
    views = [session.view(k) for k in session.keys()]
    assert model.shown_keys() == [view.key for view in F.ordered(views, 2)]
    assert model.sort_choice == 2
    model.set_sort(42)
    assert model.sort_choice == 0
    assert model.shown_keys() == list(session.keys())
    with pytest.raises(ValueError):
        model.set_filter("", "every", "any")
    assert model.filter_state == ("", "all", "any")


def test_clear_empties_the_model(world):
    _lib, _session, model, _changes = world
    model.clear()
    assert model.count == 0
    assert model.hidden() == {"rows": 0, "selected": 0, "auto_download": 0,
                              "needs_choice": 0}
    model.refresh([NEW])  # no session: nothing to draw
    assert model.views() == []
