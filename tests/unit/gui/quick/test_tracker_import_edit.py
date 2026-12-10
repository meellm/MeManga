"""One import row in its editor and the source matching (S37: D6, D9,
D11): each editor slot goes through the session and draws the row and
the editor again, auto-download switched off beside an edit says so,
the link and follow choices as the widget dialog builds them, the
matching of new series through the ``add_by_name`` seam, and the
finder answering only the one who opened it. Ports the edit-row and
matching cases of ``components/test_tracker_import_dialog.py``. The
service, router, seam and dialog stack are fakes; titles are invented."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.gui import tracker_import as ti
from memanga.gui import tracker_import_texts as IT
from memanga.gui.quick.models.import_rows import FINDING, NO_SOURCE_FOUND
from memanga.gui.quick.seams.add_by_name import FakeAddByName
from memanga.gui.quick.viewmodels.tracker_import_edit import (ADD_NEW, SourceMatcher,
                                                              facts_lines, follow_choices,
                                                              link_choices)

from .test_import_rows_model import CHOICE, LINKED, MERGED, NEW, SUGGESTED
from .test_tracker_import import Wrapped, end_world, make_world, read, views
from .test_tracker_import import world  # noqa: F401  (fixture)
from test_trackers_importer import _guards  # noqa: F401  (autouse fixture)

DEX = "https://mangadex.org/title/abc/blue-lock"
PILL = "https://mangapill.com/manga/2/blue-lock"
BLUE_LOCK = {"id": "blue-lock", "title": "Blue Lock", "cover_url": "", "chapters": 290,
             "sources": 9}
PICK = {"primary": {"source": "mangadex.org", "url": DEX, "reason": ""}, "backup": None}


@pytest.fixture
def known(qapp, tmp_path):
    """A world whose seam knows "Blue Lock" (and only it)."""
    made = make_world(tmp_path, matches=[BLUE_LOCK], pick=PICK)
    yield made
    end_world(made)


@pytest.fixture
def held(qapp, tmp_path):
    """As :func:`known`, with the seam's answers held back."""
    made = make_world(tmp_path, matches=[BLUE_LOCK], pick=PICK)
    made.seam.hold = True
    yield made
    end_world(made)


def release_all(seam):
    while seam.pending:
        seam.release()


def source_of(world, key):
    return world.session.view(key).source_url


# 8
def test_the_editor_shows_the_row(world):
    read(world)
    world.vm.edit(NEW)
    view = world.session.view(NEW)
    editor = world.vm.editor
    assert world.vm.step == "edit"
    assert (editor.key, editor.row_key) == (NEW, NEW)
    assert editor.heading == IT.title_text(view)
    assert editor.facts == facts_lines(view)
    assert editor.resultText == IT.result_text(view)
    assert (editor.importShown, editor.importOn) == (True, True)
    assert (editor.titleShown, editor.title) == (True, "Blue Lock")
    assert (editor.sourceShown, editor.sourceText) == (True, f"Source: {IT.NO_SOURCE}")
    assert (editor.removeSourceShown, editor.finding) == (False, False)
    assert editor.message == ""


def test_the_editor_of_a_linked_row(world):
    read(world)
    world.vm.edit(LINKED)
    editor = world.vm.editor
    assert (editor.importShown, editor.titleShown, editor.sourceShown) == (False, False, False)
    assert (editor.linkChoices, editor.linkNote) == ([], IT.LINKED_NOTE)
    world.vm.edit("anilist:999")  # no such row: the editor keeps its row
    assert editor.key == LINKED


def test_set_import_goes_through_the_session_and_redraws(world):
    read(world)
    world.vm.edit(NEW)
    changes = []

    def changed():
        changes.append(True)

    world.vm.editor.changed.connect(changed)
    world.vm.editor.setImport(False)
    assert world.session.view(NEW).select is False
    assert world.vm.rows.byKey(NEW)["ticked"] is False
    assert world.vm.editor.importOn is False
    assert changes
    world.vm.editor.setImport(True)
    assert world.session.view(NEW).select is True


def test_a_title_edit_and_a_refused_one(world):
    read(world)
    world.vm.edit(NEW)
    world.vm.editor.setTitle("Blue Lock (2018)")
    assert world.session.view(NEW).title == "Blue Lock (2018)"
    assert world.vm.rows.byKey(NEW)["name"] == "Blue Lock (2018)"
    assert world.vm.editor.title == "Blue Lock (2018)"
    refused = world.session.set_title(NEW, "")
    assert refused.ok is False
    world.vm.editor.setTitle("")
    assert world.session.view(NEW).title == "Blue Lock (2018)"
    assert world.vm.editor.message == IT.edit_refusal_text(refused.code, "anilist")


