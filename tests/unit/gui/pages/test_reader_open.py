"""
Opening a chapter without freezing the window. The chapter's file is
found at once; its pages are indexed on a worker. An index that is done
quickly opens the chapter in the same call, as before; a slow one leaves
the window usable, says "Opening chapter…" and opens when the worker is
done. Only the chapter asked for last opens. Leaving, changing chapter or
closing the app while one is opening marks nothing and saves nothing for
it, and a file an index job reads is never removed under it.

Tests of a slow open set the open grace to 0 (slow_open) and hold the
index at a gate (held); everything else opens through the quick path.
"""

import json
import logging
import threading
import time
from pathlib import Path

import pytest

from .test_reader_boundary import (_focus_quietly, _no_removal,
                                   _tracker_spy)
from .test_reader_lazy_loading import (STRIP_SIZES, _end_on_screen, _jpg,
                                       _same_place, _settle, _top_anchor)
from .test_reader_view_options import (PORTRAIT, _activate, _chrome_parts,
                                       _focus, _focused, _key, _laid_out,
                                       _last_top, _press, _stage)

NOTICE = "Opening chapter…"


class _HeldIndex:
    """Chapter-file index jobs wait at a gate of their own (one per file)
    until it is released, then index the real file."""

    def __init__(self, monkeypatch):
        from memanga.gui.pages import reader_pages
        self._real = reader_pages.index_chapter_file
        self._lock = threading.Lock()
        self._gates = {}
        self._started = {}
        self._finished = {}
        self._all_open = False
        self.threads = []
        monkeypatch.setattr(reader_pages, "index_chapter_file", self._index)

    def _event(self, table, name):
        with self._lock:
            event = table.get(name)
            if event is None:
                event = table[name] = threading.Event()
                if table is self._gates and self._all_open:
                    event.set()
            return event

    def _index(self, path, cancelled=None):
        self.threads.append((path.name, threading.current_thread().name))
        self._event(self._started, path.name).set()
        try:
            self._event(self._gates, path.name).wait(30)
            return self._real(path, cancelled=cancelled)
        finally:
            self._event(self._finished, path.name).set()

    def started(self, path, timeout=5.0) -> bool:
        return self._event(self._started, path.name).wait(timeout)

    def is_started(self, path) -> bool:
        return self._event(self._started, path.name).is_set()

    def finished(self, path, timeout=5.0) -> bool:
        return self._event(self._finished, path.name).wait(timeout)

    def release(self, path):
        self._event(self._gates, path.name).set()

    def hold(self, path):
        """Hold the next index of *path* again."""
        for table in (self._gates, self._started, self._finished):
            self._event(table, path.name).clear()

    def release_all(self):
        with self._lock:
            self._all_open = True
            gates = list(self._gates.values())
        for gate in gates:
            gate.set()


@pytest.fixture
def held(monkeypatch):
    index = _HeldIndex(monkeypatch)
    yield index
    index.release_all()  # no worker is left waiting


@pytest.fixture
def slow_open(app_window, monkeypatch):
    """No grace: an open whose index is not done at once goes through the
    opening state, entered from another page or changed to inside the
    reader. (After app_window, which sets long graces.)"""
    from memanga.gui.pages.reader import ReaderPage
    monkeypatch.setattr(ReaderPage, "OPEN_GRACE_MS", 0)
    monkeypatch.setattr(ReaderPage, "ENTER_GRACE_MS", 0)


def _file(app_window, title, chapter) -> Path:
    return (Path(app_window.config.download_dir) / title
            / f"{title} - Chapter {chapter}.cbz")


def _go(app_window, manga, chapter="1"):
    app_window.show()
    app_window.show_page("reader", manga=manga, chapter=chapter)
    return app_window._pages["reader"]


def _opened(qtbot, reader, chapter):
    qtbot.waitUntil(lambda: (reader._open_state == "open"
                             and str(reader._chapter) == chapter),
                    timeout=10000)


def _record(app_window, title, chapter) -> str:
    """The stored position record of a chapter, as stored."""
    return json.dumps(app_window.app_state.get_reader_position(title,
                                                               chapter),
                      sort_keys=True)


def _shown_texts(reader):
    from PySide6.QtWidgets import QLabel
    return [label.text() for label in reader.findChildren(QLabel)
            if label.isVisible()]


def _view_controls(reader):
    return (reader._view_btn, reader._zoom_in_btn, reader._zoom_out_btn,
            reader._progress_track, reader._page_indicator,
            *[button for button, _icon in reader._mode_btns.values()])


def _indexed_spy(reader):
    """Every indexed(token) the reader's indexer sends, received on the
    GUI thread after the reader's own handler."""
    from PySide6.QtCore import QObject, Qt

    class Receiver(QObject):
        def __init__(self):
            super().__init__()
            self.got = []

        def on_indexed(self, token):
            self.got.append(token)

    receiver = Receiver()
    reader._indexer.indexed.connect(receiver.on_indexed,
                                    Qt.ConnectionType.QueuedConnection)
    return receiver


def _untouched(app_window, reader, title, chapters, asked, records):
    """Nothing read, sent, removed or saved for *chapters*."""
    state = app_window.app_state
    for chapter in chapters:
        assert not state.is_chapter_read(title, chapter)
        assert _file(app_window, title, chapter).exists()
        assert state.is_chapter_downloaded(title, chapter)
        assert _record(app_window, title, chapter) == records[chapter]
    assert asked == [] and _no_removal(reader)


# ── The opening state ────────────────────────────────────────────────────


class TestOpening:
    def test_a_slow_chapter_says_so_and_opens_when_indexed(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            slow_open):
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4,
                       chapters=("1", "2"))
        path = _file(app_window, title, "1")
        reader = _go(app_window, sample_manga)
        assert held.started(path)

        # show_page returned with the chapter still indexing: its file is
        # known, its title and Prev/Next are up, the view controls wait.
        assert reader._open_state == "opening"
        assert reader._images == [] and reader._scroll is None
        assert reader._artifact_path == path
        assert reader._title_parts == (title, "1")
        assert reader._prev_btn.isHidden()
        assert not reader._next_btn.isHidden()
        assert not any(c.isEnabled() for c in _view_controls(reader))
        assert reader._page_indicator.text() == "— / —"
        assert reader._progress_pct.text() == "0%"

        # The notice comes from its timer, 150 ms after the open began.
        assert reader._opening_label is None
        assert reader._opening_timer.isActive()
        assert reader._opening_timer.interval() == 150
        qtbot.waitUntil(lambda: reader._opening_label is not None,
                        timeout=3000)
        qtbot.waitUntil(lambda: NOTICE in _shown_texts(reader),
                        timeout=3000)
        assert reader._open_state == "opening" and reader._images == []

        held.release(path)
        _opened(qtbot, reader, "1")
        assert len(reader._images) == 4 and reader._scroll is not None
        assert reader._opening_label is None
        assert not reader._opening_timer.isActive()
        assert NOTICE not in _shown_texts(reader)
        assert reader._view_btn.isEnabled()
        assert reader._page_indicator.isEnabled()
        assert reader._progress_track.isEnabled()
        assert reader._page_indicator.text() == "1 / 4"
        # Indexed on the indexer's own workers.
        assert held.threads == [(path.name, held.threads[0][1])]
        assert held.threads[0][1].startswith("memanga-index")

    def test_a_quick_chapter_opens_in_the_same_call(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        # The fixture's grace: the open finishes inside show_page, by the
        # same path a quick chapter takes in use.
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4)
        reader = app_window._pages["reader"]
        spy = _indexed_spy(reader)
        reader = _go(app_window, sample_manga)
        assert reader._open_state == "open" and len(reader._images) == 4
        assert reader._open_job is None
        assert not reader._opening_timer.isActive()
        assert reader._opening_label is None
        images, scroll = reader._images, reader._scroll

        # The worker's queued report arrives afterwards and changes
        # nothing.
        qtbot.waitUntil(lambda: bool(spy.got), timeout=5000)
        assert spy.got == [reader._indexer.token]
        qapp.processEvents()
        assert reader._images is images and reader._scroll is scroll
        assert reader._open_state == "open"
        assert reader._opening_label is None
        assert NOTICE not in _shown_texts(reader)


