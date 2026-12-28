"""Opening a chapter (the widget reader's test_reader_open: opening, only
the last asked, leaving while opening, failures, the enter grace and the
index thread). Slow opens hold the index at a gate; timer slots are called
directly; nothing sleeps. Tests that only need an open chapter index it in
place (quick_open): no worker thread outlives them."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal

from memanga.gui.quick.reader.layout import Anchor
from memanga.gui.quick.reader.page_files import IndexJob, index_chapter
from memanga.gui.quick.reader import retired
from memanga.gui.quick.reader import session as session_module
from memanga.gui.quick.reader.position import PagedPlace, Saved
from memanga.gui.quick.reader.session import (FAILED, IDLE, NOT_IN_LIBRARY, OPEN, OPENING,
                                              UNAVAILABLE, ReaderSession)

TITLE = "Test Manga"
MANGA = {"title": TITLE, "url": "https://mock.test/m/1", "source": "mock.test",
         "status": "reading", "mode": "manual"}
GROUP_A = "0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b"
INDEX_LOG = "memanga.gui.quick.reader.page_files"


class Held:
    """Chapter-file index jobs wait at a gate of their own (one per file)
    until it is released, then index the real file."""

    def __init__(self, monkeypatch):
        from memanga.gui.quick.reader import page_files

        self._real = page_files.index_chapter_file
        self._lock = threading.Lock()
        self._events: dict[tuple[str, str], threading.Event] = {}
        self._open = False
        self.threads: list[str] = []
        monkeypatch.setattr(page_files, "index_chapter_file", self._index)

    def _event(self, kind: str, path: Path) -> threading.Event:
        with self._lock:
            event = self._events.setdefault((kind, path.name), threading.Event())
            if kind == "gate" and self._open:
                event.set()
            return event

    def _index(self, path, cancelled=None):
        self.threads.append(threading.current_thread().name)
        self._event("started", path).set()
        try:
            self._event("gate", path).wait(30)
            return self._real(path, cancelled=cancelled)
        finally:
            self._event("finished", path).set()

    def release(self, path: Path) -> None:
        self._event("gate", path).set()

    def started(self, path: Path) -> bool:
        return self._event("started", path).wait(5)

    def finished(self, path: Path) -> bool:
        return self._event("finished", path).wait(5)

    def release_all(self) -> None:
        with self._lock:
            self._open = True
            gates = [e for (kind, _name), e in self._events.items() if kind == "gate"]
        for gate in gates:
            gate.set()


@pytest.fixture
def held(monkeypatch):
    index = Held(monkeypatch)
    yield index
    index.release_all()  # no worker is left waiting


@pytest.fixture
def library(config, state, make_cbz):
    """A download folder with chapters 1 (2 pages), 2 (3 pages) and 3
    (4 pages) of TITLE, and the controller the session reads."""
    folder = Path(config.download_dir) / TITLE
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for chapter, pages in (("1", 2), ("2", 3), ("3", 4)):
        source = make_cbz(pages=pages, name=f"source{chapter}.cbz")
        path = folder / f"{TITLE} - Chapter {chapter}.cbz"
        path.write_bytes(source.read_bytes())
        files[chapter] = path
    return SimpleNamespace(controller=SimpleNamespace(config=config, state=state),
                           files=files, folder=folder)


@pytest.fixture
def make_session(qapp, library):
    made = []

    def make(**kwargs):
        session = ReaderSession(library.controller, **kwargs)
        made.append(session)
        return session

    yield make
    for session in made:
        session.shutdown()


def _count(session):
    seen = []
    session.changed.connect(lambda: seen.append(session.state))
    return seen


def _settle(qapp, held, path):
    """The held job for ``path`` is done and its queued result delivered."""
    assert held.finished(path)
    qapp.processEvents()


def test_the_constants_are_the_widget_readers():
    assert (session_module.OPEN_GRACE_MS, session_module.OPENING_NOTICE_MS,
            session_module.ENTER_GRACE_MS) == (50, 150, 0)


# 12
def test_a_quick_chapter_is_open_when_open_returns(make_session, library, monkeypatch):
    monkeypatch.setattr(session_module, "OPEN_GRACE_MS", 30_000)
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=False)
    assert session.state == OPEN
    assert len(session.pages) == 2
    assert session.artifact_path == library.files["1"]
    assert (session.title, session.chapter, session.notice) == (TITLE, "1", False)
    assert session.serial == 1


# 13
def test_a_slow_chapter_says_so_and_opens_when_indexed(make_session, library, held, qtbot):
    session = make_session()
    session.open(MANGA, TITLE, "2", entering=True)
    assert session.state == OPENING
    assert session.notice is False
    assert session._notice_timer.isActive()
    assert session._notice_timer.interval() == 150
    session._on_notice_timeout()
    assert session.notice is True
    held.release(library.files["2"])
    qtbot.waitUntil(lambda: session.state == OPEN, timeout=10_000)
    assert len(session.pages) == 3
    assert session.notice is False
    assert not session._notice_timer.isActive()


# 14
def test_the_index_runs_off_the_interface_thread(make_session, library, held, qtbot,
                                                 monkeypatch):
    seen = []
    real = ReaderSession._on_indexed

    def spy(self, token):
        seen.append(threading.current_thread() is threading.main_thread())
        real(self, token)

    monkeypatch.setattr(ReaderSession, "_on_indexed", spy)
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=True)
    held.release(library.files["1"])
    qtbot.waitUntil(lambda: session.state == OPEN, timeout=10_000)
    assert held.threads and all(name.startswith("memanga-index") for name in held.threads)
    assert seen == [True]


# 15
def test_a_then_b_opens_only_b(make_session, library, held, qapp, qtbot):
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=True)
    held.started(library.files["1"])
    session.open(MANGA, TITLE, "2", entering=False)
    held.release(library.files["1"])
    _settle(qapp, held, library.files["1"])
    assert (session.state, session.chapter, session.pages) == (OPENING, "2", [])
    held.release(library.files["2"])
    qtbot.waitUntil(lambda: session.state == OPEN, timeout=10_000)
    assert (session.chapter, len(session.pages)) == ("2", 3)
    assert session.artifact_path == library.files["2"]


def test_three_in_a_row_open_the_last(make_session, library, held, qapp, qtbot):
    session = make_session()
    for chapter in ("1", "2", "3"):
        session.open(MANGA, TITLE, chapter, entering=chapter == "1")
    held.release(library.files["1"])
    held.release(library.files["2"])
    held.release(library.files["3"])
    qtbot.waitUntil(lambda: session.state == OPEN, timeout=10_000)
    assert (session.chapter, len(session.pages), session.serial) == ("3", 4, 3)


# 16
def test_leaving_while_opening_changes_nothing_later(make_session, library, held, qapp):
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=True)
    held.started(library.files["1"])
    session.leave()
    assert (session.state, session.pages, session.notice) == (IDLE, [], False)
    assert not session._notice_timer.isActive()
    held.release(library.files["1"])
    _settle(qapp, held, library.files["1"])
    assert (session.state, session.pages) == (IDLE, [])


# 17
def test_a_missing_file_fails_at_once(make_session, library, config):
    session = make_session()
    session.open(MANGA, TITLE, "9", entering=True)
    assert session.state == FAILED
    folder = Path(config.download_dir) / TITLE
    assert session.failure == (
        f"Could not load chapter 9 images.\n\nLooked in: {folder}\n"
        "The file may not have been downloaded yet.")
    assert session.artifact_path is None


def test_a_removed_groups_chapter_fails_without_an_index(make_session, library, config,
                                                         state, monkeypatch):
    manga = dict(MANGA, source="mangadex.org", url="https://mangadex.org/title/abc")
    config.set("mangadex.removed_group_ids", [GROUP_A])
    state.set_available_chapters(TITLE, [{"number": "1", "source": "mangadex.org",
                                          "group_ids": [GROUP_A],
                                          "group_names": ["Group A"]}])
    session = make_session()
    asked = []
    monkeypatch.setattr(session._indexer, "request", lambda *a: asked.append(a))
    session.open(manga, TITLE, "1", entering=True)
    assert (session.state, session.failure, asked) == (FAILED, UNAVAILABLE, [])
    assert session.credit == "MangaDex · Group A"


def test_next_and_previous_pass_a_saved_chapter_of_a_removed_group(make_session, library, config, state):
    for number in ("1", "2", "3"):
        state.add_downloaded_chapter(TITLE, number)
    state.set_chapter_groups(TITLE, "2", "mangadex.org", [GROUP_A], [])
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=True)
    assert session.neighbour(+1) == "2"
    config.set("mangadex.removed_group_ids", [GROUP_A])
    assert session.neighbour(+1) == "3"
    session.open(MANGA, TITLE, "3")
    assert session.neighbour(-1) == "1"


def test_a_corrupt_archive_fails_with_one_warning(make_session, library, qtbot, caplog):
    library.files["1"].write_bytes(b"not a zip file")
    session = make_session()
    with caplog.at_level(logging.WARNING, logger=INDEX_LOG):
        session.open(MANGA, TITLE, "1", entering=True)
        qtbot.waitUntil(lambda: session.state == FAILED, timeout=10_000)
    warnings = [r for r in caplog.records
                if r.name == INDEX_LOG and r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert session.failure.startswith("Chapter 1 could not be read.")


def test_an_index_error_fails_and_a_later_open_works(make_session, library, qtbot,
                                                     monkeypatch):
    from memanga.gui.quick.reader import page_files

    real = page_files.index_chapter_file

    def broken(path, cancelled=None):
        raise RuntimeError("broken archive reader")

    monkeypatch.setattr(page_files, "index_chapter_file", broken)
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=True)
    qtbot.waitUntil(lambda: session.state == FAILED, timeout=10_000)
    monkeypatch.setattr(page_files, "index_chapter_file", real)
    session.open(MANGA, TITLE, "2", entering=False)
    qtbot.waitUntil(lambda: session.state == OPEN, timeout=10_000)
    assert len(session.pages) == 3


# 18
def test_a_refused_job_opens_in_place(make_session, library, monkeypatch, caplog):
    session = make_session()

    def refuse(path, is_folder):
        raise RuntimeError("cannot schedule new futures after shutdown")

    monkeypatch.setattr(session._indexer, "request", refuse)
    with caplog.at_level(logging.WARNING, logger="memanga.gui.quick"):
        session.open(MANGA, TITLE, "1", entering=True)
    assert (session.state, len(session.pages)) == (OPEN, 2)
    assert any("indexing it in place" in r.getMessage() for r in caplog.records)


# 19
def test_entering_waits_for_nothing_a_chapter_change_still_does(make_session, library,
                                                                 held, monkeypatch):
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=True)
    assert session.state == OPENING
    # A chapter change waits for the index (a long grace, so the ordering
    # is what is checked, not the clock): released 10 ms later, it opens in
    # the same call.
    monkeypatch.setattr(session_module, "OPEN_GRACE_MS", 30_000)
    timer = threading.Timer(0.01, held.release, args=(library.files["2"],))
    timer.start()
    try:
        session.open(MANGA, TITLE, "2", entering=False)
    finally:
        timer.join()
    assert (session.state, session.chapter, len(session.pages)) == (OPEN, "2", 3)


# 20
def test_shutdown_while_opening(make_session, library, held, qapp):
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=True)
    held.started(library.files["1"])
    session.shutdown()
    assert session.state == IDLE
    held.release(library.files["1"])
    _settle(qapp, held, library.files["1"])
    assert (session.state, session.pages) == (IDLE, [])
    serial = session.serial
    session.open(MANGA, TITLE, "2", entering=True)
    assert (session.state, session.serial) == (IDLE, serial)


# 21
def test_an_unknown_series_fails_without_an_index(make_session, library, monkeypatch):
    session = make_session()
    asked = []
    monkeypatch.setattr(session._indexer, "request", lambda *a: asked.append(a))
    session.open(None, "Gone", "1", entering=True)
    assert (session.state, session.failure, asked) == (FAILED, NOT_IN_LIBRARY, [])
    assert (session.title, session.chapter) == ("Gone", "1")


# 22
def test_changed_once_per_transition(make_session, library, held, qtbot):
    session = make_session()
    seen = _count(session)
    session.open(MANGA, TITLE, "1", entering=True)
    assert seen == [OPENING]
    session._on_notice_timeout()
    session._on_notice_timeout()
    assert seen == [OPENING, OPENING]
    held.release(library.files["1"])
    qtbot.waitUntil(lambda: session.state == OPEN, timeout=10_000)
    assert seen == [OPENING, OPENING, OPEN]
    session.leave()
    session.leave()
    assert seen == [OPENING, OPENING, OPEN, IDLE]
    session.open(MANGA, TITLE, "9", entering=False)
    assert seen[-1:] == [FAILED] and len(seen) == 5


# ── The place in the chapter ───────────────────────────────────

class FakeTimer(QObject):
    """A single-shot timer the test fires itself (``timeout.emit()``)."""

    timeout = Signal()

    def __init__(self):
        super().__init__()
        self.active = False
        self.starts = 0
        self.stops = 0

    def start(self):
        self.active = True
        self.starts += 1

    def stop(self):
        self.active = False
        self.stops += 1

    def isActive(self):  # noqa: N802 (QTimer's name)
        return self.active

    def fire(self):
        self.active = False
        self.timeout.emit()


class InPlaceIndexer(QObject):
    """The chapter indexer without threads: request() indexes on the
    calling thread and returns the job done, so open() finishes at once
    and nothing emits later."""

    indexed = Signal(int)

    def __init__(self, files=None, parent=None):
        super().__init__(parent)
        self.token = 0
        self.closed = False

    def request(self, path, is_folder):
        if self.closed:
            return None
        self.cancel()
        job = IndexJob(self.token, Path(path), bool(is_folder))
        job.pages = index_chapter(job.path, job.is_folder)
        job.done.set()
        return job

    def cancel(self):
        self.token += 1

    def shutdown(self):
        self.closed = True
        self.cancel()


@pytest.fixture
def quick_open(monkeypatch):
    """Every open finishes in its call, indexed on this thread."""
    monkeypatch.setattr(session_module, "OPEN_GRACE_MS", 30_000)
    monkeypatch.setattr(session_module, "ChapterIndexer", InPlaceIndexer)


def _source(session, place=(Anchor(1, 0.5), 1620.0, 2000.0, False), calls=None):
    def source():
        if calls is not None:
            calls.append((session.chapter, len(session.pages)))
        return place
    session.position_source = source


def test_the_autosave_constant_is_the_widget_readers():
    assert session_module.AUTOSAVE_MS == 2000


# 12
def test_open_reads_the_saved_place(make_session, library, state, quick_open):
    state.set_reader_position(TITLE, "2", mode="continuous", page_index=1, page_offset=0.5,
                              page_count=3)
    session = make_session()
    session.open(MANGA, TITLE, "2", entering=False)
    assert session.state == OPEN
    assert session.saved == Saved(anchor=Anchor(1, 0.5))
    session.open(MANGA, TITLE, "1", entering=False)
    assert session.saved is None
    session.open(MANGA, TITLE, "9", entering=False)  # not on disk
    assert session.state == FAILED and session.saved is None


# 13
def test_the_autosave_starts_once_and_saves(make_session, library, state, quick_open):
    timer = FakeTimer()
    session = make_session(autosave_timer=timer)
    session.open(MANGA, TITLE, "2", entering=False)
    _source(session)
    saves = []
    session.position_saved.connect(lambda: saves.append(1))
    session.note_position_change()
    session.note_position_change()
    assert timer.starts == 1
    timer.fire()
    record = state.get_reader_position(TITLE, "2")
    assert (record["page_index"], record["page_offset"], record["page_count"]) == (1, 0.5, 3)
    assert record["scroll_ratio"] == pytest.approx(1620 / 2000)
    assert saves == [1]
    session.note_position_change()
    assert timer.starts == 2


def test_an_autosave_error_is_logged(make_session, library, quick_open, caplog):
    timer = FakeTimer()
    session = make_session(autosave_timer=timer)
    session.open(MANGA, TITLE, "2", entering=False)

    def broken():
        raise RuntimeError("no window")

    session.position_source = broken
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        timer.fire()
    assert any("could not be saved" in r.getMessage() for r in caplog.records)


# 14
def test_nothing_is_saved_while_restoring_read_or_without_pages(make_session, library, state,
                                                               quick_open):
    timer = FakeTimer()
    session = make_session(autosave_timer=timer)
    session.open(MANGA, TITLE, "2", entering=False)
    _source(session, (Anchor(1, 0.5), 1620.0, 2000.0, True))
    session.save_position()
    assert state.get_reader_position(TITLE, "2") is None
    _source(session)
    session.read_marked = True
    session.save_position()
    session.note_position_change()
    assert state.get_reader_position(TITLE, "2") is None
    assert timer.starts == 0
    session.open(MANGA, TITLE, "9", entering=False)
    _source(session)
    session.save_position()
    session.note_position_change()
    assert state.get_reader_position(TITLE, "9") is None
    assert timer.starts == 0


# 15
def test_leaving_another_open_and_shutdown_save_the_chapter_left(make_session, library, state,
                                                                quick_open):
    timer = FakeTimer()
    session = make_session(autosave_timer=timer)
    calls = []
    session.open(MANGA, TITLE, "1", entering=False)
    _source(session, calls=calls)
    timer.start()
    session.leave()
    assert calls == [("1", 2)]
    assert not timer.isActive()
    assert state.get_reader_position(TITLE, "1")["page_count"] == 2
    session.open(MANGA, TITLE, "2", entering=False)
    session.open(MANGA, TITLE, "3", entering=False)
    assert calls == [("1", 2), ("2", 3)]
    assert state.get_reader_position(TITLE, "2")["page_count"] == 3
    session.shutdown()
    assert calls == [("1", 2), ("2", 3), ("3", 4)]
    assert state.get_reader_position(TITLE, "3")["page_count"] == 4
    session.open(MANGA, TITLE, "1", entering=False)  # closed: nothing
    session.save_position()
    assert calls == [("1", 2), ("2", 3), ("3", 4)]


# 16
def test_a_save_at_the_start_clears_the_record(make_session, library, state, quick_open):
    state.set_reader_position(TITLE, "2", mode="continuous", page_index=2, page_count=3)
    session = make_session()
    session.open(MANGA, TITLE, "2", entering=False)
    _source(session, (Anchor(0, 0.01), 7.0, 2000.0, False))
    session.save_position()
    assert state.get_reader_position(TITLE, "2") is None


# ── The series' layout and a paged place ───────────────────────

def test_open_resolves_the_series_options(make_session, library, config, quick_open):
    session = make_session()
    assert session.options["mode"] == "continuous"
    config.set("manga", [dict(MANGA, reader_mode="single", reader_fit="width")])
    session.open(MANGA, TITLE, "2", entering=False)
    assert (session.options["mode"], session.options["fit"]) == ("single", "width")
    config.set("manga", [dict(MANGA, reader_mode="double")])
    session.open(MANGA, TITLE, "1", entering=False)
    assert session.options["mode"] == "double"
    session.open(None, "Elsewhere", "1", entering=False)  # not in the library
    assert session.options["mode"] == "continuous"


def test_a_paged_place_saves_its_view(make_session, library, state, quick_open):
    session = make_session()
    session.open(MANGA, TITLE, "3", entering=False)
    views = ((0, 0), (1, 2), (3, 3))
    _source(session, PagedPlace("double", views, 2))
    session.save_position()
    record = state.get_reader_position(TITLE, "3")
    assert (record["mode"], record["page_index"], record["page_count"]) == ("double", 1, 4)
    _source(session, PagedPlace("double", views, 0))
    session.save_position()
    assert state.get_reader_position(TITLE, "3") is None  # the first view clears


# ── the indexer outlives the session (a worker may still emit) ──────

def test_shutdown_retires_the_indexer_it_made(make_session, library):
    session = make_session()
    indexer = session._indexer
    assert indexer.parent() is session
    session.shutdown()
    session.shutdown()
    assert indexer.parent() is None
    assert sum(owner is indexer for owner in retired._RETIRED) == 1
    assert not indexer.isSignalConnected(
        indexer.metaObject().method(indexer.metaObject().indexOfSignal("indexed(int)")))


def test_an_indexer_given_is_left_to_its_owner(make_session, library):
    indexer = InPlaceIndexer()
    session = make_session(indexer=indexer)
    session.shutdown()
    assert indexer.closed
    assert all(owner is not indexer for owner in retired._RETIRED)


# ── Marking read, the trackers, the neighbour chapters ─────────

class FakeTrackers:
    def __init__(self, queued=True):
        self.queued = queued
        self.calls = []

    def chapter_finished(self, title, labels):
        self.calls.append((title, list(labels)))
        return self.queued


class FakeEvents:
    def __init__(self):
        self.published = []

    def publish(self, event, data=None):
        self.published.append((event, data))


def _with_services(library, trackers=None, events=None):
    controller = library.controller
    return SimpleNamespace(config=controller.config, state=controller.state,
                           trackers=trackers, events=events)


def test_mark_read_once(library, state, quick_open, qapp):
    events, timer = FakeEvents(), FakeTimer()
    session = ReaderSession(_with_services(library, events=events), autosave_timer=timer)
    session.open(MANGA, TITLE, "2", entering=False)
    _source(session)
    session.note_position_change()
    assert timer.active
    state.set_reader_position(TITLE, "2", mode="continuous", page_index=1, page_offset=0.5,
                              page_count=3)
    assert session.mark_read() is True
    assert session.read_marked is True and not timer.active
    assert state.is_chapter_read(TITLE, "2")
    assert state.get_reader_position(TITLE, "2") is None
    assert events.published == [("chapter_read", {"title": TITLE, "chapter": "2"})]
    session.save_position()  # a read chapter's place is not saved again
    assert state.get_reader_position(TITLE, "2") is None
    assert session.mark_read() is False
    assert len(events.published) == 1
    session.open(MANGA, TITLE, "1", entering=False)
    assert session.read_marked is False and session.syncing == []
    session.shutdown()


# The chapter is sent once, only when
# newly read; opening, moving and changing chapter send nothing.
def test_trackers_get_a_newly_read_chapter_only(library, state, quick_open, qapp):
    trackers = FakeTrackers()
    manga = dict(MANGA, trackers={"mal": 12, "anilist": 34})
    session = ReaderSession(_with_services(library, trackers=trackers))
    session.open(manga, TITLE, "2", entering=False)
    session.open(manga, TITLE, "1", entering=False)
    _source(session)
    session.save_position()
    assert trackers.calls == []  # opening, moving, another chapter
    assert session.mark_read() is True
    assert trackers.calls == [(TITLE, ["1"])]
    assert session.syncing == ["AniList", "MyAnimeList"]  # the providers' order
    session.open(manga, TITLE, "1", entering=False)  # read before: nothing sent
    assert session.mark_read() is True
    assert trackers.calls == [(TITLE, ["1"])] and session.syncing == []
    trackers.queued = False
    session.open(manga, TITLE, "2", entering=False)
    assert session.mark_read() is True
    assert trackers.calls[-1] == (TITLE, ["2"]) and session.syncing == []
    session.shutdown()


def test_no_series_marks_nothing(library, state, quick_open, qapp):
    session = ReaderSession(library.controller)
    assert session.mark_read() is False
    session.open(None, "Elsewhere", "1", entering=False)
    assert session.mark_read() is False
    assert session.neighbour(+1) is None and session.has_later() is False
    session.shutdown()


def test_neighbours_and_later_chapters(make_session, library, state, quick_open):
    for chapter in ("1", "2", "3"):
        state.add_downloaded_chapter(TITLE, chapter)
    session = make_session()
    session.open(MANGA, TITLE, "2", entering=False)
    assert (session.neighbour(-1), session.neighbour(+1)) == ("1", "3")
    assert session.has_later() is False
    state.set_available_chapters(TITLE, [{"number": "2"}, {"number": "4"}])
    assert session.has_later() is True
    session.open(MANGA, TITLE, "3", entering=False)
    assert session.neighbour(+1) is None and session.neighbour(-1) == "2"
    # A controller without trackers or events still marks.
    assert session.mark_read() is True and state.is_chapter_read(TITLE, "3")


# ── Remove after reading ──────────────────────────────────────

class FakeTrash:
    """Stands in for ``memanga.gui.trash``: moves into ``folder``."""

    def __init__(self, folder):
        self.folder = folder
        self.moved = []

    def trash_name(self):
        return "Trash"

    def move_to_trash(self, path):
        self.folder.mkdir(exist_ok=True)
        target = self.folder / Path(path).name
        Path(path).rename(target)
        self.moved.append(Path(path).name)
        return str(target)


class FakeNotifier:
    def __init__(self):
        self.added = []

    def add(self, ntype, message, details=None):
        self.added.append((ntype, message, details))


@pytest.fixture
def removing(library, config, state, quick_open, qapp, monkeypatch, tmp_path):
    """removing(setting=True, **session_options) -> (session, timer, trash,
    events): a session whose finished chapters go to a fake trash on the
    test's ticks."""
    from memanga.gui import trash as trash_module

    trash = FakeTrash(tmp_path / "trash")
    monkeypatch.setattr(trash_module, "move_to_trash", trash.move_to_trash)
    monkeypatch.setattr(trash_module, "trash_name", trash.trash_name)
    made = []

    def make(setting=True, **kwargs):
        config.set("reader.remove_after_read", setting)
        events, timer = FakeEvents(), FakeTimer()
        controller = SimpleNamespace(config=config, state=state, trackers=None, events=events,
                                     notifier=FakeNotifier())
        session = ReaderSession(controller, removal_timer=timer, **kwargs)
        made.append(session)
        return session, timer, trash, events

    yield make
    for session in made:
        session.shutdown()


