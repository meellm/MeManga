"""Download batches: one request's admitted attempts end in one summary;
an older attempt's events change nothing. Ported from the widget tests
of the same names (`tests/unit/gui/test_app_download_batches.py`)."""

from __future__ import annotations

import logging
from quick_fakes import count_new

from memanga.gui.quick.core import batches as batches_mod


def _batch(controller, *members, label="M"):
    batches = controller.batches
    batch_id = batches.begin_download_batch()
    for task_id, attempt in members:
        batches.add_batch_member(batch_id, task_id, attempt)
    batches.end_download_batch(batch_id, label)
    return batch_id


def _done(n, attempt, **extra):
    return {"task_id": f"M:{n}", "title": "M", "chapter": str(n), "path": "",
            "attempt": attempt, **extra}


def _failed(n, attempt, error="HTTP 404"):
    return {"task_id": f"M:{n}", "title": "M", "chapter": str(n),
            "error": error, "attempt": attempt}


def _notes(controller):
    return [n["message"] for n in controller.state.get("notifications", [])]


def test_one_summary_one_detailed_error_no_per_chapter_entries(controller):
    _batch(controller, *[(f"M:{n}", n) for n in range(1, 6)])
    for n in range(1, 5):
        controller.batches.on_download_complete(_done(n, n))
    controller.batches.on_download_error(_failed(5, 5))
    notes = _notes(controller)
    assert not any(m.startswith("Downloaded") for m in notes)
    assert sum(m.startswith("Failed: M") for m in notes) == 1
    assert notes.count("M: 4 saved, 1 failed") == 1
    assert controller.batches._download_batches == {} and controller.batches._batch_of == {}


def test_failures_past_five_are_counted_not_listed(controller):
    _batch(controller, *[(f"M:{n}", n) for n in range(1, 8)])
    for n in range(1, 8):
        controller.batches.on_download_error(_failed(n, n))
    notes = _notes(controller)
    assert sum(m.startswith("Failed: M") for m in notes) == 5
    [summary] = [m for m in notes if m.startswith("M: ")]
    assert summary.startswith("M: 7 failed (2 failures without their own")


def test_all_cancelled_posts_nothing(controller):
    _batch(controller, ("M:1", 1), ("M:2", 2))
    before = _notes(controller)
    controller.batches.on_download_cancelled({"task_id": "M:1", "attempt": 1})
    controller.batches.on_download_cancelled({"task_id": "M:2", "attempt": 2})
    assert _notes(controller) == before
    assert controller.batches._download_batches == {}


def test_deferral_is_not_the_end(controller):
    _batch(controller, ("M:1", 1), ("M:2", 2))
    controller.batches.on_download_complete(_done(1, 1))
    # Chapter 2 was deferred: queued again under the same attempt.
    controller.batches.note_attempt({"task_id": "M:2", "attempt": 2})
    assert not any(m.startswith("M: ") for m in _notes(controller))
    controller.batches.on_download_complete(_done(2, 2))
    assert _notes(controller).count("M: 2 saved") == 1


def test_a_terminal_event_counts_once(controller):
    _batch(controller, ("M:1", 1), ("M:2", 2))
    controller.batches.on_download_complete(_done(1, 1))
    controller.batches.on_download_complete(_done(1, 1))
    controller.batches.on_download_complete(_done(2, 2))
    assert _notes(controller).count("M: 2 saved") == 1


def test_single_chapter_keeps_its_ordinary_notification(controller):
    _batch(controller, ("M:1", 1))
    controller.batches.on_download_complete(_done(1, 1))
    assert _notes(controller).count("Downloaded M Ch. 1") == 1


def test_a_finished_download_leaves_the_records_and_the_history_to_the_pipeline(controller):
    # Issues #295, #240: the worker's chapter pipeline wrote the chapter
    # records and the history before it published the end; no second set.
    state = controller.state
    state.add_failed_chapter("M", "1", "mock.test", "boom")
    history = len(state.get("download_history", []))
    controller.batches.on_download_complete(_done(1, None))
    assert len(state.get("download_history", [])) == history
    assert "Downloaded M Ch. 1" in _notes(controller)
    assert "1" in state.get_failed_chapters("M")
    assert not state.is_chapter_downloaded("M", "1")


