"""The PDF render lane's page renderer is made and connected on the GUI
thread and handed to the lane's host thread, which makes and connects no
Qt object: that thread keeps the interpreter lock, and the renderer's
constructor waits for Qt's signal/slot mutexes (page_files.py's notes).
After a renderer had to be dropped the lane retires instead of making a
new one, and its pages render on the decode workers. Real loader, lanes
and PDFs; forwarding spies and event holds only."""

from __future__ import annotations

import logging
import threading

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
    from PySide6.QtPdf import QPdfPageRenderer
    from memanga.gui.quick.reader import page_files as rp

    class Reusing(QPdfPageRenderer):
        def __init__(self):
            super().__init__()
            self.asked = 0

        def requestPage(self, page, size, options):
            self.asked += 1
            if self.asked == 1:
                return super().requestPage(page, size, options)
            return 1  # the first request's id, as if still pending

    made.kind = Reusing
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
