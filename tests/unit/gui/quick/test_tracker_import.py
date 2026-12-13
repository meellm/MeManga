"""Import from the trackers (``App.trackerImport``, S37: TR07, TR09,
D1-D12, D14): which lists are read, connecting first, the reading lines,
the plan, an empty plan and each failed read, changing the list after
edits, ticks and bulk ticks with their sentences, a refusal about
another row, the primary button, the confirm step, an import that does
not start, is refused, fails or is done, closing, and the lifetime.
Ports ``components/test_tracker_import_dialog.py`` (behaviour cases).
The tracker service, its router's mailbox and the dialog stack are
fakes; the session is the engine's; titles and ids are invented."""

from __future__ import annotations

import gc
from types import SimpleNamespace

import pytest

from memanga.gui import tracker_import as ti
from memanga.gui import tracker_import_texts as IT
from memanga.gui import tracker_service as TS
from memanga.gui.quick.core.tracker_requests import TrackerRequests
from memanga.gui.quick.seams.add_by_name import FakeAddByName
from memanga.gui.quick.viewmodels.source_finder import SourceFinderViewModel
from memanga.gui.quick.viewmodels.tracker_import import TrackerImportViewModel
from memanga.gui.tracker_service import Result

from .test_import_rows_model import (CHOICE, LINKED, MERGED, NEW, PLANNED, ROWS, SUGGESTED,
                                     make_session)
from .test_settings_kindle_vm import Events
from .test_trackers_vm import Accounts, Dialogs, Service, connected
from test_trackers_importer import _guards  # noqa: F401  (autouse fixture)

DEX = "https://mangadex.org/title/blue-lock"


class ImportService(Service):
    """The service's import requests besides the account ones."""

    def __init__(self):
        super().__init__()
        self.sessions = {}

    def import_fetch(self, providers):
        return self._new("import_fetch", list(providers))

    def import_session(self, rid):
        return self.sessions.get(rid)

    def import_apply(self, rid):
        self.calls.append(("import_apply", rid))
        return self.apply_answer

    def post_import(self, rid, step, code, data):
        """A result of an import request; ``data`` as the service puts it
        (a ``provider`` key included)."""
        self.mail.setdefault(rid, []).append(Result(rid, "import", step, code, None, data))


class Trackers:
    """``App.trackers`` as the import sees it."""

    def __init__(self):
        self.open = False
        self.connects = []
        self.asked = 0

    def may_open(self):
        return not self.open

    def connectAccount(self, provider):  # noqa: N802 (the slot's name)
        self.connects.append(provider)

    def ask_status_again(self):
        self.asked += 1


class Wrapped:
    """The session, with some methods answered by the test."""

    def __init__(self, session, /, **answers):
        self._session = session
        self.__dict__.update(answers)

    def __getattr__(self, name):
        return getattr(self._session, name)


