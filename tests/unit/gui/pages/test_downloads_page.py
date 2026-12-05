"""Downloads page behavior tests."""

from __future__ import annotations

import threading


def _queue_fake_download(app_window, tid="sim-47"):
    app_window.worker._cancel_flags[tid] = threading.Event()
    fake = {
        "task_id": tid,
        "manga": {"title": "T"},
        "chapter": type("C", (), {"number": "1"})(),
        "output_dir": "/tmp",
        "output_format": "pdf",
        "state": None,
        "kindle_cfg": None,
        "naming_template": None,
        "cancel": app_window.worker._cancel_flags[tid],
    }
    app_window.worker._download_queue.append(fake)
    app_window.events.publish(
        "download_queued",
        {"task_id": tid, "title": "T", "chapter": "1"},
    )


def test_cancel_all_disabled_when_empty(app_window, qapp):
    app_window.show_page("downloads")
    qapp.processEvents()
    page = app_window._pages["downloads"]
    assert len(page._active_items) == 0
    assert page._cancel_all_btn.isEnabled() is False

    _queue_fake_download(app_window)
    app_window.events.poll()
    qapp.processEvents()
    page._run_refresh()   # the coalesced refresh, without waiting for it
    assert page._cancel_all_btn.isEnabled() is True

    page._cancel_all()
    app_window.events.poll()
    qapp.processEvents()
    page._run_refresh()
    assert len(page._active_items) == 0
    assert page._cancel_all_btn.isEnabled() is False


def test_cancel_all_noop_when_empty(app_window, qapp, monkeypatch):
    import memanga.gui.pages.downloads as downloads_mod

    toasts = []
    monkeypatch.setattr(
        downloads_mod, "Toast", lambda *a, **k: toasts.append((a, k))
    )
    cancelled = []
    app_window.events.subscribe("download_cancelled", cancelled.append)

    page = app_window._pages["downloads"]
    assert len(page._active_items) == 0
    page._cancel_all()
    app_window.events.poll()
    qapp.processEvents()

    assert toasts == []
    assert cancelled == []


def test_cancel_all_confirms_when_cancelling(app_window, qapp, monkeypatch):
    import memanga.gui.pages.downloads as downloads_mod

    toasts = []
    monkeypatch.setattr(
        downloads_mod, "Toast", lambda parent, msg, **k: toasts.append(msg)
    )

    _queue_fake_download(app_window)
    app_window.events.poll()
    qapp.processEvents()

    page = app_window._pages["downloads"]
    page._cancel_all()
    app_window.events.poll()
    qapp.processEvents()

    assert len(app_window.worker._download_queue) == 0
    assert toasts == ["Cancelled all downloads"]


def test_cancel_all_drops_queued_flags(app_window, qapp, monkeypatch):
    # Queued chapters never run, so nothing else would drop their flags.
    import memanga.gui.pages.downloads as downloads_mod
    monkeypatch.setattr(downloads_mod, "Toast", lambda *a, **k: None)
    _queue_fake_download(app_window)
    app_window.events.poll()
    qapp.processEvents()
    app_window._pages["downloads"]._cancel_all()
    assert "sim-47" not in app_window.worker.active_tasks


def test_stopped_source_turns_the_button_into_resume(app_window, qapp,
                                                     monkeypatch):
    # A source that kept asking us to wait is stopped; with nothing paused
    # the button resumes it instead of pausing everything.
    import memanga.gui.pages.downloads as downloads_mod
    monkeypatch.setattr(downloads_mod, "Toast", lambda *a, **k: None)
    page = app_window._pages["downloads"]
    worker = app_window.worker
    resumed = []
    monkeypatch.setattr(worker, "held_sources", lambda: {
        "a.test": {"host": "img.a.test", "seconds": 120, "stopped": True,
                   "waiting": 4}})
    monkeypatch.setattr(worker, "resume_all", lambda: resumed.append(1))
    app_window.events.publish("source_hold", {
        "source": "a.test", "host": "img.a.test", "seconds": 120,
        "waiting": 4, "stopped": True})
    app_window.events.poll()
    qapp.processEvents()
    # The label is derived from the worker's holds by the coalesced refresh.
    page._run_refresh()
    assert page._pause_all_btn.text().strip() == "Resume all"
    assert not worker.is_paused()
    page._toggle_pause_all()
    assert resumed == [1]
    assert page._pause_all_btn.text().strip() == "Pause all"
    assert not worker.is_paused()