def _tick(timer):
    timer.timeout.emit()


@pytest.mark.parametrize("setting, noted", [(True, True), (False, False), ("yes", False)])
def test_marking_read_notes_the_removal_only_with_the_setting_on(removing, setting, noted):
    session, _timer, _trash, _events = removing(setting)
    session.open(MANGA, TITLE, "2", entering=False)
    path = session.artifact_path
    assert path is not None and path.name == f"{TITLE} - Chapter 2.cbz"
    session.mark_read()
    assert session.removals.pending == ((TITLE, "2", path) if noted else None)


def test_a_chapter_without_a_file_notes_nothing(removing):
    session, _timer, _trash, _events = removing()
    session.open(MANGA, TITLE, "9", entering=False)  # not downloaded
    assert session.artifact_path is None
    session.mark_read()
    assert session.removals.pending is None


def test_the_next_chapter_queues_the_finished_one(removing, library, state):
    session, timer, trash, events = removing()
    state.add_downloaded_chapter(TITLE, "2")
    session.open(MANGA, TITLE, "2", entering=False)
    path = session.artifact_path
    session.mark_read()
    session.open(MANGA, TITLE, "3", entering=False)
    assert session.removals.queue == [(TITLE, "2", path)] and session.removals.pending is None
    assert timer.active and trash.moved == []
    _tick(timer)
    assert trash.moved == [path.name] and not path.exists()
    assert not state.is_chapter_downloaded(TITLE, "2")
    assert ("chapter_removed", {"title": TITLE, "chapter": "2"}) in events.published
    assert library.files["3"].exists() and session.artifact_path.name.endswith("3.cbz")


