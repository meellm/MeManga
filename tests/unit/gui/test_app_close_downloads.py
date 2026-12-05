"""Closing with download work.

The question comes first, and keeping the downloads (the default) leaves
everything as it was. Stopping drops the waiting list without a trace,
waits for running chapters and for jobs that may write the state, handles
their events, and only then saves for the last time. Nothing pops up and
nothing new is queued while closing; real outcomes are still recorded.

Chapter downloads go through the real worker and chapter pipeline; only
the page download is a stand-in that waits on a gate per chapter, then
writes its file (a chapter past its last cancel check) or stops at the
cancel. The question, the unsaved-changes prompt and warnings are
recorded instead of shown. Every wait is bounded.
"""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

TITLE = "Close Test"
MANGA = {"title": TITLE, "status": "reading", "mode": "manual",
         "sources": [{"url": "https://a.test/m", "source": "a.test"}]}


def _wait(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _chapter(number):
    from memanga.downloader import ChapterWithSource
    from memanga.scrapers.base import Chapter
    return ChapterWithSource(
        Chapter(number=str(number), url=f"https://a.test/c/{number}"),
        "a.test", "https://a.test/m")


def _task(number):
    return f"{TITLE}:{number}"


def _memory(state):
    with state._lock:
        return json.loads(json.dumps(state._data, default=str))


def _on_disk(window):
    from memanga.state import State
    return State(window.config.config_dir)


class _Chapters:
    """Stands in for the page download. Each chapter waits on its own
    gate; then it raises what ``defer`` holds for it, stops when it is in
    ``stop_at_cancel`` and its cancel flag is set, or writes its file and
    returns it."""

    def __init__(self, folder):
        self.folder = folder
        self.gates: dict[str, threading.Event] = {}
        self.ran: list[str] = []
        self.defer: dict[str, Exception] = {}
        self.stop_at_cancel: set[str] = set()
        self.released = False
        self._lock = threading.Lock()

    def gate(self, number):
        with self._lock:
            gate = self.gates.setdefault(str(number), threading.Event())
            if self.released:
                gate.set()
            return gate

    def open(self, *numbers):
        for number in numbers:
            self.gate(number).set()

    def release_all(self):
        with self._lock:
            self.released = True
            gates = list(self.gates.values())
        for gate in gates:
            gate.set()

    def __call__(self, manga, chapter, output_dir, output_format,
                 cancel_event=None, **kwargs):
        number = str(chapter.number)
        gate = self.gate(number)
        with self._lock:
            self.ran.append(number)
        gate.wait(10)
        error = self.defer.pop(number, None)
        if error is not None:
            raise error
        if (number in self.stop_at_cancel and cancel_event is not None
                and cancel_event.is_set()):
            raise InterruptedError("Download cancelled")
        path = self.folder / f"{number}.pdf"
        path.write_bytes(b"%PDF")
        return path


@pytest.fixture
def chapters(monkeypatch, tmp_path):
    import memanga.downloader as dl
    fake = _Chapters(tmp_path)
    monkeypatch.setattr(dl, "download_chapter", fake)
    monkeypatch.setattr(dl, "_find_chapter_on_backup",
                        lambda manga, num, state=None: None)
    yield fake
    fake.release_all()


@pytest.fixture
def answers():
    """Answers, in order: ``stop`` for the downloads question (True:
    "Stop and close"), ``unsaved`` for the unsaved-changes prompt (True:
    "Close without saving"). None left means the default (keep)."""
    return SimpleNamespace(stop=[], unsaved=[])


@pytest.fixture
def asked(monkeypatch, answers):
    from memanga.gui import app as app_mod
    rec = SimpleNamespace(stop=[], unsaved=[], warnings=[], during_stop=None)

    def ask_stop(parent, text):
        assert parent is not None
        rec.stop.append(text)
        if rec.during_stop is not None:
            rec.during_stop()
        return answers.stop.pop(0) if answers.stop else False

    def ask_unsaved(parent, heading, text):
        rec.unsaved.append(text)
        return answers.unsaved.pop(0) if answers.unsaved else False

    class _Box:
        @staticmethod
        def warning(parent, heading, text):
            rec.warnings.append(text)

    monkeypatch.setattr(app_mod, "ask_stop_downloads", ask_stop)
    monkeypatch.setattr(app_mod, "ask_close_without_saving", ask_unsaved)
    monkeypatch.setattr(app_mod, "QMessageBox", _Box)
    return rec


@pytest.fixture
def waits(monkeypatch):
    """The closing wait. Records each wait's first text; ``during(dialog)``
    runs on the GUI thread as it starts; with ``real`` False its loop
    returns at once, as a loop ended from outside does."""
    from memanga.gui import app as app_mod
    rec = SimpleNamespace(texts=[], during=None, real=True)
    real_exec = app_mod.ClosingWaitDialog.exec

    def exec_(dialog):
        rec.texts.append(dialog._label.text())
        if rec.during is not None:
            rec.during(dialog)
        if not rec.real:
            return 0
        return real_exec(dialog)

    monkeypatch.setattr(app_mod.ClosingWaitDialog, "exec", exec_)
    return rec


@pytest.fixture
def window(app_window, asked, waits, chapters):
    app_window.show()
    app_window.worker.set_max_concurrent_downloads(2)
    yield app_window
    chapters.release_all()
    _wait(lambda: sum(app_window.worker.owned_jobs()) == 0)


def _queue(window, folder, *numbers):
    for number in numbers:
        window.worker.download_chapter(
            dict(MANGA), _chapter(number), str(folder), "pdf",
            window.app_state)


def _record(window, *names):
    order = []
    for name in names:
        window.events.subscribe(
            name, lambda d, n=name: order.append((n, d.get("task_id"))))
    return order


def _record_saves(window, monkeypatch, order):
    state = window.app_state
    real = state.flush_pending
    control = SimpleNamespace(fail_after=None, calls=0)

    def flush_pending(*args, **kwargs):
        control.calls += 1
        order.append(("save", control.calls))
        if control.fail_after is not None and control.calls > control.fail_after:
            return False
        return real(*args, **kwargs)

    monkeypatch.setattr(state, "flush_pending", flush_pending)
    return control


def _running_and_waiting(window, chapters, tmp_path, running=2, waiting=2):
    # Exactly ``running`` may start: the total limit says so (all chapters
    # share one source, whose own limit of two is not lower).
    assert 1 <= running <= 2
    assert window.worker.set_max_concurrent_downloads(running) == running
    _queue(window, tmp_path, *range(1, running + waiting + 1))
    assert _wait(lambda: len(chapters.ran) == running)
    counts = window.worker.download_counts()
    assert (counts["running"], counts["waiting"]) == (running, waiting)
    # Their queued and started events are handled now, before the test
    # records anything.
    while window.events.poll():
        pass


def _assert_untouched(window, running, waiting):
    counts = window.worker.download_counts()
    assert (counts["running"], counts["waiting"]) == (running, waiting)
    assert counts["stopped"] is False
    assert not window._closing
    assert window.isVisible()
    assert window._timer.isActive() and window._flush_timer.isActive()
    assert not window.trackers._closed
    assert not window._pages["reader"]._autosave_closed
    assert not any(flag.is_set()
                   for flag in window.worker.active_tasks.values())


class TestCloseQuestion:
    def test_idle_close_asks_nothing_and_shows_no_wait(
            self, window, asked, waits):
        assert window.close() is True
        assert asked.stop == [] and waits.texts == []
        assert not window.isVisible()
        assert window.worker.download_counts()["stopped"] is True
        assert not window._timer.isActive()

    def test_keep_downloading_changes_nothing_and_asks_again(
            self, window, asked, chapters, tmp_path):
        _running_and_waiting(window, chapters, tmp_path)
        assert window.close() is False
        assert len(asked.stop) == 1
        assert asked.stop[0].startswith(
            "2 chapter(s) are downloading and 2 are waiting.\n\n")
        _assert_untouched(window, 2, 2)
        assert asked.unsaved == []
        # Nothing was saved or stopped: the next close asks again.
        assert window.close() is False
        assert len(asked.stop) == 2
        _assert_untouched(window, 2, 2)
        chapters.release_all()
        assert _wait(lambda: window.worker.download_counts()["waiting"] == 0
                     and sum(window.worker.owned_jobs()) == 0)
        window.events.poll()
        assert sorted(chapters.ran) == ["1", "2", "3", "4"]

    def test_held_chapters_only_are_asked_about_and_stop_at_once(
            self, window, asked, answers, waits, chapters, tmp_path):
        from memanga.downloader.errors import SourceUnavailableError
        for number in ("1", "2"):
            chapters.defer[number] = SourceUnavailableError(
                "img.a.test asked to wait", host="img.a.test",
                retry_after=86400)
        _queue(window, tmp_path, 1, 2, 3)
        # Both are in the page download before either is deferred: a
        # chapter admitted after its source asked to wait would not start.
        assert _wait(lambda: sorted(chapters.ran) == ["1", "2"])
        chapters.open("1", "2")
        assert _wait(lambda: window.worker.download_counts()["held"] == 3
                     and window.worker.owned_jobs() == (0, 0))
        assert window.close() is False
        assert asked.stop[0].startswith(
            "3 chapter(s) are waiting to download. 3 of the waiting ones "
            "are held because a source asked to wait.")
        answers.stop.append(True)
        assert window.close() is True
        # Nothing was running: no wait, and no request for any of them.
        assert waits.texts == []
        assert sorted(chapters.ran) == ["1", "2"]
        assert window.worker.held_sources() == {}
        disk = _on_disk(window)
        assert not any(disk.is_chapter_downloaded(TITLE, n)
                       for n in ("1", "2", "3"))

    def test_a_pending_download_request_is_asked_about_and_queues_nothing(
            self, window, asked, answers, waits, chapters, monkeypatch):
        import memanga.downloader as downloader
        entered, gate = threading.Event(), threading.Event()

        def check(manga, _state, return_all=False, **kwargs):
            entered.set()
            gate.wait(10)
            found = [_chapter(1), _chapter(2)]
            return (found, found) if return_all else found

        monkeypatch.setattr(downloader, "check_for_updates", check)
        state = window.app_state
        last_check = state.get("last_check")
        window.worker.check_updates([dict(MANGA)], state, window.config,
                                    force=True, queue_all=True)
        assert entered.wait(5)
        assert window.close() is False
        assert asked.stop[0].startswith(
            "A download request is still looking up its chapters.\n\n")
        assert window.worker.download_counts()["listing"] == 1
        answers.stop.append(True)
        waits.during = lambda dialog: gate.set()
        try:
            assert window.close() is True
        finally:
            gate.set()
        # The request was waited for and admitted nothing.
        assert len(waits.texts) == 1
        assert "1 other task(s) are finishing." in waits.texts[0]
        assert chapters.ran == []
        assert window.worker.download_counts()["waiting"] == 0
        assert state.get("last_check") == last_check
        assert state.get_new_chapters(TITLE) == 0

    def test_a_finished_request_still_in_the_bus_is_handled_first(
            self, window, asked, chapters, monkeypatch):
        import memanga.downloader as downloader
        found = [_chapter(1), _chapter(2)]
        monkeypatch.setattr(
            downloader, "check_for_updates",
            lambda manga, _state, return_all=False, **kw:
                (found, found) if return_all else found)
        window.worker.pause_all()
        window.worker.check_updates([dict(MANGA)], window.app_state,
                                    window.config, force=True,
                                    queue_all=True)
        # Ended: its result waits in the bus, not handled yet.
        assert _wait(lambda: window.worker.owned_jobs() == (0, 0))
        assert window.worker.download_counts()["waiting"] == 0
        assert window.close() is False
        [text] = asked.stop
        assert text.startswith("2 chapter(s) are waiting to download. "
                               "Downloads are paused.\n\n")
        assert window.worker.download_counts()["waiting"] == 2
        assert chapters.ran == []


class TestCloseDrain:
    def test_stop_drops_the_queue_and_records_running_ones_first(
            self, window, asked, answers, waits, chapters, tmp_path,
            monkeypatch, qapp):
        from PySide6.QtCore import QTimer, Qt
        from PySide6.QtTest import QTest
        _running_and_waiting(window, chapters, tmp_path)
        chapters.stop_at_cancel.add("1")
        order = _record(window, "download_complete", "download_cancelled",
                        "download_error", "download_queued",
                        "download_started")
        _record_saves(window, monkeypatch, order)
        answers.stop.append(True)
        visible = []

        def during(dialog):
            # Esc and the dialog's own close do not end the wait.
            QTimer.singleShot(0, lambda: QTest.keyClick(
                dialog, Qt.Key.Key_Escape))
            QTimer.singleShot(50, dialog.close)
            QTimer.singleShot(150, lambda: visible.append(dialog.isVisible()))
            QTimer.singleShot(300, chapters.release_all)

        waits.during = during
        assert window.close() is True

        assert visible == [True]
        [text] = waits.texts
        assert text.startswith("Finishing before MeManga closes…\n"
                               "2 chapter(s) are stopping or being saved.")
        # The dropped chapters never ran and left no event.
        assert sorted(chapters.ran) == ["1", "2"]
        dropped = {_task(3), _task(4)}
        assert [e for e in order if e[1] in dropped] == []
        # Both running chapters ended, were handled, then the final save.
        terminals = [e for e in order
                     if e[0] in ("download_complete", "download_cancelled")]
        assert sorted(terminals) == [("download_cancelled", _task(1)),
                                     ("download_complete", _task(2))]
        assert order[-1][0] == "save"
        assert order.index(terminals[-1]) < len(order) - 1
        assert [e for e in order if e[0] == "save"] == [("save", 1),
                                                         ("save", 2)]
        # The chapter saved while closing has its file and its record.
        assert (tmp_path / "2.pdf").exists()
        assert not (tmp_path / "1.pdf").exists()
        disk = _on_disk(window)
        assert disk.is_chapter_downloaded(TITLE, "2")
        assert not disk.is_chapter_downloaded(TITLE, "1")
        assert [h["chapter"] for h in disk.get_download_history()
                if h.get("title") == TITLE] == ["2"]
        assert len(window._saved_while_closing) == 1
        assert asked.warnings == []
        assert not window._timer.isActive()
        assert window.worker.owned_jobs() == (0, 0)

    def test_a_counted_job_in_flight_is_waited_for(
            self, window, asked, waits, monkeypatch):
        entered, gate = threading.Event(), threading.Event()
        state = window.app_state

        def job():
            entered.set()
            gate.wait(10)
            state.add_notification("info", "written by a late job")

        assert window.worker.submit_task(job) is not None
        assert entered.wait(5)
        waits.during = lambda dialog: gate.set()
        try:
            assert window.close() is True
        finally:
            gate.set()
        # No download work: no question, but the wait ran for the job.
        assert asked.stop == []
        assert len(waits.texts) == 1
        assert "1 other task(s) are finishing." in waits.texts[0]
        assert any(n.get("message") == "written by a late job"
                   for n in _on_disk(window).get_notifications(limit=100))

    def test_a_loop_ended_from_outside_still_waits(
            self, window, asked, answers, waits, chapters, tmp_path,
            monkeypatch):
        _running_and_waiting(window, chapters, tmp_path, running=1,
                             waiting=0)
        order = _record(window, "download_complete")
        _record_saves(window, monkeypatch, order)
        answers.stop.append(True)
        waits.real = False
        waits.during = lambda dialog: threading.Timer(
            0.3, chapters.release_all).start()

        assert window.close() is True

        assert len(waits.texts) == 1
        assert order[-2:] == [("download_complete", _task(1)), ("save", 2)]
        assert _on_disk(window).is_chapter_downloaded(TITLE, "1")
        assert window.worker.owned_jobs() == (0, 0)

    def test_the_wait_cannot_be_dismissed_and_ends_by_itself(
            self, app_window, qapp, qtbot):
        from PySide6.QtGui import QCloseEvent
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QDialog, QPushButton
        from memanga.gui.app import ClosingWaitDialog
        from memanga.gui.workers import closing_wait_text
        done = [False]
        status = [(1, 2)]
        dialog = ClosingWaitDialog(app_window, lambda: done[0],
                                   lambda: status[0], closing_wait_text)
        assert dialog.findChildren(QPushButton) == []
        dialog.show()
        qtbot.waitUntil(dialog.isVisible, timeout=2000)
        assert "1 chapter(s) are stopping or being saved." in \
            dialog._label.text()
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        qapp.processEvents()
        assert dialog.isVisible()
        assert dialog.close() is False
        dialog.reject()
        event = QCloseEvent()
        qapp.sendEvent(dialog, event)
        assert not event.isAccepted()
        assert dialog.isVisible()
        # It keeps saying what is left.
        status[0] = (0, 1)
        qtbot.waitUntil(
            lambda: "chapter(s)" not in dialog._label.text(), timeout=2000)
        assert "1 other task(s) are finishing." in dialog._label.text()
        done[0] = True
        qtbot.waitUntil(lambda: not dialog.isVisible(), timeout=2000)
        assert dialog.result() == QDialog.DialogCode.Accepted
        dialog.deleteLater()


class TestCloseFences:
    @staticmethod
    def _result():
        found = [_chapter(1), _chapter(2)]
        return {"results": [{"manga": dict(MANGA), "chapters": found,
                             "all_chapters": found}],
                "queue_all": True, "redownload": False,
                "retry_failed": False, "errors": 0}

    def test_a_request_result_while_closing_changes_nothing(
            self, window, chapters):
        admitted = []
        window.events.subscribe("downloads_admitted", admitted.append)
        state = window.app_state
        while window.events.poll():
            pass
        before = _memory(state)
        # Set by the close once it can no longer be refused.
        window._closing = True
        window.events.publish("check_complete", self._result())
        window.events.poll()
        assert window.worker.download_counts()["waiting"] == 0
        assert chapters.ran == [] and admitted == []
        assert _memory(state) == before

    def test_no_toast_summary_or_hold_notice_while_closing(
            self, window, monkeypatch):
        import memanga.gui.components.toast as toast_mod
        toasts = []
        monkeypatch.setattr(toast_mod, "Toast",
                            lambda *a, **k: toasts.append((a, k)))
        state = window.app_state
        batch = window.begin_download_batch()
        for n in (1, 2):
            window.add_batch_member(batch, _task(n), n)
        window.end_download_batch(batch, TITLE)
        before = [n["message"] for n in state.get_notifications(limit=100)]
        window._closing = True
        window._on_source_hold({"host": "a.test", "waiting": 2,
                                "seconds": 120, "stopped": False})
        window._toast_current_page("hello", "info")
        done = {"title": TITLE, "chapter": "1", "path": "",
                "task_id": _task(1), "attempt": 1}
        window._on_download_complete(done)
        window._on_download_complete(dict(done))   # the same end again
        window._on_download_complete(
            {**done, "chapter": "2", "task_id": _task(2), "attempt": 2})
        after = [n["message"] for n in state.get_notifications(limit=100)]
        assert after == before          # no summary, no hold notice
        assert toasts == []
        assert window._download_batches == {}
        # Counted once per attempt.
        assert window._saved_while_closing == {(_task(1), 1), (_task(2), 2)}

    def test_a_failure_while_closing_keeps_its_notification(self, window):
        window._closing = True
        window._on_download_error({"task_id": _task(5), "title": TITLE,
                                   "chapter": "5", "error": "HTTP 500",
                                   "attempt": 9})
        messages = [n["message"]
                    for n in window.app_state.get_notifications(limit=100)]
        assert any(m.startswith(f"Failed: {TITLE}") for m in messages)
        assert window._saved_while_closing == set()

    def test_a_second_close_while_one_runs_is_refused(
            self, window, asked, answers, chapters, tmp_path):
        from PySide6.QtGui import QCloseEvent
        _running_and_waiting(window, chapters, tmp_path, running=1,
                             waiting=1)
        inner = []

        def during_stop():
            event = QCloseEvent()
            window.closeEvent(event)
            inner.append(event.isAccepted())

        asked.during_stop = during_stop
        assert window.close() is False
        assert inner == [False]
        assert len(asked.stop) == 1          # not asked a second time
        assert window._close_running is False
        _assert_untouched(window, 1, 1)


class TestCloseFailureGates:
    def test_refused_settings_save_keeps_the_downloads(
            self, window, asked, answers, chapters, tmp_path, monkeypatch):
        _running_and_waiting(window, chapters, tmp_path)
        failing = [True]
        real = window.config.flush_pending
        monkeypatch.setattr(window.config, "flush_pending",
                            lambda *a, **k: False if failing[0]
                            else real(*a, **k))
        answers.stop.append(True)
        assert window.close() is False
        assert len(asked.stop) == 1 and len(asked.unsaved) == 1
        _assert_untouched(window, 2, 2)
        failing[0] = False

    def test_refused_state_save_keeps_the_downloads(
            self, window, asked, answers, chapters, tmp_path, monkeypatch):
        _running_and_waiting(window, chapters, tmp_path)
        order = []
        control = _record_saves(window, monkeypatch, order)
        control.fail_after = 0
        answers.stop.append(True)
        assert window.close() is False
        assert len(asked.stop) == 1 and len(asked.unsaved) == 1
        assert "could not finish saving" in asked.unsaved[0]
        _assert_untouched(window, 2, 2)
        # Nothing was changed, so the next close asks about them again.
        assert window.close() is False
        assert len(asked.stop) == 2
        control.fail_after = None

    def test_close_without_saving_still_stops_waits_and_reports(
            self, window, asked, answers, waits, chapters, tmp_path,
            monkeypatch):
        _running_and_waiting(window, chapters, tmp_path, running=1,
                             waiting=1)
        order = []
        control = _record_saves(window, monkeypatch, order)
        control.fail_after = 0
        answers.stop.append(True)
        answers.unsaved.append(True)
        waits.during = lambda dialog: chapters.release_all()

        assert window.close() is True

        assert window.worker.download_counts()["stopped"] is True
        assert chapters.ran == ["1"]
        assert window.app_state.is_chapter_downloaded(TITLE, "1")
        [text] = asked.warnings
        assert "MeManga closes now, as you chose" in text
        assert text.endswith(
            " 1 chapter(s) finished downloading while closing; their files "
            "are saved, but that could not be recorded, so MeManga may "
            "download them again.")
        control.fail_after = None

    @pytest.mark.parametrize("finishes", [True, False])
    def test_a_failed_final_save_names_chapters_saved_while_closing(
            self, window, asked, answers, waits, chapters, tmp_path,
            monkeypatch, finishes):
        _running_and_waiting(window, chapters, tmp_path, running=1,
                             waiting=0)
        if not finishes:
            chapters.stop_at_cancel.add("1")
        order = []
        control = _record_saves(window, monkeypatch, order)
        control.fail_after = 1          # the state gate's save works
        answers.stop.append(True)
        waits.during = lambda dialog: chapters.release_all()

        assert window.close() is True

        assert not window.isVisible()
        [text] = asked.warnings
        assert text.startswith("The last changes could not be saved to ")
        sentence = ("1 chapter(s) finished downloading while closing; "
                    "their files are saved, but that could not be "
                    "recorded, so MeManga may download them again.")
        assert (sentence in text) is finishes
        assert (tmp_path / "1.pdf").exists() is finishes
        control.fail_after = None