def test_link_choices_as_the_widget_builds_them(world):
    read(world)
    choice = world.session.view(CHOICE)
    assert choice.candidates and choice.match != "suggested"
    assert link_choices(choice)[0] == {"text": ADD_NEW, "value": "",
                                       "current": choice.link_to is None}
    assert [c["value"] for c in link_choices(choice)] == ["", *choice.candidates]
    assert [c["text"] for c in link_choices(choice)][1:] == [
        f"Link to ‘{title}’" for title in choice.candidates]
    suggested = world.session.view(SUGGESTED)
    assert suggested.candidates
    assert [c["value"] for c in link_choices(suggested)] == list(suggested.candidates)
    assert link_choices(world.session.view(LINKED)) == []
    world.vm.edit(CHOICE)
    assert world.vm.editor.linkChoices == link_choices(choice)
    assert world.vm.editor.linkNote == IT.LINK_NOTE


def test_set_link_takes_only_an_offered_value(world):
    read(world)
    world.vm.edit(CHOICE)
    target = world.session.view(CHOICE).candidates[0]
    world.vm.editor.setLink("Not Offered")
    assert world.session.view(CHOICE).link_to is None
    world.vm.editor.setLink(target)
    assert world.session.view(CHOICE).link_to == target
    assert [c["value"] for c in world.vm.editor.linkChoices if c["current"]] == [target]
    world.vm.editor.setLink("")
    assert world.session.view(CHOICE).link_to is None


def test_follow_choices_and_set_follow(world):
    read(world)
    view = world.session.view(MERGED)
    choices = follow_choices(view)
    assert [c["value"] for c in choices] == [view.lists[0][0], view.lists[1][0]]
    assert [c["current"] for c in choices] == [entry[0] == view.follow for entry in view.lists]
    assert follow_choices(world.session.view(NEW)) == []
    world.vm.edit(MERGED)
    other = "mal" if view.follow == "anilist" else "anilist"
    world.vm.editor.setFollow("kitsu")  # not offered: nothing
    assert world.session.view(MERGED).follow == view.follow
    world.vm.editor.setFollow(other)
    assert world.session.view(MERGED).follow == other
    assert world.vm.editor.followChoices == follow_choices(world.session.view(MERGED))


def test_an_edit_outside_the_editor_step_does_nothing(world):
    read(world)
    world.vm.editor.show(NEW)  # shown, but the list is the step
    world.vm.editor.setImport(False)
    assert world.session.view(NEW).select is True


def test_removing_the_source_switches_auto_download_off_and_says_so(known):
    read(known)
    assert source_of(known, NEW) == DEX
    known.vm.edit(NEW)
    editor = known.vm.editor
    assert (editor.removeSourceShown, editor.autoShown) == (True, True)
    editor.setAuto(True)
    assert known.session.view(NEW).auto_download is True
    assert (editor.autoOn, editor.message) == (True, "")
    editor.removeSource()
    view = known.session.view(NEW)
    assert (view.source_url, view.auto_download) == (None, False)
    assert editor.message == IT.AUTO_OFF_TEXT
    assert editor.sourceText == f"Source: {IT.NO_SOURCE}"
    assert known.vm.rows.byKey(NEW)["sourceText"] == NO_SOURCE_FOUND


def test_a_pasted_source_and_the_finder(world):
    read(world)
    world.vm.edit(NEW)
    world.vm.editor.setSource(f"  {PILL}  ")
    assert source_of(world, NEW) == PILL
    assert world.vm.editor.sourceText == f"Source: {PILL}"
    world.vm.editor.findSource()
    assert (world.finder.is_open, world.finder.owner) == (True, "import")
    assert world.finder.property("query") == "Blue Lock"
    world.finder.results.append("Blue Lock", "mangadex.org", DEX)
    world.finder.choose(0)
    assert source_of(world, NEW) == DEX
    assert world.vm.rows.byKey(NEW)["sourceText"] == "mangadex.org"


# 9
def test_a_known_title_gets_the_seam_source(known):
    read(known)
    assert source_of(known, NEW) == DEX
    assert known.seam.picks == [BLUE_LOCK]
    row = known.vm.rows.byKey(NEW)
    assert (row["sourceText"], row["sourceTone"]) == ("mangadex.org", "ink2")
    assert known.vm.finding(NEW) is False
    others = [v for v in views(known.session) if v.can_source and v.key != NEW]
    assert others and all(v.source_url is None for v in others)
    # Selected rows first, then list order; one lookup per row.
    wanted = sorted((v for v in views(known.session) if v.can_source),
                    key=lambda v: (not v.select, v.index))
    assert known.seam.lookups == [v.title or v.titles[0] for v in wanted]


def test_matching_is_not_a_user_edit(known):
    read(known)
    known.vm.readAgain()  # nothing asked: matching edits nothing of the user's
    assert known.vm.step == "reading"


def test_an_unknown_title_reads_no_source_found(world):
    read(world)
    assert world.seam.lookups and world.seam.picks == []
    for view in views(world.session):
        if view.can_source:
            assert view.source_url is None
            row = world.vm.rows.byKey(view.key)
            assert (row["sourceText"], row["sourceTone"]) == (NO_SOURCE_FOUND, "amber")
            assert world.vm.finding(view.key) is False


