"""The Downloads page's view-model: rows from the worker's events, the
attempt rule, the counts, "Up next" and the hold lines, and the page's
actions. Ported from the widget tests of the same names
(`tests/unit/gui/pages/test_downloads_page.py`,
`tests/unit/gui/pages/test_pages.py::TestDownloadsPage`)."""

from __future__ import annotations

import gc
import logging
import threading
import weakref
from datetime import datetime, timedelta

import pytest

from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.viewmodels import downloads as downloads_mod
from memanga.gui.quick.viewmodels.downloads import DownloadsViewModel


@pytest.fixture
def dialogs(qapp):
    return Dialogs()


@pytest.fixture
def vm(controller, dialogs, caplog):
    made = DownloadsViewModel(controller, dialogs=dialogs)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        yield made
    made.close()
    # Handlers and slots swallow errors: none may have happened.
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


def _publish(controller, name, **data):
    controller.events.publish(name, data)
    controller.events.poll()


def _row(vm, tid="M:1"):
    row = vm.rows.row_for(tid)
    return (row["status"], row["pagesText"], row["progress"]) if row else None


def _toasts(controller):
    return [text for text, _kind in controller.toasts.shown]


def _queue(controller, tid="M:1", title="M", chapter="1", source="a.test", **extra):
    """A queued chapter, as the worker holds it (pending) and announces it:
    an unknown domain is its own scheduling key."""
    controller.worker.active_tasks[tid] = threading.Event()
    controller.worker.counts["waiting"] += 1
    _publish(controller, "download_queued", task_id=tid, title=title, chapter=chapter,
             source=source, **{"domain": source, **extra})


def _start(controller, tid="M:1", title="M", chapter="1", **extra):
    counts = controller.worker.counts
    counts["waiting"] = max(0, counts["waiting"] - 1)
    counts["running"] += 1
    _publish(controller, "download_started", task_id=tid, title=title, chapter=chapter,
             **extra)


def _fail(controller, tid="M:1", title="M", chapter="1", error="HTTP 503", **extra):
    controller.worker.counts["running"] = max(0, controller.worker.counts["running"] - 1)
    controller.worker.active_tasks.pop(tid, None)
    _publish(controller, "download_error", task_id=tid, title=title, chapter=chapter,
             error=error, **extra)


# 17
def test_cancel_all_disabled_when_empty(vm, controller):
    vm._refresh()
    assert vm.property("hasLiveWork") is False
    _queue(controller, "sim-47", title="T")
    vm._refresh()
    assert vm.property("hasLiveWork") is True


def test_cancel_all_noop_when_empty(vm, controller, dialogs):
    vm.cancelAll()
    assert dialogs.property("depth") == 0
    assert controller.worker.actions == [] and controller.toasts.shown == []


# 18
def test_cancel_all_confirms_when_cancelling(vm, controller, dialogs):
    _queue(controller, "sim-47", title="T")
    vm.cancelAll()
    assert dialogs.property("kind") == "confirm"
    assert dialogs.property("confirmTitle") == "Cancel all downloads?"
    assert dialogs.property("confirmMessage") == (
        "1 chapter is downloading or waiting. Chapters already saved stay.")
    assert dialogs.property("confirmLabel") == "Cancel all"
    assert dialogs.property("cancelLabel") == "Keep downloading"
    assert dialogs.property("confirmDanger") is True
    dialogs.reject(dialogs.property("serial"))
    assert controller.worker.actions == [] and controller.toasts.shown == []

    controller.worker.cancelled = (["sim-47"], [])
    vm.cancelAll()
    dialogs.accept(dialogs.property("serial"))
    assert controller.worker.actions == ["cancel_all"]
    assert controller.toasts.shown == [("Cancelled all downloads", "warning")]


