"""The PDF render lane's page renderer is made and connected on the GUI
thread and handed to the lane's host thread, which makes and connects no
Qt object: that thread keeps the interpreter lock, and the renderer's
constructor waits for Qt's signal/slot mutexes (page_files.py's notes).
After a renderer had to be dropped the lane retires instead of making a
new one, and its pages render on the decode workers until the next
chapter, which gets a new lane. Real loader, lanes and PDFs; forwarding
spies and event holds only."""

from __future__ import annotations

import logging
import threading
import time

import pytest
import shiboken6

from .test_page_files_pdf import _assert_lane_gone, _lane_loader, _on_lane, _vector_pdf


def _same(a, b) -> bool:
    return shiboken6.getCppPointer(a) == shiboken6.getCppPointer(b)


def _on_gui_thread() -> bool:
    from PySide6.QtCore import QCoreApplication, QThread
    return _same(QThread.currentThread(), QCoreApplication.instance().thread())


@pytest.fixture(autouse=True)
def _pdf_and_free_lock():
    pytest.importorskip("pikepdf")
    from memanga.gui.quick.reader import page_files
    assert not page_files._QT_PDF_LANE.locked()
    yield
    assert not page_files._QT_PDF_LANE.locked()


def _reusing():
    """A page renderer that answers every request after its first with
    the first one's id (Qt's answer for a request it never rendered)."""
    from PySide6.QtPdf import QPdfPageRenderer

    class Reusing(QPdfPageRenderer):
        def __init__(self):
            super().__init__()
            self.asked = 0

        def requestPage(self, page, size, options):
            self.asked += 1
            if self.asked == 1:
                return super().requestPage(page, size, options)
            return 1  # the first request's id, as if still pending
    return Reusing


class _Made(list):
    """(renderer, made on the GUI thread) per call; ``kind`` is the class
    made."""

    kind = None


@pytest.fixture
def made(monkeypatch):
    """Stands in for page_files._new_pdf_renderer and records each call."""
    from PySide6.QtPdf import QPdfPageRenderer
    from memanga.gui.quick.reader import page_files as rp
    calls = _Made()
    calls.kind = QPdfPageRenderer

    def factory():
        renderer = calls.kind()
        calls.append((renderer, _on_gui_thread()))
        return renderer
    monkeypatch.setattr(rp, "_new_pdf_renderer", factory)
    return calls


@pytest.fixture
def inline_renders(monkeypatch):
    """Forwarding spy on the inline render (a Python thread renders the
    page): the threads that did."""
    from memanga.gui.quick.reader import page_files as rp
    real = rp._render_inline
    threads = []

    def spy(ref, data):
        threads.append(threading.current_thread().name)
        return real(ref, data)
    monkeypatch.setattr(rp, "_render_inline", spy)
    return threads


