"""Downloads page behavior tests."""

from __future__ import annotations

import threading

import pytest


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

    class _Timer:
        """Records the delay a completion starts; fired by the test."""
        def __init__(self, parent):
            self.parent, self.single, self.interval = parent, None, None
            self.slots, self.started, self.deleted = [], False, False
            self.timeout = types.SimpleNamespace(connect=self.slots.append)
            later.append(self)

        def setSingleShot(self, on):
            self.single = on

        def setInterval(self, ms):
            self.interval = ms

        def start(self):
            self.started = True

        def deleteLater(self):
            self.deleted = True

        def __call__(self):
            for slot in list(self.slots):
                slot()

    monkeypatch.setattr(downloads_mod, "QTimer", _Timer)
    page = app_window._pages["downloads"]
    _publish(app_window, qapp, "download_started", task_id="M:1", title="M",
             chapter="1")
    _publish(app_window, qapp, "download_complete", task_id="M:1", title="M",
             chapter="1", path=None)
    assert _row(page)[0] == "saved"
    # One 2 s single shot per completion, owned by the page.
    assert (later[0].parent, later[0].single, later[0].interval,
            later[0].started) == (page, True, 2000, True)
    # Asked for again within the 2 s before the move.
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test")
    later[0]()
    assert later[0].deleted   # a fired timer goes away
    assert _row(page)[0] == "queued"
    assert page._completed_widgets == []
    # A completion nobody restarted moves as before.
    _publish(app_window, qapp, "download_started", task_id="M:2", title="M",
             chapter="2")
    _publish(app_window, qapp, "download_complete", task_id="M:2", title="M",
             chapter="2", path=None)
    assert later[1] is not later[0] and later[1].parent is page
    later[1]()
    assert "M:2" not in page._active_items
    assert len(page._completed_widgets) == 1
    page._run_refresh()
    assert page._tab_buttons["completed"].text() == "Completed  1"


def test_a_saved_row_moves_after_its_delay_and_never_on_a_deleted_page(
        theme, qapp, qtbot, retire_window):
    from memanga.gui.app import MeMangaApp

    window = MeMangaApp()
    page = window._pages["downloads"]
    _publish(window, qapp, "download_started", task_id="M:1", title="M",
             chapter="1")
    _publish(window, qapp, "download_complete", task_id="M:1", title="M",
             chapter="1", path=None)
    assert _row(page)[0] == "saved"
    # On a live page the delay still moves the row.
    qtbot.wait(2500)
    assert "M:1" not in page._active_items
    assert len(page._completed_widgets) == 1

    _publish(window, qapp, "download_started", task_id="M:2", title="M",
             chapter="2")
    _publish(window, qapp, "download_complete", task_id="M:2", title="M",
             chapter="2", path=None)
    assert _row(page, "M:2")[0] == "saved"
    assert retire_window(window) is True
    # The page is gone before its delay ends: the move is not called.
    with qtbot.capture_exceptions() as raised:
        qtbot.wait(2500)
    assert raised == []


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


# ── Admission counts, attempts, Retry failed ────────────────────────────


def _chapters(*numbers):
    import types
    return [types.SimpleNamespace(number=n, title="", url=f"https://x/c/{n}",
                                  source="x.test", is_backup=False)
            for n in numbers]


def _toasts(monkeypatch):
    import memanga.gui.pages.downloads as downloads_mod
    toasts = []
    monkeypatch.setattr(downloads_mod, "Toast",
                        lambda parent, msg, **k: toasts.append(msg))
    return toasts


def test_admission_says_what_really_happened(app_window, qapp, monkeypatch):
    # 300 listed; 2 were saved (the selection already left them out);
    # 5 of the selected are queued already.
    import threading
    toasts = _toasts(monkeypatch)
    page = app_window._pages["downloads"]
    manga = {"title": "M", "mode": "manual", "source": "x.test", "url": "u"}
    numbers = [str(n) for n in range(3, 301)]
    pending = {f"M:{n}" for n in numbers[:5]}
    for task_id in pending:
        app_window.worker._cancel_flags[task_id] = threading.Event()
    admitted = []

    def download_chapter(**kw):
        task_id = f"M:{kw['chapter'].number}"
        if task_id in pending:
            return None
        admitted.append(task_id)
        return task_id

    monkeypatch.setattr(app_window.worker, "download_chapter", download_chapter)
    page._on_check_complete({"results": [{
        "manga": manga, "chapters": _chapters(*numbers), "all_chapters": [],
        "listed": 300, "saved": 2}], "queue_all": True})
    assert len(admitted) == 293
    assert toasts == ["Queued 293 chapter(s). 5 already in the queue, "
                      "2 already saved."]