def test_a_download_all_listing_shows_cancel_all_at_once(vm, controller, qtbot):
    # Nothing is queued while it lists its chapters: its announcement is
    # what offers "Cancel all", and what takes it away after.
    assert vm.property("hasLiveWork") is False
    controller.worker.counts["listing"] = 1
    _publish(controller, "downloads_listing", listing=1)
    qtbot.waitUntil(lambda: vm.property("hasLiveWork") is True, timeout=2000)
    controller.worker.counts["listing"] = 0
    _publish(controller, "downloads_listing", listing=0)
    qtbot.waitUntil(lambda: vm.property("hasLiveWork") is False, timeout=2000)


def test_cancel_all_reaches_a_download_all_still_listing(vm, controller, dialogs):
    # Nothing queued yet: the series are still being checked.
    controller.worker.counts["listing"] = 1
    vm._refresh()
    assert vm.property("hasLiveWork") is True
    vm.cancelAll()
    assert dialogs.property("confirmMessage") == (
        "0 chapters are downloading or waiting. 1 download request still listing "
        "chapters queues nothing. Chapters already saved stay.")
    controller.worker.cancelled = ([], [])
    dialogs.accept(dialogs.property("serial"))
    assert controller.worker.actions == ["cancel_all"]
    assert controller.toasts.shown == [("Cancelled all downloads", "warning")]


# 19
def test_cancel_all_drops_queued_flags(vm, controller, dialogs):
    _queue(controller, "sim-47", title="T")
    controller.worker.cancelled = (["sim-47"], [])
    vm.cancelAll()
    dialogs.accept(dialogs.property("serial"))
    assert vm.property("upNext") == ""


# 20
def test_stopped_source_turns_the_button_into_resume(vm, controller):
    worker = controller.worker
    worker.held = {"a.test": {"host": "img.a.test", "seconds": 120, "stopped": True,
                              "waiting": 4}}
    _publish(controller, "source_hold", source="a.test", host="img.a.test", seconds=120,
             waiting=4, stopped=True)
    # The hold itself is announced once, by the controller (as the widget
    # window did), when the event arrives.
    notice = ("img.a.test keeps limiting requests. 4 chapters are waiting. Press Resume "
              "all on the Downloads page, or Download all again, to try again.")
    assert controller.toasts.shown == [(notice, "warning")]
    vm._refresh()
    assert vm.property("pauseLabel") == "Resume all"
    assert not worker.is_paused()
    worker.resume_all = lambda: worker.actions.append("resume_all") or worker.held.clear()
    vm.togglePause()
    assert worker.actions == ["resume_all"]
    assert vm.property("pauseLabel") == "Pause all"
    # Resuming adds only its own toast; the notice is not repeated.
    assert controller.toasts.shown == [(notice, "warning"), ("Downloads resumed", "info")]


# 21
def test_queued_again_shows_waiting_without_old_pages(vm, controller):
    _queue(controller)
    _start(controller)
    assert _row(vm) == ("running", "Starting…", pytest.approx(0.0))
    _publish(controller, "download_progress", task_id="M:1", current=1, total=1)
    assert _row(vm) == ("running", "1 / 1 pages", pytest.approx(1.0))
    # Deferred: back in the queue, so off the card and into "Up next".
    _queue(controller)
    assert _row(vm) is None
    vm._refresh()
    assert vm.property("upNext") == "Up next: M 1"


# 22
def test_failed_row_queued_again_has_no_error(vm, controller):
    _start(controller)
    _fail(controller)
    assert _row(vm)[0] == "failed"
    _queue(controller)
    assert _row(vm) is None
    _start(controller)
    assert _row(vm) == ("running", "Starting…", pytest.approx(0.0))
    assert vm.rows.row_for("M:1")["subText"] == "a.test · PDF"


def test_a_row_names_the_source_domain_not_the_scheduler_key(vm, controller):
    # A known scraper's domains share one scheduling key ("module:Class");
    # the row shows the domain the chapter comes from.
    _queue(controller, source="mangapark_cc:MangaParkCCScraper", domain="mangapark.cc")
    _start(controller)
    assert vm.rows.row_for("M:1")["subText"] == "mangapark.cc · PDF"