# ── Only the chapter asked for last opens ────────────────────────────────


class TestOnlyTheLastAsked:
    @pytest.mark.parametrize("first", ["older", "newer"])
    def test_a_then_b_opens_only_b(self, app_window, qapp, qtbot, tmp_path,
                                   sample_manga, held, slow_open,
                                   monkeypatch, first):
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
                       chapters=("1",))
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 5,
               chapters=("2",))
        records = {c: _record(app_window, title, c) for c in ("1", "2")}
        asked = _tracker_spy(app_window, monkeypatch)
        a, b = _file(app_window, title, "1"), _file(app_window, title, "2")
        reader = _go(app_window, sample_manga, "1")
        assert held.started(a)
        reader._go_next_chapter()
        assert held.started(b)
        assert str(reader._chapter) == "2"
        assert reader._open_state == "opening"
        assert reader._artifact_path == b

        if first == "older":
            held.release(a)
            assert held.finished(a)
            qtbot.wait(100)
            # The stale result built nothing.
            assert reader._open_state == "opening"
            assert reader._images == [] and reader._scroll is None
            assert reader._page_slots == {}
            held.release(b)
            _opened(qtbot, reader, "2")
        else:
            held.release(b)
            _opened(qtbot, reader, "2")
            images, scroll = reader._images, reader._scroll
            held.release(a)
            assert held.finished(a)
            qtbot.wait(100)
            assert reader._images is images and reader._scroll is scroll
        assert len(reader._images) == 5
        assert reader._title_parts == (title, "2")
        assert all(ref.source == b for ref in reader._images)
        _untouched(app_window, reader, title, ("1", "2"), asked, records)

    def test_three_in_a_row_open_the_last(self, app_window, qapp, qtbot,
                                          tmp_path, sample_manga, held,
                                          slow_open, monkeypatch):
        for chapter, pages in (("1", 3), ("2", 5), ("3", 7)):
            title = _stage(app_window, tmp_path, sample_manga,
                           [PORTRAIT] * pages, chapters=(chapter,))
        records = {c: _record(app_window, title, c) for c in "123"}
        asked = _tracker_spy(app_window, monkeypatch)
        reader = _go(app_window, sample_manga, "1")
        assert held.started(_file(app_window, title, "1"))
        reader._go_next_chapter()
        assert held.started(_file(app_window, title, "2"))
        reader._go_next_chapter()
        assert str(reader._chapter) == "3"
        # Both workers hold the stale jobs; the last one waits its turn.
        held.release_all()
        _opened(qtbot, reader, "3")
        qtbot.wait(100)
        assert str(reader._chapter) == "3" and len(reader._images) == 7
        assert reader._artifact_path == _file(app_window, title, "3")
        _untouched(app_window, reader, title, "123", asked, records)


# ── Leaving or moving on while opening ───────────────────────────────────


class TestLeavingWhileOpening:
    @pytest.mark.parametrize("how", ["back", "esc", "library"])
    def test_leaving_changes_nothing(self, app_window, qapp, qtbot,
                                     tmp_path, sample_manga, held,
                                     slow_open, monkeypatch, how):
        app_window.config.set("reader.remove_after_read", True)
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4)
        app_window.app_state.set_reader_position(
            title, "1", mode="continuous", page_index=2, page_offset=0.25,
            page_count=4)
        records = {"1": _record(app_window, title, "1")}
        asked = _tracker_spy(app_window, monkeypatch)
        path = _file(app_window, title, "1")
        reader = _go(app_window, sample_manga)
        assert held.started(path)
        assert reader._open_state == "opening"

        if how == "back":
            reader._back_btn.click()
        elif how == "esc":
            _key(reader, "Key_Escape")
        else:
            app_window.show_page("library")
        assert app_window._current_page != "reader"
        assert reader._open_state is None and reader._open_job is None
        assert not reader._opening_timer.isActive()
        _untouched(app_window, reader, title, ("1",), asked, records)

        # The job ends later: nothing appears, nothing is written.
        held.release(path)
        assert held.finished(path)
        qtbot.wait(200)
        assert reader._open_state is None
        assert reader._images == [] and reader._scroll is None
        assert reader._opening_label is None
        _untouched(app_window, reader, title, ("1",), asked, records)

    def test_next_while_opening_moves_on(self, app_window, qapp, qtbot,
                                         tmp_path, sample_manga, held,
                                         slow_open, monkeypatch):
        app_window.config.set("gui.reader_view_mode", "single")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
                       chapters=("1",))
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 5,
               chapters=("2",))
        state = app_window.app_state
        state.set_reader_position(title, "1", mode="single", page_index=2,
                                  page_count=3)
        records = {c: _record(app_window, title, c) for c in ("1", "2")}
        asked = _tracker_spy(app_window, monkeypatch)
        reader = _go(app_window, sample_manga, "1")
        assert held.started(_file(app_window, title, "1"))

        _key(reader, "Key_N")
        assert str(reader._chapter) == "2"
        assert state.get_reading_progress(title)["last_chapter"] == "2"
        assert reader._open_state == "opening"
        _untouched(app_window, reader, title, ("1", "2"), asked, records)

        held.release_all()
        _opened(qtbot, reader, "2")
        assert len(reader._images) == 5
        assert state.get_reading_progress(title)["last_chapter"] == "2"
        _untouched(app_window, reader, title, ("1", "2"), asked, records)


# ── Chapters that cannot be opened ───────────────────────────────────────


def _reader_warnings(caplog, name):
    return [r.getMessage() for r in caplog.records
            if r.name == name and r.levelno == logging.WARNING]


INDEX_LOG = "memanga.gui.quick.reader.page_files"
READER_LOG = "memanga.gui.pages.reader"