def test_leaving_the_reader_queues_it(removing):
    session, timer, trash, _events = removing()
    session.open(MANGA, TITLE, "2", entering=False)
    path = session.artifact_path
    session.mark_read()
    session.leave()
    assert session.removals.queue == [(TITLE, "2", path)] and timer.active
    _tick(timer)
    assert trash.moved == [path.name]


def test_reopening_the_finished_chapter_keeps_it(removing):
    session, timer, trash, _events = removing()
    session.open(MANGA, TITLE, "2", entering=False)
    path = session.artifact_path
    session.mark_read()
    session.leave()
    session.open(MANGA, TITLE, "2", entering=False)
    assert session.removals.pending == (TITLE, "2", path) and session.removals.queue == []
    _tick(timer)
    _tick(timer)
    assert trash.moved == [] and path.exists()
    session.leave()
    _tick(timer)
    assert trash.moved == [path.name]


def test_the_removed_chapter_has_no_artifact_path(removing):
    session, timer, _trash, _events = removing()
    session.open(MANGA, TITLE, "2", entering=False)
    session.mark_read()
    session.leave()
    assert session.artifact_path is not None
    _tick(timer)
    assert session.artifact_path is None


def test_the_session_exposes_its_series(removing):
    session, _timer, _trash, _events = removing()
    assert session.manga is None
    session.open(MANGA, TITLE, "2", entering=False)
    assert session.manga is MANGA


