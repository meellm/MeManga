"""Sync now in the tracker dialog (``App.trackers.sync``, S35: TR04, ST29,
D1-D10): who may start it, the review (sections, held updates with their
own ticks, notes, the summary), Apply, Stop, the results, out-of-date and
failed reads, Read again, and a sync closed during its apply told by one
notification and one toast. Ports ``components/test_tracker_sync_dialog.py``
and the page cases of ``test_tracker_sync_requests.py``. The tracker
service is a fake; titles are invented."""

from __future__ import annotations

import copy

import pytest

from memanga.gui import tracker_service as TS
from memanga.gui import tracker_texts as TT
from memanga.gui.quick.viewmodels.tracker_sync import held_key

from .test_trackers_vm import NOW, close, connected, make

PULL = [{"title": "Alpha", "local": 3, "send": 5, "provider": "anilist"}]
PUSH = [{"title": "Beta", "provider": "anilist", "remote": 2, "send": 4, "needs_pull": False,
         "seconds": 2},
        {"title": "Alpha", "provider": "mal", "remote": 1, "send": 5, "needs_pull": True,
         "seconds": 2}]
HELD = [{"key": ["last_chapter", "Gamma", "anilist"], "kind": "last_chapter", "title": "Gamma",
         "provider": "anilist", "send": 12, "remote": 11, "needs_pull": False,
         "needs_push": False, "seconds": 2},
        {"key": ["resume", "Alpha", "mal"], "kind": "resume", "title": "Alpha",
         "provider": "mal", "send": 5, "needs_pull": True, "needs_push": True, "seconds": 2}]
NOTES = [{"code": "backoff", "provider": "mal"}]
READ = {"read": True, "fetched_at": NOW, "pull": PULL, "push": PUSH, "held": HELD,
        "notes": NOTES}
BACKOFF = NOW + 600


class Notes:
    def __init__(self):
        self.added = []

    def add(self, ntype, message, details=None):
        self.added.append((ntype, message))


@pytest.fixture
def both(qapp):
    found = make(qapp, blocks={"anilist": connected(),
                               "mal": dict(connected(), backoff_until=BACKOFF)})
    found.controller.notifier = Notes()
    found.sync = found.vm.sync
    yield found
    close(found)


def _read(made, data=None):
    made.vm.syncNow()
    rid = made.service.last("sync_preview")[-1]
    made.service.post(rid, TS.STEP_PREVIEW, kind="sync", **copy.deepcopy(data or READ))
    made.deliver(rid)
    return rid


def _apply(made, ticked=(0,)):
    rid = _read(made)
    for index in ticked:
        made.sync.setHeld(made.sync.held[index]["key"], True)
    made.sync.apply()
    return rid


# 1
def test_sync_now_needs_a_connected_tracker(qapp):
    made = make(qapp)
    made.vm.syncNow()
    assert made.service.calls == []
    assert made.dialogs.opened == []
    close(made)


def test_sync_now_while_another_action_runs_is_a_toast(both):
    both.service.account_active = True
    both.vm.syncNow()
    assert both.dialogs.opened == []
    assert both.toasts == [(TT.SYNC_BUSY, "info")]


def test_sync_now_reads_every_connected_tracker(both):
    both.vm.syncNow()
    assert [c[0] for c in both.service.calls] == ["sync_preview"]
    assert both.dialogs.opened == ["tracker"]
    assert (both.vm.step, both.vm.title, both.vm.wide) == ("sync_reading", TT.SYNC_TITLE,
                                                          True)
    assert both.vm.provider == ""
    assert both.sync.status == TT.sync_reading_text(["anilist", "mal"])
    assert both.sync.status == "Reading AniList and MyAnimeList…"
    both.vm.syncNow()  # one dialog at a time
    assert [c[0] for c in both.service.calls] == ["sync_preview"]


def test_the_reading_sentence_for_one_tracker(qapp):
    made = make(qapp, blocks={"mal": connected()})
    made.vm.syncNow()
    assert made.vm.sync.status == "Reading MyAnimeList…"
    close(made)


# 2
def test_a_read_shows_the_review(both):
    _read(both)
    sync = both.sync
    assert both.vm.step == "sync_review"
    assert sync.readAt == TT.read_at_text(NOW)
    assert (sync.raiseShown, sync.raiseLabel, sync.raiseOn) == (True, TT.raise_heading(1), True)
    assert sync.raiseLines == [TT.pull_line(PULL[0])]
    assert (sync.sendShown, sync.sendLabel, sync.sendOn) == (True, TT.send_heading(2), True)
    assert sync.sendLines == [TT.push_line(row, applied=True) for row in PUSH]
    assert sync.heldHeading == TT.HELD_HEADING
    assert sync.held == [{"key": held_key(row), "statement": TT.held_statement(row),
                          "boxText": TT.held_box_text(row), "boxName": TT.held_box_name(row),
                          "ticked": False, "need": ""} for row in HELD]
    assert sync.notesHeading == TT.NOTES_HEADING
    assert sync.noteLines == [TT.note_line(NOTES[0], backoff_until=BACKOFF)]
    assert sync.summary == TT.sync_summary(1, 2, 0, 2, has_raise=True, has_send=True)
    assert sync.canApply is True