class TestFailures:
    @staticmethod
    def _requests(reader, monkeypatch):
        asked = []
        real = reader._indexer.request
        monkeypatch.setattr(reader._indexer, "request",
                            lambda *args: (asked.append(args),
                                           real(*args))[1])
        return asked

    def test_a_missing_file_fails_at_once(self, app_window, qapp, qtbot,
                                          tmp_path, sample_manga,
                                          slow_open, monkeypatch):
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 2,
               missing=("1",))
        jobs = self._requests(app_window._pages["reader"], monkeypatch)
        reader = _go(app_window, sample_manga)
        assert reader._open_state == "failed" and jobs == []
        assert reader._artifact_path is None
        assert reader._open_job is None
        assert not reader._opening_timer.isActive()
        qtbot.waitUntil(lambda: any(
            t.startswith("Could not load chapter 1 images.")
            for t in _shown_texts(reader)), timeout=3000)
        assert NOTICE not in _shown_texts(reader)
        assert not any(c.isEnabled() for c in _view_controls(reader))

    def test_a_removed_group_chapter_fails_at_once(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            slow_open, monkeypatch):
        from .test_mangadex_attribution import GROUP_A, UNAVAILABLE, _entry
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 2)
        app_window.config.set("mangadex.removed_group_ids", [GROUP_A])
        app_window.app_state.set_available_chapters(
            title, [_entry("1", GROUP_A, "Group A")])
        jobs = self._requests(app_window._pages["reader"], monkeypatch)
        reader = _go(app_window, sample_manga)
        assert reader._open_state == "failed" and jobs == []
        assert reader._images == []
        qtbot.waitUntil(lambda: any(UNAVAILABLE in t
                                    for t in _shown_texts(reader)),
                        timeout=3000)

    def test_a_corrupt_archive_fails_with_one_warning(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            slow_open, caplog):
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 2)
        _file(app_window, title, "1").write_bytes(b"not a zip")
        caplog.set_level(logging.WARNING)
        reader = _go(app_window, sample_manga)
        qtbot.waitUntil(lambda: reader._open_state == "failed",
                        timeout=10000)
        assert reader._images == []
        assert len(_reader_warnings(caplog, INDEX_LOG)) == 1
        qtbot.waitUntil(lambda: any(
            t.startswith("Could not load chapter 1 images.")
            for t in _shown_texts(reader)), timeout=3000)

    def test_an_index_error_fails_and_the_reader_stays_usable(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            slow_open, monkeypatch, caplog):
        from memanga.gui.pages import reader_pages
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
                       chapters=("1", "2"))
        real = reader_pages.index_chapter_file

        def broken(path, cancelled=None):
            if path.name.endswith("Chapter 1.cbz"):
                raise RuntimeError("cannot read it")
            return real(path, cancelled=cancelled)
        monkeypatch.setattr(reader_pages, "index_chapter_file", broken)
        caplog.set_level(logging.WARNING)
        reader = _go(app_window, sample_manga)
        qtbot.waitUntil(lambda: reader._open_state == "failed",
                        timeout=10000)
        warnings = _reader_warnings(caplog, INDEX_LOG)
        assert len(warnings) == 1 and "cannot read it" in warnings[0]
        assert not reader._next_btn.isHidden()

        reader._go_next_chapter()
        _opened(qtbot, reader, "2")
        assert len(reader._images) == 3
        assert len(_reader_warnings(caplog, INDEX_LOG)) == 1

    def test_a_refused_job_opens_in_place(self, app_window, qapp, qtbot,
                                          tmp_path, sample_manga,
                                          slow_open, monkeypatch, caplog):
        from memanga.gui.pages import reader_pages

        class RefusingPool:
            def submit(self, *args, **kwargs):
                raise RuntimeError("cannot schedule new futures")

            def shutdown(self, *args, **kwargs):
                pass
        reader = app_window._pages["reader"]
        monkeypatch.setattr(reader._indexer, "_executor", RefusingPool())
        threads = []
        real = reader_pages.index_chapter_file
        monkeypatch.setattr(
            reader_pages, "index_chapter_file",
            lambda path, cancelled=None: (
                threads.append(threading.current_thread()),
                real(path, cancelled=cancelled))[1])
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4)
        caplog.set_level(logging.WARNING)
        reader = _go(app_window, sample_manga)
        # Indexed in place, in the same call: the chapter still opens.
        assert reader._open_state == "open" and len(reader._images) == 4
        assert threads == [threading.main_thread()]
        assert len(_reader_warnings(caplog, READER_LOG)) == 1
        assert not reader._opening_timer.isActive()


# ── Files in use: remove-after-read and closing ──────────────────────────


class TestFilesInUse:
    def test_the_finished_chapter_goes_before_the_next_is_indexed(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            monkeypatch):
        from memanga.gui.pages.reader import ReaderPage
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("gui.reader_view_mode", "single")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 2,
                       chapters=("1", "2"))
        state = app_window.app_state
        a, b = _file(app_window, title, "1"), _file(app_window, title, "2")
        held.release(a)
        asked = _tracker_spy(app_window, monkeypatch)
        reader = _go(app_window, sample_manga, "1")
        assert reader._open_state == "open"
        removed = []
        real_remove = reader._remove_after_read
        monkeypatch.setattr(
            reader, "_remove_after_read",
            lambda *args: (removed.append((args, held.is_started(b))),
                           real_remove(*args)))
        _key(reader, "Key_End")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None and a.exists()

        monkeypatch.setattr(ReaderPage, "OPEN_GRACE_MS", 0)
        reader._go_next_chapter()
        assert held.started(b)
        assert reader._open_state == "opening"
        # Removed once, before chapter 2's index job existed.
        assert removed == [((title, "1", a), False)]
        assert not a.exists() and not state.is_chapter_downloaded(title, "1")
        assert state.is_chapter_read(title, "1")

        held.release(b)
        _opened(qtbot, reader, "2")
        assert not state.is_chapter_read(title, "2")
        assert b.exists() and state.is_chapter_downloaded(title, "2")
        assert removed == [((title, "1", a), False)]
        assert asked == [(title, ["1"])] and _no_removal(reader)

    @pytest.mark.slow
    def test_a_reopened_chapter_is_kept_while_its_index_job_reads_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            monkeypatch):
        from memanga.gui.pages import reader_pages
        from memanga.gui.pages.reader import ReaderPage
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("gui.reader_view_mode", "continuous")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 8)
        state = app_window.app_state
        a = _file(app_window, title, "1")
        held.release(a)
        asked = _tracker_spy(app_window, monkeypatch)
        removed_events = []
        app_window.events.subscribe("chapter_removed",
                                    lambda data: removed_events.append(data))
        reader = _go(app_window, sample_manga)
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        removed = []
        real_remove = reader._remove_after_read
        monkeypatch.setattr(reader, "_remove_after_read",
                            lambda *args: (removed.append(args),
                                           real_remove(*args)))
        _key(reader, "Key_End")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

        # A decode still reads the file when the chapter is left: its
        # removal is queued.
        gate, decoding, decoded = (threading.Event(), threading.Event(),
                                   threading.Event())
        real_decode = reader_pages.decode_page

        def stuck_decode(ref, *args, **kwargs):
            decoding.set()
            gate.wait(30)
            try:
                return real_decode(ref, *args, **kwargs)
            finally:
                decoded.set()
        monkeypatch.setattr(reader_pages, "decode_page", stuck_decode)
        reader._zoom_out()
        qtbot.waitUntil(decoding.is_set, timeout=5000)
        try:
            app_window.show_page("detail", manga=sample_manga)
            assert reader._removal_queue == [(title, "1", a)]
            assert a.exists()

            # Reopened with its index held: the removal is handed back
            # to the chapter and waits until it is left again.
            monkeypatch.setattr(ReaderPage, "OPEN_GRACE_MS", 0)
            monkeypatch.setattr(ReaderPage, "ENTER_GRACE_MS", 0)
            held.hold(a)
            app_window.show_page("reader", manga=sample_manga, chapter="1")
            assert held.started(a)
            assert reader._open_state == "opening"
            assert reader._removal_queue == []
            assert reader._pending_removal == (title, "1", a)
        finally:
            gate.set()
        assert decoded.wait(5)
        qtbot.wait(200)  # the decode job has let go of the file

        # Only the index job has the file now.
        assert reader._page_loader.wait_idle(0, a) is False
        began = time.monotonic()
        app_window.show_page("detail", manga=sample_manga)
        assert time.monotonic() - began < reader.REMOVAL_WAIT_S + 1.5
        assert a.exists() and state.is_chapter_downloaded(title, "1")
        assert reader._removal_queue == [(title, "1", a)]
        assert removed == [] and removed_events == []

        held.release(a)
        qtbot.waitUntil(lambda: not a.exists(), timeout=10000)
        qtbot.waitUntil(lambda: len(removed_events) == 1, timeout=5000)
        qtbot.wait(3 * reader.REMOVAL_RETRY_MS)
        assert removed == [(title, "1", a)]
        assert len(removed_events) == 1
        assert not state.is_chapter_downloaded(title, "1")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._removal_queue == []

    def test_closing_while_opening_waits_for_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            slow_open):
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4)
        path = _file(app_window, title, "1")
        reader = _go(app_window, sample_manga)
        assert held.started(path)
        spy = _indexed_spy(reader)
        job_future = reader._indexer._queued[-1]

        began = time.monotonic()
        reader.shutdown_page_loader()
        assert time.monotonic() - began < 1.0
        assert reader._open_state is None and reader._open_job is None
        assert not reader._opening_timer.isActive()
        assert reader._indexer.request(path, False) is None

        # The job ends after close: it raises nothing and delivers
        # nothing.
        held.release(path)
        assert job_future.result(timeout=5) is None
        qtbot.wait(100)
        assert spy.got == []
        assert reader._images == [] and reader._scroll is None
        assert path.exists()