# ── A damaged chapter file says so, and R reads it again ─────────

def _png():
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (80, 120), (200, 30, 30)).save(buffer, "PNG")
    return buffer.getvalue()


def _write_cbz(path, pages):
    """The archive at ``path`` written anew with ``pages`` (name, bytes)."""
    import zipfile

    with zipfile.ZipFile(path, "w") as archive:
        for name, data in pages:
            archive.writestr(name, data)


def test_r_reads_a_replaced_archive_again_at_the_same_place(make_session, library,
                                                            quick_open):
    from memanga.gui.quick.reader import page_files

    good = _png()
    path = library.files["3"]
    _write_cbz(path, [("p1.png", good), ("p2.png", b"garbage"), ("p3.png", good),
                      ("p4.png", good)])
    session = make_session()
    session.open(MANGA, TITLE, "3", entering=False)
    assert session.state == OPEN
    assert [p.member for p in session.pages] == ["p1.png", "p2.png", "p3.png", "p4.png"]
    broken = session.pages[1]
    _source(session, (Anchor(2, 0.25), 1000.0, 3000.0, False))
    # Repaired: a rebuilt archive whose members have other names.
    _write_cbz(path, [(f"{i:03d}.png", good) for i in range(1, 5)])
    with pytest.raises(KeyError):
        page_files._decode(broken)  # the old page reference can never load again
    serial = session.serial
    assert session.retry(failed_pages=True) is True
    assert (session.state, session.serial) == (OPEN, serial + 1)
    assert [p.member for p in session.pages] == ["001.png", "002.png", "003.png", "004.png"]
    assert all(p.width == 80 and p.height == 120 for p in session.pages)
    assert session.saved == Saved(anchor=Anchor(2, 0.25))