def test_second_identical_request_is_only_already_queued(
        app_window, qapp, monkeypatch):
    import threading
    toasts = _toasts(monkeypatch)
    page = app_window._pages["downloads"]
    manga = {"title": "M", "mode": "manual", "source": "x.test", "url": "u"}
    for n in ("1", "2"):
        app_window.worker._cancel_flags[f"M:{n}"] = threading.Event()
    monkeypatch.setattr(app_window.worker, "download_chapter", lambda **kw: None)
    batches = []
    monkeypatch.setattr(app_window, "add_batch_member",
                        lambda *a: batches.append(a))
    page._on_check_complete({"results": [{
        "manga": manga, "chapters": _chapters("1", "2"), "all_chapters": [],
        "listed": 2, "saved": 0}], "queue_all": True})
    assert toasts == ["Nothing new to queue. 2 already in the queue."]
    assert batches == []   # nothing admitted, nothing owned


def test_admission_reads_per_manga_not_per_chapter(app_window, qapp, monkeypatch):
    import memanga.email_settings as email_settings
    _toasts(monkeypatch)
    page = app_window._pages["downloads"]
    state = app_window.app_state
    reads, kindle = [], []
    real_downloaded = state.get_downloaded_chapters
    monkeypatch.setattr(state, "get_downloaded_chapters",
                        lambda title: reads.append(title) or real_downloaded(title))
    real_kindle = email_settings.kindle_delivery_settings
    monkeypatch.setattr(email_settings, "kindle_delivery_settings",
                        lambda cfg, manga: kindle.append(1) or real_kindle(cfg, manga))
    monkeypatch.setattr(app_window.worker, "download_chapter", lambda **kw: None)
    results = [{"manga": {"title": t, "mode": "manual", "source": "x.test",
                          "url": "u"},
                "chapters": _chapters(*[str(n) for n in range(1, 51)]),
                "all_chapters": []} for t in ("A", "B")]
    page._on_check_complete({"results": results, "queue_all": True})
    assert sorted(reads) == ["A", "B"] and len(kindle) == 2


def test_retry_failed_admission_queues_saved_chapters(
        app_window, qapp, monkeypatch):
    toasts = _toasts(monkeypatch)
    page = app_window._pages["downloads"]
    app_window.app_state.add_downloaded_chapter("M", "2")   # old copy kept
    queued = []
    monkeypatch.setattr(app_window.worker, "download_chapter",
                        lambda **kw: queued.append(kw["chapter"].number)
                        or f"M:{kw['chapter'].number}")
    page._on_check_complete({"results": [{
        "manga": {"title": "M", "mode": "manual", "source": "x.test", "url": "u"},
        "chapters": _chapters("2", "7"), "all_chapters": [], "listed": 9,
        "not_listed": 1}], "queue_all": True, "retry_failed": True})
    assert queued == ["2", "7"]
    assert toasts == ["Retrying 2 failed chapter(s). 1 not listed by the source."]


@pytest.mark.parametrize("name, extra", [
    ("download_progress", {"current": 1, "total": 1}),
    ("download_complete", {"title": "M", "chapter": "1", "path": None}),
    ("download_error", {"title": "M", "chapter": "1", "error": "boom"}),
    ("download_cancelled", {}),
])
def test_older_attempt_events_leave_the_new_row(app_window, qapp, name, extra):
    page = app_window._pages["downloads"]
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test", attempt=3)
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test", attempt=4)
    _publish(app_window, qapp, name, task_id="M:1", attempt=3, **extra)
    assert _row(page) == ("queued", "Waiting", 0)
    assert page._active_items["M:1"].attempt_id == 4