# ── Zoom while opening ───────────────────────────────────────────────────


class TestZoomWhileOpening:
    """A zoom key while the chapter is still opening sets the level the
    pages open at; the label says that level from the key on."""

    def test_the_label_and_the_pages_follow_the_keys(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            slow_open, monkeypatch):
        from memanga.gui.pages import reader_layout as rl
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("gui.reader_view_mode", "continuous")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 6)
        records = {"1": _record(app_window, title, "1")}
        asked = _tracker_spy(app_window, monkeypatch)
        path = _file(app_window, title, "1")
        reader = _go(app_window, sample_manga)
        assert held.started(path)
        assert reader._open_state == "opening"
        assert reader._zoom_label.text() == "100%"

        _key(reader, "Key_Equal")
        assert reader._zoom_level == pytest.approx(1.10)
        assert reader._zoom_label.text() == "110%"
        _key(reader, "Key_Plus")
        assert reader._zoom_label.text() == "125%"
        _key(reader, "Key_Minus")
        assert reader._zoom_level == pytest.approx(1.10)
        assert reader._zoom_label.text() == "110%"
        # Still nothing to zoom: the buttons wait with the other controls.
        assert not reader._zoom_in_btn.isEnabled()
        assert not reader._zoom_out_btn.isEnabled()
        assert reader._open_state == "opening" and reader._images == []

        held.release(path)
        _opened(qtbot, reader, "1")
        _laid_out(qtbot, reader)
        # The pages opened at that level, and the label still says it.
        assert reader._zoom_level == pytest.approx(1.10)
        assert reader._zoom_label.text() == "110%"
        column = reader._strip_column()
        size = reader._page_sizes[0]
        assert reader._page_heights[0] == rl.strip_page_size(
            size, column, reader._zoom_level)[1]
        assert reader._page_heights[0] > rl.strip_page_size(
            size, column, 1.0)[1]
        assert reader._zoom_in_btn.isEnabled()
        assert reader._zoom_out_btn.isEnabled()

        # The next key goes one rung on from there.
        _key(reader, "Key_Equal")
        assert reader._zoom_level == pytest.approx(1.25)
        assert reader._zoom_label.text() == "125%"
        _untouched(app_window, reader, title, ("1",), asked, records)

    def test_a_chapter_that_fails_keeps_the_level_in_the_label(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            slow_open):
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 2)
        path = _file(app_window, title, "1")
        path.write_bytes(b"not a zip")
        reader = _go(app_window, sample_manga)
        assert held.started(path)
        _key(reader, "Key_Equal")
        assert reader._zoom_label.text() == "110%"
        held.release(path)
        qtbot.waitUntil(lambda: reader._open_state == "failed",
                        timeout=10000)
        assert reader._zoom_label.text() == "110%"
        assert not reader._zoom_in_btn.isEnabled()
        assert not reader._zoom_out_btn.isEnabled()


# ── Entering from another page does not wait ─────────────────────────────


class TestEnterGrace:
    def test_entering_waits_for_nothing_a_chapter_change_still_does(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            monkeypatch):
        from memanga.gui.pages.reader import ReaderPage
        monkeypatch.setattr(ReaderPage, "ENTER_GRACE_MS", 0)
        assert ReaderPage.OPEN_GRACE_MS == 30_000  # the fixture's
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3,
                       chapters=("1", "2"))
        a, b = _file(app_window, title, "1"), _file(app_window, title, "2")
        held.release(b)
        reader = _go(app_window, sample_manga, "1")
        assert held.started(a)
        # Entered from another page: show_page returned without waiting.
        assert reader._open_state == "opening" and reader._images == []
        held.release(a)
        _opened(qtbot, reader, "1")
        # A chapter change inside the reader keeps its grace: in the call.
        _key(reader, "Key_N")
        assert reader._open_state == "open"
        assert str(reader._chapter) == "2" and len(reader._images) == 3

    def test_a_short_chapter_entered_opens_from_the_result(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            monkeypatch):
        from memanga.gui.pages.reader import ReaderPage
        monkeypatch.setattr(ReaderPage, "ENTER_GRACE_MS", 0)
        app_window.config.set("gui.reader_view_mode", "single")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4)
        state = app_window.app_state
        state.set_reader_position(title, "1", mode="single", page_index=2,
                                  page_count=4)
        record = _record(app_window, title, "1")
        asked = _tracker_spy(app_window, monkeypatch)
        path = _file(app_window, title, "1")
        app_window.show()
        _activate(app_window, qtbot)
        reader = _go(app_window, sample_manga)
        assert held.started(path)
        assert reader._open_state == "opening"
        assert _focused() is reader
        held.release(path)
        _opened(qtbot, reader, "1")
        assert reader._current_page == 2  # its saved place
        assert _focused() is reader
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert _record(app_window, title, "1") == record
        assert path.exists()


# ── Tab order without pages ──────────────────────────────────────────────


def _describe_widget(widget):
    name = (widget.accessibleName() or widget.objectName()
            or getattr(widget, "text", lambda: "")() or "")
    return (f"{type(widget).__name__}({name!r}, policy="
            f"{widget.focusPolicy().name}, visible={widget.isVisible()}, "
            f"enabled={widget.isEnabled()})")