def test_r_keeps_an_unchanged_chapter_and_one_without_a_failed_page(make_session, library,
                                                                    quick_open):
    good = _png()
    path = library.files["3"]
    _write_cbz(path, [("p1.png", good), ("p2.png", b"garbage")])
    session = make_session()
    session.open(MANGA, TITLE, "3", entering=False)
    _source(session)
    serial = session.serial
    assert session.retry(failed_pages=True) is False  # nothing changed: the page retry runs
    _write_cbz(path, [("a.png", good), ("b.png", good)])
    assert session.retry() is False  # no page failed
    assert (session.state, session.serial) == (OPEN, serial)
    assert [p.member for p in session.pages] == ["p1.png", "p2.png"]


def test_a_chapter_read_in_this_visit_reopens_at_its_place(make_session, library,
                                                           quick_open):
    good = _png()
    path = library.files["3"]
    _write_cbz(path, [("p1.png", good), ("p2.png", b"garbage"), ("p3.png", good)])
    session = make_session()
    session.open(MANGA, TITLE, "3", entering=False)
    _source(session, (Anchor(2, 0.5), 2000.0, 2000.0, False))
    assert session.mark_read() is True  # its saved place is cleared
    _write_cbz(path, [("x1.png", good), ("x2.png", good), ("x3.png", good)])
    assert session.retry(failed_pages=True) is True
    assert session.saved == Saved(anchor=Anchor(2, 0.5))
    # The kept place is for that open only (and none was saved).
    session.position_source = None
    session.open(MANGA, TITLE, "3", entering=False)
    assert session.saved is None


