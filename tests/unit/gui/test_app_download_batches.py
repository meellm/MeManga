"""Download batches: one request's admitted attempts end in one summary;
an older attempt's events change nothing."""

from __future__ import annotations

import pytest


def _batch(app, *members, label="M"):
    batch_id = app.begin_download_batch()
    for task_id, attempt in members:
        app.add_batch_member(batch_id, task_id, attempt)
    app.end_download_batch(batch_id, label)
    return batch_id


def _done(n, attempt, **extra):
    return {"task_id": f"M:{n}", "title": "M", "chapter": str(n), "path": "",
            "attempt": attempt, **extra}


def _failed(n, attempt, error="HTTP 404"):
    return {"task_id": f"M:{n}", "title": "M", "chapter": str(n),
            "error": error, "attempt": attempt}


def _notes(app):
    return [n["message"] for n in app.app_state.get("notifications", [])]


@pytest.fixture
def app(app_window):
    return app_window


def test_one_summary_one_detailed_error_no_per_chapter_entries(app):
    _batch(app, *[(f"M:{n}", n) for n in range(1, 6)])
    for n in range(1, 5):
        app._on_download_complete(_done(n, n))
    app._on_download_error(_failed(5, 5))
    notes = _notes(app)
    assert not any(m.startswith("Downloaded") for m in notes)
    assert sum(m.startswith("Failed: M") for m in notes) == 1
    assert notes.count("M: 4 saved, 1 failed") == 1
    assert app._download_batches == {} and app._batch_of == {}


def test_failures_past_five_are_counted_not_listed(app):
    _batch(app, *[(f"M:{n}", n) for n in range(1, 8)])
    for n in range(1, 8):
        app._on_download_error(_failed(n, n))
    notes = _notes(app)
    assert sum(m.startswith("Failed: M") for m in notes) == 5
    [summary] = [m for m in notes if m.startswith("M: ")]
    assert summary.startswith("M: 7 failed (2 failure(s) without")


def test_all_cancelled_posts_nothing(app):
    _batch(app, ("M:1", 1), ("M:2", 2))
    before = _notes(app)
    app._on_download_cancelled({"task_id": "M:1", "attempt": 1})
    app._on_download_cancelled({"task_id": "M:2", "attempt": 2})
    assert _notes(app) == before
    assert app._download_batches == {}


def test_deferral_is_not_the_end(app):
    _batch(app, ("M:1", 1), ("M:2", 2))
    app._on_download_complete(_done(1, 1))
    # Chapter 2 was deferred: queued again under the same attempt.
    app._note_attempt({"task_id": "M:2", "attempt": 2})
    assert not any(m.startswith("M: ") for m in _notes(app))
    app._on_download_complete(_done(2, 2))
    assert _notes(app).count("M: 2 saved") == 1


def test_a_terminal_event_counts_once(app):
    _batch(app, ("M:1", 1), ("M:2", 2))
    app._on_download_complete(_done(1, 1))
    app._on_download_complete(_done(1, 1))
    app._on_download_complete(_done(2, 2))
    assert _notes(app).count("M: 2 saved") == 1


def test_single_chapter_keeps_its_ordinary_notification(app):
    _batch(app, ("M:1", 1))
    app._on_download_complete(_done(1, 1))
    assert _notes(app).count("Downloaded M Ch. 1") == 1


def test_older_attempt_changes_no_batch_badge_or_notification(app):
    app.config.set("manga", [{"title": "M", "mode": "auto",
                              "source": "mock.test", "url": "u"}])
    app.app_state.set_new_chapters("M", 1)
    app.register_new_chapter_batch("M", task_ids=["M:1"])
    _batch(app, ("M:1", 2))
    app._note_attempt({"task_id": "M:1", "attempt": 2})
    before = _notes(app)
    # The cancelled attempt 1 still reports, after attempt 2 was queued.
    app._on_download_complete(_done(1, 1))
    app._on_download_error(_failed(1, 1))
    app._on_download_cancelled({"task_id": "M:1", "attempt": 1})
    assert _notes(app) == before
    assert app.app_state.get_new_chapters("M") == 1
    assert app._batch_of == {("M:1", 2): next(iter(app._download_batches))}
    app._on_download_complete(_done(1, 2))
    assert app.app_state.get_new_chapters("M") == 0
    assert _notes(app).count("Downloaded M Ch. 1") == 1


def test_terminal_event_before_its_attempt_is_added(app):
    # A caller whose download ends before it can add the attempt.
    batch_id = app.begin_download_batch()
    app._on_download_complete(_done(1, 1))
    app.add_batch_member(batch_id, "M:1", 1)
    app.end_download_batch(batch_id, "M")
    assert app._download_batches == {} and app._batch_of == {}
    assert _notes(app).count("Downloaded M Ch. 1") == 1