# 23
def test_failed_redownload_row_says_the_copy_is_kept(vm, controller):
    controller.state.add_downloaded_chapter("M", "1")
    _start(controller)
    _fail(controller, error="HTTP 404")
    assert vm.rows.row_for("M:1")["subText"] == "Error: HTTP 404 · existing copy kept"


# 24
def test_failed_rows_dismiss_and_clear_keep_their_records(vm, controller):
    state = controller.state
    for n in ("1", "2"):
        state.add_failed_chapter("M", n, "a.test", "HTTP 404")
        _start(controller, f"M:{n}", chapter=n)
        _fail(controller, f"M:{n}", chapter=n, error="HTTP 404")
    vm._refresh()
    # Failed rows are not work in progress.
    assert vm.property("statusLine") == "No active downloads · 2 failed"
    assert vm.property("failedOnly") is True and vm.property("hasLiveWork") is False
    # "x" on a failed row dismisses it; nothing is sent to the worker.
    vm.cancel("M:1")
    assert _row(vm, "M:1") is None and controller.worker.actions == []
    vm.clearFailed()
    assert vm.rows.count == 0
    assert _toasts(controller) == ["Cleared 1 failed row. Its record is kept."]
    assert set(state.get_failed_chapters("M")) == {"1", "2"}


def test_cancel_all_marks_every_running_row_at_once(vm, controller, dialogs):
    # As the row's own cancel: the running chapters stop at their next
    # page, seconds later, and their rows say so meanwhile.
    _start(controller, "M:1", chapter="1")
    _publish(controller, "download_progress", task_id="M:1", current=3, total=20)
    _start(controller, "M:2", chapter="2")
    _queue(controller, "M:3", chapter="3")
    controller.worker.cancelled = (["M:3"], ["M:1", "M:2"])
    vm.cancelAll()
    dialogs.accept(dialogs.property("serial"))
    assert controller.worker.actions == ["cancel_all"]
    for tid in ("M:1", "M:2"):
        row = vm.rows.row_for(tid)
        assert (row["status"], row["pagesText"]) == ("cancelling", "Cancelling…")
    _publish(controller, "download_progress", task_id="M:2", current=1, total=20)
    assert vm.rows.row_for("M:2")["pagesText"] == "Cancelling…"
    _publish(controller, "download_cancelled", task_id="M:1")
    assert _row(vm, "M:1") is None


def test_a_cancelled_running_row_says_so_at_once(vm, controller):
    # The chapter stops at its next page, seconds later: the row does not
    # look unchanged meanwhile, and late progress does not undo that.
    _start(controller)
    _publish(controller, "download_progress", task_id="M:1", current=3, total=20)
    vm.cancel("M:1")
    assert controller.worker.actions == [("cancel_download", "M:1")]
    row = vm.rows.row_for("M:1")
    assert (row["status"], row["pagesText"]) == ("cancelling", "Cancelling…")
    _publish(controller, "download_progress", task_id="M:1", current=4, total=20)
    assert vm.rows.row_for("M:1")["pagesText"] == "Cancelling…"
    _publish(controller, "download_cancelled", task_id="M:1")
    assert _row(vm, "M:1") is None


# 25
def test_live_work_keeps_cancel_all(vm, controller, dialogs):
    _start(controller)
    _fail(controller, error="x")
    _queue(controller, "M:2", chapter="2")
    vm._refresh()
    assert vm.property("statusLine") == "1 queued · 1 failed"
    assert vm.property("failedOnly") is False and vm.property("hasLiveWork") is True
    controller.worker.cancelled = (["M:2"], [])
    vm.cancelAll()
    dialogs.accept(dialogs.property("serial"))
    assert controller.worker.actions == ["cancel_all"]
    assert _row(vm)[0] == "failed"   # the failed row is not cleared