def test_the_renderer_is_made_on_the_gui_thread_and_lives_on_the_host(
        qapp, qtbot, tmp_path, monkeypatch, made, inline_renders):
    from PySide6.QtPdf import QPdfPageRenderer
    from memanga.gui.quick.reader import page_files as rp
    delivered_on_lane = []
    real_rendered = rp._LaneBridge._on_rendered

    def on_rendered(bridge, *args):
        delivered_on_lane.append(_on_lane())
        return real_rendered(bridge, *args)
    monkeypatch.setattr(rp._LaneBridge, "_on_rendered", on_rendered)
    refs = rp.index_chapter_file(_vector_pdf(tmp_path / "v.pdf", count=2))
    loader, got = _lane_loader(rp.FilesInUse())
    try:
        assert loader.request(0, refs[0], refs[0].width, refs[0].height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        lane = loader._lane
        assert len(made) == 1
        renderer, on_gui = made[0]
        assert on_gui
        assert _same(renderer.thread(), lane.thread)
        assert renderer.renderMode() == QPdfPageRenderer.RenderMode.MultiThreaded
        assert loader.request(1, refs[1], refs[1].width, refs[1].height)
        qtbot.waitUntil(lambda: 1 in got, timeout=10000)
        assert [got[i][2] for i in range(2)] == ["ok", "ok"]
        assert got[1][1].size().toTuple() == (refs[1].width, refs[1].height)
        assert len(made) == 1  # once per lane
        assert delivered_on_lane == [True, True]
        assert inline_renders == []
        assert lane.stats()["requested"] == lane.stats()["rendered"] == 2
    finally:
        loader.shutdown()
    _assert_lane_gone(lane)


def test_a_lane_made_off_the_gui_thread_raises_and_leaves_none(qapp, made):
    from memanga.gui.quick.reader import page_files as rp
    before = set(rp.live_lanes())
    errors = []

    def make():
        try:
            rp.PdfRenderLane()
        except Exception as error:  # noqa: BLE001 (checked below)
            errors.append(error)
    thread = threading.Thread(target=make)
    thread.start()
    thread.join(30)
    assert [type(e) for e in errors] == [RuntimeError]
    assert made == []
    assert set(rp.live_lanes()) == before


def test_a_failing_renderer_leaves_no_lane_and_pages_render_inline(
        qapp, qtbot, tmp_path, monkeypatch, caplog, inline_renders):
    from PySide6.QtCore import QThread
    from memanga.gui.quick.reader import page_files as rp
    started = []

    class Watched(QThread):
        def start(self, *args):
            started.append(self)
            return super().start(*args)

    def broken():
        raise RuntimeError("no renderer")
    monkeypatch.setattr(rp, "QThread", Watched)
    monkeypatch.setattr(rp, "_new_pdf_renderer", broken)
    before = set(rp.live_lanes())
    with pytest.raises(RuntimeError, match="no renderer"):
        rp.PdfRenderLane()
    assert started == [] and set(rp.live_lanes()) == before
    ref = rp.index_chapter_file(_vector_pdf(tmp_path / "v.pdf"))[0]
    caplog.set_level(logging.WARNING, logger="memanga.gui.quick.reader.page_files")
    loader, got = _lane_loader(rp.FilesInUse())
    try:
        assert loader.request(0, ref, ref.width, ref.height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        assert got[0][2] == "ok"
        assert got[0][1].size().toTuple() == (ref.width, ref.height)
        assert loader._lane is None and loader._lane_failed
        assert started == [] and set(rp.live_lanes()) == before
        assert len(inline_renders) == 1 and inline_renders[0].startswith("memanga-reader")
        assert any("render lane did not start" in r.getMessage() for r in caplog.records)
    finally:
        loader.shutdown()


def test_after_a_reused_request_the_lane_retires(
        qapp, qtbot, tmp_path, monkeypatch, made, inline_renders):
    # Job 1's request comes back with job 0's id (Qt's answer for a
    # request it never rendered): job 1 fails, job 2 (queued behind it)
    # and job 3 (later) render on the decode workers, and no renderer is
    # made again.
    from memanga.gui.quick.reader import page_files as rp

    made.kind = _reusing()
    real_open = rp._open_qt_pdf
    lane_opens = []
    entered, release = threading.Event(), threading.Event()

    def open_(source):
        doc = real_open(source)
        if _on_lane():
            lane_opens.append(source)
            if len(lane_opens) == 2:  # job 1 waits here, its file open
                entered.set()
                assert release.wait(30), "the held open was never released"
        return doc
    monkeypatch.setattr(rp, "_open_qt_pdf", open_)
    refs = rp.index_chapter_file(_vector_pdf(tmp_path / "v.pdf", count=3))
    loader, got = _lane_loader(rp.FilesInUse(), max_workers=2)
    try:
        assert loader.request(0, refs[0], refs[0].width, refs[0].height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        lane = loader._lane
        assert loader.request(1, refs[1], refs[1].width, refs[1].height)
        assert entered.wait(10)
        assert loader.request(2, refs[2], refs[2].width, refs[2].height)
        qtbot.waitUntil(lambda: lane.queued() == 1, timeout=10000)
        release.set()
        qtbot.waitUntil(lambda: len(got) == 3, timeout=10000)
        assert loader.request(3, refs[0], refs[0].width, refs[0].height)
        qtbot.waitUntil(lambda: 3 in got, timeout=10000)
        assert [got[i][2] for i in range(4)] == ["ok", rp.DECODE_FAILED, "ok", "ok"]
        for index, ref in ((2, refs[2]), (3, refs[0])):
            assert got[index][1].size().toTuple() == (ref.width, ref.height)
        assert [type(renderer).__name__ for renderer, _gui in made] == ["Reusing"]
        assert len(inline_renders) == 2
        assert all(name.startswith("memanga-reader") for name in inline_renders)
        assert lane.render(refs[0], None, None) is None  # retired: refused at once
        assert lane.thread.isRunning()
        stats = lane.stats()
        assert stats["rebuilt"] == stats["failed"] == 1
        assert stats["requested"] == stats["rendered"] == 1
        assert stats["submitted"] == 3
    finally:
        release.set()
        loader.shutdown()
    _assert_lane_gone(lane)


def _retire_lane(loader, refs, got, qtbot, made):
    """Pages 0 and 1 of *refs* on a lane whose renderer reuses request
    ids: page 1 fails and the lane retires. The lane."""
    from memanga.gui.quick.reader import page_files as rp
    made.kind = _reusing()
    assert loader.request(0, refs[0], refs[0].width, refs[0].height)
    qtbot.waitUntil(lambda: 0 in got, timeout=10000)
    assert loader.request(1, refs[1], refs[1].width, refs[1].height)
    qtbot.waitUntil(lambda: 1 in got, timeout=10000)
    assert [got[i][2] for i in range(2)] == ["ok", rp.DECODE_FAILED]
    lane = loader._lane
    assert lane.retired
    return lane


def test_the_next_chapter_gets_a_new_lane_after_a_retirement(
        qapp, qtbot, tmp_path, monkeypatch, made, inline_renders):
    from PySide6.QtPdf import QPdfPageRenderer
    from memanga.gui.quick.reader import page_files as rp
    refs_a = rp.index_chapter_file(_vector_pdf(tmp_path / "a.pdf", count=2))
    refs_b = rp.index_chapter_file(
        _vector_pdf(tmp_path / "b.pdf", count=2, size=(100, 140)))
    loader, got = _lane_loader(rp.FilesInUse())
    old = new = None
    try:
        old = _retire_lane(loader, refs_a, got, qtbot, made)
        made.kind = QPdfPageRenderer
        token = loader.reset()
        assert loader._lane is None
        assert old.closed
        assert old in rp.live_lanes() or old.thread.isFinished()
        got.clear()
        ref = refs_b[0]
        assert loader.request(0, ref, ref.width, ref.height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        assert got[0][0] == token and got[0][2] == "ok"
        assert got[0][1].size().toTuple() == (ref.width, ref.height)
        new = loader._lane
        assert new is not old
        assert len(made) == 2
        renderer, on_gui = made[1]
        assert on_gui
        assert _same(renderer.thread(), new.thread)
        assert inline_renders == []
        assert new.stats()["requested"] == new.stats()["rendered"] == 1
        assert old.stats()["submitted"] == 2
        qtbot.waitUntil(old.thread.isFinished, timeout=10000)
        token = loader.reset()
        assert old not in rp.live_lanes()
        assert loader._lane is new  # a working lane is kept
        ref = refs_b[1]
        assert loader.request(1, ref, ref.width, ref.height)
        qtbot.waitUntil(lambda: 1 in got, timeout=10000)
        assert got[1][0] == token and got[1][2] == "ok"
        assert len(made) == 2
        joins = []
        real_join = rp.PdfRenderLane.join

        def join(lane, timeout):
            joins.append((lane, timeout))
            return real_join(lane, timeout)
        monkeypatch.setattr(rp.PdfRenderLane, "join", join)
    finally:
        loader.shutdown()
    # reset() looks at the replaced lane without waiting; then one
    # LANE_JOIN_S budget for both lanes, all of it for the first.
    assert len(joins) == 3
    assert joins[0][0] is old and joins[0][1] == 0
    assert joins[1][0] is old and joins[1][1] == rp.LANE_JOIN_S
    assert joins[2][0] is new and 0 <= joins[2][1] <= rp.LANE_JOIN_S
    _assert_lane_gone(new)
    _assert_lane_gone(old)


def test_a_page_of_the_left_chapter_does_not_hold_up_the_new_lane(
        qapp, qtbot, tmp_path, monkeypatch, made, inline_renders):
    from PySide6.QtPdf import QPdfPageRenderer
    from memanga.gui.quick.reader import page_files as rp
    before = set(rp.live_lanes())
    refs_a = rp.index_chapter_file(_vector_pdf(tmp_path / "a.pdf", count=3))
    refs_b = rp.index_chapter_file(
        _vector_pdf(tmp_path / "b.pdf", size=(100, 140)))
    loader, got = _lane_loader(rp.FilesInUse(), max_workers=2)
    entered, release = threading.Event(), threading.Event()
    held = []
    spied = rp._render_inline

    def hold(ref, data):
        # Before the real render: _QT_PDF_LANE stays free meanwhile.
        held.append(ref.page)
        entered.set()
        assert release.wait(30), "the held render was never released"
        return spied(ref, data)
    old = new = None
    try:
        old = _retire_lane(loader, refs_a, got, qtbot, made)
        monkeypatch.setattr(rp, "_render_inline", hold)
        made.kind = QPdfPageRenderer
        ref = refs_a[2]
        assert loader.request(2, ref, ref.width, ref.height)
        assert entered.wait(10)
        started = time.monotonic()
        token = loader.reset()
        assert time.monotonic() - started < 0.5
        got.clear()
        ref = refs_b[0]
        assert loader.request(0, ref, ref.width, ref.height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        assert got[0][0] == token and got[0][2] == "ok"
        assert got[0][1].size().toTuple() == (ref.width, ref.height)
        new = loader._lane
        assert new is not old
        assert new.stats()["rendered"] == 1
        assert held == [2] and inline_renders == []
        release.set()
        qtbot.waitUntil(lambda: loader.wait_idle(0), timeout=10000)
        qtbot.wait(100)  # a stale delivery would be queued by now
        assert 2 not in got
        assert all(delivery[0] == token for delivery in got.values())
        assert len(inline_renders) == 1
        assert len(made) == 2
    finally:
        release.set()
        loader.shutdown()
    _assert_lane_gone(new)
    _assert_lane_gone(old)
    assert set(rp.live_lanes()) == before


def test_a_working_lane_is_kept_for_the_next_chapter(
        qapp, qtbot, tmp_path, made, inline_renders):
    from memanga.gui.quick.reader import page_files as rp
    ref_a = rp.index_chapter_file(_vector_pdf(tmp_path / "a.pdf"))[0]
    ref_b = rp.index_chapter_file(
        _vector_pdf(tmp_path / "b.pdf", size=(100, 140)))[0]
    loader, got = _lane_loader(rp.FilesInUse())
    lane = None
    try:
        assert loader.request(0, ref_a, ref_a.width, ref_a.height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        lane = loader._lane
        token = loader.reset()
        got.clear()
        assert loader.request(0, ref_b, ref_b.width, ref_b.height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        assert got[0][0] == token and got[0][2] == "ok"
        assert loader._lane is lane and not lane.retired
        assert len(made) == 1
        assert inline_renders == []
    finally:
        loader.shutdown()
    _assert_lane_gone(lane)


def test_a_retirement_is_logged_once(
        qapp, qtbot, tmp_path, monkeypatch, caplog, made, inline_renders):
    # As in test_after_a_reused_request_the_lane_retires: job 1 retires
    # the lane while job 2 waits behind it, job 3 comes later.
    from PySide6.QtPdf import QPdfPageRenderer
    from memanga.gui.quick.reader import page_files as rp
    caplog.set_level(logging.WARNING, logger="memanga.gui.quick.reader.page_files")

    def retired_records():
        return [r for r in caplog.records
                if "render lane retired" in r.getMessage()]
    made.kind = _reusing()
    real_open = rp._open_qt_pdf
    lane_opens = []
    entered, release = threading.Event(), threading.Event()

    def open_(source):
        doc = real_open(source)
        if _on_lane():
            lane_opens.append(source)
            if len(lane_opens) == 2:  # job 1 waits here, its file open
                entered.set()
                assert release.wait(30), "the held open was never released"
        return doc
    monkeypatch.setattr(rp, "_open_qt_pdf", open_)
    refs = rp.index_chapter_file(_vector_pdf(tmp_path / "a.pdf", count=3))
    ref_b = rp.index_chapter_file(
        _vector_pdf(tmp_path / "b.pdf", size=(100, 140)))[0]
    loader, got = _lane_loader(rp.FilesInUse(), max_workers=2)
    old = new = None
    try:
        assert loader.request(0, refs[0], refs[0].width, refs[0].height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        old = loader._lane
        assert loader.request(1, refs[1], refs[1].width, refs[1].height)
        assert entered.wait(10)
        assert loader.request(2, refs[2], refs[2].width, refs[2].height)
        qtbot.waitUntil(lambda: old.queued() == 1, timeout=10000)
        release.set()
        qtbot.waitUntil(lambda: len(got) == 3, timeout=10000)
        assert loader.request(3, refs[0], refs[0].width, refs[0].height)
        qtbot.waitUntil(lambda: 3 in got, timeout=10000)
        assert [got[i][2] for i in range(4)] == ["ok", rp.DECODE_FAILED, "ok", "ok"]
        assert len(retired_records()) == 1
        old._retire()  # said once, however often it is called
        assert len(retired_records()) == 1
        made.kind = QPdfPageRenderer
        token = loader.reset()
        got.clear()
        assert loader.request(0, ref_b, ref_b.width, ref_b.height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        assert got[0][0] == token and got[0][2] == "ok"
        new = loader._lane
        assert new is not old
        assert len(retired_records()) == 1
    finally:
        release.set()
        loader.shutdown()
    _assert_lane_gone(new)
    _assert_lane_gone(old)