def test_rows_waiting_for_their_lookup_read_finding(held):
    read(held)
    assert len(held.seam.pending) == 1
    assert held.vm.finding(NEW) is True
    assert held.vm.rows.byKey(NEW)["sourceText"] == FINDING
    held.vm.edit(NEW)
    assert held.vm.editor.finding is True
    release_all(held.seam)
    assert source_of(held, NEW) == DEX
    assert held.vm.finding(NEW) is False
    assert held.vm.editor.finding is False
    assert held.vm.editor.sourceText == f"Source: {DEX}"


def test_a_user_source_is_never_overwritten(held):
    read(held)
    held.vm.user_source(NEW, PILL)
    assert held.vm.finding(NEW) is False
    release_all(held.seam)
    assert source_of(held, NEW) == PILL
    assert held.vm.rows.byKey(NEW)["sourceText"] == "mangapill.com"


def test_a_removed_source_is_not_matched_again(known):
    read(known)
    lookups = list(known.seam.lookups)
    known.vm.edit(NEW)
    known.vm.editor.removeSource()
    release_all(known.seam)
    assert source_of(known, NEW) is None
    assert known.seam.lookups == lookups
    assert known.vm.finding(NEW) is False
    assert known.vm.rows.byKey(NEW)["sourceText"] == NO_SOURCE_FOUND


def test_a_new_plan_cancels_the_pending_lookup_and_its_late_answer_is_ignored(held):
    read(held)
    token = len(held.seam.lookups)
    held.vm.readAgain()
    assert held.seam.cancelled == [token]
    release_all(held.seam)  # the fake answers even so: the answer is dropped
    assert source_of(held, NEW) is None
    assert held.vm.rows.count == 0


def test_a_close_cancels_the_pending_lookup(held):
    read(held)
    token = len(held.seam.lookups)
    held.vm.closeAsked()
    assert held.seam.cancelled == [token]
    release_all(held.seam)
    assert source_of(held, NEW) is None


def test_a_refused_address_counts_as_none(qapp, tmp_path):
    made = make_world(tmp_path, matches=[BLUE_LOCK], pick=PICK)
    asked = []

    def refuse(key, url):
        asked.append((key, url))
        return ti.EditResult(False, "source_unsupported", key)

    read(made, session=Wrapped(made.session, set_source=refuse))
    assert asked == [(NEW, DEX)]
    assert source_of(made, NEW) is None
    assert made.vm.rows.byKey(NEW)["sourceText"] == NO_SOURCE_FOUND
    assert made.vm.finding(NEW) is False
    # The matching went on with the next rows.
    assert len(made.seam.lookups) == sum(1 for v in views(made.session) if v.can_source)
    end_world(made)


# 17
def test_the_finder_chosen_for_the_edit_dialog_changes_no_import_row(world):
    read(world)
    world.vm.find_source(NEW)
    world.finder.cancel()
    world.finder.open("One Piece", "edit")
    world.finder.results.append("One Piece", "mangadex.org", DEX)
    world.finder.choose(0)
    assert source_of(world, NEW) is None
    assert world.vm.message == ""


# A tracker's title and a source's title of the same series differ in
# case and punctuation: they are compared as search results are grouped.

class OneRow:
    """A plan of one row to match, with its title and alternative titles."""

    def __init__(self, title, *titles):
        self.row = SimpleNamespace(key="row", select=True, index=0, can_source=True,
                                   source_url=None, title=title, titles=list(titles))

    def keys(self):
        return [self.row.key]

    def view(self, key):
        return self.row

    def set_source(self, key, url):
        self.row.source_url = url


def _found(title):
    return {"id": title, "title": title, "cover_url": "", "chapters": 10, "sources": 3}


def _match(row, *found):
    seam = FakeAddByName([_found(title) for title in found], PICK)
    SourceMatcher(seam, lambda keys: None).start(row)
    return seam


@pytest.mark.parametrize("row", [
    OneRow("Kaguya-sama: Love Is War"),
    OneRow("Kaguya-sama wa Kokurasetai", "Kaguya-sama: Love Is War"),
], ids=["title", "alternative title"])
def test_a_title_matches_by_its_grouping_key(row):
    seam = _match(row, "Berserk", "Kaguya-sama - Love is War!", "KAGUYA SAMA LOVE IS WAR")
    assert [pick["title"] for pick in seam.picks] == ["Kaguya-sama - Love is War!"]
    assert row.row.source_url == DEX


@pytest.mark.parametrize("row, found", [
    (OneRow("Kaguya-sama: Love Is War"), ("Kaguya-sama: Ultra Romantic",)),
    (OneRow("?!"), ("!?", "…")),
], ids=["another series", "punctuation only"])
def test_other_titles_do_not_match(row, found):
    seam = _match(row, *found)
    assert seam.lookups and seam.picks == []
    assert row.row.source_url is None