def test_an_attempt_has_one_owner(app):
    first = app.begin_download_batch()
    app.add_batch_member(first, "M:1", 1)
    app.add_batch_member(first, "M:2", 2)
    app.end_download_batch(first, "M")
    second = app.begin_download_batch()
    app.add_batch_member(second, "M:1", 1)   # duplicate: stays with first
    app.end_download_batch(second, "M")
    assert second not in app._download_batches
    app._on_download_complete(_done(1, 1))
    app._on_download_complete(_done(2, 2))
    assert _notes(app).count("M: 2 saved") == 1


def _auto_badge(app, pending=("M:1",), count=1):
    app.config.set("manga", [{"title": "M", "mode": "auto",
                              "source": "mock.test", "url": "u"}])
    app.app_state.set_new_chapters("M", count)
    app.register_new_chapter_batch("M", task_ids=list(pending))


def test_old_attempt_settles_its_own_batch_not_the_replacement(app):
    old = _batch(app, ("M:1", 1), ("M:2", 2))
    app._on_download_complete(_done(2, 2))
    # Chapter 1 is asked for again; its replacement belongs to a new
    # batch and the badge now waits for the replacement.
    _auto_badge(app)
    new = _batch(app, ("M:1", 3))
    # The old attempt still reports its end, after the replacement exists.
    app._on_download_cancelled({"task_id": "M:1", "attempt": 1})
    assert old not in app._download_batches          # settled, not leaked
    assert _notes(app).count("M: 1 saved") == 1      # its own summary
    assert new in app._download_batches              # replacement untouched
    assert app.app_state.get_new_chapters("M") == 1  # badge untouched
    app._on_download_complete(_done(1, 3))
    assert app._download_batches == {} and app._batch_of == {}
    assert _notes(app).count("Downloaded M Ch. 1") == 1
    assert app.app_state.get_new_chapters("M") == 0


def test_repeat_after_the_batch_is_gone_does_nothing(app):
    app.config.set("manga", [{"title": "M", "mode": "manual",
                              "source": "mock.test", "url": "u"}])
    app.app_state.set_new_chapters("M", 2)
    _batch(app, ("M:1", 1))
    app._on_download_complete(_done(1, 1))
    assert app._download_batches == {}
    app._on_download_complete(_done(1, 1))
    app._on_download_error(_failed(1, 1))
    notes = _notes(app)
    assert notes.count("Downloaded M Ch. 1") == 1
    assert not any(m.startswith("Failed: M") for m in notes)
    assert app.app_state.get_new_chapters("M") == 1   # one decrement only


def test_early_success_in_a_multi_chapter_batch_only_in_the_summary(app):
    batch_id = app.begin_download_batch()
    app._on_download_complete(_done(1, 1))   # ends before it is added
    app.add_batch_member(batch_id, "M:1", 1)
    app.add_batch_member(batch_id, "M:2", 2)
    app.end_download_batch(batch_id, "M")
    app._on_download_complete(_done(2, 2))
    notes = _notes(app)
    assert not any(m.startswith("Downloaded") for m in notes)
    assert notes.count("M: 2 saved") == 1


def test_lone_download_ending_during_an_admission_keeps_its_notification(app):
    batch_id = app.begin_download_batch()
    app.add_batch_member(batch_id, "M:1", 1)
    app._on_download_complete(_done(9, 9))   # a Detail download, no batch
    assert not any(m.startswith("Downloaded") for m in _notes(app))
    app.end_download_batch(batch_id, "M")
    assert _notes(app).count("Downloaded M Ch. 9") == 1


def test_replacement_admitted_before_its_events_protects_the_badge(app):
    _auto_badge(app)
    _batch(app, ("M:1", 5))   # admitted; its queued event not seen yet
    before = _notes(app)
    app._on_download_complete(_done(1, 4))   # the older attempt ends
    assert _notes(app) == before
    assert app.app_state.get_new_chapters("M") == 1


def test_ended_attempts_are_bounded(app, monkeypatch):
    monkeypatch.setattr(app, "_ENDED_ATTEMPTS_KEPT", 3)
    for n in range(1, 6):
        app._on_download_cancelled({"task_id": f"M:{n}", "attempt": n})
    assert list(app._ended_attempts) == [("M:3", 3), ("M:4", 4), ("M:5", 5)]


def test_events_without_an_attempt_keep_their_old_handling(app):
    # Older callers and test doubles: each event is handled on its own.
    app._on_download_complete({"task_id": "M:1", "title": "M",
                               "chapter": "1", "path": ""})
    app._on_download_complete({"task_id": "M:1", "title": "M",
                               "chapter": "1", "path": ""})
    assert _notes(app).count("Downloaded M Ch. 1") == 2