def test_a_partial_download_adds_no_second_warning(controller):
    # The pipeline already added the partial warning.
    state = controller.state
    notes = len(state.get("notifications", []))
    controller.batches.on_download_complete(_done(
        1, None, source="mangadex.org", from_backup=True,
        partial={"failed_pages": [4, 8], "total": 40}))
    assert len(state.get("notifications", [])) == notes
    assert state.get_partial_chapter("M", "1") is None


def test_older_attempt_changes_no_batch_badge_or_notification(controller):
    controller.config.set("manga", [{"title": "M", "mode": "auto",
                              "source": "mock.test", "url": "u"}])
    count_new(controller.state, "M", 1)
    controller.new_chapters.register_new_chapter_batch("M", task_ids=["M:1"])
    _batch(controller, ("M:1", 2))
    controller.batches.note_attempt({"task_id": "M:1", "attempt": 2})
    before = _notes(controller)
    # The cancelled attempt 1 still reports, after attempt 2 was queued.
    controller.batches.on_download_complete(_done(1, 1))
    controller.batches.on_download_error(_failed(1, 1))
    controller.batches.on_download_cancelled({"task_id": "M:1", "attempt": 1})
    assert _notes(controller) == before
    assert controller.state.get_new_chapters("M") == 1
    batches = controller.batches
    assert batches._batch_of == {("M:1", 2): next(iter(batches._download_batches))}
    controller.batches.on_download_complete(_done(1, 2))
    assert controller.state.get_new_chapters("M") == 0
    assert _notes(controller).count("Downloaded M Ch. 1") == 1


def test_terminal_event_before_its_attempt_is_added(controller):
    # A caller whose download ends before it can add the attempt.
    batch_id = controller.batches.begin_download_batch()
    controller.batches.on_download_complete(_done(1, 1))
    controller.batches.add_batch_member(batch_id, "M:1", 1)
    controller.batches.end_download_batch(batch_id, "M")
    assert controller.batches._download_batches == {} and controller.batches._batch_of == {}
    assert _notes(controller).count("Downloaded M Ch. 1") == 1


def test_an_attempt_has_one_owner(controller):
    first = controller.batches.begin_download_batch()
    controller.batches.add_batch_member(first, "M:1", 1)
    controller.batches.add_batch_member(first, "M:2", 2)
    controller.batches.end_download_batch(first, "M")
    second = controller.batches.begin_download_batch()
    controller.batches.add_batch_member(second, "M:1", 1)   # duplicate: stays with first
    controller.batches.end_download_batch(second, "M")
    assert second not in controller.batches._download_batches
    controller.batches.on_download_complete(_done(1, 1))
    controller.batches.on_download_complete(_done(2, 2))
    assert _notes(controller).count("M: 2 saved") == 1


def _auto_badge(controller, pending=("M:1",), count=1):
    controller.config.set("manga", [{"title": "M", "mode": "auto",
                              "source": "mock.test", "url": "u"}])
    count_new(controller.state, "M", count)
    controller.new_chapters.register_new_chapter_batch("M", task_ids=list(pending))


def test_old_attempt_settles_its_own_batch_not_the_replacement(controller):
    old = _batch(controller, ("M:1", 1), ("M:2", 2))
    controller.batches.on_download_complete(_done(2, 2))
    # Chapter 1 is asked for again; its replacement belongs to a new
    # batch and the badge now waits for the replacement.
    _auto_badge(controller)
    new = _batch(controller, ("M:1", 3))
    # The old attempt still reports its end, after the replacement exists.
    controller.batches.on_download_cancelled({"task_id": "M:1", "attempt": 1})
    assert old not in controller.batches._download_batches          # settled, not leaked
    assert _notes(controller).count("M: 1 saved") == 1      # its own summary
    assert new in controller.batches._download_batches              # replacement untouched
    assert controller.state.get_new_chapters("M") == 1  # badge untouched
    controller.batches.on_download_complete(_done(1, 3))
    assert controller.batches._download_batches == {} and controller.batches._batch_of == {}
    assert _notes(controller).count("Downloaded M Ch. 1") == 1
    assert controller.state.get_new_chapters("M") == 0


def test_repeat_after_the_batch_is_gone_does_nothing(controller):
    controller.config.set("manga", [{"title": "M", "mode": "manual",
                              "source": "mock.test", "url": "u"}])
    count_new(controller.state, "M", 2)
    _batch(controller, ("M:1", 1))
    controller.batches.on_download_complete(_done(1, 1))
    assert controller.batches._download_batches == {}
    controller.batches.on_download_complete(_done(1, 1))
    controller.batches.on_download_error(_failed(1, 1))
    notes = _notes(controller)
    assert notes.count("Downloaded M Ch. 1") == 1
    assert not any(m.startswith("Failed: M") for m in notes)
    assert controller.state.get_new_chapters("M") == 1   # one decrement only