def _online_seam(state, tmp_path, chapter):
    """A held fake ``read_online`` seam with ``chapter`` listed."""
    from quick_fakes import FakeReadOnline

    state.set_available_chapters(TITLE, [{"number": chapter, "source": "mock.test",
                                          "url": f"https://mock.test/c/{chapter}"}])
    seam = FakeReadOnline(tmp_path / "online")
    seam.hold = True
    return seam


def test_a_place_held_for_the_open_is_the_page_fetched_first(make_session, library, state,
                                                             quick_open, tmp_path):
    # R on a chapter whose file is gone opens it online: the place held
    # for that open (none is saved: it was read) is asked for first, and
    # is where it opens.
    good = _png()
    path = library.files["3"]
    _write_cbz(path, [("p1.png", good), ("p2.png", b"garbage"), ("p3.png", good)])
    seam = _online_seam(state, tmp_path, "3")
    session = make_session(read_online=seam, online_defer=lambda fn: None)
    session.open(MANGA, TITLE, "3", entering=False)
    assert session.state == OPEN and session.online is False and seam.firsts == []
    _source(session, (Anchor(2, 0.5), 2000.0, 2000.0, False))
    assert session.mark_read() is True
    assert state.get_reader_position(TITLE, "3") is None
    path.unlink()
    assert session.retry(failed_pages=True) is True
    assert (session.state, session.online, seam.firsts) == (OPENING, True, [2])
    seam.give_page(0, 3, tmp_path / "online" / "001.jpg")
    assert session.state == OPEN and session.saved == Saved(anchor=Anchor(2, 0.5))