# 3
def test_an_empty_read_and_a_read_of_nothing(both):
    rid = _read(both, {"read": True, "fetched_at": NOW, "notes": NOTES})
    assert both.vm.step == "sync_empty"
    assert both.sync.status == TT.EMPTY_READ
    assert both.sync.noteLines == [TT.note_line(NOTES[0], backoff_until=BACKOFF)]
    assert both.controller.tracker_requests.follows(rid) is False
    both.dialogs.close_top()
    _read(both, {"read": False, "notes": []})
    assert (both.vm.step, both.sync.status) == ("sync_empty", TT.NOTHING_READ)
    assert both.sync.noteLines == []


# 4
def test_without_the_raise_its_dependants_wait(both):
    _read(both)
    sync = both.sync
    sync.setHeld(sync.held[1]["key"], True)
    assert sync.held[1]["ticked"] is True
    sync.setRaise(False)
    assert sync.sendLines[1].endswith("(not applied: needs the raise above)")
    assert sync.sendLines[0] == TT.push_line(PUSH[0], applied=True)
    assert (sync.held[1]["need"], sync.held[1]["ticked"]) == (TT.NEEDS_RAISE, False)
    sync.setHeld(sync.held[1]["key"], True)  # cannot be ticked now
    assert sync.held[1]["ticked"] is False
    sync.setRaise(True)
    assert (sync.held[1]["need"], sync.held[1]["ticked"]) == ("", False)  # not kept
    sync.setSend(False)
    assert sync.held[1]["need"] == TT.NEEDS_SEND
    assert sync.held[0]["need"] == ""


# 5
def test_nothing_selected(both):
    _read(both)
    both.sync.setRaise(False)
    both.sync.setSend(False)
    assert both.sync.canApply is False
    assert both.sync.summary == TT.NOTHING_SELECTED
    both.sync.apply()
    assert not [c for c in both.service.calls if c[0] == "sync_apply"]
    assert both.vm.step == "sync_review"


# 6
def test_apply_passes_the_flags_and_exactly_the_ticked_keys(both):
    rid = _apply(both, ticked=(0,))
    assert both.service.last("sync_apply") == ("sync_apply", rid, True, True,
                                               [HELD[0]["key"]])
    assert both.vm.step == "sync_applying"
    assert (both.sync.status, both.sync.stopShown) == (TT.APPLYING_TEXT, True)


def test_apply_with_the_send_off(both):
    rid = _read(both)
    both.sync.setSend(False)
    both.sync.apply()
    assert both.service.last("sync_apply") == ("sync_apply", rid, True, False, [])


def test_a_refused_apply_changes_nothing(both):
    both.service.apply_answer = False
    _apply(both)
    assert both.vm.step == "sync_review"
    assert both.sync.stopShown is False


# 7
def test_the_duration_shows_only_over_a_minute(both):
    _apply(both)
    assert both.sync.duration == ""  # 2 + 2 + 2 seconds
    both.dialogs.close_top()
    slow = copy.deepcopy(READ)
    for row in slow["push"] + slow["held"]:
        row["seconds"] = 40
    _read(both, slow)
    both.sync.setHeld(both.sync.held[0]["key"], True)
    both.sync.apply()
    assert both.sync.duration == TT.duration_text(120)


# 8
def test_stop(both):
    rid = _apply(both)
    both.sync.stop()
    assert ("sync_stop", rid) in both.service.calls
    assert (both.sync.status, both.sync.duration, both.sync.stopShown) == \
        (TT.STOPPING_TEXT, "", False)


# 9
def test_the_results(both):
    rid = _apply(both, ticked=(0,))
    pairs = [{"provider": "anilist", "title": "Beta", "outcome": "sent", "progress": 4},
             {"provider": "mal", "title": "Alpha", "outcome": "queued", "progress": 5}]
    raised = [{"title": "Alpha", "send": 5}]
    both.service.post(rid, TS.STEP_DONE, kind="sync", pairs=pairs, raised=raised,
                      stopped=True, summary={})
    both.deliver(rid)
    sync = both.sync
    assert both.vm.step == "sync_done"
    assert sync.resultText == TT.STOPPED_TEXT
    counts = TS.sync_counts(pairs)
    assert sync.outcome == (TT.sync_result_summary(1, counts["sent"], counts["not_sent"],
                                                   counts["queued"])
                            + " " + TT.not_ticked_line(1))
    assert sync.resultLines == [TT.raised_line(raised[0])] \
        + [TT.result_line(pair, {}, NOW) for pair in pairs]
    assert both.controller.tracker_requests.follows(rid) is False