def _tab_stops_after(start, last, limit=5000):
    """The widgets that can be Tab stops (their focus policy takes Tab),
    in focus-chain order from *start* up to and including *last*, and
    the raw chain walked (every widget, for a failure message).

    Qt's focus chain holds every widget, labels and frames included, and
    setTabOrder leaves those where they are ("Return if only NoFocus
    widgets are between first and second", qwidget.cpp); Tab passes over
    them, and over disabled and hidden widgets. So the order is read from
    the Tab-capable widgets only, enabled or not, shown or not."""
    from PySide6.QtCore import Qt
    stops, raw = [], []
    widget = start.nextInFocusChain()
    for _ in range(limit):
        if widget is None or widget is start:
            break
        raw.append(widget)
        if widget.focusPolicy() & Qt.FocusPolicy.TabFocus:
            stops.append(widget)
        if widget is last:
            break
        widget = widget.nextInFocusChain()
    return stops, raw


class TestTabOrderWithoutPages:
    """Opening and failed: the page area has no control, so Tab goes
    from the top bar's last control to the slider, then the page field.
    Those controls are disabled in both states, so the order is read
    from the focus chain rather than by pressing Tab."""

    @staticmethod
    def _assert_order(reader, state):
        stops, raw = _tab_stops_after(_last_top(reader),
                                      reader._page_indicator)
        assert stops == [reader._progress_track, reader._page_indicator], (
            f"{state}: Tab-capable widgets after the top bar's last "
            "control: "
            + ", ".join(_describe_widget(w) for w in stops)
            + " | raw chain: "
            + ", ".join(_describe_widget(w) for w in raw[:40]))

    def test_opening_and_failed(self, app_window, qapp, qtbot, tmp_path,
                                sample_manga, held, slow_open):
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4)
        path = _file(app_window, title, "1")
        path.write_bytes(b"not a zip")
        reader = _go(app_window, sample_manga)
        assert held.started(path)
        assert reader._open_state == "opening"
        self._assert_order(reader, "opening")
        held.release(path)
        qtbot.waitUntil(lambda: reader._open_state == "failed",
                        timeout=10000)
        self._assert_order(reader, "failed")


# ── The previous body is deleted a few pages per turn ────────────────────


def _pages_of(body):
    from memanga.gui.pages.reader_page_widget import PageWidget
    return body.findChildren(PageWidget)


class _Teardown:
    """What the disposer did, turn by turn: a "tick" after each of its
    turns, and a "gone" each time a page widget of the watched bodies
    is destroyed (the body itself: "body:<name>")."""

    def __init__(self, reader):
        self.reader = reader
        self.seen = []
        reader._body_disposer._timer.timeout.connect(
            lambda: self.seen.append("tick"))

    def watch(self, body, name):
        for page in _pages_of(body):
            page.destroyed.connect(
                lambda *_args, n=name: self.seen.append(f"page:{n}"))
        body.destroyed.connect(
            lambda *_args, n=name: self.seen.append(f"body:{n}"))

    def drained(self):
        disposer = self.reader._body_disposer
        return disposer.pending() == 0 and not disposer.bodies()

    def per_turn(self):
        """Page widgets destroyed between two of the disposer's turns."""
        counts, current = [], 0
        for event in self.seen:
            if event == "tick":
                counts.append(current)
                current = 0
            elif event.startswith("page:"):
                current += 1
        counts.append(current)
        return counts


def _open_long(app_window, tmp_path, manga, chapters, pages=40):
    """Continuous chapters of *pages* portrait pages each."""
    app_window.config.set("gui.reader_view_mode", "continuous")
    for chapter in chapters:
        title = _stage(app_window, tmp_path, manga, [PORTRAIT] * pages,
                       chapters=(chapter,))
    return title