def test_a_state_that_cannot_give_the_place_still_opens_online(make_session, library, state,
                                                               monkeypatch, quick_open,
                                                               tmp_path, caplog):
    def unreadable(title, chapter):
        raise OSError("the state could not be read")

    seam = _online_seam(state, tmp_path, "7")
    monkeypatch.setattr(state, "get_reader_position", unreadable)
    session = make_session(read_online=seam, online_defer=lambda fn: None)
    with caplog.at_level(logging.DEBUG, logger="memanga.gui.quick"):
        session.open(MANGA, TITLE, "7", entering=False)
    assert (session.state, session.online) == (OPENING, True)
    assert seam.opens == [(TITLE, "7")] and seam.firsts == [0]
    assert "No saved place for chapter 7" in caplog.text


def test_a_damaged_file_is_named_and_r_reads_it_once_replaced(make_session, library,
                                                              quick_open):
    from memanga.gui.quick.reader.session import unreadable_text
    from memanga.gui.quick.viewmodels.reader_values import ONLINE_RETRY, values

    path = library.files["1"]
    path.write_bytes(b"not a zip file")
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=False)
    assert session.state == FAILED
    assert session.failure == unreadable_text("1", path) == (
        f"Chapter 1 could not be read.\n\nFile: {path}\n"
        "The file may be damaged. Download it again to replace it.")
    assert values(session)["messageText"] == f"{session.failure}\n\n{ONLINE_RETRY}"
    _write_cbz(path, [("a.png", _png()), ("b.png", _png())])
    assert session.retry() is True
    assert (session.state, len(session.pages)) == (OPEN, 2)


def test_r_looks_for_a_missing_file_again(make_session, library, config, quick_open):
    from memanga.gui.quick.reader.session import missing_text
    from memanga.gui.quick.viewmodels.reader_values import ONLINE_RETRY, values

    session = make_session()
    session.open(MANGA, TITLE, "9", entering=False)
    assert session.failure == missing_text("9", Path(config.download_dir) / TITLE)
    assert values(session)["messageText"].endswith(f"\n\n{ONLINE_RETRY}")
    assert session.retry() is True and session.state == FAILED  # still not there
    _write_cbz(library.folder / f"{TITLE} - Chapter 9.cbz", [("a.png", _png())])
    assert session.retry() is True
    assert (session.state, len(session.pages)) == (OPEN, 1)


def test_r_has_nothing_to_open_outside_the_library(make_session, library, quick_open):
    from memanga.gui.quick.viewmodels.reader_values import values

    session = make_session()
    session.open(None, "Gone", "1", entering=False)
    assert session.failure == NOT_IN_LIBRARY
    assert session.retry() is False
    assert values(session)["messageText"] == NOT_IN_LIBRARY


def test_the_signature_follows_a_replaced_file_or_page(tmp_path):
    from memanga.gui.quick.reader.unreadable import chapter_signature

    archive = tmp_path / "c.cbz"
    _write_cbz(archive, [("p1.png", b"garbage")])
    before = chapter_signature(archive, False)
    assert before is not None and before == chapter_signature(archive, False)
    _write_cbz(archive, [("page-1.png", _png())])
    assert chapter_signature(archive, False) != before
    folder = tmp_path / "Chapter 1"
    folder.mkdir()
    (folder / "01.png").write_bytes(b"garbage")
    (folder / "02.png").write_bytes(_png())
    before = chapter_signature(folder, True)
    assert before == chapter_signature(folder, True)
    (folder / "01.png").write_bytes(_png())  # replaced in place: same name, same count
    assert chapter_signature(folder, True) != before
    assert chapter_signature(tmp_path / "gone.cbz", False) is None