def test_retry_failed_button_follows_the_records(app_window, qapp, monkeypatch):
    toasts = _toasts(monkeypatch)
    page = app_window._pages["downloads"]
    page._run_refresh()
    assert page._retry_failed_btn.isHidden()
    app_window.config.set("manga", [
        {"title": "M", "source": "x.test", "url": "u"},
        {"title": "N", "source": "x.test", "url": "u"}])
    state = app_window.app_state
    state.add_failed_chapter("M", "2", "x.test", "boom")
    state.add_failed_chapter("M", "7", "x.test", "boom")
    state.add_failed_chapter("Gone", "1", "x.test", "boom")   # not in library
    page._run_refresh()
    assert not page._retry_failed_btn.isHidden()
    assert page._retry_failed_btn.text().strip() == "Retry failed (2)"
    assert page._retry_failed_btn.accessibleName() == "Retry failed chapters"
    calls = []
    monkeypatch.setattr(app_window.worker, "check_updates",
                        lambda manga_list, *a, **kw: calls.append((manga_list, kw)))
    page._retry_failed()
    page._retry_failed()   # a second click while it runs does nothing
    [(manga_list, kw)] = calls
    assert [m["title"] for m in manga_list] == ["M"]
    assert kw["only_failed"] is True and kw["queue_all"] is True
    assert kw["force"] is True
    page._run_refresh()
    assert not page._retry_failed_btn.isEnabled()
    assert toasts == ["Checking failed chapters..."]
    # The check ends (here: offline) and the button is offered again.
    page._on_check_complete({"results": [], "errors": 1, "queue_all": True,
                             "retry_failed": True})
    page._run_refresh()
    assert page._retry_failed_btn.isEnabled()


# ── Header layout, again-count wording, rows shown in groups ─────────────


def test_redownload_names_only_saved_chapters_as_again(
        app_window, qapp, monkeypatch):
    toasts = _toasts(monkeypatch)
    page = app_window._pages["downloads"]
    state = app_window.app_state
    state.add_downloaded_chapter("M", "1")   # chapter 3 was never saved
    reads = []
    real_downloaded = state.get_downloaded_chapters
    monkeypatch.setattr(state, "get_downloaded_chapters",
                        lambda title: reads.append(title) or real_downloaded(title))
    monkeypatch.setattr(app_window.worker, "download_chapter",
                        lambda **kw: f"M:{kw['chapter'].number}")
    page._on_check_complete({"results": [{
        "manga": {"title": "M", "mode": "manual", "source": "x.test", "url": "u"},
        "chapters": _chapters("1", "3"), "all_chapters": [], "listed": 2}],
        "queue_all": True, "redownload": True})
    assert toasts == ["Queued 2 chapter(s), 1 to download again."]
    assert reads == ["M"]


def test_header_keeps_its_title_whole_with_the_widest_controls(app_window, qapp):
    page = app_window._pages["downloads"]
    app_window.resize(1100, 750)   # the default window
    app_window.show()
    app_window.show_page("downloads")
    qapp.processEvents()
    title_row = [page._title_label, page._pause_all_btn, page._cancel_all_btn]
    before = [w.geometry() for w in title_row]
    # Widest labels, and a count with four digits.
    page._pause_all_btn.setText("  Resume all")
    page._cancel_all_btn.setText("  Clear failed")
    page._retry_failed_btn.setText("  Retry failed (9999)")
    page._retry_failed_btn.setVisible(True)
    qapp.processEvents()
    # Retry failed sits in the tab row, not the title row.
    assert page._tab_bar.indexOf(page._retry_failed_btn) >= 0
    assert page._title_row.indexOf(page._retry_failed_btn) == -1
    # The title gets its full width and every control at least its minimum.
    assert page._title_label.width() >= page._title_label.sizeHint().width()
    for button in (page._pause_all_btn, page._cancel_all_btn,
                   page._retry_failed_btn):
        assert button.width() >= button.minimumSizeHint().width()
    header = page._title_label.parentWidget()
    assert page._title_row.minimumSize().width() <= header.width()
    # Showing or hiding the button moves nothing in the title row.
    page._pause_all_btn.setText("  Pause all")
    page._cancel_all_btn.setText("  Cancel all")
    page._retry_failed_btn.setVisible(False)
    qapp.processEvents()
    assert [w.geometry() for w in title_row] == before