def test_early_success_in_a_multi_chapter_batch_only_in_the_summary(controller):
    batch_id = controller.batches.begin_download_batch()
    controller.batches.on_download_complete(_done(1, 1))   # ends before it is added
    controller.batches.add_batch_member(batch_id, "M:1", 1)
    controller.batches.add_batch_member(batch_id, "M:2", 2)
    controller.batches.end_download_batch(batch_id, "M")
    controller.batches.on_download_complete(_done(2, 2))
    notes = _notes(controller)
    assert not any(m.startswith("Downloaded") for m in notes)
    assert notes.count("M: 2 saved") == 1


def test_lone_download_ending_during_an_admission_keeps_its_notification(controller):
    batch_id = controller.batches.begin_download_batch()
    controller.batches.add_batch_member(batch_id, "M:1", 1)
    controller.batches.on_download_complete(_done(9, 9))   # a Detail download, no batch
    assert not any(m.startswith("Downloaded") for m in _notes(controller))
    controller.batches.end_download_batch(batch_id, "M")
    assert _notes(controller).count("Downloaded M Ch. 9") == 1


def test_replacement_admitted_before_its_events_protects_the_badge(controller):
    _auto_badge(controller)
    _batch(controller, ("M:1", 5))   # admitted; its queued event not seen yet
    before = _notes(controller)
    controller.batches.on_download_complete(_done(1, 4))   # the older attempt ends
    assert _notes(controller) == before
    assert controller.state.get_new_chapters("M") == 1


def test_ended_attempts_are_bounded(controller, monkeypatch):
    monkeypatch.setattr(batches_mod, "ENDED_ATTEMPTS_KEPT", 3)
    for n in range(1, 6):
        controller.batches.on_download_cancelled({"task_id": f"M:{n}", "attempt": n})
    assert list(controller.batches._ended_attempts) == [("M:3", 3), ("M:4", 4), ("M:5", 5)]


def test_events_without_an_attempt_keep_their_old_handling(controller):
    # Older callers and test doubles: each event is handled on its own.
    controller.batches.on_download_complete({"task_id": "M:1", "title": "M",
                               "chapter": "1", "path": ""})
    controller.batches.on_download_complete({"task_id": "M:1", "title": "M",
                               "chapter": "1", "path": ""})
    assert _notes(controller).count("Downloaded M Ch. 1") == 2


# ── added here ──────────────────────────────────────────────────────

def test_summary_toast_kind(controller):
    _batch(controller, ("M:1", 1), ("M:2", 2))
    controller.batches.on_download_complete(_done(1, 1))
    controller.batches.on_download_error(_failed(2, 2))
    _batch(controller, ("M:3", 3), ("M:4", 4), label="N")
    controller.batches.on_download_complete(_done(3, 3))
    controller.batches.on_download_complete(_done(4, 4))
    assert controller.toasts.shown == [("M: 1 saved, 1 failed", "warning"),
                                       ("N: 2 saved", "success")]
    notes = _notes(controller)
    assert "M: 1 saved, 1 failed" in notes and "N: 2 saved" in notes


def test_nothing_is_said_while_closing(controller):
    _batch(controller, ("M:1", 1), ("M:2", 2))
    before = _notes(controller)
    controller.closing = True
    controller.batches.on_download_complete(_done(1, 1))
    controller.batches.on_download_complete(_done(2, 2))
    assert _notes(controller) == before
    assert controller.toasts.shown == []
    assert controller.batches.saved_while_closing == {("M:1", 1), ("M:2", 2)}
    assert controller.batches._download_batches == {}


def test_events_reach_the_batches_through_the_bus(controller, event_bus):
    event_bus.publish("download_complete", _done(1, 1))
    controller.pump.tick()
    assert _notes(controller).count("Downloaded M Ch. 1") == 1


def test_a_closing_save_failure_counts_the_late_chapters(controller, state, monkeypatch,
                                                         caplog):
    controller.closing = True
    controller.batches.on_download_complete(_done(1, 1))
    monkeypatch.setattr(state, "flush_pending", lambda *a, **k: False)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        controller.shutdown()
    assert ("1 chapter(s) finished downloading while closing; their files are "
            "saved but that was not recorded") in [r.getMessage() for r in caplog.records]