def test_history_shows_kindle_and_deletion_status(app_window, qapp):
    # Issue #338: History says which chapters went to the Kindle and
    # which of those had their local copy deleted afterwards.
    from PySide6.QtWidgets import QLabel

    state = app_window.app_state
    state.add_download_history("Kept", "1", "pdf", "/x/k.pdf", 1.0)
    state.add_download_history("Sent", "2", "pdf", "/x/s.pdf", 1.0, True)
    state.add_download_history("Gone", "3", "pdf", "/x/g.pdf", 1.0, True,
                               deleted_after_send=True)

    app_window.show_page("downloads")
    page = app_window._pages["downloads"]
    page._switch_tab("history")
    qapp.processEvents()

    labels = page._history_content.findChildren(QLabel, "history_delivery")
    # Newest first.
    assert [lbl.text() for lbl in labels] == ["Sent · deleted", "Sent", ""]
    assert [lbl.toolTip() for lbl in labels] == [
        "Sent to Kindle; local copy deleted", "Sent to Kindle", ""]
    assert labels[0].accessibleName() == "Sent to Kindle; local copy deleted"


# ── Row states, dismiss/clear, coalesced refresh ────────────────────────


def _publish(app_window, qapp, name, **data):
    app_window.events.publish(name, data)
    app_window.events.poll()
    qapp.processEvents()


def _row(page, tid="M:1"):
    item = page._active_items[tid]
    return item.state, item._status_label.text(), item._progress.value()


def test_queued_again_shows_waiting_without_old_pages(app_window, qapp):
    page = app_window._pages["downloads"]
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test")
    _publish(app_window, qapp, "download_started", task_id="M:1", title="M",
             chapter="1")
    assert _row(page) == ("running", "Downloading", 0)
    _publish(app_window, qapp, "download_progress", task_id="M:1",
             current=1, total=1)
    assert _row(page) == ("running", "1/1 pages", 100)
    # Deferred: back in the queue.
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test")
    assert _row(page) == ("queued", "Waiting", 0)
    assert page._active_items["M:1"].source_key == "a.test"


def test_failed_row_queued_again_has_no_error(app_window, qapp):
    page = app_window._pages["downloads"]
    _publish(app_window, qapp, "download_started", task_id="M:1", title="M",
             chapter="1")
    _publish(app_window, qapp, "download_error", task_id="M:1", title="M",
             chapter="1", error="HTTP 503")
    assert _row(page)[0] == "failed"
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test")
    _publish(app_window, qapp, "download_started", task_id="M:1", title="M",
             chapter="1")
    item = page._active_items["M:1"]
    assert _row(page) == ("running", "Downloading", 0)
    assert item._status_label.toolTip() == ""


def test_failed_redownload_row_says_the_copy_is_kept(app_window, qapp):
    page = app_window._pages["downloads"]
    app_window.app_state.add_downloaded_chapter("M", "1")
    _publish(app_window, qapp, "download_started", task_id="M:1", title="M",
             chapter="1")
    _publish(app_window, qapp, "download_error", task_id="M:1", title="M",
             chapter="1", error="HTTP 404")
    assert _row(page)[1].endswith(" · existing copy kept")


def test_failed_rows_dismiss_and_clear_keep_their_records(
        app_window, qapp, monkeypatch):
    import memanga.gui.pages.downloads as downloads_mod
    toasts = []
    monkeypatch.setattr(downloads_mod, "Toast",
                        lambda parent, msg, **k: toasts.append(msg))
    cancels = []
    monkeypatch.setattr(app_window.worker, "cancel_download", cancels.append)
    page = app_window._pages["downloads"]
    state = app_window.app_state
    for n in ("1", "2"):
        state.add_failed_chapter("M", n, "a.test", "HTTP 404")
        _publish(app_window, qapp, "download_started", task_id=f"M:{n}",
                 title="M", chapter=n)
        _publish(app_window, qapp, "download_error", task_id=f"M:{n}",
                 title="M", chapter=n, error="HTTP 404")
    page._run_refresh()
    # Failed rows are not work in progress.
    assert page._meta_label.text() == "2 failed"
    assert page._cancel_all_btn.text().strip() == "Clear failed"
    assert page._cancel_all_btn.isEnabled()
    assert page._tab_buttons["active"].text() == "Active"
    # "x" on a failed row dismisses it; nothing is sent to the worker.
    page._cancel_download("M:1")
    assert "M:1" not in page._active_items and cancels == []
    page._cancel_all()
    assert page._active_items == {}
    assert toasts == ["Cleared 1 failed row(s). Their records are kept."]
    assert set(state.get_failed_chapters("M")) == {"1", "2"}