# ── A missing chapter never opens, or removes, another chapter's file ──

NEIGHBOUR_NAMES = [f"{TITLE} - Chapter 0010.000.cbz", f"{TITLE} - Chapter 10.cbz"]


def _neighbour(library, state, name):
    """Chapter 10 saved as ``name`` beside the fixture's files and
    recorded as downloaded."""
    path = library.folder / name
    _write_cbz(path, [("a.png", _png()), ("b.png", _png())])
    state.add_downloaded_chapter(TITLE, "10")
    return path


@pytest.mark.parametrize("name", NEIGHBOUR_NAMES)
def test_a_missing_chapter_reads_online_beside_a_neighbour(make_session, library, state,
                                                           quick_open, tmp_path, name):
    library.files["1"].unlink()
    ten = _neighbour(library, state, name)
    seam = _online_seam(state, tmp_path, "1")
    session = make_session(read_online=seam, online_defer=lambda fn: None)
    session.open(MANGA, TITLE, "1", entering=False)
    assert (session.state, session.online) == (OPENING, True)
    assert seam.opens == [(TITLE, "1")]
    assert session.artifact_path != ten


@pytest.mark.parametrize("name", NEIGHBOUR_NAMES)
def test_a_recorded_missing_chapter_says_so_beside_a_neighbour(make_session, library, state,
                                                               config, quick_open, name):
    from memanga.gui.quick.reader.session import missing_text

    library.files["1"].unlink()
    ten = _neighbour(library, state, name)
    state.add_downloaded_chapter(TITLE, "1")
    session = make_session()
    session.open(MANGA, TITLE, "1", entering=False)
    assert session.state == FAILED
    assert session.failure == missing_text("1", Path(config.download_dir) / TITLE)
    assert session.artifact_path is None
    assert ten.exists()


@pytest.mark.parametrize("name", NEIGHBOUR_NAMES)
@pytest.mark.parametrize("recorded", [True, False])
def test_reading_a_missing_chapter_removes_no_neighbour(removing, library, state, tmp_path,
                                                        recorded, name):
    from quick_fakes import FakeReadOnline

    from .page_files import write_pages

    library.files["1"].unlink()
    ten = _neighbour(library, state, name)
    if recorded:
        state.add_downloaded_chapter(TITLE, "1")
        session, timer, trash, _events = removing()
    else:
        folder = tmp_path / "online"
        write_pages(folder, 2)
        state.set_available_chapters(TITLE, [{"number": "1", "source": "mock.test",
                                              "url": "https://mock.test/c/1"}])
        session, timer, trash, _events = removing(read_online=FakeReadOnline(folder),
                                                  online_defer=lambda fn: None)
    session.open(MANGA, TITLE, "1", entering=False)
    if recorded:
        assert session.state == FAILED and session.artifact_path is None
        session.mark_read()
    else:
        assert (session.state, session.online, len(session.pages)) == (OPEN, True, 2)
        assert session.artifact_path != ten
        assert session.mark_read() is True
    assert session.removals.pending is None
    session.leave()
    _tick(timer)
    assert session.removals.pending is None and session.removals.queue == []
    assert ten.exists() and trash.moved == []
    assert state.is_chapter_downloaded(TITLE, "10")


@pytest.mark.parametrize("name", NEIGHBOUR_NAMES)
def test_finishing_a_chapter_removes_its_own_file_only(removing, library, state, name):
    ten = _neighbour(library, state, name)
    state.add_downloaded_chapter(TITLE, "1")
    session, timer, trash, _events = removing()
    session.open(MANGA, TITLE, "1", entering=False)
    assert session.state == OPEN and session.artifact_path == library.files["1"]
    assert session.mark_read() is True
    session.leave()
    _tick(timer)
    assert trash.moved == [library.files["1"].name]
    assert not library.files["1"].exists() and ten.exists()
    assert not state.is_chapter_downloaded(TITLE, "1")
    assert state.is_chapter_downloaded(TITLE, "10")


def test_a_renamed_file_of_a_downloaded_chapter_opens(make_session, library, state,
                                                      quick_open):
    state.add_downloaded_chapter(TITLE, "2")
    renamed = library.folder / f"{TITLE} old copy - Chapter 2 scan.cbz"
    library.files["2"].rename(renamed)
    session = make_session()
    session.open(MANGA, TITLE, "2", entering=False)
    assert session.state == OPEN and len(session.pages) == 3
    assert session.artifact_path == renamed


def test_a_renamed_lettered_chapter_is_not_read_as_its_number(removing, library, state,
                                                              config):
    from memanga.gui.quick.reader.session import missing_text

    lettered = library.folder / f"{TITLE} scan - Chapter 5a.cbz"
    _write_cbz(lettered, [("a.png", _png()), ("b.png", _png())])
    state.add_downloaded_chapter(TITLE, "5")
    state.add_downloaded_chapter(TITLE, "5a")
    session, timer, trash, _events = removing()
    session.open(MANGA, TITLE, "5", entering=False)
    assert session.state == FAILED
    assert session.failure == missing_text("5", Path(config.download_dir) / TITLE)
    assert session.artifact_path is None
    session.mark_read()
    assert session.removals.pending is None
    session.leave()
    _tick(timer)
    assert session.removals.pending is None and session.removals.queue == []
    assert lettered.exists() and trash.moved == []
    assert state.is_chapter_downloaded(TITLE, "5a")