def make_world(root, *, blocks=("anilist", "mal"), matches=(), pick=None):
    lib, session = make_session(root)
    events, service, accounts = Events(), ImportService(), Accounts()
    accounts.blocks.update({provider: connected() for provider in blocks})
    toasts = []
    controller = SimpleNamespace(
        config=lib.config, state=SimpleNamespace(trackers=accounts, library=lib.state.library),
        events=events, trackers=service, tracker_requests=TrackerRequests(service),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    dialogs, trackers = Dialogs(), Trackers()
    finder = SourceFinderViewModel(controller, dialogs)
    seam = FakeAddByName(list(matches), pick)
    vm = TrackerImportViewModel(controller, dialogs, trackers, finder,
                                SimpleNamespace(add_by_name=seam))
    current = []
    vm.currentKeyRequested.connect(current.append)

    def deliver(rid):
        events.deliver()
        controller.tracker_requests.on_request({"request": rid})

    return SimpleNamespace(vm=vm, lib=lib, session=session, events=events, service=service,
                           accounts=accounts, controller=controller, dialogs=dialogs,
                           trackers=trackers, finder=finder, seam=seam, toasts=toasts,
                           current=current, deliver=deliver)


def end_world(world):
    world.vm.close()
    world.finder.close()


@pytest.fixture
def world(qapp, tmp_path):
    made = make_world(tmp_path)
    yield made
    end_world(made)


def fetched_rid(world):
    return world.service.last("import_fetch")[-1]


def post(world, rid, result_step, /, code=None, **data):
    world.service.post_import(rid, result_step, code, dict(data))
    world.deliver(rid)


def read(world, session=None, truncated=()):
    """Open (when closed) and answer the read with the plan."""
    if not world.dialogs.stack:
        world.vm.open()
    rid = fetched_rid(world)
    world.service.sessions[rid] = session if session is not None else world.session
    post(world, rid, TS.STEP_PLAN, truncated=list(truncated))
    return rid


def views(session):
    return [session.view(key) for key in session.keys()]


# 3
def test_open_reads_both_lists_when_both_are_connected(world):
    world.vm.open()
    assert world.dialogs.opened == ["import"]
    assert world.vm.account == "both"
    assert world.service.last("import_fetch")[1] == ["anilist", "mal"]
    assert world.vm.step == "reading"
    assert world.vm.text == IT.START_TEXT
    assert world.vm.readingHint == IT.READING_HINT
    assert [a["value"] for a in world.vm.accounts] == ["anilist", "mal", "both"]
    world.vm.open()  # one dialog at a time
    assert world.dialogs.opened == ["import"]


@pytest.mark.parametrize(("blocks", "account", "fetches"), [
    (("mal",), "mal", [["mal"]]),
    (("anilist",), "anilist", [["anilist"]]),
    ((), "anilist", []),
])
def test_open_picks_the_connected_list(qapp, tmp_path, blocks, account, fetches):
    made = make_world(tmp_path, blocks=blocks)
    made.vm.open()
    assert made.vm.account == account
    assert [call[1] for call in made.service.calls if call[0] == "import_fetch"] == fetches
    assert [a["value"] for a in made.vm.accounts] == ["anilist", "mal"]
    end_world(made)


def test_nothing_opens_over_a_tracker_dialog(world):
    world.trackers.open = True
    world.vm.open()
    assert world.dialogs.opened == []
    assert world.service.calls == []


# 4
def test_an_unconnected_list_asks_to_connect_and_reads_once_connected(qapp, tmp_path):
    made = make_world(tmp_path, blocks=())
    made.vm.open()
    assert made.vm.step == "connect"
    assert made.vm.connectLabel == "Connect AniList"
    assert "AniList" in made.vm.connectText
    made.vm.connectAccount()
    assert made.trackers.connects == ["anilist"]
    made.accounts.blocks["anilist"] = connected()
    made.events.publish(TS.EVENT_ACCOUNTS_CHANGED, {"change": "connected",
                                                    "provider": "anilist"})
    made.events.deliver()
    assert made.vm.step == "reading"
    assert made.service.last("import_fetch")[1] == ["anilist"]
    end_world(made)


def test_choosing_an_unconnected_list_asks_to_connect(qapp, tmp_path):
    made = make_world(tmp_path, blocks=("anilist",))
    made.vm.open()
    rid = fetched_rid(made)
    made.vm.setAccount("mal")
    assert made.vm.step == "connect"
    assert made.vm.connectLabel == "Connect MyAnimeList"
    assert ("cancel", rid) in made.service.calls
    made.vm.setAccount("both")  # not offered with one connection
    assert made.vm.account == "mal"
    end_world(made)


# 5
def test_reading_lines_then_the_plan(world):
    world.vm.open()
    rid = fetched_rid(world)
    post(world, rid, TS.STEP_READING, provider="anilist", step="account")
    post(world, rid, TS.STEP_READING, provider="anilist", step="list")
    assert world.vm.readingLines == [IT.reading_text("anilist", "account"),
                                     IT.reading_text("anilist", "list")]
    read(world, truncated=[{"provider": "mal", "count": 1000}])
    session = world.session
    assert world.vm.step == "review"
    assert world.vm.rows.count == session.size == ROWS
    assert world.vm.showing == IT.showing_text(ROWS, ROWS)
    assert world.vm.note == f"{ROWS} series on your lists"
    assert world.vm.totalsLine == IT.totals_text(
        dict(session.totals(), refresh_series=session.refreshed_series()))
    assert world.vm.truncatedLine == IT.truncated_text("mal", 1000)
    assert world.vm.hiddenLine == ""
    assert world.vm.text == ""
    assert world.vm.readingHint == ""


def test_the_footer_note(world):
    read(world)
    assert world.vm.footerNote == world.vm.note
    world.vm.unselectShown()
    assert world.vm.message and world.vm.footerNote == world.vm.message


def test_with_nothing_to_do_the_footer_says_so(world):
    session = Wrapped(world.session, refreshed_series=lambda: 0,
                      totals=lambda: dict(world.session.totals(), add=0, link=0))
    read(world, session=session)
    assert world.vm.primaryLabel == ""
    assert world.vm.footerNote == "Nothing to import."
    world.vm.edit(NEW)
    assert world.vm.footerNote == ""  # the editor says its own


def test_an_answer_of_another_request_is_dropped(world):
    world.vm.open()
    rid = fetched_rid(world)
    world.vm.readAgain()  # nothing edited: a new read at once
    assert ("cancel", rid) in world.service.calls
    assert world.controller.tracker_requests.follows(rid) is False
    world.service.sessions[rid] = world.session
    post(world, rid, TS.STEP_PLAN)
    assert world.vm.step == "reading"


def test_an_empty_plan(world):
    world.vm.open()
    rid = fetched_rid(world)
    read(world, session=SimpleNamespace(size=0))
    assert (world.vm.step, world.vm.text) == ("empty", IT.EMPTY_TEXT)
    assert (world.vm.againShown, world.vm.backShown) == (True, False)
    assert ("cancel", rid) in world.service.calls
    assert world.controller.tracker_requests.follows(rid) is False


@pytest.mark.parametrize("code", ["busy", "not_connected", "sign_in", "another_account",
                                  "settings", "try_later", "unreachable", "request_failed",
                                  "connection_changed", "internal"])
def test_each_failed_read(world, code):
    world.vm.open()
    rid = fetched_rid(world)
    data = {"provider": "mal", "error": "Timeout"}
    post(world, rid, TS.STEP_FAILED, code=code, **data)
    assert world.vm.step == "failed"
    assert world.vm.text == IT.fetch_failed_text(code, data)
    assert (world.vm.againShown, world.vm.backShown) == (True, False)
    assert world.controller.tracker_requests.follows(rid) is False
    world.vm.readAgain()
    assert world.vm.step == "reading"
    assert fetched_rid(world) != rid


# 6
def test_another_list_without_edits_is_read_at_once(world):
    rid = read(world)
    world.vm.setAccount("mal")
    assert ("cancel", rid) in world.service.calls
    assert world.service.last("import_fetch")[1] == ["mal"]
    assert world.vm.step == "reading"
    assert world.vm.rows.count == 0


def test_another_list_after_edits_asks_first(world):
    read(world)
    world.vm.toggle(NEW)
    world.vm.setAccount("mal")
    assert (world.vm.step, world.vm.text) == ("discard", IT.DISCARD_TEXT)
    assert (world.vm.againShown, world.vm.backShown) == (True, True)
    world.vm.backToList()
    assert (world.vm.step, world.vm.account) == ("review", "both")
    assert world.vm.rows.count == ROWS
    world.vm.setAccount("anilist")
    world.vm.discardAndRead()
    assert world.service.last("import_fetch")[1] == ["anilist"]
    assert world.vm.step == "reading"


def test_read_again_after_edits_asks_first(world):
    read(world)
    world.vm.toggle(NEW)
    world.vm.readAgain()
    assert world.vm.step == "discard"
    world.vm.discardAndRead()
    assert world.service.last("import_fetch")[1] == ["anilist", "mal"]


# 7
def test_a_tick_redraws_its_row(world):
    read(world)
    assert world.vm.rows.byKey(NEW)["ticked"] is True
    world.vm.toggle(NEW)
    assert world.vm.rows.byKey(NEW)["ticked"] is False
    assert world.vm.message == ""
    world.vm.toggle(LINKED)  # no box: nothing
    assert world.vm.rows.byKey(LINKED)["ticked"] is False


def test_bulk_ticks_of_the_shown_rows_and_unselect_all(world):
    read(world)
    world.vm.setFilter("blue", "all", "any")
    assert world.vm.rows.shown_keys() == [NEW]
    assert world.vm.hiddenLine == IT.hidden_text(world.vm.rows.hidden())
    world.vm.unselectShown()
    assert world.vm.message == IT.bulk_text(1, 0, False)
    world.vm.selectShown()
    assert world.vm.message == IT.bulk_text(1, 0, True)
    world.vm.clearFilter()
    assert world.vm.hiddenLine == ""
    ticked = sum(1 for view in views(world.session) if view.select)
    world.vm.unselectAll()
    assert world.vm.message == IT.bulk_text(ticked, 0, False)
    assert not any(view.select for view in views(world.session))
    assert world.vm.primaryLabel in ("", "Refresh tracker details")


def test_a_refusal_about_another_row_makes_it_current(world):
    refused = ti.EditResult(False, "title_twice", PLANNED)
    session = Wrapped(world.session, set_selected=lambda key, on: refused)
    read(world, session=session)
    world.vm.toggle(NEW)
    assert world.vm.message == f"{IT.edit_refusal_text('title_twice', 'anilist')} " \
                               f"{IT.MOVED_TEXT}"
    assert world.current == [PLANNED]


def test_a_refused_bulk_tick_says_nothing_was_selected(world):
    refused = ti.EditResult(False, "series_twice", SUGGESTED)
    session = Wrapped(world.session, select_many=lambda keys, on: refused)
    read(world, session=session)
    world.vm.selectShown()
    assert world.vm.message == (f"{IT.BULK_UNDONE_TEXT} "
                                f"{IT.edit_refusal_text('series_twice', 'anilist')}")
    assert world.current == [SUGGESTED]


def test_the_sort_and_its_words(world):
    read(world)
    assert world.vm.sortChoices == [words for words, _c, _d in IT.SORT_CHOICES]
    assert [c["value"] for c in world.vm.showChoices][0] == "all"
    assert [c["text"] for c in world.vm.statusChoices][0] == IT.STATUS_WORDS["any"]
    world.vm.setSort(2)
    assert world.vm.sort == 2
    names = [world.vm.rows.byKey(k)["name"] for k in world.vm.rows.shown_keys()]
    assert names == sorted(names, key=str.casefold, reverse=True)


# 10
def test_a_row_still_needing_a_choice_opens_in_the_editor(world):
    issue = ti.Issue("unresolved", CHOICE)
    read(world, session=Wrapped(world.session, check=lambda: issue))
    world.vm.primary()
    assert world.vm.step == "edit"
    assert world.vm.editor.key == CHOICE
    assert world.vm.editor.message == IT.edit_refusal_text("unresolved", "anilist")
    assert world.current == [CHOICE]
    assert not [c for c in world.service.calls if c[0] == "import_apply"]


def test_with_auto_download_the_confirm_step_comes_first(world):
    autos = [(NEW, "Blue Lock", 7, "mangadex.org")]
    session = Wrapped(world.session, auto_rows=lambda: autos)
    rid = read(world, session=session)
    world.vm.primary()
    assert world.vm.step == "confirm"
    totals = dict(world.session.totals(), refresh_series=world.session.refreshed_series())
    assert world.vm.confirm == {
        "totals": IT.totals_text(totals),
        "changes": IT.changes_text(world.session.changes(), creates=bool(totals["add"])),
        "autoHeading": IT.auto_heading(1),
        "autoLines": [IT.auto_line("Blue Lock", 7, "mangadex.org")],
        "risk": IT.AUTO_RISK_TEXT,
        "refresh": "",
        "sent": IT.CONFIRM_NOTHING_SENT,
    }
    world.vm.importNow()
    assert ("import_apply", rid) in world.service.calls
    assert (world.vm.step, world.vm.text, world.vm.holdsClose) == (
        "importing", IT.IMPORTING_TEXT, True)


def test_back_from_the_confirm_step(world):
    autos = [(NEW, "Blue Lock", 7, "mangadex.org")]
    rid = read(world, session=Wrapped(world.session, auto_rows=lambda: autos))
    world.vm.primary()
    assert world.vm.step == "confirm"
    world.vm.backToList()
    assert (world.vm.step, world.vm.confirm) == ("review", {})
    assert ("import_apply", rid) not in world.service.calls


def test_without_auto_download_the_primary_imports_at_once(world):
    rid = read(world)
    totals = world.session.totals()
    assert world.vm.primaryLabel == f"Import {totals['add'] + totals['link']} series"
    world.vm.primary()
    assert ("import_apply", rid) in world.service.calls
    assert world.vm.step == "importing"


# 11
def test_an_import_that_does_not_start(world):
    read(world)
    world.service.apply_answer = False
    world.vm.primary()
    assert (world.vm.step, world.vm.message) == ("review", IT.NOT_STARTED_TEXT)


# 12
def test_a_refusal_an_edit_can_cure_goes_back_to_its_row(world):
    rid = read(world)
    world.vm.primary()
    post(world, rid, TS.STEP_REFUSED, code="title_twice", key=PLANNED)
    assert world.vm.step == "refused"
    assert world.vm.text == IT.refused_import_text("title_twice", "anilist")
    assert (world.vm.againShown, world.vm.backShown, world.vm.holdsClose) == (False, True,
                                                                              False)
    world.vm.backToList()
    assert world.vm.step == "review"
    assert world.current == [PLANNED]


def test_a_refusal_only_a_new_read_can_follow(world):
    rid = read(world)
    world.vm.primary()
    post(world, rid, TS.STEP_REFUSED, code="expired", key=None)
    assert world.vm.text == IT.refused_import_text("expired", None)
    assert (world.vm.againShown, world.vm.backShown) == (True, False)
    world.vm.backToList()  # not offered: nothing
    assert world.vm.step == "refused"
    world.vm.readAgain()
    assert world.vm.step == "reading"


# 13
@pytest.mark.parametrize(("code", "again"), [("rollback_state", False),
                                             ("rollback_config", False),
                                             ("internal", True)])
def test_a_failed_import(world, code, again):
    rid = read(world)
    world.vm.primary()
    data = {"error": "OSError"}
    post(world, rid, TS.STEP_FAILED, code=code, **data)
    assert world.vm.step == "failed"
    assert world.vm.text == IT.failed_import_text(code, data)
    assert world.vm.againShown is again
    assert world.vm.rows.count == 0


# 14
def test_the_result_and_its_toast(world):
    rid = read(world)
    series = world.session.refreshed_series()
    world.vm.primary()
    data = {"added": ["Blue Lock"], "linked": ["Match Me"], "refreshed": 1,
            "auto_download": [{"title": "Blue Lock", "after": 7}], "ahead": 2}
    post(world, rid, TS.STEP_DONE, **data)
    progress = world.lib.state.library.get_progress("Blue Lock")
    assert world.vm.step == "result"
    assert world.vm.result == {
        "summary": IT.result_summary(data, series),
        "added": [IT.added_line("Blue Lock", None, progress)],
        "auto": [IT.auto_result_line("Blue Lock", 7)],
        "autoNote": IT.AUTO_RESULT_NOTE,
        "ahead": IT.ahead_text(2),
        "noSource": IT.NO_SOURCE_NOTE,
        "sent": IT.RESULT_NOTHING_SENT,
    }
    assert world.toasts == [("Imported 2 series", "success")]
    assert world.controller.tracker_requests.follows(rid) is False


def test_long_result_lists_are_capped_and_a_refresh_only_toast(world):
    rid = read(world)
    world.vm.primary()
    titles = [f"Series {n}" for n in range(IT.RESULT_LINES + 5)]
    post(world, rid, TS.STEP_DONE, added=titles, linked=[], auto_download=[], ahead=0)
    added = world.vm.result["added"]
    assert len(added) == IT.RESULT_LINES + 1 and added[-1] == IT.more_line(5)
    assert (world.vm.result["autoNote"], world.vm.result["ahead"]) == ("", "")
    world.dialogs.close_top()
    rid = read(world)
    world.vm.primary()
    post(world, rid, TS.STEP_DONE, added=[], linked=[], auto_download=[], ahead=0)
    assert world.toasts[-1] == ("Tracker details refreshed", "success")


# 15
def test_closing_waits_while_the_import_runs(world):
    read(world)
    world.vm.primary()
    world.vm.closeAsked()
    assert world.dialogs.stack and world.vm.step == "importing"


def test_closing_elsewhere_closes(world):
    read(world)
    world.vm.closeAsked()
    assert world.dialogs.stack == []
    assert world.vm.step == ""


# 16
def test_after_a_close_the_request_ends_and_the_counts_are_asked_again(world):
    rid = read(world)
    world.vm.editor.show(NEW)
    world.vm.find_source(NEW)
    assert world.finder.is_open and world.finder.owner == "import"
    world.vm.closeAsked()
    assert world.finder.is_open is False
    assert world.dialogs.stack == []
    assert ("cancel", rid) in world.service.calls
    assert world.controller.tracker_requests.follows(rid) is False
    assert world.trackers.asked == 1
    assert world.vm.rows.count == 0


# 18
def test_no_row_key_or_id_in_a_sentence(world):
    read(world)
    world.vm.edit(MERGED)
    sentences = [value for name in ("message", "text", "totalsLine", "showing", "note",
                                    "primaryLabel", "hiddenLine")
                 for value in [world.vm.property(name)]]
    rows = [world.vm.rows.get(i) for i in range(world.vm.rows.count)]
    sentences += [row[name] for row in rows for name in row if name != "rowKey"
                  and isinstance(row[name], str)]
    editor = world.vm.editor
    sentences += [editor.heading, editor.resultText, editor.linkNote, editor.sourceText,
                  editor.autoReason, *editor.facts,
                  *[c["text"] for c in editor.linkChoices + editor.followChoices]]
    for text in sentences:
        assert "anilist:" not in text and "mal:" not in text
        assert "818181" not in text and "a" * 32 not in text


def test_close_leaves_the_bus_and_a_deleted_view_model_ignores_events(qapp, tmp_path):
    made = make_world(tmp_path)
    made.vm.open()
    rid = fetched_rid(made)
    made.vm.close()
    assert ("cancel", rid) in made.service.calls
    assert made.events.handlers.get(TS.EVENT_ACCOUNTS_CHANGED) == []
    made.vm.open()
    assert made.dialogs.opened == ["import"]
    made.finder.close()

    (tmp_path / "other").mkdir()
    other = make_world(tmp_path / "other")
    other.finder.close()
    del other.vm
    gc.collect()
    other.events.publish(TS.EVENT_ACCOUNTS_CHANGED, {})
    other.events.deliver()  # nothing left to call: no error