def test_live_work_keeps_cancel_all(app_window, qapp, monkeypatch):
    page = app_window._pages["downloads"]
    calls = []
    monkeypatch.setattr(app_window.worker, "cancel_all",
                        lambda: calls.append(1) or (["M:2"], []))
    _publish(app_window, qapp, "download_started", task_id="M:1", title="M",
             chapter="1")
    _publish(app_window, qapp, "download_error", task_id="M:1", title="M",
             chapter="1", error="x")
    _publish(app_window, qapp, "download_queued", task_id="M:2", title="M",
             chapter="2", source="a.test")
    page._run_refresh()
    assert page._meta_label.text() == "1 waiting  ·  1 failed"
    assert page._cancel_all_btn.text().strip() == "Cancel all"
    page._cancel_all()
    assert calls == [1]
    assert "M:1" in page._active_items   # the failed row is not cleared


def test_held_and_stopped_rows_follow_the_worker(app_window, qapp, monkeypatch):
    page = app_window._pages["downloads"]
    holds = {}
    monkeypatch.setattr(app_window.worker, "held_sources", lambda: holds)
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test")
    _publish(app_window, qapp, "download_queued", task_id="B:1", title="B",
             chapter="1", source="b.test")
    holds["a.test"] = {"host": "img.a.test", "stopped": False, "seconds": 120,
                       "waiting": 1}
    page._run_refresh()
    assert _row(page) == ("held", "Waiting · img.a.test asked to wait", 0)
    assert _row(page, "B:1") == ("queued", "Waiting", 0)
    assert page._meta_label.text() == "1 waiting  ·  1 held"
    holds["a.test"]["stopped"] = True
    page._run_refresh()
    assert _row(page) == ("stopped", "Stopped · img.a.test asked to wait", 0)
    assert page._pause_all_btn.text().strip() == "Resume all"
    holds.clear()
    page._run_refresh()
    assert _row(page) == ("queued", "Waiting", 0)
    assert page._pause_all_btn.text().strip() == "Pause all"


def test_many_events_cost_one_refresh(app_window, qapp, monkeypatch):
    page = app_window._pages["downloads"]
    state = app_window.app_state
    reads = []
    real_get = state.get

    def counting_get(key, *a, **k):
        if key == "download_history":
            reads.append(1)
        return real_get(key, *a, **k)

    monkeypatch.setattr(state, "get", counting_get)
    for n in range(300):
        app_window.events.publish("download_queued", {
            "task_id": f"M:{n}", "title": "M", "chapter": str(n),
            "source": "a.test"})
    for _ in range(10):   # the bus hands out 50 events per poll
        app_window.events.poll()
    assert len(page._active_items) == 300
    # No refresh ran inside the 300 handlers; one is pending.
    assert reads == [] and page._refresh_timer.isActive()
    from PySide6.QtTest import QTest
    QTest.qWait(page.REFRESH_MS + 300)
    assert reads == [1]
    assert not page._refresh_timer.isActive()
    assert page._tab_buttons["active"].text() == "Active  300"


def test_completion_timer_does_not_move_a_restarted_row(
        app_window, qapp, monkeypatch):
    import types
    import memanga.gui.pages.downloads as downloads_mod
    later = []
    monkeypatch.setattr(downloads_mod, "QTimer", types.SimpleNamespace(
        singleShot=lambda ms, fn: later.append(fn)))
    page = app_window._pages["downloads"]
    _publish(app_window, qapp, "download_started", task_id="M:1", title="M",
             chapter="1")
    _publish(app_window, qapp, "download_complete", task_id="M:1", title="M",
             chapter="1", path=None)
    assert _row(page)[0] == "saved"
    # Asked for again within the 2 s before the move.
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test")
    later[0]()
    assert _row(page)[0] == "queued"
    assert page._completed_widgets == []
    # A completion nobody restarted moves as before.
    _publish(app_window, qapp, "download_started", task_id="M:2", title="M",
             chapter="2")
    _publish(app_window, qapp, "download_complete", task_id="M:2", title="M",
             chapter="2", path=None)
    later[1]()
    assert "M:2" not in page._active_items
    assert len(page._completed_widgets) == 1
    page._run_refresh()
    assert page._tab_buttons["completed"].text() == "Completed  1"


def test_cancel_of_an_earlier_attempt_keeps_the_new_row(
        app_window, qapp, monkeypatch):
    page = app_window._pages["downloads"]
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test")
    monkeypatch.setattr(app_window.worker, "is_pending", lambda tid: True)
    _publish(app_window, qapp, "download_cancelled", task_id="M:1")
    assert _row(page)[0] == "queued"
    monkeypatch.setattr(app_window.worker, "is_pending", lambda tid: False)
    _publish(app_window, qapp, "download_cancelled", task_id="M:1")
    assert "M:1" not in page._active_items