# 26
def test_held_and_stopped_rows_follow_the_worker(vm, controller):
    _queue(controller, "M:1", source="a.test")
    _queue(controller, "B:1", title="B", source="b.test")
    controller.worker.held = {"a.test": {"host": "img.a.test", "stopped": False,
                                         "seconds": 120, "waiting": 1}}
    vm._refresh()
    assert vm.property("holdLines") == [{
        "key": "a.test", "stopped": False,
        "text": "img.a.test asked to wait · 1 chapter continues by itself"}]
    assert vm.property("pauseLabel") == "Pause all"
    controller.worker.held["a.test"]["stopped"] = True
    vm._refresh()
    assert vm.property("holdLines") == [{
        "key": "a.test", "stopped": True,
        "text": "Stopped · img.a.test kept asking to wait · 1 waiting"}]
    assert vm.property("pauseLabel") == "Resume all"
    controller.worker.held.clear()
    vm._refresh()
    assert vm.property("holdLines") == [] and vm.property("pauseLabel") == "Pause all"


@pytest.mark.parametrize("waiting, tail", [(1, "1 chapter continues by itself"),
                                           (2, "2 chapters continue by themselves")])
def test_a_hold_line_counts_its_chapters(waiting, tail):
    held = {"a.test": {"host": "img.a.test", "stopped": False, "waiting": waiting}}
    assert downloads_mod.hold_lines(held)[0]["text"] == f"img.a.test asked to wait · {tail}"


def test_clearing_two_failed_rows_says_so(vm, controller):
    for n in ("1", "2"):
        controller.state.add_failed_chapter("M", n, "a.test", "HTTP 404")
        _start(controller, f"M:{n}", chapter=n)
        _fail(controller, f"M:{n}", chapter=n, error="HTTP 404")
    vm._refresh()
    vm.clearFailed()
    assert vm.rows.count == 0
    assert _toasts(controller) == ["Cleared 2 failed rows. Their records are kept."]


def test_cancel_all_counts_in_the_plural(vm, controller, dialogs):
    _queue(controller, "M:1")
    _queue(controller, "M:2", chapter="2")
    controller.worker.counts["listing"] = 2
    vm.cancelAll()
    assert dialogs.property("confirmMessage") == (
        "2 chapters are downloading or waiting. 2 download requests still listing "
        "chapters queue nothing. Chapters already saved stay.")


# 27
@pytest.mark.parametrize("events", [50, 500])
def test_many_events_cost_one_refresh(vm, controller, monkeypatch, qtbot, events):
    state = controller.state
    reads, changes = [], []
    real_get = state.get

    def counting_get(key, *a, **k):
        if key == "download_history":
            reads.append(1)
        return real_get(key, *a, **k)

    monkeypatch.setattr(state, "get", counting_get)
    _start(controller)
    vm.rows.dataChanged.connect(lambda *args: changes.append(1))
    for n in range(1, events + 1):
        controller.events.publish("download_progress",
                                  {"task_id": "M:1", "current": n, "total": events})
    # A poll takes at most POLL_CAP events: a burst takes several polls,
    # and still one refresh.
    while controller.events.poll() == controller.events.POLL_CAP:
        pass
    assert len(changes) == events
    # No refresh ran inside the handlers; one is pending.
    assert reads == [] and vm._timer.isActive()
    assert vm._timer.interval() == 250 and vm._timer.isSingleShot()
    qtbot.waitUntil(lambda: not vm._timer.isActive(), timeout=2000)
    assert reads == [1]


# 28
def test_completion_timer_does_not_move_a_restarted_row(vm, controller):
    _start(controller)
    _publish(controller, "download_complete", task_id="M:1", title="M", chapter="1",
             path=None)
    assert _row(vm) == ("saved", "Saved", pytest.approx(1.0))
    (timer,) = vm._lingers
    assert (timer.parent(), timer.isSingleShot(), timer.interval(), timer.isActive()) \
        == (vm, True, 2000, True)
    # Asked for again and started within the 2 s.
    _queue(controller)
    _start(controller)
    timer.timeout.emit()
    assert _row(vm)[0] == "running"
    assert vm._lingers == set()


# 29
def test_a_saved_row_moves_after_its_delay(vm, controller):
    emptied = []
    vm.emptied.connect(lambda: emptied.append(1))
    _start(controller)
    _publish(controller, "download_complete", task_id="M:1", title="M", chapter="1",
             path=None)
    (timer,) = vm._lingers
    timer.timeout.emit()
    assert _row(vm) is None and emptied == [1]
    assert "M:1" not in vm._attempts