def test_results_not_stopped_with_every_held_ticked(both):
    rid = _apply(both, ticked=(0, 1))
    both.service.post(rid, TS.STEP_DONE, kind="sync", pairs=[], raised=[])
    both.deliver(rid)
    assert both.sync.resultText == ""
    assert both.sync.outcome == TT.sync_result_summary(0, 0, 0, 0)


# 10
@pytest.mark.parametrize("code", ["expired", "connection", "library", "progress"])
def test_an_out_of_date_read(both, code):
    rid = _apply(both)
    both.service.post(rid, TS.STEP_OUTDATED, kind="sync", code=code)
    both.deliver(rid)
    assert (both.vm.step, both.sync.status) == ("sync_outdated", TT.outdated_text(code))


def test_a_failed_read_and_a_failed_apply(both):
    _read(both, {"read": True})
    both.dialogs.close_top()
    both.vm.syncNow()
    rid = both.service.last("sync_preview")[-1]
    both.service.post(rid, TS.STEP_FAILED, kind="sync", code="error", phase="read",
                      error="OSError")
    both.deliver(rid)
    assert both.vm.step == "sync_failed"
    assert both.sync.status == TT.sync_failure_text("error", {"phase": "read",
                                                              "error": "OSError"})
    both.sync.readAgain()
    rid = both.service.last("sync_preview")[-1]
    both.service.post(rid, TS.STEP_PREVIEW, kind="sync", **copy.deepcopy(READ))
    both.deliver(rid)
    both.sync.apply()
    both.service.post(rid, TS.STEP_FAILED, kind="sync", code="error", phase="apply",
                      error="OSError")
    both.deliver(rid)
    assert both.sync.status == TT.sync_failure_text("error", {"phase": "apply",
                                                              "error": "OSError"})


# 11
def test_read_again_cancels_and_clears_every_tick(both):
    old = _read(both)
    both.sync.setHeld(both.sync.held[0]["key"], True)
    both.sync.setRaise(False)
    both.sync.readAgain()
    assert ("cancel", old) in both.service.calls
    new = both.service.last("sync_preview")[-1]
    assert new != old and both.vm.step == "sync_reading"
    assert both.controller.tracker_requests.follows(old) is False
    both.service.post(new, TS.STEP_PREVIEW, kind="sync", **copy.deepcopy(READ))
    both.deliver(new)
    assert both.sync.raiseOn is True
    assert [row["ticked"] for row in both.sync.held] == [False, False]


# 12
def test_closing_before_an_apply_stores_nothing(both):
    rid = _read(both)
    both.dialogs.close_top()
    assert ("cancel", rid) in both.service.calls
    both.events.publish(TS.EVENT_FINISHED, {"reason": TS.KIND_SYNC, "request": rid})
    both.deliver()
    assert both.controller.notifier.added == []
    assert both.vm.step == ""


def test_closing_during_an_apply_tells_its_outcome_once(both):
    rid = _apply(both)
    both.service.cancel_answer = False
    both.dialogs.close_top()
    payload = {"reason": TS.KIND_SYNC, "request": rid, "raised": 1,
               "pairs": [{"provider": "anilist", "title": "Beta", "outcome": "sent"}]}
    both.events.publish(TS.EVENT_FINISHED, {**payload, "request": rid + 40})
    both.events.publish(TS.EVENT_FINISHED, payload)
    both.events.publish(TS.EVENT_FINISHED, payload)
    both.deliver()
    ntype, text, toast = TS.sync_closed_notice(payload)
    assert both.controller.notifier.added == [(ntype, text)]
    assert both.toasts.count((toast, "info")) == 1


def test_a_failed_apply_after_closing_is_told_as_unfinished(both):
    rid = _apply(both)
    both.service.cancel_answer = False
    both.dialogs.close_top()
    payload = {"reason": TS.KIND_SYNC, "request": rid, "error": "OSError"}
    both.events.publish(TS.EVENT_FINISHED, payload)
    both.deliver()
    assert both.controller.notifier.added == [("error", TT.sync_closed_failed_text("OSError"))]
    assert both.toasts[-1] == (TT.SYNC_CLOSED_FAILED_TOAST, "info")


# 13
def test_after_any_close_the_status_is_asked_again(both):
    _read(both)
    assert not [c for c in both.service.calls if c[0] == "status"]
    both.dialogs.close_top()
    assert len([c for c in both.service.calls if c[0] == "status"]) == 1


# 14
def test_nothing_follows_the_router_after_close(both):
    rid = _read(both)
    both.vm.close()
    assert both.controller.tracker_requests.follows(rid) is False
    both.sync.readAgain()
    both.sync.apply()
    assert [c[0] for c in both.service.calls].count("sync_preview") == 1
    assert not [c for c in both.service.calls if c[0] == "sync_apply"]