def test_new_rows_wait_hidden_and_show_together(app_window, qapp):
    page = app_window._pages["downloads"]
    for n in ("1", "2", "3"):
        _publish(app_window, qapp, "download_queued", task_id=f"M:{n}",
                 title="M", chapter=n, source="a.test")
    rows = [page._active_items[f"M:{n}"] for n in ("1", "2", "3")]
    assert all(row.isHidden() for row in rows)
    # Events still reach a row that is not shown yet.
    _publish(app_window, qapp, "download_error", task_id="M:2", title="M",
             chapter="2", error="boom")
    assert rows[1].state == "failed"
    page._run_refresh()
    assert not any(row.isHidden() for row in rows)
    assert page._pending_rows == []
    assert page._active_layout.isEnabled() and page._active_content.updatesEnabled()
    shown = [page._active_layout.itemAt(i).widget()
             for i in range(page._active_layout.count())]
    assert [w for w in shown if w in rows] == rows   # arrival order


def test_removed_or_replaced_rows_are_never_shown(app_window, qapp):
    page = app_window._pages["downloads"]
    _publish(app_window, qapp, "download_queued", task_id="M:1", title="M",
             chapter="1", source="a.test")
    _publish(app_window, qapp, "download_queued", task_id="M:2", title="M",
             chapter="2", source="a.test")
    cancelled, replaced = page._active_items["M:1"], page._active_items["M:2"]
    shown = []
    cancelled.show = lambda: shown.append("M:1")
    replaced.show = lambda: shown.append("M:2 old")
    _publish(app_window, qapp, "download_cancelled", task_id="M:1")
    # A new row for chapter 2 replaces the pending one.
    page._remove_row("M:2")
    _publish(app_window, qapp, "download_queued", task_id="M:2", title="M",
             chapter="2", source="a.test")
    new = page._active_items["M:2"]
    page._run_refresh()
    assert shown == [] and not new.isHidden()
    assert "M:1" not in page._active_items and page._pending_rows == []


def test_a_row_that_fails_to_show_stays_pending_and_the_list_recovers(
        app_window, qapp):
    page = app_window._pages["downloads"]
    for n in ("1", "2", "3"):
        _publish(app_window, qapp, "download_queued", task_id=f"M:{n}",
                 title="M", chapter=n, source="a.test")
    first, broken, last = (page._active_items[f"M:{n}"] for n in ("1", "2", "3"))

    def fail():
        raise RuntimeError("cannot show")

    broken.show = fail
    page._run_refresh()
    # Not claimed shown, not lost: retried by the next refresh.
    assert not first.isHidden()
    assert page._pending_rows == [broken, last]
    assert page._active_layout.isEnabled() and page._active_content.updatesEnabled()
    del broken.show
    page._run_refresh()
    assert not broken.isHidden() and not last.isHidden()
    assert page._pending_rows == []


@pytest.mark.parametrize("extra", [
    {},                        # Download all / from chapter
    {"retry_failed": True},    # Retry failed
])
def test_sidebar_counts_the_queue_after_an_explicit_request(
        app_window, qapp, monkeypatch, extra):
    # Paused: nothing completes and no page changes, so only the admission
    # can bring the Downloads badge up to date. No notification is added.
    monkeypatch.setattr(app_window.worker, "network", None)
    app_window.worker.pause_all()
    page = app_window._pages["downloads"]
    badge = app_window._sidebar._buttons["downloads"]._badge
    notes_before = len(app_window.app_state.get("notifications", []))
    data = {"results": [{
        "manga": {"title": "M", "mode": "manual", "source": "x.test", "url": "u"},
        "chapters": _chapters("1", "2", "3"), "all_chapters": [], "listed": 3}],
        "queue_all": True, **extra}
    # As the event bus delivers it: the sidebar's own check refresh first.
    app_window.events.publish("check_complete", data)
    for _ in range(5):
        app_window.events.poll()
        qapp.processEvents()
    assert len(app_window.worker._download_queue) == 3
    assert badge.text() == "3"
    notes = app_window.app_state.get("notifications", [])
    assert len(notes) == notes_before
    assert not any("new chapter" in n["message"] for n in notes)