# 30
def test_cancel_of_an_earlier_attempt_keeps_the_new_row(vm, controller):
    _queue(controller)
    controller.worker.is_pending = lambda tid: True
    _publish(controller, "download_cancelled", task_id="M:1")
    vm._refresh()
    assert vm.property("upNext") == "Up next: M 1"
    controller.worker.is_pending = lambda tid: False
    _publish(controller, "download_cancelled", task_id="M:1")
    vm._refresh()
    assert vm.property("upNext") == ""


# 31
@pytest.mark.parametrize("name, extra", [
    ("download_progress", {"current": 1, "total": 1}),
    ("download_complete", {"title": "M", "chapter": "1", "path": None}),
    ("download_error", {"title": "M", "chapter": "1", "error": "boom"}),
    ("download_cancelled", {}),
])
def test_older_attempt_events_leave_the_new_row(vm, controller, name, extra):
    _start(controller, attempt=3)
    _queue(controller, attempt=4)
    _start(controller, attempt=4)
    _publish(controller, name, task_id="M:1", attempt=3, **extra)
    assert _row(vm) == ("running", "Starting…", pytest.approx(0.0))
    assert vm.rows.row_for("M:1")["attempt"] == 4


# 32
def test_pause_all_toggles_worker_flag(vm, controller):
    vm.togglePause()
    assert controller.worker.is_paused() is True
    assert vm.property("pauseLabel") == "Resume all"
    vm.togglePause()
    assert controller.worker.is_paused() is False
    assert controller.toasts.shown == [
        ("Downloads paused. Chapters already downloading finish.", "info"),
        ("Downloads resumed", "info")]


def test_cancel_all_drains_queue(vm, controller, dialogs):
    for i in range(2):
        _queue(controller, f"sim-{i}", title="T")
    controller.worker.cancelled = (["sim-0", "sim-1"], [])
    vm.cancelAll()
    dialogs.accept(dialogs.property("serial"))
    # As the worker does: the queued chapters leave with their events.
    for i in range(2):
        controller.worker.active_tasks.pop(f"sim-{i}")
        _publish(controller, "download_cancelled", task_id=f"sim-{i}")
    vm._refresh()
    assert vm.property("upNext") == "" and vm.rows.count == 0


# 33
def _history(*days_ago_and_mb):
    now = datetime.now()
    return [{"timestamp": (now - timedelta(days=d)).isoformat(), "size_mb": mb}
            for d, mb in days_ago_and_mb]


@pytest.mark.parametrize("counts, failed, history, expected", [
    ({}, 0, [], "No active downloads"),
    ({"running": 1, "waiting": 3}, 0, [], "1 active · 3 queued"),
    ({"running": 0, "waiting": 2, "paused": True}, 0, [], "2 queued · paused"),
    ({}, 2, [], "No active downloads · 2 failed"),
    ({"running": 1}, 0, [(0, 300.0), (0, 400.0), (3, 500.0)],
     "1 active · 2 completed today · 1.2 GB on this device"),
    ({}, 0, [(2, 12.4)], "No active downloads · 12 MB on this device"),
])
def test_status_line(vm, controller, counts, failed, history, expected):
    controller.worker.counts.update(counts)
    controller.state.set("download_history", _history(*history))
    for n in range(failed):
        _publish(controller, "download_error", task_id=f"M:{n}", title="M",
                 chapter=str(n), error="x")
    vm._refresh()
    assert vm.property("statusLine") == expected


# 34
def test_up_next_names_four_and_counts_the_rest(vm, controller):
    for n in range(1, 7):
        _queue(controller, f"M:{n}", chapter=str(n))
    vm._refresh()
    assert vm.property("upNext") == "Up next: M 1 · M 2 · M 3 · M 4 and 2 more"


