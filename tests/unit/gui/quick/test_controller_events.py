"""The controller's event handlers: checks, holds, Kindle delivery and the
network coming back."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from memanga.gui import tracker_service
from memanga.gui.quick.core.batches import DownloadBatches
from memanga.gui.quick.core.controller import AppController
from memanga.gui.quick.models.library import build_row
from memanga.gui.quick.reader.prefetch import next_entry
from memanga.gui.quick.viewmodels import chapter_rows, library_home
from memanga.gui.workers import source_hold_message

from .conftest import FakeNetwork, FakeToasts, FakeTrackers, FakeWorker

# ── ported from tests/unit/gui/test_app_error_notifications.py ──────

LONG_ERROR = (
    "All sources failed for 'Issue 342 Repro': mangapill.com: "
    "HTTPSConnectionPool(host='127.0.0.1', port=9): Max retries exceeded "
    "with url: /manga/issue-342-repro (Caused by NewConnectionError("
    "\"HTTPSConnection(host='127.0.0.1', port=9): Failed to establish a "
    "new connection: [Errno 111] Connection refused\"))"
)


class TestCheckError:
    def test_full_error_kept_as_details(self, controller, state):
        controller.on_check_error({"title": "Issue 342 Repro",
                                   "error": LONG_ERROR})
        note = state.get_notifications()[0]
        assert note["type"] == "error"
        assert note["message"].startswith("Check failed: Issue 342 Repro - ")
        assert len(note["message"]) < len(LONG_ERROR)
        assert note["details"] == LONG_ERROR
        assert "Connection refused" in note["details"]

    def test_title_in_the_message_is_redacted(self, controller, state,
                                              isolated_home):
        title = f"{isolated_home}/Lib/reader@example.com"
        controller.on_check_error({"title": title, "error": "boom"})
        message = state.get_notifications()[0]["message"]
        assert str(isolated_home) not in message
        assert "reader@example.com" not in message
        assert message.startswith("Check failed: ~/Lib/***@example.com")

    def test_correlated_check_adds_nothing(self, controller, state):
        controller.on_check_error({"title": "T", "error": LONG_ERROR,
                                   "request_id": 7})
        assert state.get_notifications() == []


class TestDownloadError:
    def test_full_error_kept_as_details(self, controller, state):
        error = ("Could not write '/srv/out/Vinland Saga/Chapter 71.pdf': "
                 "[Errno 28] No space left on device")
        controller.batches.on_download_error({"task_id": "Vinland Saga:71",
                                              "title": "Vinland Saga",
                                              "error": error})
        note = state.get_notifications()[0]
        assert note["message"].startswith("Failed: Vinland Saga - ")
        assert note["details"] == error


class TestKindleError:
    def test_send_failure_is_logged(self, controller, caplog):
        with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
            controller.on_kindle_error({"task_id": "Vinland Saga:71",
                                        "error": "SMTP down"})
        assert any(r.getMessage() == "Not sent to Kindle: Vinland Saga Ch. 71: SMTP down"
                   for r in caplog.records)

    def test_send_failure_is_notified_with_details(self, controller, state,
                                                   event_bus):
        added = []
        event_bus.subscribe("notification_added", added.append)
        error = ("(535, b'5.7.8 Username and Password not accepted. "
                 "Learn more at https://support.example.com/mail/?p=BadCredentials')")

        controller.on_kindle_error({"task_id": "Vinland Saga:71",
                                    "error": error})
        event_bus.poll()

        note = state.get_notifications()[0]
        assert note["type"] == "error"
        assert note["message"].startswith("Not sent to Kindle: Vinland Saga Ch. 71 - ")
        assert note["details"] == error
        assert added == [{}]


CONTROLLER_HANDLERS = {
    "source_hold": "on_source_hold",
    "source_resumed": "on_source_resumed",
    "check_complete": "on_check_complete",
    "check_error": "on_check_error",
    "kindle_sent": "on_kindle_sent",
    "kindle_skipped": "on_kindle_skipped",
    "kindle_error": "on_kindle_error",
    tracker_service.EVENT_FINISHED: "on_tracker_sync_finished",
    tracker_service.EVENT_ACCOUNTS_CHANGED: "on_tracker_accounts_changed",
    "network_online": "on_network_recovered",
}
BATCH_HANDLERS = {
    "download_queued": "note_attempt",
    "download_started": "note_attempt",
    "download_complete": "on_download_complete",
    "download_error": "on_download_error",
    "download_cancelled": "on_download_cancelled",
}


def test_subscriptions(qapp, config, state, event_bus, monkeypatch):
    seen = []

    def recorder(name):
        def record(_self, data=None):
            seen.append((name, data))
        return record

    for name in set(CONTROLLER_HANDLERS.values()):
        monkeypatch.setattr(AppController, name, recorder(name))
    for name in set(BATCH_HANDLERS.values()):
        monkeypatch.setattr(DownloadBatches, name, recorder(name))
    made = AppController(config=config, state=state, events=event_bus,
                         worker=FakeWorker(), network=FakeNetwork(),
                         trackers=FakeTrackers(), toasts=FakeToasts())
    try:
        events = {**CONTROLLER_HANDLERS, **BATCH_HANDLERS}
        for event in events:
            event_bus.publish(event, {"event": event})
        made.pump.tick()
        assert sorted(seen, key=repr) == sorted(
            ((handler, {"event": event}) for event, handler in events.items()), key=repr)
    finally:
        made.shutdown()


# ── ported from tests/unit/gui/test_app_kindle_notifications.py ─────

class TestKindleSkippedNotification:
    def test_adds_warning_with_title_chapter_and_reason(self, controller, state,
                                                        event_bus):
        added = []
        event_bus.subscribe("notification_added", added.append)

        controller.on_kindle_skipped({
            "task_id": "Vinland Saga:71", "title": "Vinland Saga",
            "chapter": "71", "path": "/downloads/Vinland Saga/Chapter 71",
            "reason": "Image folders can't be sent to Kindle; "
                      "only PDF and EPUB can.",
        })
        event_bus.poll()

        notes = state.get_notifications()
        assert len(notes) == 1
        assert notes[0]["type"] == "warn"
        message = notes[0]["message"]
        assert message.startswith("Not sent to Kindle: Vinland Saga Ch. 71")
        assert "Image folders can't be sent to Kindle" in message
        assert message.endswith(
            "Choose PDF or EPUB in Settings to send to Kindle.")
        assert "CBZ" not in message
        assert added == [{}]

    def test_archive_reason_is_shown(self, controller, state):
        # Issue #362: CBZ and ZIP are skipped too, with their own reason.
        controller.on_kindle_skipped({
            "task_id": "Vinland Saga:71", "title": "Vinland Saga",
            "chapter": "71", "path": "/downloads/Vinland Saga/ch71.cbz",
            "reason": "CBZ files can't be sent to Kindle; "
                      "only PDF and EPUB can.",
        })
        message = state.get_notifications()[0]["message"]
        assert message == (
            "Not sent to Kindle: Vinland Saga Ch. 71 — CBZ files can't be "
            "sent to Kindle; only PDF and EPUB can. Choose PDF or EPUB in "
            "Settings to send to Kindle.")


class TestKindleSentNotification:
    """Issue #338: with delete-after-send on, the notification says what
    happened to the local copy, and never claims a deletion that failed."""

    _SENT = {"task_id": "Vinland Saga:71", "title": "Vinland Saga",
             "chapter": "71", "path": "/downloads/Vinland Saga/ch71.pdf"}

    @pytest.fixture(autouse=True)
    def _setup(self, controller, state, event_bus):
        self.controller, self.state, self.event_bus = controller, state, event_bus

    def _notes(self, data):
        added = []
        self.event_bus.subscribe("notification_added", added.append)
        self.controller.on_kindle_sent(data)
        self.event_bus.poll()
        assert added == [{}]
        notes = self.state.get_notifications()
        assert len(notes) == 1
        return notes[0]

    def test_sent_without_delete_is_unchanged(self):
        note = self._notes(dict(self._SENT))
        assert note["type"] == "kindle"
        assert note["message"] == "Sent to Kindle: ch71.pdf"
        assert "details" not in note

    def test_sent_and_deleted(self):
        note = self._notes({**self._SENT, "local_copy": "deleted"})
        assert note["type"] == "kindle"
        assert note["message"] == "Sent to Kindle: ch71.pdf — local copy deleted"

    @pytest.mark.parametrize("path", [
        "C:\\Users\\me\\Manga\\Vinland Saga\\ch71.pdf",
        "C:\\Manga/Vinland Saga\\ch71.pdf",
    ])
    def test_sent_names_the_file_of_a_windows_path(self, path):
        note = self._notes({**self._SENT, "path": path})
        assert note["message"] == "Sent to Kindle: ch71.pdf"

    def test_sent_but_delete_failed_is_a_warning_with_details(self):
        error = "[Errno 13] Permission denied: 'ch71.pdf'"
        note = self._notes({**self._SENT, "local_copy": "kept",
                            "delete_error": error})
        assert note["type"] == "warn"
        assert note["message"].startswith(
            "Sent to Kindle; local copy not deleted: Vinland Saga Ch. 71 - ")
        assert "Permission denied" in note["message"]
        assert "local copy deleted" not in note["message"]
        assert note["details"] == error


# ── source holds ────────────────────────────────────────────────────

HOLD = {"host": "example.test", "source": "example", "waiting": 3, "seconds": 30}


def test_source_hold_notifies_and_toasts(controller, state):
    controller.on_source_hold(dict(HOLD))
    message = source_hold_message(HOLD)
    (note,) = state.get_notifications()
    assert (note["type"], note["message"]) == ("warn", message)
    assert controller.toasts.shown == [(message, "warning")]


def test_source_hold_is_silent_while_closing(controller, state):
    controller.closing = True
    controller.on_source_hold(dict(HOLD))
    assert state.get_notifications() == []
    assert controller.toasts.shown == []


def test_source_resumed_toasts_only_with_waiting_chapters(controller):
    controller.on_source_resumed({"host": "example.test", "waiting": 0})
    controller.on_source_resumed({"source": "example", "waiting": 2})
    controller.on_source_resumed({"host": "example.test", "waiting": 1})
    assert controller.toasts.shown == [("example: continuing 2 waiting chapters", "info"),
                                       ("example.test: continuing 1 waiting chapter", "info")]


# ── checks ──────────────────────────────────────────────────────────

def _chapter(n):
    return SimpleNamespace(number=str(n), url=f"https://example.test/{n}",
                           title=f"Chapter {n}", source="example", source_url="s",
                           is_backup=False, group_ids=["g"], group_names=["G"])


def _result(title="M", new=(), listed=(), **manga):
    return {"manga": {"title": title, "mode": "manual", **manga},
            "chapters": [_chapter(n) for n in new],
            "all_chapters": [_chapter(n) for n in listed]}


@pytest.fixture
def silent(event_bus):
    seen = []
    event_bus.subscribe("check_complete_silent", seen.append)
    return seen


def test_check_complete_is_ignored_while_closing(controller, state, silent, event_bus):
    controller.closing = True
    controller.on_check_complete({"results": [_result(new=(1, 2), listed=(1, 2))],
                                  "errors": []})
    event_bus.poll()
    assert state.get_notifications() == []
    assert state.get_new_chapters("M") == 0
    assert state.get_available_chapters("M") == []
    assert state.get("last_check") is None
    assert silent == []
    assert controller.trackers.drains == []


def test_a_correlated_check_records_nothing(controller, state, silent, event_bus):
    controller.on_check_complete({"results": [_result(new=(1, 2), listed=(1, 2))],
                                  "errors": [], "request_id": 4})
    event_bus.poll()
    assert state.get_notifications() == []
    assert state.get_new_chapters("M") == 0
    assert state.get("last_check") is None
    assert silent == []
    assert controller.trackers.drains == []


def test_a_failed_check_keeps_the_last_check(controller, state, silent, event_bus):
    controller.on_check_complete({"results": [], "errors": ["offline"]})
    event_bus.poll()
    assert state.get("last_check") is None
    assert silent == []
    assert controller.trackers.drains == []


def test_new_chapters_are_notified_once(controller, state, silent, event_bus):
    added = []
    event_bus.subscribe("notification_added", added.append)
    controller.on_check_complete({"results": [_result(new=(3, 4), listed=(1, 2, 3, 4))],
                                  "errors": []})
    event_bus.poll()
    (note,) = state.get_notifications()
    assert (note["type"], note["message"]) == ("check", "Found 2 new chapters")
    assert added == [{}]
    assert state.get_new_chapters("M") == 2
    assert state.get("last_check") is not None
    assert state.get("check_history")[-1]["new_chapters"] == 2
    assert silent == [{}]
    assert controller.trackers.drains == ["check"]


def test_one_new_chapter_is_said_in_the_singular(controller, state, silent, event_bus):
    controller.on_check_complete({"results": [_result(new=(4,), listed=(1, 2, 3, 4))],
                                  "errors": []})
    event_bus.poll()
    (note,) = state.get_notifications()
    assert (note["type"], note["message"]) == ("check", "Found 1 new chapter")


def test_queue_all_is_not_news(controller, state, silent, event_bus):
    controller.on_check_complete({"results": [_result(new=(1, 2), listed=(1, 2))],
                                  "errors": [], "queue_all": True})
    event_bus.poll()
    assert state.get_notifications() == []
    assert state.get("last_check") is not None
    assert silent == [{}]


def test_available_chapters_are_cached(controller, state):
    controller.on_check_complete({"results": [_result(listed=(1, 2))], "errors": []})
    cached = state.get_available_chapters("M")
    assert [c["number"] for c in cached] == ["1", "2"]
    assert cached[0] == {"number": "1", "title": "Chapter 1", "source": "example",
                         "source_url": "s", "is_backup": False,
                         "url": "https://example.test/1", "group_ids": ["g"],
                         "group_names": ["G"]}


def _with_backup(new=(), listed=(), backup="https://b.test/m"):
    found = [SimpleNamespace(**{**vars(_chapter(n)), "source": "b.test", "source_url": backup,
                                "url": f"{backup}/{n}", "is_backup": True}) for n in new]
    return {"manga": {"title": "M", "mode": "manual",
                      "sources": [{"url": "s", "source": "example"}, {"url": backup}]},
            "chapters": found, "all_chapters": [_chapter(n) for n in listed]}


def _listed(state):
    return [(c["number"], c["source_url"], c["is_backup"]) for c in state.get_available_chapters("M")]


def test_a_chapter_only_the_backup_has_is_listed(controller, state):
    for _ in range(2):
        controller.on_check_complete({"results": [_with_backup(new=(3,), listed=(1, 2))], "errors": []})
    expected = [("1", "s", False), ("2", "s", False), ("3", "https://b.test/m", True)]
    assert (_listed(state), state.get_new_chapters("M")) == (expected, 1)
    assert state.get_available_chapters("M")[2]["url"] == "https://b.test/m/3"

    controller.on_check_complete({"results": [_with_backup(listed=(1, 2))], "errors": []})
    assert _listed(state) == expected, "read elsewhere, on disk, or the backup is down"


@pytest.fixture
def aside(controller, config, state):
    """A check whose primary lists 1, 2 and 5 and whose backup also has 3,
    4 and 6, of which ``new`` are new."""
    def check(new=(), **options):
        result = _with_backup(new=new, listed=(1, 2, 5))
        result["only_on_backup"] = _with_backup(new=(3, 4, 6))["chapters"]
        result["manga"].update(config.get("manga")[0])
        controller.on_check_complete({"results": [result], "errors": [], **options})
        return sorted(number for number, _url, backup in _listed(state) if backup)

    config.set("manga", [{**_with_backup()["manga"], "mode": "auto"}])
    return check


def _states(state, *numbers):
    return [(state.is_chapter_read("M", n), state.is_external_chapter("M", n)) for n in numbers]


def test_read_chapters_only_the_backup_has_are_listed(aside, controller, state):
    state.library.raise_read_elsewhere_upto("M", 5)
    for _ in range(2):
        assert aside() == ["3", "4"]
    assert _states(state, "3", "4") == [(False, True)] * 2
    assert ("3", "https://b.test/m", True) in _listed(state)
    assert (state.get_new_chapters("M"), controller.worker.downloads, state.get_notifications()) == (0, [], [])


def test_those_below_the_chapter_you_are_on_are_read_elsewhere(aside, config, state):
    config.get("manga")[0]["external_threshold"] = 5.0
    for _ in range(2):
        assert aside() == ["3", "4"]
        assert sorted(state.get_external_chapters("M")) == ["1", "2", "3", "4"]
    assert "external_threshold" not in config.get("manga")[0]


def test_one_marked_unread_by_hand_stays_unread(aside, config, state):
    config.get("manga")[0]["external_threshold"] = 5.0
    aside()
    state.unmark_chapter_read("M", "4")
    assert aside() == ["3", "4"]
    assert _states(state, "3", "4") == [(False, True), (False, False)]


def test_one_read_here_is_listed_as_read_here(aside, state):
    state.mark_chapter_read("M", "4")
    assert aside() == ["4"]
    assert _states(state, "4") == [(True, False)]


def test_one_found_and_reported_is_listed_once(aside, state):
    state.library.raise_read_elsewhere_upto("M", 5)
    assert aside(new=(6,)) == ["3", "4", "6"]
    assert state.get_new_chapters("M") == 1


def test_a_backup_removed_during_the_check_leaves_no_row_and_no_mark(controller, config, state):
    state.library.raise_read_elsewhere_upto("M", 5)
    result = _with_backup(listed=(1, 2, 5))
    result["only_on_backup"] = _with_backup(new=(3,))["chapters"]
    config.set("manga", [_result()["manga"] | {"url": "s", "source": "example"}])
    controller.on_check_complete({"results": [result], "errors": []})
    assert [number for number, _url, _backup in _listed(state)] == ["1", "2", "5"]
    assert not state.is_external_chapter("M", "3")


def test_a_backup_find_is_listed_while_the_primary_is_down(controller, state):
    controller.on_check_complete({"results": [_result(listed=(1, 2))], "errors": []})
    controller.on_check_complete({"results": [_with_backup(new=(3,))], "errors": []})
    assert [number for number, _url, _backup in _listed(state)] == ["1", "2", "3"]


def test_the_rows_of_a_removed_backup_go(controller, state):
    controller.on_check_complete({"results": [_with_backup(new=(3,), listed=(1, 2))], "errors": []})
    controller.on_check_complete({"results": [_result(listed=(1, 2))], "errors": []})
    assert _listed(state) == [("1", "s", False), ("2", "s", False)]


def test_the_rows_of_a_replaced_backup_go_while_the_primary_is_down(controller, state):
    controller.on_check_complete({"results": [_with_backup(new=(3,), listed=(1, 2))], "errors": []})
    controller.on_check_complete({"results": [_with_backup(backup="https://c.test/m")], "errors": []})
    assert _listed(state) == [("1", "s", False), ("2", "s", False)]


def test_a_late_check_goes_by_the_sources_saved_now(controller, config, state):
    late = _with_backup(new=(4,))
    now = _with_backup(new=(3,), listed=(1, 2), backup="https://c.test/m")
    config.set("manga", [now["manga"]])
    for result in (now, late):
        controller.on_check_complete({"results": [result], "errors": [], "request_id": 4})
    assert _listed(state) == [("1", "s", False), ("2", "s", False), ("3", "https://c.test/m", True)]


def test_a_backup_made_the_primary_keeps_its_rows_while_it_is_down(controller, config, state):
    before = _with_backup(new=(3,), listed=(1, 2))
    controller.on_check_complete({"results": [before], "errors": []})
    swapped = {**before["manga"], "sources": before["manga"]["sources"][::-1]}
    config.set("manga", [swapped])
    controller.on_check_complete({"results": [{"manga": swapped, "chapters": [], "all_chapters": []}],
                                  "errors": []})
    assert [number for number, _url, _backup in _listed(state)] == ["1", "2", "3"]


def test_a_swap_during_a_check_keeps_the_rows_of_the_backup(controller, config, state):
    result = _with_backup(new=(3,), listed=(1, 2))
    config.set("manga", [{**result["manga"], "sources": result["manga"]["sources"][::-1]}])
    controller.on_check_complete({"results": [result], "errors": []})
    assert [number for number, _url, _backup in _listed(state)] == ["1", "2", "3"]


def test_a_late_check_without_news_leaves_a_renamed_series_alone(controller, state):
    result = _with_backup(new=(3,), listed=(1, 2))
    controller.on_check_complete({"results": [result], "errors": []})
    state.rename_manga("M", "Renamed")
    controller.on_check_complete({"results": [_with_backup()], "errors": []})
    assert not state.has_manga_history("M")


def test_the_chapter_i_am_on_waits_for_the_primary(controller, config, state):
    result = _with_backup(new=(3,), listed=(1, 2))
    result["manga"]["external_threshold"] = "3"
    config.set("manga", [result["manga"]])
    controller.on_check_complete({"results": [result], "errors": []})
    assert config.get("manga")[0]["external_threshold"] == "3"


def test_threshold_is_resolved_and_saved(controller, config, state):
    from memanga.config import Config

    entry = {"title": "M", "mode": "manual", "source": "mock.test", "url": "u",
             "external_threshold": "3"}
    config.set("manga", [entry])
    config.save()
    controller.on_check_complete({
        "results": [{"manga": entry, "chapters": [],
                     "all_chapters": [_chapter(n) for n in range(1, 6)]}],
        "errors": []})
    assert state.get_external_chapters("M") == ["1", "2"]
    assert state.get_last_chapter("M") == "2"
    assert config.flush_pending() is True
    (saved,) = Config(config_dir=config.config_dir).get("manga")
    assert "external_threshold" not in saved


@pytest.mark.parametrize("threshold, new", [("3", 3), ("1", 5), ("9", 0), (None, 5), ("soon", 5)])
def test_chapters_read_elsewhere_are_not_new(controller, config, state, threshold, new):
    entry = {"title": "M", "mode": "manual", "source": "mock.test", "url": "u"}
    if threshold is not None:
        entry["external_threshold"] = threshold
    config.set("manga", [entry])
    listed = [_chapter(n) for n in range(1, 6)]
    controller.on_check_complete({
        "results": [{"manga": entry, "chapters": list(listed), "all_chapters": listed}],
        "errors": []})
    assert state.get_new_chapters("M") == new
    assert len(state.get_available_chapters("M")) == 5
    found = [n["message"] for n in state.get("notifications", []) if "new chapter" in n["message"]]
    assert found == ([f"Found {new} new chapters"] if new else [])


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_a_check_begun_before_the_first_one_ended_counts_the_same(controller, config, state, mode):
    entry = {"title": "M", "mode": mode, "source": "mock.test", "url": "u",
             "external_threshold": "3"}
    config.set("manga", [entry])
    listed = [_chapter(n) for n in range(1, 6)]
    asked = []
    controller.worker.download_chapter = lambda **job: asked.append(job["chapter"].number)
    for _ in range(2):
        controller.on_check_complete({
            "results": [{"manga": entry, "chapters": list(listed), "all_chapters": listed}],
            "errors": []})
        assert state.get_new_chapters("M") == 3
    assert {"1", "2"}.isdisjoint(asked)


def test_auto_mode_leaves_what_was_read_elsewhere(controller, config, state):
    entry = {"title": "M", "mode": "auto", "source": "mock.test", "url": "u",
             "external_threshold": "3"}
    config.set("manga", [entry])
    listed = [_chapter(n) for n in range(1, 6)]
    asked = []
    controller.worker.download_chapter = lambda **job: asked.append(job["chapter"].number)
    controller.on_check_complete({
        "results": [{"manga": entry, "chapters": list(listed), "all_chapters": listed}],
        "errors": []})
    assert asked == ["3", "4", "5"]


def test_an_asked_for_download_keeps_every_chapter(controller, config):
    entry = {"title": "M", "mode": "manual", "source": "mock.test", "url": "u",
             "external_threshold": "3"}
    config.set("manga", [entry])
    listed = [_chapter(n) for n in range(1, 6)]
    asked = []
    controller.worker.download_chapter = lambda **job: asked.append(job["chapter"].number)
    controller.on_check_complete({
        "results": [{"manga": entry, "chapters": list(listed), "all_chapters": listed}],
        "errors": [], "queue_all": True})
    assert asked == ["1", "2", "3", "4", "5"]


# ── the network coming back ─────────────────────────────────────────

class Recorder:
    def __init__(self):
        self.count = 0

    def hit(self):
        self.count += 1


def test_network_recovery_toasts_arms_the_drain_and_signals(controller, event_bus):
    recorder = Recorder()
    controller.networkRecovered.connect(recorder.hit)
    event_bus.publish("network_online", {})
    controller.pump.tick()
    assert controller.toasts.shown == [("Back online", "success")]
    timer = controller._tracker_online_timer
    assert timer.isActive() and timer.isSingleShot()
    assert timer.interval() == tracker_service.ONLINE_DELAY_MS
    assert recorder.count == 1
    controller._drain_online()
    assert controller.trackers.drains == ["online"]


def test_network_recovery_is_ignored_while_closing(controller):
    recorder = Recorder()
    controller.networkRecovered.connect(recorder.hit)
    controller.closing = True
    controller.on_network_recovered({})
    assert controller.toasts.shown == []
    assert controller._tracker_online_timer.isActive() is False
    assert recorder.count == 0


def test_a_blocked_group_is_out_of_every_list(controller, state, config):
    state.set_available_chapters("A", [
        {"number": str(n), "group_ids": ["gone"] if n in (2, 5) else []} for n in range(1, 6)])
    manga = {"title": "A", "url": "https://mangadex.org/title/a", "source": "mangadex.org"}
    online = SimpleNamespace(can_read=lambda _manga, _entry: True)
    state.mark_chapter_read("A", "1")

    def seen():
        rows = chapter_rows.context(manga, state, config, lambda _task: False)["merged"]
        return (len(rows), state.get_read_counts("A"), next_entry(state, "A", "1")["number"],
                library_home.resume_target(manga, state, "", online))

    assert seen() == (5, (1, 5), "2", ("reader", "2"))
    config.set("mangadex.removed_group_ids", ["gone"])
    assert seen() == (3, (1, 3), "3", ("reader", "3"))
    config.set("mangadex.removed_group_ids", [])
    assert seen() == (5, (1, 5), "2", ("reader", "2"))


@pytest.mark.parametrize("blocked, left", [((4, 5), 0), ((5,), 1), ((1, 2), 2), ((), 2)])
def test_a_check_that_finds_nothing_brings_no_blocked_chapter_back(controller, state, config, blocked, left):
    def listed(*numbers):
        return [SimpleNamespace(number=str(n), url=f"https://example.test/{n}", group_ids=["gone"] if n in blocked else ["kept"])
                for n in numbers]
    manga = {"title": "M", "mode": "manual"}
    config.set("manga", [manga])
    for number in ("1", "2", "3"):
        state.add_downloaded_chapter("M", number)
    controller.on_check_complete({"results": [{"manga": manga, "chapters": listed(4, 5), "all_chapters": listed(1, 2, 3, 4, 5)}]})
    assert state.get_new_chapters("M") == 2

    config.set("mangadex.removed_group_ids", ["gone"])
    assert state.get_new_chapters("M") == left
    kept = [n for n in range(1, 6) if n not in blocked]
    controller.on_check_complete({"results": [{"manga": manga, "chapters": [], "all_chapters": listed(*kept)}]})
    assert state.get_new_chapters("M") == left
    config.set("mangadex.removed_group_ids", [])
    assert state.get_new_chapters("M") == 2, "unblocked before the next check"


def test_a_blocked_chapter_found_on_a_backup_source_leaves_the_badge(controller, state, config):
    result = _with_backup(new=(2,), listed=(1,))
    config.set("manga", [result["manga"]])
    controller.on_check_complete({"results": [result]})
    assert state.get_new_chapters("M") == 1
    config.set("mangadex.removed_group_ids", ["g"])
    assert state.get_new_chapters("M") == 0


def test_the_badge_leaves_out_the_chapters_of_a_removed_backup(controller, state):
    controller.on_check_complete({"results": [_with_backup(new=(3, 4), listed=(1, 2))], "errors": []})
    assert state.get_new_chapters("M") == 2
    controller.on_check_complete({"results": [_result(listed=(1, 2, 3))], "errors": []})
    assert state.get_new_chapters("M") == 1, "the main source lists 3 by now"


def test_the_badge_goes_out_with_the_last_row(controller, state):
    controller.on_check_complete({"results": [_with_backup(new=(3, 4))], "errors": []})
    assert state.get_new_chapters("M") == 2
    controller.on_check_complete({"results": [_result()], "errors": []})
    assert (_listed(state), state.get_new_chapters("M")) == ([], 0)


@pytest.mark.parametrize("saved", [False, True])
def test_a_place_in_a_blocked_chapter_is_not_resumed(controller, state, config, saved):
    chapters = [{"number": str(n), "group_ids": ["gone"] if n < 4 else ["kept"]} for n in range(1, 6)]
    state.set_available_chapters("A", chapters)
    manga = {"title": "A", "source": "mangadex.org"}
    if saved:
        for number in ("3", "4", "5"):
            state.add_downloaded_chapter("A", number)
            state.set_chapter_groups("A", number, "mangadex.org", chapters[int(number) - 1]["group_ids"], [])
    state.set_reading_progress("A", "3")
    online = SimpleNamespace(can_read=lambda _manga, _entry: True)

    def place():
        chapter = library_home.last_chapter("A", state)
        return (chapter, library_home.resume_target(manga, state, chapter, online),
                library_home.hero([manga], state)["button"], build_row(manga, state)[-1])

    assert place() == ("3", ("reader", "3"), "Resume reading", "3")
    config.set("mangadex.removed_group_ids", ["gone"])
    for available in (chapters, chapters[3:]):
        state.set_available_chapters("A", available)
        assert place() == ("", ("reader", "4"), "Start reading", "")
    if saved:
        state.set_available_chapters("A", [{"number": "3", "group_ids": ["kept"]}, *chapters[3:]])
        state.mark_chapter_read("A", "4")
        state.mark_chapter_read("A", "5")
        assert place()[1] == ("reader", "4"), "not the saved copy of 3"
    config.set("mangadex.removed_group_ids", [])
    assert place() == ("3", ("reader", "3"), "Resume reading", "3")