class TestBodyDisposal:
    def test_a_long_body_goes_a_batch_per_turn(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            monkeypatch):
        from memanga.gui.pages.reader import ReaderPage
        title = _open_long(app_window, tmp_path, sample_manga, ("1", "2"))
        a, b = _file(app_window, title, "1"), _file(app_window, title, "2")
        held.release(a)
        asked = _tracker_spy(app_window, monkeypatch)
        records = {c: _record(app_window, title, c) for c in ("1", "2")}
        reader = _go(app_window, sample_manga, "1")
        assert reader._open_state == "open"
        body = reader._content
        pages = _pages_of(body)
        assert len(pages) == 40 > reader.TEARDOWN_BATCH == 8
        teardown = _Teardown(reader)
        teardown.watch(body, "A")
        at_notice = []
        reader._opening_timer.timeout.connect(
            lambda: at_notice.append(reader._body_disposer.pending()))
        monkeypatch.setattr(ReaderPage, "OPEN_GRACE_MS", 0)
        monkeypatch.setattr(ReaderPage, "OPENING_NOTICE_MS", 0)

        _key(reader, "Key_N")
        assert held.started(b)
        # When the call returns, A's body is out of the slot, hidden, its
        # pages empty, and every page widget waits in the disposer.
        assert reader._open_state == "opening"
        assert body.isHidden() and reader._body_layout.indexOf(body) == -1
        assert reader._body_disposer.bodies() == [body]
        assert reader._body_disposer.pending() == 40
        assert all(page.pixmap().isNull() and page.state() == "empty"
                   for page in pages)
        assert teardown.seen == []

        qtbot.waitUntil(teardown.drained, timeout=10000)
        qtbot.waitUntil(lambda: "body:A" in teardown.seen, timeout=5000)
        # No turn destroyed more than one batch; every page and the body
        # went exactly once; the notice came while pages still waited.
        assert max(teardown.per_turn()) <= 8
        assert teardown.seen.count("page:A") == 40
        assert teardown.seen.count("body:A") == 1
        assert teardown.seen.index("body:A") > max(
            i for i, e in enumerate(teardown.seen) if e == "page:A")
        assert at_notice and at_notice[0] > 0
        assert not reader._body_disposer._timer.isActive()

        held.release(b)
        _opened(qtbot, reader, "2")
        _untouched(app_window, reader, title, ("1", "2"), asked, records)

    @pytest.mark.parametrize("kind", ["paged", "short"])
    def test_a_small_body_goes_at_once(self, app_window, qapp, qtbot,
                                       tmp_path, sample_manga, kind):
        if kind == "paged":
            title = _open_long(app_window, tmp_path, sample_manga,
                               ("1", "2"))
            app_window.config.set("gui.reader_view_mode", "single")
        else:
            title = _open_long(app_window, tmp_path, sample_manga,
                               ("1", "2"), pages=8)
        reader = _go(app_window, sample_manga, "1")
        body = reader._content
        assert len(_pages_of(body)) <= reader.TEARDOWN_BATCH
        ticks = []
        reader._body_disposer._timer.timeout.connect(
            lambda: ticks.append(1))
        gone = []
        body.destroyed.connect(lambda *_args: gone.append(1))
        _key(reader, "Key_N")
        assert str(reader._chapter) == "2"
        assert reader._body_disposer.bodies() == []
        assert not reader._body_disposer._timer.isActive()
        qtbot.waitUntil(lambda: gone == [1], timeout=5000)
        assert ticks == []
        assert _file(app_window, title, "1").exists()

    def test_a_body_being_deleted_never_reaches_the_reader(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        title = _open_long(app_window, tmp_path, sample_manga, ("1", "2"))
        reader = app_window._pages["reader"]
        calls = []

        def spy(name):
            real = getattr(reader, name)

            def record(*args, **kwargs):
                calls.append((name, reader.sender()))
                return real(*args, **kwargs)
            monkeypatch.setattr(reader, name, record)
        for name in ("_on_scroll", "_on_vertical_range",
                     "_update_page_window", "_retry_page"):
            spy(name)
        asked = _tracker_spy(app_window, monkeypatch)
        reader = _go(app_window, sample_manga, "1")
        _laid_out(qtbot, reader)
        old_bar = reader._scroll.verticalScrollBar()
        body = reader._content
        records = {c: _record(app_window, title, c) for c in ("1", "2")}

        _key(reader, "Key_N")
        # Held back, so chapter 2 can settle first (a test-only pause).
        reader._body_disposer._timer.stop()
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        bar = reader._scroll.verticalScrollBar()
        value, furthest = bar.value(), reader._furthest
        records["2"] = _record(app_window, title, "2")
        calls.clear()

        # Its scroll bars are silenced, its pages hidden, its retry
        # signal never sent; then it goes while chapter 2 is idle.
        old_bar.setValue(old_bar.maximum())
        assert body.isHidden()
        reader._body_disposer._timer.start()
        qtbot.waitUntil(lambda: reader._body_disposer.bodies() == [],
                        timeout=10000)
        qtbot.wait(50)
        assert calls == []
        assert bar.value() == value and reader._furthest == furthest
        _untouched(app_window, reader, title, ("1", "2"), asked, records)

    def test_bodies_go_in_order_and_only_the_last_chapter_shows(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, caplog,
            monkeypatch):
        title = _open_long(app_window, tmp_path, sample_manga,
                           ("1", "2", "3"))
        asked = _tracker_spy(app_window, monkeypatch)
        records = {c: _record(app_window, title, c) for c in "123"}
        reader = _go(app_window, sample_manga, "1")
        teardown = _Teardown(reader)
        teardown.watch(reader._content, "A")
        _key(reader, "Key_N")
        teardown.watch(reader._content, "B")
        _key(reader, "Key_N")
        assert str(reader._chapter) == "3"
        qtbot.waitUntil(teardown.drained, timeout=10000)
        qtbot.waitUntil(lambda: "body:B" in teardown.seen, timeout=5000)
        names = [e for e in teardown.seen if e != "tick"]
        assert names.count("body:A") == names.count("body:B") == 1
        assert names.count("page:A") == names.count("page:B") == 40
        assert names.index("body:A") < min(
            i for i, e in enumerate(names) if e.endswith(":B"))
        assert len(reader._images) == 40
        assert reader._artifact_path == _file(app_window, title, "3")
        assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
        _untouched(app_window, reader, title, "123", asked, records)

    def test_leaving_during_a_disposal(self, app_window, qapp, qtbot,
                                       tmp_path, sample_manga):
        title = _open_long(app_window, tmp_path, sample_manga, ("1", "2"))
        state = app_window.app_state
        state.set_reader_position(title, "2", mode="continuous",
                                  page_index=5, page_offset=0.25,
                                  page_count=40)
        reader = _go(app_window, sample_manga, "1")
        body = reader._content
        _key(reader, "Key_N")
        assert reader._body_disposer.bodies() == [body]
        # Leave before any turn: the queue still drains on the series
        # page.
        app_window.show_page("detail", manga=sample_manga)
        assert reader._body_disposer.bodies() == [body]
        qtbot.waitUntil(lambda: reader._body_disposer.bodies() == [],
                        timeout=10000)
        assert state.get_reader_position(title, "2")["page_index"] == 5
        # Chapter 2 reopens at its saved place.
        reader = _go(app_window, sample_manga, "2")
        _laid_out(qtbot, reader)
        assert reader._pending_anchor is None
        assert _top_anchor(reader).page == 5
        assert not state.is_chapter_read(title, "2")
        assert not state.is_chapter_read(title, "1")

    def test_close_during_a_disposal_stops_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        _open_long(app_window, tmp_path, sample_manga, ("1", "2"))
        reader = _go(app_window, sample_manga, "1")
        body = reader._content
        _key(reader, "Key_N")
        assert reader._body_disposer.bodies() == [body]
        ticks = []
        reader._body_disposer._timer.timeout.connect(
            lambda: ticks.append(1))
        reader.shutdown_page_loader()
        assert not reader._body_disposer._timer.isActive()
        assert reader._body_disposer.bodies() == []
        assert reader._body_disposer.pending() == 0
        qtbot.wait(100)
        assert ticks == []
        # Not deleted by the disposer: it dies with the window.
        assert body.parent() is reader._body_slot
        assert len(_pages_of(body)) == 40

    def test_focus_after_next_stays_on_the_page(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        # Enter on "Next" in the end panel: the panel is hidden with its
        # body, and the chapter change gives focus to the page, as it
        # always did. Deleting the old body never moves it.
        title = _open_long(app_window, tmp_path, sample_manga, ("1", "2"))
        reader = _go(app_window, sample_manga, "1")
        _activate(app_window, qtbot)
        _laid_out(qtbot, reader)
        body = reader._content
        _focus_quietly(qtbot, reader._next_footer_btn)
        _press(reader._next_footer_btn, "Key_Return")
        reader._body_disposer._timer.stop()  # a test-only pause
        assert str(reader._chapter) == "2"
        assert _focused() is reader
        assert reader._body_disposer.bodies() == [body]

        # Tab from the top bar's last control reaches chapter 2's
        # controls only.
        _focus(qtbot, _last_top(reader))
        seen = []
        for _ in range(10):
            _press(_focused(), "Key_Tab")
            seen.append(_focused())
            if seen[-1] is reader._page_indicator:
                break
        assert seen == [reader._back_panel_btn, reader._progress_track,
                        reader._page_indicator]
        assert not any(body.isAncestorOf(widget) for widget in seen)

        _focus_quietly(qtbot, reader)
        focus = []
        reader._body_disposer._timer.timeout.connect(
            lambda: focus.append(_focused()))
        reader._body_disposer._timer.start()
        qtbot.waitUntil(lambda: reader._body_disposer.bodies() == [],
                        timeout=10000)
        assert focus and all(widget is reader for widget in focus)
        assert _focused() is reader
        assert _file(app_window, title, "1").exists()

    def test_a_restore_lands_the_same_during_a_disposal(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            monkeypatch):
        from memanga.gui.pages.reader import ReaderPage
        title = _open_long(app_window, tmp_path, sample_manga, ("1", "2"))
        a, b = _file(app_window, title, "1"), _file(app_window, title, "2")
        held.release_all()
        state = app_window.app_state

        def saved():
            state.set_reader_position(title, "2", mode="continuous",
                                      page_index=6, page_offset=0.3,
                                      page_count=40)

        # Chapter 2 alone, nothing before it.
        saved()
        reader = _go(app_window, sample_manga, "2")
        _laid_out(qtbot, reader)
        alone = _top_anchor(reader)
        assert alone.page == 6
        app_window.show_page("detail", manga=sample_manga)

        # The same open while chapter 1's body is being deleted.
        saved()
        reader = _go(app_window, sample_manga, "1")
        _laid_out(qtbot, reader)
        held.hold(b)
        monkeypatch.setattr(ReaderPage, "OPEN_GRACE_MS", 0)
        _key(reader, "Key_N")
        assert held.started(b)
        assert reader._body_disposer.bodies()
        held.release(b)
        _opened(qtbot, reader, "2")
        _laid_out(qtbot, reader)
        _same_place(reader, alone, _top_anchor(reader))
        assert not state.is_chapter_read(title, "2")
        assert a.exists() and b.exists()

    def test_the_finished_chapter_is_removed_while_its_body_waits(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            monkeypatch):
        from memanga.gui.pages.reader import ReaderPage
        app_window.config.set("reader.remove_after_read", True)
        title = _open_long(app_window, tmp_path, sample_manga, ("1", "2"))
        state = app_window.app_state
        a, b = _file(app_window, title, "1"), _file(app_window, title, "2")
        held.release(a)
        asked = _tracker_spy(app_window, monkeypatch)
        reader = _go(app_window, sample_manga, "1")
        _laid_out(qtbot, reader)
        body = reader._content
        removed = []
        real_remove = reader._remove_after_read
        monkeypatch.setattr(
            reader, "_remove_after_read",
            lambda *args: (removed.append((args, held.is_started(b))),
                           real_remove(*args)))
        _key(reader, "Key_End")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

        monkeypatch.setattr(ReaderPage, "OPEN_GRACE_MS", 0)
        _key(reader, "Key_N")
        assert held.started(b)
        # Removed once, before chapter 2's index job existed; chapter 1's
        # body still waits to be deleted, chapter 2 is not ready.
        assert removed == [((title, "1", a), False)]
        assert reader._body_disposer.bodies() == [body]
        assert reader._open_state == "opening"
        assert not a.exists() and not state.is_chapter_downloaded(title, "1")
        held.release(b)
        _opened(qtbot, reader, "2")
        qtbot.waitUntil(lambda: reader._body_disposer.bodies() == [],
                        timeout=10000)
        assert removed == [((title, "1", a), False)]
        assert asked == [(title, ["1"])] and _no_removal(reader)
        assert not state.is_chapter_read(title, "2") and b.exists()


# ── Threads ──────────────────────────────────────────────────────────────


def _chapter_of_kind(app_window, tmp_path, manga, kind):
    """Chapter 1 of *manga* as a CBZ, an image folder, an image PDF or
    an EPUB of three pages."""
    import zipfile
    title = manga["title"]
    app_window.config.set("manga", [manga])
    dl = Path(app_window.config.download_dir) / title
    dl.mkdir(parents=True, exist_ok=True)
    pages = [_jpg((40, 60), color) for color in ("red", "green", "blue")]
    if kind == "cbz":
        with zipfile.ZipFile(dl / f"{title} - Chapter 1.cbz", "w") as zf:
            for i, data in enumerate(pages):
                zf.writestr(f"page{i:03d}.jpg", data)
    elif kind == "folder":
        folder = dl / "Chapter 1"
        folder.mkdir()
        for i, data in enumerate(pages):
            (folder / f"p{i:03d}.jpg").write_bytes(data)
    elif kind == "pdf":
        import img2pdf
        (dl / f"{title} - Chapter 1.pdf").write_bytes(img2pdf.convert(pages))
    else:
        from memanga.downloader import _images_to_epub
        paths = []
        for i, data in enumerate(pages):
            paths.append(tmp_path / f"{i}.jpg")
            paths[-1].write_bytes(data)
        _images_to_epub(paths, dl / f"{title} - Chapter 1.epub", title, "1",
                        None)
    app_window.app_state.add_downloaded_chapter(title, "1")
    return title


class TestThreads:
    @pytest.mark.parametrize("kind", ["cbz", "folder", "pdf", "epub"])
    def test_index_off_the_gui_thread_and_pixmaps_on_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            slow_open, monkeypatch, kind):
        from PySide6.QtGui import QPixmap
        from memanga.gui.pages import reader as reader_module
        from memanga.gui.pages import reader_pages
        _chapter_of_kind(app_window, tmp_path, sample_manga, kind)
        made = []

        class SpyPixmap(QPixmap):
            def __init__(self, *args):
                made.append(threading.current_thread())
                super().__init__(*args)

            @staticmethod
            def fromImage(*args, **kwargs):
                made.append(threading.current_thread())
                return QPixmap.fromImage(*args, **kwargs)
        monkeypatch.setattr(reader_module, "QPixmap", SpyPixmap)
        monkeypatch.setattr(reader_pages, "QPixmap", SpyPixmap)
        index_threads = []
        for name in ("index_chapter_file", "index_chapter_folder"):
            real = getattr(reader_pages, name)

            def spy(path, cancelled=None, _real=real):
                index_threads.append(threading.current_thread())
                return _real(path, cancelled=cancelled)
            monkeypatch.setattr(reader_pages, name, spy)

        reader = _go(app_window, sample_manga)
        qtbot.waitUntil(lambda: reader._open_state == "open", timeout=10000)
        assert len(reader._images) == 3
        _settle(qtbot, reader)
        qtbot.waitUntil(lambda: bool(reader._shown_pages), timeout=10000)
        assert len(index_threads) == 1
        assert index_threads[0].name.startswith("memanga-index")
        # Pixmaps come from _on_page_ready, on the GUI thread only.
        assert made
        assert all(t is threading.main_thread() for t in made)


# ── After a slow open, the chapter behaves as after a quick one ──────────


class TestAfterASlowOpen:
    def test_an_unread_end_is_restored_and_stays_unread(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            slow_open, monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("gui.reader_view_mode", "continuous")
        title = _stage(app_window, tmp_path, sample_manga, STRIP_SIZES)
        state = app_window.app_state
        state.set_reader_position(title, "1", mode="continuous",
                                  page_index=7, page_offset=0.9,
                                  page_count=8)
        asked = _tracker_spy(app_window, monkeypatch)
        reader = app_window._pages["reader"]
        prefetches = []
        monkeypatch.setattr(reader, "_maybe_prefetch_next",
                            lambda: prefetches.append(1))
        path = _file(app_window, title, "1")
        reader = _go(app_window, sample_manga)
        assert held.started(path)
        assert reader._open_state == "opening" and prefetches == []

        held.release(path)
        _opened(qtbot, reader, "1")
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        assert reader._pending_anchor is None
        assert _top_anchor(reader).page == 7
        assert _end_on_screen(reader)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert state.get_reader_position(title, "1")["page_index"] == 7
        assert prefetches == [1]

        _key(reader, "Key_End")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_a_paged_chapter_says_its_direction(
            self, app_window, qapp, qtbot, tmp_path, sample_manga, held,
            slow_open):
        from memanga.gui.pages.reader_chrome import DIRECTION_NAMES
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.config.set("reader.direction", "rtl")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4)
        path = _file(app_window, title, "1")
        reader = _go(app_window, sample_manga)
        assert held.started(path)
        assert not reader._hud.isVisible()
        held.release(path)
        _opened(qtbot, reader, "1")
        qtbot.waitUntil(reader._hud.isVisible, timeout=3000)
        assert reader._hud.text() == DIRECTION_NAMES["rtl"]
        assert reader._current_page == 0


# ── The chrome built ahead of the first chapter ──────────────────────────


def _prebuild_after(monkeypatch, reader, ms):
    """Switch the prebuild on (the window fixture has it off) and arm it
    as the reader's constructor does."""
    from memanga.gui.pages.reader import ReaderPage
    monkeypatch.setattr(ReaderPage, "CHROME_PREBUILD_MS", ms)
    reader._arm_chrome_prebuild()


def _show_exposed(qtbot, app_window):
    with qtbot.waitExposed(app_window):
        app_window.show()


def _state_text(app_window):
    with app_window.app_state._locked() as data:
        return json.dumps(data, sort_keys=True, default=str)


def _top_bars(reader):
    from PySide6.QtWidgets import QFrame
    return reader.findChildren(QFrame, "readerTopBar")


class TestChromePrebuild:
    def test_a_new_window_arms_it_and_closing_stops_it(
            self, qapp, qtbot, theme, isolated_home):
        # Without the window fixture, which switches the prebuild off
        # before the window is built: the product default, armed by the
        # reader's constructor, stopped by closing the window.
        from memanga.gui.app import MeMangaApp
        from memanga.gui.pages.reader import ReaderPage
        assert ReaderPage.CHROME_PREBUILD_MS == 1500
        window = MeMangaApp()
        try:
            reader = window._pages["reader"]
            timer = reader._chrome_prebuild_timer
            assert timer.isActive() and timer.isSingleShot()
            assert timer.interval() == 1500
            assert reader._chrome is None
            _show_exposed(qtbot, window)
            assert window.close()
            assert not timer.isActive()
        finally:
            window.worker.shutdown()
            window.close()

    def test_the_window_fixture_leaves_it_off(self, app_window):
        reader = app_window._pages["reader"]
        assert reader.CHROME_PREBUILD_MS is None
        assert not reader._chrome_prebuild_timer.isActive()
        assert reader._chrome is None

    def test_it_builds_the_chrome_and_nothing_else(
            self, app_window, qapp, qtbot, monkeypatch):
        reader = app_window._pages["reader"]
        _show_exposed(qtbot, app_window)
        page = app_window._current_page
        focus = qapp.focusWidget()
        state = _state_text(app_window)
        calls = []
        for owner, name in ((reader._indexer, "request"),
                            (reader._page_loader, "request"),
                            (app_window.config, "save_later")):
            real = getattr(owner, name)
            monkeypatch.setattr(
                owner, name,
                lambda *args, _name=name, _real=real, **kwargs: (
                    calls.append(_name) or _real(*args, **kwargs)))
        assert reader._chrome is None
        _prebuild_after(monkeypatch, reader, 1)
        qtbot.waitUntil(lambda: reader._chrome is not None, timeout=5000)
        assert not reader._chrome_prebuild_timer.isActive()
        assert calls == []
        assert reader._open_state is None and reader._open_job is None
        assert reader._manga is None and reader._chapter is None
        assert reader._images == [] and reader._content is None
        assert reader._scroll is None
        assert app_window._current_page == page
        assert qapp.focusWidget() is focus
        assert _state_text(app_window) == state
        assert len(_top_bars(reader)) == 1

    def test_a_first_open_after_it_uses_that_chrome(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4)
        reader = app_window._pages["reader"]
        _show_exposed(qtbot, app_window)
        _prebuild_after(monkeypatch, reader, 1)
        qtbot.waitUntil(lambda: reader._chrome is not None, timeout=5000)
        parts = _chrome_parts(reader)
        controls = list(reader._toolbar_controls)
        reader = _go(app_window, sample_manga)
        assert reader._open_state == "open" and len(reader._images) == 4
        now = _chrome_parts(reader)
        assert len(now) == len(parts)
        assert all(a is b for a, b in zip(now, parts))
        assert reader._toolbar_controls == controls
        assert reader._title_parts == (title, "1")
        assert reader._view_btn.isEnabled()
        assert reader._page_indicator.isEnabled()
        assert reader._progress_track.isEnabled()
        assert reader._page_indicator.text() == "1 / 4"
        _settle(qtbot, reader)
        qtbot.waitUntil(lambda: 0 in reader._shown_pages, timeout=10000)
        assert len(_top_bars(reader)) == 1

    def test_an_open_before_it_leaves_it_nothing_to_do(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4)
        reader = app_window._pages["reader"]
        _prebuild_after(monkeypatch, reader, 300)
        assert reader._chrome_prebuild_timer.isActive()
        reader = _go(app_window, sample_manga)
        assert reader._open_state == "open"
        parts = _chrome_parts(reader)
        built = []
        monkeypatch.setattr(reader, "_ensure_chrome",
                            lambda: built.append(1))
        qtbot.waitUntil(
            lambda: not reader._chrome_prebuild_timer.isActive(),
            timeout=5000)
        qapp.processEvents()
        assert built == []
        assert all(a is b for a, b in zip(_chrome_parts(reader), parts))
        assert len(_top_bars(reader)) == 1

    def test_it_waits_for_the_window_on_screen(
            self, app_window, qapp, qtbot, monkeypatch):
        reader = app_window._pages["reader"]
        assert not app_window.isVisible()
        _prebuild_after(monkeypatch, reader, 20)
        qtbot.wait(200)
        assert reader._chrome is None
        assert reader._chrome_prebuild_timer.isActive()
        _show_exposed(qtbot, app_window)
        qtbot.waitUntil(lambda: reader._chrome is not None, timeout=5000)
        assert len(_top_bars(reader)) == 1

    def test_a_theme_change_before_the_first_open_retints_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, theme):
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        reader = app_window._pages["reader"]
        _show_exposed(qtbot, app_window)
        _prebuild_after(monkeypatch, reader, 1)
        qtbot.waitUntil(lambda: reader._chrome is not None, timeout=5000)
        parts = _chrome_parts(reader)
        buttons = (reader._zoom_in_btn, reader._zoom_out_btn,
                   reader._view_btn)
        icons = [b.icon().cacheKey() for b in buttons]
        target = "light" if theme.current_theme() != "light" else "dark"
        theme.set_theme(target)
        assert theme.tokens()["surfaces.bg_1"] in reader._top_bar.styleSheet()
        assert not any(old == b.icon().cacheKey()
                       for old, b in zip(icons, buttons))
        reader = _go(app_window, sample_manga)
        assert reader._open_state == "open"
        assert all(a is b for a, b in zip(_chrome_parts(reader), parts))
        assert theme.tokens()["surfaces.bg_1"] in reader._top_bar.styleSheet()

    def test_shutdown_before_it_builds_nothing(
            self, app_window, qapp, qtbot, monkeypatch):
        reader = app_window._pages["reader"]
        _show_exposed(qtbot, app_window)
        _prebuild_after(monkeypatch, reader, 100)
        assert reader._chrome_prebuild_timer.isActive()
        reader.shutdown_page_loader()
        assert not reader._chrome_prebuild_timer.isActive()
        qtbot.wait(300)
        assert reader._chrome is None
        assert _top_bars(reader) == []