def test_up_next_drops_tasks_the_worker_forgot(vm, controller):
    _queue(controller, "M:1")
    _queue(controller, "M:2", chapter="2")
    controller.worker.active_tasks.pop("M:1")
    vm._refresh()
    assert vm.property("upNext") == "Up next: M 2"


# 35
def test_partial_and_saved_texts(vm, controller):
    _start(controller)
    _publish(controller, "download_complete", task_id="M:1", title="M", chapter="1",
             path=None, partial={"failed_pages": [3, 9], "total": 48})
    assert _row(vm) == ("partial", "Saved · 2 of 48 pages missing", pytest.approx(1.0))
    _start(controller, "M:2", chapter="2")
    _publish(controller, "download_progress", task_id="M:2", current=12, total=48)
    assert _row(vm, "M:2") == ("running", "12 / 48 pages", pytest.approx(0.25))


def test_progress_with_zero_total_is_zero(vm, controller):
    _start(controller)
    _publish(controller, "download_progress", task_id="M:1", current=0, total=0)
    assert _row(vm)[2] == pytest.approx(0.0)


def test_a_row_takes_the_library_cover_and_the_source(vm, controller):
    controller.config.set("manga", [{"title": "M", "source": "a.test", "url": "u",
                                     "cover_url": "https://a.test/c.jpg"}])
    _queue(controller, source="img.a.test")
    _start(controller)
    row = vm.rows.row_for("M:1")
    assert row["coverUrl"] == "https://a.test/c.jpg"
    assert row["letter"] == ord("M") and 0 <= row["hue"] < 360
    assert row["subText"] == "img.a.test · PDF"
    assert row["chapter"] == "1" and row["title"] == "M"


def test_an_error_while_waiting_shows_a_failed_row(vm, controller):
    _queue(controller)
    _fail(controller, error="offline")
    assert _row(vm)[0] == "failed"
    vm._refresh()
    assert vm.property("upNext") == ""


def test_resume_source_uses_resume_all_without_a_per_source_call(vm, controller):
    vm.resumeSource("a.test")
    assert controller.worker.actions == ["resume_all"]
    controller.worker.resume_source = lambda key: controller.worker.actions.append(key)
    vm.resumeSource("b.test")
    assert controller.worker.actions == ["resume_all", "b.test"]


# 36
def test_rows_exist_before_the_page_was_opened(controller):
    # Made at start, before any QML: the events of a download fill a row.
    made = DownloadsViewModel(controller)
    try:
        _start(controller)
        assert made.rows.row_for("M:1")["status"] == "running"
    finally:
        made.close()


# 37
def test_close_drops_subscriptions_and_timers(controller, event_bus):
    made = DownloadsViewModel(controller)
    _start(controller)
    _publish(controller, "download_complete", task_id="M:1", title="M", chapter="1",
             path=None)
    assert made._timer.isActive() and len(made._lingers) == 1
    made.close()
    assert made._subscriptions == [] and made._lingers == set()
    assert not made._timer.isActive()
    for name in downloads_mod.ROW_EVENTS + downloads_mod.REFRESH_EVENTS:
        assert all(getattr(h, "__self__", None) is not made
                   for h in event_bus._subscribers.get(name, []))
    _start(controller, "M:2", chapter="2")
    assert made.rows.row_for("M:2") == {}


def test_a_closed_view_model_with_a_spent_delay_goes_with_its_last_reference(controller):
    """A saved row's delay that has run is deleted on the next event
    loop. Nothing it holds may keep the view-model: dropped from inside
    that deletion, the view-model would delete the half-deleted timer
    again (a crash in a later test's event loop)."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid

    gc.disable()
    try:
        made = DownloadsViewModel(controller)
        _start(controller)
        _publish(controller, "download_complete", task_id="M:1", title="M", chapter="1",
                 path=None)
        (timer,) = made._lingers
        timer.timeout.emit()
        assert made.rows.row_for("M:1") == {} and made._lingers == set()
        made.close()
        gone = weakref.ref(made)
        del made
        assert gone() is None
        assert not isValid(timer)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    finally:
        gc.enable()
