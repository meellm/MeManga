"""
The widget reader's lazy page window (issues #389, #390).

Covers the reader's page window: no decode on the main thread, memory
bounded by the window instead of the chapter length, paged-mode prefetch,
resume position and failed pages. The page file tests are in
quick/reader/test_page_files.py and test_page_files_pdf.py.
"""

import threading
import time
import zipfile
from pathlib import Path

import pytest

from ..quick.reader.test_page_files import _jpg, _png
from ..quick.reader.test_page_files_pdf import (
    _assert_lane_gone,
    _hold_copy,
    _LaneOpens,
    _open_fds,
    _PdfDocs,
    _vector_pdf,
)


def _stage_chapter(app_window, manga, make_cbz, *, pages, chapter="1"):
    """Drop a downloaded CBZ where the reader looks for it."""
    app_window.config.set("manga", [manga])
    title = manga["title"]
    dl = Path(app_window.config.download_dir) / title
    dl.mkdir(parents=True, exist_ok=True)
    cbz = make_cbz(pages=pages, name=f"ch{chapter}.cbz")
    (dl / f"{title} - Chapter {chapter}.cbz").write_bytes(cbz.read_bytes())
    app_window.app_state.add_downloaded_chapter(title, chapter)
    return title


def _settle(qtbot, reader):
    """Wait until every requested page has come back to the GUI thread."""
    qtbot.waitUntil(lambda: not reader._page_loader.has_pending(),
                    timeout=10000)


def _window_bound(reader):
    """Most pages the reader may hold decoded for its current position."""
    first, last, step = reader._visible_page_range()
    return ((last - first + 1)
            + (reader.PAGE_PREFETCH_AHEAD + reader.PAGE_PREFETCH_BEHIND)
            * step)


# ── Reader page window ───────────────────────────────────────────────────


@pytest.fixture
def decode_spy(monkeypatch):
    """Record which thread decodes which page."""
    from memanga.gui.pages import reader_pages
    calls = []
    real_decode = reader_pages.decode_page

    def spy(ref, *args, **kwargs):
        calls.append((ref.member, threading.current_thread()))
        return real_decode(ref, *args, **kwargs)
    monkeypatch.setattr(reader_pages, "decode_page", spy)
    return calls


class TestReaderLazyLoading:
    def test_open_decodes_only_the_window_and_never_on_main_thread(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            decode_spy):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=30)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        # Every page is known (and laid out) up front...
        assert len(reader._images) == 30
        assert len(reader._page_labels) == 30
        _settle(qtbot, reader)

        # ...but only the pages around the reading position were decoded.
        assert decode_spy, "the visible page was never decoded"
        assert all(t is not threading.main_thread() for _, t in decode_spy)
        decoded = {member for member, _ in decode_spy}
        assert len(decoded) <= _window_bound(reader) < 30
        assert "page000.jpg" in decoded
        assert "page029.jpg" not in decoded

    def test_scrolling_keeps_memory_bounded(self, app_window, qapp, qtbot,
                                            sample_manga, make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=30)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        qapp.processEvents()
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        assert 0 in reader._shown_pages

        sb = reader._scroll.verticalScrollBar()
        assert sb.maximum() > 0
        sb.setValue(sb.maximum() // 2)
        _settle(qtbot, reader)

        first, last, _ = reader._visible_page_range()
        assert first > 2
        assert set(range(first, last + 1)) <= reader._shown_pages
        # The first page left the window: its pixmap is released.
        assert 0 not in reader._shown_pages
        assert reader._page_slots[0].pixmap().isNull()
        assert len(reader._shown_pages) <= _window_bound(reader) + 2
        assert reader._page_cache.total_bytes <= reader.PAGE_CACHE_BYTES

    def test_cache_budget_holds_while_reading_through(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=20)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        qapp.processEvents()
        reader = app_window._pages["reader"]
        reader._page_cache.max_bytes = 3 * 400 * 600 * 4
        sb = reader._scroll.verticalScrollBar()
        for step in range(1, 11):
            sb.setValue(sb.maximum() * step // 10)
            _settle(qtbot, reader)
            assert (reader._page_cache.total_bytes
                    <= reader._page_cache.max_bytes
                    or len(reader._page_cache) == 1)

    def test_single_mode_prefetches_next_pages(self, app_window, qapp,
                                               qtbot, sample_manga,
                                               make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=8)
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        cached = {key[0] for key in reader._page_cache.keys()}
        assert {0, 1, 2, 3} <= cached
        assert 7 not in cached

        # The prefetched page shows at once, without waiting for a worker.
        reader._go_to_page(1)
        assert not reader._page_labels[0].pixmap().isNull()

    def test_double_mode_prefetches_whole_spreads(self, app_window, qapp,
                                                  qtbot, sample_manga,
                                                  make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=12)
        app_window.config.set("gui.reader_view_mode", "double")
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        # Cover alone, then spreads: (0), (1, 2), (3, 4), (5, 6), ...
        # The open view and the next three views are decoded.
        cached = {key[0] for key in reader._page_cache.keys()}
        assert set(range(0, 7)) <= cached
        assert 9 not in cached
        reader._go_to_page(2)
        assert reader._current_page == 1
        assert len(reader._page_labels) == 2
        assert all(not lbl.pixmap().isNull() for lbl in reader._page_labels)

    def test_continuous_resume_decodes_restored_position(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        title = _stage_chapter(app_window, sample_manga, make_cbz, pages=20)
        app_window.app_state.set_reader_position(
            title, "1", mode="continuous", scroll_ratio=0.5)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        qapp.processEvents()  # restore is deferred one event-loop turn
        qapp.processEvents()
        reader = app_window._pages["reader"]
        sb = reader._scroll.verticalScrollBar()
        assert sb.value() == pytest.approx(sb.maximum() * 0.5,
                                           abs=sb.maximum() * 0.05)
        _settle(qtbot, reader)
        first, last, _ = reader._visible_page_range()
        assert first > 2
        assert set(range(first, last + 1)) <= reader._shown_pages
        assert 0 not in reader._shown_pages
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_previous_chapter_results_are_ignored(self, app_window, qapp,
                                                  qtbot, sample_manga,
                                                  make_cbz):
        from PySide6.QtGui import QImage
        _stage_chapter(app_window, sample_manga, make_cbz, pages=4,
                       chapter="1")
        _stage_chapter(app_window, sample_manga, make_cbz, pages=4,
                       chapter="2")
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        old_token = reader._page_loader.token
        reader._go_next_chapter()
        assert reader._chapter == "2"
        _settle(qtbot, reader)

        stale = QImage(7, 7, QImage.Format.Format_RGB32)
        key = (3, *reader._page_targets[3])
        reader._page_cache.clear()
        reader._on_page_ready(old_token, *key, 7, 7, stale)
        assert key not in reader._page_cache
        assert reader._page_slots[3].pixmap().isNull() or \
            reader._page_slots[3].pixmap().width() != 7

    def test_failed_small_page_keeps_its_message_readable(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch,
            tmp_path):
        from PySide6.QtGui import QImage
        from memanga.gui.pages import reader_pages

        def tiny_cbz(pages, name):
            out = tmp_path / name
            with zipfile.ZipFile(out, "w") as zf:
                for i in range(pages):
                    zf.writestr(f"page{i:03d}.jpg", _jpg((12, 12)))
            return out
        monkeypatch.setattr(reader_pages, "decode_page",
                            lambda ref, *args, **kwargs: QImage())
        _stage_chapter(app_window, sample_manga, tiny_cbz, pages=2)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)

        label = reader._page_slots[0]
        metrics = label.fontMetrics()
        assert "couldn't be loaded" in label.text()
        assert label.height() >= metrics.height()
        assert label.width() >= min(metrics.horizontalAdvance(label.text()),
                                    reader._page_target_w)
        # The next page moved down with it.
        assert reader._page_offsets[1] >= (reader._page_offsets[0]
                                           + label.height())

    def test_over_limit_page_says_it_is_too_large(
            self, app_window, qapp, qtbot, sample_manga, tmp_path,
            declared_png):
        """Issue #386: the reader says why the page is missing, and the
        page's declared size doesn't stretch its slot."""
        def cbz_with_bomb(pages, name):
            out = tmp_path / name
            with zipfile.ZipFile(out, "w") as zf:
                zf.writestr("page000.jpg", _jpg((400, 600)))
                zf.writestr("page001.png", declared_png(2048, 65536))
            return out
        _stage_chapter(app_window, sample_manga, cbz_with_bomb, pages=2)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)

        assert 1 in reader._failed_pages
        label = reader._page_slots[1]
        assert label.text() == ("Page 2 is too large to show "
                                "(2048 x 65536 pixels).")
        assert label.height() <= 2 * reader._page_target_w
        assert "couldn't be loaded" not in label.text()

    def test_failed_page_shows_placeholder_and_is_not_retried(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        from PySide6.QtGui import QImage
        from memanga.gui.pages import reader_pages
        calls = []

        def broken(ref, *args, **kwargs):
            calls.append(ref.member)
            return QImage()
        monkeypatch.setattr(reader_pages, "decode_page", broken)
        _stage_chapter(app_window, sample_manga, make_cbz, pages=3)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)

        assert 0 in reader._failed_pages
        assert "couldn't be loaded" in reader._page_slots[0].text()
        before = len(calls)
        reader._update_page_window()
        _settle(qtbot, reader)
        assert len(calls) == before

    def test_leaving_the_reader_releases_pages(self, app_window, qapp,
                                               qtbot, sample_manga,
                                               make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=6)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        assert len(reader._page_cache)
        app_window.show_page("detail", manga=sample_manga)
        assert len(reader._page_cache) == 0
        assert not reader._shown_pages
        assert not reader._page_loader.has_pending()

    def test_close_stops_the_page_workers(self, app_window, qapp, tmp_path):
        from memanga.gui.pages.reader_pages import index_chapter_folder
        (tmp_path / "p.png").write_bytes(_png())
        ref = index_chapter_folder(tmp_path)[0]
        reader = app_window._pages["reader"]
        app_window.close()
        assert reader._page_loader.request(0, ref, 800, 1200) is False

    def test_zoom_resizes_continuous_pages_in_place(self, app_window, qapp,
                                                    qtbot, sample_manga,
                                                    make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=12)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        labels = list(reader._page_labels)
        old_width = labels[0].width()
        old_key = (0, *reader._page_rasters[0])
        assert old_key in reader._page_cache
        assert labels[0].pixmap().size().toTuple() == reader._page_rasters[0]

        reader._zoom_in()
        # Same widgets, new sizes: no per-page widget rebuild on zoom,
        # and the page keeps its pixels while it is enlarged.
        assert reader._page_labels == labels
        assert labels[0].width() > old_width
        assert not labels[0].pixmap().isNull()
        assert reader._image_layout.indexOf(reader._end_panel) >= 0

        qtbot.waitUntil(lambda: not reader._zoom_settle_timer.isActive(),
                        timeout=5000)
        _settle(qtbot, reader)
        new_key = (0, *reader._page_rasters[0])
        assert new_key in reader._page_cache
        assert 0 in reader._shown_pages
        # Sharp: the pixmap is the wanted raster (here the page's natural
        # size, since 110 % enlarges past it), painted at the new size.
        assert reader._page_slots[0].pixmap().size().toTuple() == \
            reader._page_rasters[0]


class TestRemoveAfterReadWithLazyPages:
    """Pages are decoded from the chapter file on demand, so
    remove-after-read (#104) deletes it only once the reader leaves the
    chapter, after its page jobs are cancelled — exactly once."""

    def _finish_chapter(self, app_window, qapp, qtbot, sample_manga,
                        make_cbz, chapters=("1",)):
        app_window.config.set("reader.remove_after_read", True)
        for chapter in chapters:
            title = _stage_chapter(app_window, sample_manga, make_cbz,
                                   pages=20, chapter=chapter)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga,
                             chapter=chapters[0])
        qapp.processEvents()
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        sb = reader._scroll.verticalScrollBar()
        assert sb.maximum() > 0
        sb.setValue(sb.maximum())
        qapp.processEvents()
        _settle(qtbot, reader)
        artifact = (Path(app_window.config.download_dir) / title
                    / f"{title} - Chapter {chapters[0]}.cbz")
        return reader, title, artifact

    def _finish_pdf_chapter(self, app_window, qapp, qtbot, sample_manga,
                            chapters=("1",)):
        """As _finish_chapter, for image-PDF chapters as MeManga writes
        them (img2pdf): 20 JPEG pages of 400 x 600."""
        pytest.importorskip("pikepdf")
        import img2pdf
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("manga", [sample_manga])
        title = sample_manga["title"]
        dl = Path(app_window.config.download_dir) / title
        dl.mkdir(parents=True, exist_ok=True)
        pages = [_jpg((400, 600), color) for color in ("white", "gray") * 10]
        for chapter in chapters:
            (dl / f"{title} - Chapter {chapter}.pdf").write_bytes(
                img2pdf.convert(pages))
            app_window.app_state.add_downloaded_chapter(title, chapter)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga,
                             chapter=chapters[0])
        qapp.processEvents()
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        sb = reader._scroll.verticalScrollBar()
        assert sb.maximum() > 0
        sb.setValue(sb.maximum())
        qapp.processEvents()
        _settle(qtbot, reader)
        return reader, title, dl / f"{title} - Chapter {chapters[0]}.pdf"

    def _finish_vector_chapter(self, app_window, qapp, qtbot, sample_manga,
                               chapters=("1",)):
        """As _finish_pdf_chapter, for chapters of drawn pages only: every
        page renders through the reader's render lane."""
        pytest.importorskip("pikepdf")
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("manga", [sample_manga])
        title = sample_manga["title"]
        dl = Path(app_window.config.download_dir) / title
        dl.mkdir(parents=True, exist_ok=True)
        for chapter in chapters:
            _vector_pdf(dl / f"{title} - Chapter {chapter}.pdf", count=10,
                        size=(200, 300))
            app_window.app_state.add_downloaded_chapter(title, chapter)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga,
                             chapter=chapters[0])
        qapp.processEvents()
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        sb = reader._scroll.verticalScrollBar()
        assert sb.maximum() > 0
        sb.setValue(sb.maximum())
        qapp.processEvents()
        _settle(qtbot, reader)
        return reader, title, dl / f"{title} - Chapter {chapters[0]}.pdf"

    def _hold_a_lane_render(self, reader, monkeypatch, qtbot):
        """Hold the next lane render with its document open, and start it
        (smaller rasters than any rendered so far, as _hold_decodes)."""
        lane = reader._page_loader._lane
        assert lane is not None and lane.thread.isRunning()
        opens = _LaneOpens(monkeypatch, hold=True)
        reader._zoom_out()
        qtbot.waitUntil(opens.entered.is_set, timeout=5000)
        return lane, opens

    def _record_removals(self, reader, monkeypatch, artifact):
        """_remove_after_read forwarded, with the descriptors open on
        *artifact* at each call."""
        seen = []
        real_remove = reader._remove_after_read

        def remove(*args):
            seen.append((args, _open_fds(artifact)))
            return real_remove(*args)
        monkeypatch.setattr(reader, "_remove_after_read", remove)
        return seen

    def test_next_waits_for_a_lane_render_then_removes_once(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch):
        # 12: the removal's bounded wait covers a render on the lane; it
        # runs once, with the file closed.
        reader, title, artifact = self._finish_vector_chapter(
            app_window, qapp, qtbot, sample_manga, chapters=("1", "2"))
        assert app_window.app_state.is_chapter_read(title, "1")
        assert reader._page_loader._lane.stats()["rendered"] >= 1
        lane, opens = self._hold_a_lane_render(reader, monkeypatch, qtbot)
        assert _open_fds(artifact) >= 1
        files = reader._files_in_use
        busy_at_wait = []
        real_wait = files.wait_idle

        def wait_idle(timeout, path=None):
            if path == artifact and not busy_at_wait:
                busy_at_wait.append(real_wait(0, path) is False)
                opens.release.set()  # the render ends inside the wait
            return real_wait(timeout, path)
        monkeypatch.setattr(files, "wait_idle", wait_idle)
        seen = self._record_removals(reader, monkeypatch, artifact)
        try:
            reader._go_next_chapter()
        finally:
            opens.release.set()
        assert reader._chapter == "2"
        assert busy_at_wait == [True]
        assert seen == [((title, "1", artifact), 0)]
        assert not artifact.exists()
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert lane.thread.isRunning()  # the reader goes on with it

    def test_close_waits_for_a_lane_render_then_removes(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch):
        # 13: the loader's shutdown joins the lane before the removal
        # wait; the render ends inside the join and the file is removed.
        from memanga.gui.pages import reader_pages as rp
        reader, title, artifact = self._finish_vector_chapter(
            app_window, qapp, qtbot, sample_manga)
        lane, opens = self._hold_a_lane_render(reader, monkeypatch, qtbot)
        joins = []
        real_join = rp.PdfRenderLane.join

        def join(self_, timeout):
            joins.append(timeout)
            opens.release.set()  # the render ends inside the join
            return real_join(self_, timeout)
        monkeypatch.setattr(rp.PdfRenderLane, "join", join)
        seen = self._record_removals(reader, monkeypatch, artifact)
        try:
            assert app_window.close() is True
        finally:
            opens.release.set()
        assert joins == [rp.LANE_JOIN_S]
        _assert_lane_gone(lane)
        assert seen == [((title, "1", artifact), 0)]
        assert not artifact.exists()
        from memanga.state import State
        saved = State(app_window.config.config_dir)
        assert not saved.is_chapter_downloaded(title, "1")
        assert saved.is_chapter_read(title, "1")

    @pytest.mark.slow
    def test_close_with_a_lane_render_past_the_bounds_keeps_the_chapter(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch):
        # 13, second half: the render outlasts the join and the removal
        # wait: the file is kept, the user is told, and the lane is left
        # to the exit backstop until its render ends.
        from memanga.gui.pages import reader_pages as rp
        reader, title, artifact = self._finish_vector_chapter(
            app_window, qapp, qtbot, sample_manga)
        lane, opens = self._hold_a_lane_render(reader, monkeypatch, qtbot)
        seen = self._record_removals(reader, monkeypatch, artifact)
        try:
            began = time.monotonic()
            assert app_window.close() is True
            # The join and the removal wait, each bounded.
            assert (time.monotonic() - began
                    < rp.LANE_JOIN_S + reader.REMOVAL_WAIT_S + 1.5)
            assert seen == []
            assert artifact.exists()
            assert app_window.app_state.is_chapter_downloaded(title, "1")
            assert any("still in use" in n["message"] for n in
                       app_window.app_state.get_notifications())
            assert lane in rp.live_lanes()
            assert not lane.thread.isFinished()
        finally:
            opens.release.set()
        assert lane.join(10)
        _assert_lane_gone(lane)
        assert _open_fds(artifact) == 0

    @pytest.mark.parametrize("how", ["next", "back", "close"])
    def test_a_finished_pdf_is_removed_after_its_document_closes(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch, how):
        docs = _PdfDocs(monkeypatch)
        reader, title, artifact = self._finish_pdf_chapter(
            app_window, qapp, qtbot, sample_manga,
            chapters=("1", "2") if how == "next" else ("1",))
        assert app_window.app_state.is_chapter_read(title, "1")
        # Only the chapter's index opened it; every page came from the
        # document it handed over.
        assert len(docs.opened) == 1
        assert docs.threads()[0].startswith("memanga-index")
        kept = docs.opened[0][1]
        files = reader._files_in_use
        seen = []
        real_remove = reader._remove_after_read

        def remove(*args):
            seen.append((args, docs.closes_of(kept), files._held))
            return real_remove(*args)
        monkeypatch.setattr(reader, "_remove_after_read", remove)
        if how == "next":
            reader._go_next_chapter()
            assert reader._chapter == "2"
        elif how == "back":
            app_window.show_page("detail", manga=sample_manga)
        else:
            app_window.close()
        assert len(seen) == 1
        args, closes_at_removal, held_at_removal = seen[0]
        assert args == (title, "1", artifact)
        # Closed (once) before the file was moved, and no longer kept.
        assert closes_at_removal == 1
        assert held_at_removal is None or held_at_removal.pdf is not kept
        assert not artifact.exists()
        assert app_window.app_state.is_chapter_read(title, "1")
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        if how == "close":
            from memanga.state import State
            saved = State(app_window.config.config_dir)
            assert not saved.is_chapter_downloaded(title, "1")
            assert saved.is_chapter_read(title, "1")

    @pytest.mark.slow
    def test_close_while_a_pdf_page_copies_keeps_the_chapter(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch):
        reader, title, artifact = self._finish_pdf_chapter(
            app_window, qapp, qtbot, sample_manga)
        files = reader._files_in_use
        entered, gate = _hold_copy(monkeypatch)
        # Smaller rasters than any decoded so far: once the zoom settles,
        # a worker copies a page out of the kept document again.
        reader._zoom_out()
        qtbot.waitUntil(entered.is_set, timeout=5000)
        try:
            began = time.monotonic()
            app_window.close()
            # The close waited out the deadline, but no longer.
            assert time.monotonic() - began < reader.REMOVAL_WAIT_S + 1.5
            # The document is still leased: nothing deleted, nothing lost,
            # and the user is told.
            assert artifact.exists()
            assert app_window.app_state.is_chapter_downloaded(title, "1")
            assert any("Couldn't move" in note["message"] for note in
                       app_window.app_state.get_notifications())
        finally:
            gate.set()
        # The lease ends: the document closes and the file is free.
        qtbot.waitUntil(lambda: files.wait_idle(0, artifact), timeout=5000)
        assert files._held is None

    def test_revisit_after_zoom_renders_until_the_chapter_is_left(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            decode_spy):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        # Marked read at once; the file stays while the chapter is open.
        assert app_window.app_state.is_chapter_read(title, "1")
        assert artifact.exists()
        assert app_window.app_state.is_chapter_downloaded(title, "1")
        assert 0 not in reader._shown_pages  # first page was released

        # Zooming out asks for smaller rasters than any decoded so far
        # (400x600 pages are already at their natural size, so zooming in
        # would need no decode at all).
        reader._zoom_out()
        reader._scroll.verticalScrollBar().setValue(0)
        decode_spy.clear()
        _settled_zoom(qtbot, reader)
        assert reader._page_rasters[0] != (400, 600)
        # Page 0 was decoded again, from the kept chapter file.
        assert "page000.jpg" in [member for member, _t in decode_spy]
        assert 0 in reader._shown_pages
        assert reader._page_slots[0].pixmap().size().toTuple() == \
            reader._page_rasters[0]
        assert not reader._failed_pages

        app_window.show_page("detail", manga=sample_manga)
        assert not artifact.exists()
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")

    def test_removal_runs_exactly_once(self, app_window, qapp, qtbot,
                                       sample_manga, make_cbz, monkeypatch):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        calls = []
        real_remove = reader._remove_after_read
        monkeypatch.setattr(reader, "_remove_after_read",
                            lambda *args: (calls.append(args),
                                           real_remove(*args)))
        app_window.show_page("detail", manga=sample_manga)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        app_window.show_page("detail", manga=sample_manga)
        app_window.close()
        assert calls == [(title, "1", artifact)]
        assert not artifact.exists()

    def test_next_chapter_removes_the_finished_one(self, app_window, qapp,
                                                   qtbot, sample_manga,
                                                   make_cbz):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz,
            chapters=("1", "2"))
        assert artifact.exists()
        reader._go_next_chapter()
        assert reader._chapter == "2"
        assert reader._images
        assert not artifact.exists()
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_downloaded(title, "2")

    def test_close_removes_before_the_final_state_flush(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        from memanga.state import State
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        app_window.close()
        assert not artifact.exists()
        saved = State(app_window.config.config_dir)
        assert not saved.is_chapter_downloaded(title, "1")
        assert saved.is_chapter_read(title, "1")

    def test_removal_waits_for_a_running_decode(self, app_window, qapp,
                                                qtbot, sample_manga,
                                                make_cbz, monkeypatch):
        from memanga.gui.pages import reader_pages
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        events = []
        sources = []
        gate = threading.Event()
        real_decode = reader_pages.decode_page

        def slow_decode(ref, *args, **kwargs):
            sources.append(ref.source)
            events.append("decode-start")
            gate.wait(5)
            image = real_decode(ref, *args, **kwargs)
            events.append("decode-end")  # the file read has finished
            return image
        monkeypatch.setattr(reader_pages, "decode_page", slow_decode)
        real_remove = reader._remove_after_read
        monkeypatch.setattr(reader, "_remove_after_read",
                            lambda *args: (events.append("remove"),
                                           real_remove(*args)))

        # Smaller rasters than any decoded so far: once the zoom settles,
        # the workers read the chapter file again.
        reader._zoom_out()
        qtbot.waitUntil(lambda: "decode-start" in events, timeout=5000)
        assert sources[0] == artifact  # a decode is reading this file
        release = threading.Timer(0.3, gate.set)
        release.start()
        try:
            app_window.show_page("detail", manga=sample_manga)
        finally:
            gate.set()
            release.cancel()

        removed_at = events.index("remove")
        before = events[:removed_at]
        assert before.count("decode-start") == before.count("decode-end")
        assert "decode-start" not in events[removed_at:]
        assert not artifact.exists()

    def _hold_decodes(self, reader, monkeypatch, qtbot, artifact):
        """Make the next page decodes block until the returned gate is
        set, and start them: a decode of *artifact* is then running."""
        from memanga.gui.pages import reader_pages
        gate = threading.Event()
        started = threading.Event()
        sources = []
        real_decode = reader_pages.decode_page

        def stuck_decode(ref, *args, **kwargs):
            sources.append(ref.source)
            started.set()
            gate.wait(30)
            return real_decode(ref, *args, **kwargs)
        monkeypatch.setattr(reader_pages, "decode_page", stuck_decode)
        # Smaller rasters than any decoded so far (the 400x600 pages are
        # at their natural size already, so zooming in decodes nothing):
        # once the zoom settles, the workers read the chapter file again.
        reader._zoom_out()
        qtbot.waitUntil(started.is_set, timeout=5000)
        assert sources and sources[0] == artifact
        return gate

    @pytest.mark.slow
    def test_removal_past_the_deadline_is_kept_and_retried(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        # Pages left showing the chapter must refresh once it is removed.
        refreshed = []
        detail = app_window._pages["detail"]
        library = app_window._pages["library"]
        monkeypatch.setattr(
            detail, "_refresh_chapter_list",
            lambda: refreshed.append(("detail", app_window.app_state
                                      .is_chapter_downloaded(title, "1"))))
        monkeypatch.setattr(
            library, "_on_check_done",
            lambda: refreshed.append(("library", app_window.app_state
                                      .is_chapter_downloaded(title, "1"))))
        gate = self._hold_decodes(reader, monkeypatch, qtbot, artifact)
        try:
            began = time.monotonic()
            app_window.show_page("detail", manga=sample_manga)
            # The UI waited out the deadline, but no longer.
            assert time.monotonic() - began < reader.REMOVAL_WAIT_S + 1.5
            # A decode still reads the file: nothing deleted, nothing lost.
            assert artifact.exists()
            assert app_window.app_state.is_chapter_downloaded(title, "1")
            assert reader._removal_queue == [(title, "1", artifact)]
            assert reader._removal_timer.isActive()
        finally:
            gate.set()

        qtbot.waitUntil(lambda: not artifact.exists(), timeout=10000)
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert reader._removal_queue == []
        assert not reader._removal_timer.isActive()
        # Still on Detail, no navigation: both pages heard of the removal
        # and saw the chapter as no longer downloaded.
        qtbot.waitUntil(lambda: ("detail", False) in refreshed
                        and ("library", False) in refreshed, timeout=5000)
        assert detail._stats_label.text().startswith("Downloaded: 0 chapters")

    @pytest.mark.slow
    def test_reopening_a_queued_chapter_keeps_it_until_left_again(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        gate = self._hold_decodes(reader, monkeypatch, qtbot, artifact)
        try:
            app_window.show_page("detail", manga=sample_manga)
            assert reader._removal_queue == [(title, "1", artifact)]
            # The held decode ends just before the reopen, so the loader
            # is idle during the reopen's bounded wait: the exact window
            # in which the queued removal used to delete the file.
            gate.set()
            app_window.show_page("reader", manga=sample_manga, chapter="1")
        finally:
            gate.set()

        assert artifact.exists()
        assert reader._removal_queue == []
        assert reader._pending_removal == (title, "1", artifact)
        assert len(reader._images) == 20
        _settle(qtbot, reader)
        # The chapter was read, so Back saved no resume position and the
        # reopen starts at the top. The pages on screen come from the
        # kept file.
        first, last, _ = reader._visible_page_range()
        assert set(range(first, last + 1)) <= reader._shown_pages
        assert not reader._page_slots[first].pixmap().isNull()
        assert not reader._failed_pages
        assert app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")
        # The retry timer leaves the open chapter alone.
        qtbot.wait(3 * reader.REMOVAL_RETRY_MS)
        assert artifact.exists()

        app_window.show_page("detail", manga=sample_manga)
        assert not artifact.exists()
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")

    @pytest.mark.slow
    def test_close_with_a_stuck_decode_keeps_the_chapter(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        gate = self._hold_decodes(reader, monkeypatch, qtbot, artifact)
        try:
            app_window.close()
        finally:
            gate.set()
        # No retry is possible after close: file and state stay in step,
        # and the user is told why.
        assert artifact.exists()
        assert app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert any("still in use" in n["message"]
                   for n in app_window.app_state.get_notifications())
        assert reader._removal_queue == []


class TestChapterRemovedRefresh:
    """chapter_removed, published after a deferred remove-after-read,
    refreshes pages already showing the manga without navigation."""

    def test_visible_detail_refreshes_hero_and_list(self, app_window, qapp,
                                                    sample_manga,
                                                    monkeypatch):
        title = sample_manga["title"]
        app_window.config.set("manga", [sample_manga])
        for chapter in ("1", "2"):
            app_window.app_state.add_downloaded_chapter(title, chapter)
        app_window.show()
        app_window.show_page("detail", manga=sample_manga)
        detail = app_window._pages["detail"]
        assert detail._stats_label.text().startswith("Downloaded: 2 chapters")
        lists = []
        real_refresh = detail._refresh_chapter_list
        monkeypatch.setattr(detail, "_refresh_chapter_list",
                            lambda: (lists.append(True), real_refresh()))

        app_window.app_state.remove_downloaded_chapter(title, "1")
        app_window.events.publish("chapter_removed",
                                  {"title": "Other Manga", "chapter": "1"})
        app_window.events.poll()
        assert lists == []  # another manga: untouched

        app_window.events.publish("chapter_removed",
                                  {"title": title, "chapter": "1"})
        app_window.events.poll()
        assert lists == [True]
        assert detail._stats_label.text().startswith("Downloaded: 1 chapters")

    def test_library_schedules_its_refresh(self, app_window, qapp,
                                           sample_manga, monkeypatch):
        library = app_window._pages["library"]
        calls = []
        monkeypatch.setattr(library, "_on_check_done",
                            lambda: calls.append(True))
        app_window.events.publish("chapter_removed",
                                  {"title": sample_manga["title"],
                                   "chapter": "1"})
        app_window.events.poll()
        assert calls == [True]


# ── Layout model in the reader: fit, spreads, anchored position ──────────

# Page sizes of a mixed chapter: narrow pages (under the strip column) of
# very different heights, as in a webtoon.
STRIP_SIZES = [(400, 600), (400, 2400), (400, 1200), (400, 3000),
               (400, 900), (400, 1800), (400, 600), (400, 2000)]


@pytest.fixture
def sized_cbz(tmp_path):
    """Factory: a CBZ maker for _stage_chapter with the given page sizes."""
    def factory(sizes):
        def make(pages, name):
            out = tmp_path / name
            with zipfile.ZipFile(out, "w") as zf:
                for i, size in enumerate(sizes):
                    zf.writestr(f"page{i:03d}.jpg", _jpg(size))
            return out
        return make
    return factory


def _laid_out(qtbot, reader):
    """Let the window settle and the resize debounce re-fit the pages."""
    qtbot.wait(reader.RESIZE_DEBOUNCE_MS + 80)
    qtbot.waitUntil(
        lambda: (not reader._relayout_timer.isActive()
                 and reader._layout_viewport
                 == reader._layout_viewport_size()),
        timeout=5000)


def _open_shown(app_window, qapp, qtbot, manga, make, *, mode, pages=8):
    app_window.config.set("gui.reader_view_mode", mode)
    title = _stage_chapter(app_window, manga, make, pages=pages)
    app_window.show()
    app_window.show_page("reader", manga=manga, chapter="1")
    qapp.processEvents()
    reader = app_window._pages["reader"]
    _laid_out(qtbot, reader)
    return reader, title


def _top_anchor(reader):
    """The page and offset actually at the top of the viewport."""
    from memanga.gui.pages import reader_layout as rl
    y = reader._scroll.verticalScrollBar().value()
    return rl.capture_anchor(reader._page_offsets, reader._page_heights, y)


def _same_place(reader, before, after):
    assert after.page == before.page
    height = reader._page_heights[after.page]
    assert abs(after.offset - before.offset) * height <= 1


def _padded_viewport(reader):
    from memanga.gui.pages import reader_layout as rl
    inner, _pad = rl.paged_viewport(reader._layout_viewport_size())
    return inner


class TestPagedFit:
    def test_single_page_fits_the_window_without_scrolling(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="single", pages=3)
        assert reader._fit == "page"
        label = reader._page_labels[0]
        width, height = _padded_viewport(reader)
        assert label.width() <= width and label.height() <= height
        # Fitted, not just small: one axis fills the padded viewport.
        assert width - label.width() <= 1 or height - label.height() <= 1
        assert reader._scroll.verticalScrollBar().maximum() == 0
        assert reader._scroll.horizontalScrollBar().maximum() == 0

    def test_resize_refits_once_after_the_debounce(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="single", pages=3)
        assert reader._relayout_timer.isSingleShot()
        assert reader._relayout_timer.interval() == 120
        calls = []
        real = reader._rebuild_images
        monkeypatch.setattr(reader, "_rebuild_images",
                            lambda: (calls.append(True), real()))
        before = reader._page_labels[0].size()

        app_window.resize(app_window.width() + 200,
                          app_window.height() + 120)
        qtbot.waitUntil(lambda: len(calls) == 1, timeout=5000)
        qtbot.wait(reader.RESIZE_DEBOUNCE_MS * 3)
        assert len(calls) == 1  # no feedback loop (scroll bars, ...)
        assert reader._page_labels[0].size() != before
        assert reader._scroll.verticalScrollBar().maximum() == 0

        # The same size again: nothing to lay out.
        reader._schedule_relayout()
        qtbot.wait(reader.RESIZE_DEBOUNCE_MS * 3)
        assert len(calls) == 1

    def test_fit_keys_change_and_remember_the_fit(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        # Pages larger than the window, so no fit hits the 2x cap.
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz([(1000, 1500)] * 3),
                                    mode="single", pages=3)

        def press(key):
            reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key,
                                           Qt.KeyboardModifier.NoModifier))

        width, _height = _padded_viewport(reader)
        press(Qt.Key.Key_W)
        assert reader._fit == "width"
        label = reader._page_labels[0]
        # Fit width: the page (taller than the window now) fills the
        # width left beside the vertical scroll bar.
        bar = reader._scroll.verticalScrollBar().sizeHint().width()
        assert abs(label.width() - (width - bar)) <= 1
        # ...and it opens at the top of the page, not in its middle.
        vbar = reader._scroll.verticalScrollBar()
        assert vbar.maximum() > 0 and vbar.value() == 0

        # Zoom keeps the point at the centre of the window.
        vbar.setValue(vbar.maximum() // 2)
        span = vbar.maximum() + vbar.pageStep()
        centre = (vbar.value() + vbar.pageStep() / 2) / span
        reader._zoom_in()
        span = vbar.maximum() + vbar.pageStep()
        assert (vbar.value() + vbar.pageStep() / 2) / span == \
            pytest.approx(centre, abs=0.01)
        reader._reset_zoom()
        press(Qt.Key.Key_O)
        assert reader._page_labels[0].size().toTuple() == (1000, 1500)
        # W and B give width and page (F is fullscreen now).
        press(Qt.Key.Key_W)
        assert reader._fit == "width"
        press(Qt.Key.Key_B)
        assert reader._fit == "page"
        press(Qt.Key.Key_H)
        entry = next(m for m in app_window.config.get("manga")
                     if m["title"] == title)
        assert entry["reader_fit"] == "height"

        app_window.show_page("detail", manga=sample_manga)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        assert reader._fit == "height"

    def test_two_up_wide_page_is_alone_and_steps_return(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        sizes = [(400, 600)] * 3 + [(1200, 600)] + [(400, 600)] * 4
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(sizes), mode="double")
        assert reader._views == [(0, 0), (1, 2), (3, 3), (4, 5), (6, 7)]
        reader._go_to_page(3)
        assert reader._current_view() == (3, 3)
        assert len(reader._page_labels) == 1
        label = reader._page_labels[0]
        width, height = _padded_viewport(reader)
        assert width - label.width() <= 1 or height - label.height() <= 1

        seen = [reader._current_view()]
        for step in (+1, +1, -1, -1):
            reader._page_step(step)
            seen.append(reader._current_view())
        assert seen == [(3, 3), (4, 5), (6, 7), (4, 5), (3, 3)]
        # A pair shares one height and touches.
        reader._go_to_page(4)
        left, right = reader._page_labels
        assert left.height() == right.height()
        assert reader._scroll.horizontalScrollBar().maximum() == 0


    @pytest.mark.parametrize("layout, target, first",
                             [("single", 1, 1), ("double", 2, 1)])
    def test_prefetched_view_shows_at_once_on_a_visible_reader(
            self, app_window, qapp, qtbot, sample_manga, make_cbz, layout,
            target, first):
        from memanga.gui.pages import reader_layout as rl
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode=layout, pages=12)
        _settle(qtbot, reader)
        viewport = reader._layout_viewport
        view = reader._views[rl.view_index(reader._views, target)]
        expected = reader._view_sizes(view)
        rasters = {index: reader._raster_for(index, size)
                   for index, size in expected.items()}
        # The next view was prefetched at the raster it is shown at...
        for index, (w, h) in rasters.items():
            assert (index, w, h) in reader._page_cache

        reader._go_to_page(target)
        # ...so the page turn shows it at once, from the cache, laid out
        # for the same viewport.
        assert reader._current_page == first
        assert reader._layout_viewport == viewport
        assert reader._page_targets == expected
        assert all(not lbl.pixmap().isNull() for lbl in reader._page_labels)
        assert all(lbl.state() == "sharp" for lbl in reader._page_labels)
        for index, (w, h) in rasters.items():
            assert not reader._page_loader.is_pending((index, w, h))


    @pytest.mark.parametrize("fit", ["width", "page"])
    def test_open_lays_out_once_at_the_final_size(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz, fit):
        make = sized_cbz([(1000, 1500)] * 3)
        for chapter in ("1", "2"):
            title = _stage_chapter(app_window, sample_manga, make, pages=3,
                                   chapter=chapter)
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.config.update_manga(
            title, lambda entry: entry.update(reader_fit=fit))
        app_window.show()
        qapp.processEvents()
        reader = app_window._pages["reader"]

        def check(open_chapter):
            open_chapter()
            # Straight after opening: the final size, at the page's top.
            size = reader._page_labels[0].size()
            assert reader._scroll.verticalScrollBar().value() == 0
            _laid_out(qtbot, reader)
            assert reader._page_labels[0].size() == size
            bar = reader._scroll.verticalScrollBar()
            assert bar.value() == 0
            if fit == "width":
                assert bar.maximum() > 0  # the page overflows downwards

        check(lambda: app_window.show_page("reader", manga=sample_manga,
                                           chapter="1"))
        check(lambda: (app_window.show_page("detail", manga=sample_manga),
                       app_window.show_page("reader", manga=sample_manga,
                                            chapter="1")))
        check(reader._go_next_chapter)
        assert str(reader._chapter) == "2"

    def test_resize_keeps_a_page_read_from_its_top(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 3),
                                mode="single", pages=3)
        _key(reader, "Key_W")
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 0 and bar.value() == 0
        width, height = app_window.width(), app_window.height()
        for size in ((width + 200, height + 150), (width, height)):
            before = reader._page_labels[0].size()
            app_window.resize(*size)
            qtbot.waitUntil(
                lambda: reader._page_labels[0].size() != before,
                timeout=5000)
            _laid_out(qtbot, reader)
            assert reader._scroll.verticalScrollBar().value() == 0


class TestAnchoredPosition:
    def _scroll_into(self, reader, page, fraction):
        y = (reader._page_offsets[page]
             + int(reader._page_heights[page] * fraction))
        reader._scroll.verticalScrollBar().setValue(y)
        return _top_anchor(reader)

    def test_zoom_keeps_the_page_and_offset_at_the_top(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        before = self._scroll_into(reader, 3, 0.4)
        for zoom in (reader._zoom_in, reader._zoom_in,
                     reader._zoom_out, reader._zoom_out):
            zoom()
            assert reader._pending_anchor is None
            _same_place(reader, before, _top_anchor(reader))
        assert reader._zoom_level == pytest.approx(1.0)
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_late_size_correction_above_keeps_the_place(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        from PySide6.QtGui import QImage
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(STRIP_SIZES), mode="continuous")
        _settle(qtbot, reader)
        before = self._scroll_into(reader, 5, 0.3)
        _settle(qtbot, reader)
        w, h = reader._page_targets[0]
        image = QImage(w, h, QImage.Format.Format_RGB32)
        # The decode says page 0 is twice as tall as its header said.
        reader._on_page_ready(reader._page_loader.token, 0, w, h,
                              400, 1200, image)
        qtbot.waitUntil(lambda: reader._page_targets[0] == (400, 1200),
                        timeout=5000)
        assert reader._page_heights[0] == 1200
        _same_place(reader, before, _top_anchor(reader))

    def test_layout_switch_keeps_the_page(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        from memanga.gui.pages import reader_layout as rl
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(STRIP_SIZES), mode="continuous")
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[4] - 20)
        dominant = rl.dominant_page(reader._page_offsets,
                                    reader._page_heights, bar.value(),
                                    reader._scroll.viewport().height())
        assert dominant == 4
        reader._set_view_mode("single")
        assert reader._current_page == 4
        reader._set_view_mode("continuous")
        assert reader._pending_anchor is None
        bar = reader._scroll.verticalScrollBar()
        assert abs(bar.value() - reader._page_offsets[4]) <= 1
        reader._set_view_mode("double")
        assert reader._current_view()[0] <= 4 <= reader._current_view()[1]

    def test_position_saves_and_restores_as_an_anchor(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        before = self._scroll_into(reader, 3, 0.4)
        app_window.show_page("detail", manga=sample_manga)
        pos = app_window.app_state.get_reader_position(title, "1")
        assert pos["page_index"] == 3
        assert pos["page_offset"] == pytest.approx(0.4, abs=0.001)
        assert pos["page_count"] == 8
        assert 0 < pos["scroll_ratio"] < 1  # still read by older versions

        app_window.show_page("reader", manga=sample_manga, chapter="1")
        _laid_out(qtbot, reader)
        assert reader._pending_anchor is None
        _same_place(reader, before, _top_anchor(reader))
        assert not app_window.app_state.is_chapter_read(title, "1")

        reader._set_view_mode("single")
        reader._go_to_page(5)
        app_window.show_page("detail", manga=sample_manga)
        pos = app_window.app_state.get_reader_position(title, "1")
        assert (pos["page_index"], pos["page_count"]) == (5, 8)
        assert "page_offset" not in pos
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        assert reader._current_page == 5

    def test_legacy_and_stale_records(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        make = sized_cbz(STRIP_SIZES)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    make, mode="single")
        state = app_window.app_state

        def reopen(**position):
            app_window.show_page("detail", manga=sample_manga)
            state.set_reader_position(title, "1", **position)
            app_window.show_page("reader", manga=sample_manga, chapter="1")
            qapp.processEvents()

        # Older record, ratio only, opened paged: the page at half the
        # strip's height (heights 600, 2400, 1200, 3000, ...).
        reopen(mode="continuous", scroll_ratio=0.5)
        assert reader._current_page == 3

        reader._set_view_mode("continuous")
        reopen(mode="continuous", scroll_ratio=0.5)
        bar = reader._scroll.verticalScrollBar()
        assert bar.value() == pytest.approx(bar.maximum() * 0.5,
                                            abs=bar.maximum() * 0.05)

        # Saved against another page count: page kept, offset dropped.
        reopen(mode="continuous", page_index=3, page_offset=0.5,
               page_count=12)
        assert reader._pending_anchor is None
        bar = reader._scroll.verticalScrollBar()
        assert abs(bar.value() - reader._page_offsets[3]) <= 1

        # An index past the end is ignored.
        reopen(mode="continuous", page_index=8, page_offset=0.5,
               page_count=8)
        assert reader._scroll.verticalScrollBar().value() == 0
        assert not state.is_chapter_read(title, "1")


def _no_tracker_calls(app_window, monkeypatch):
    """Record the tracker updates a read mark would send."""
    asked = []
    monkeypatch.setattr(app_window.trackers, "chapter_finished",
                        lambda *a, **k: asked.append(a) or True)
    return asked


def _key(reader, name):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress,
                                   getattr(Qt.Key, name),
                                   Qt.KeyboardModifier.NoModifier))


def _wheel(reader, delta_y):
    """One plain wheel notch on the page (negative: towards the end)."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    reader.eventFilter(reader._scroll.viewport(), QWheelEvent(
        QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(0, delta_y),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False))


def _drag(reader, delta_y):
    """Press, drag by *delta_y* and release on the page."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    viewport = reader._scroll.viewport()
    for kind, y, button in (
            (QEvent.Type.MouseButtonPress, 200, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseMove, 200 + delta_y, Qt.MouseButton.NoButton),
            (QEvent.Type.MouseButtonRelease, 200 + delta_y,
             Qt.MouseButton.LeftButton)):
        reader.eventFilter(viewport, QMouseEvent(
            kind, QPointF(100, y), QPointF(100, y), button,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


# Explicit forward actions in continuous: keys and a wheel notch down.
FORWARD_ACTIONS = ["Key_Down", "Key_PageDown", "Key_Space", "Key_End",
                   "wheel"]


def _forward(reader, action):
    if action == "wheel":
        _wheel(reader, -120)
    else:
        _key(reader, action)


def _end_on_screen(reader):
    from memanga.gui.pages import reader_layout as rl
    return rl.strip_read(reader._page_offsets, reader._page_heights,
                         reader._scroll.verticalScrollBar().value(),
                         reader._viewport_height())


def _no_removal(reader):
    return reader._pending_removal is None and not reader._removal_queue


def _reopen(app_window, manga, how, request):
    """Leave the reader (Back) or restart the app (close, start again on
    the same config and state). Returns the window to read in."""
    if how == "reopen":
        app_window.show_page("detail", manga=manga)
        return app_window
    from memanga.gui.app import MeMangaApp
    app_window.config.save()
    app_window.close()
    window = MeMangaApp()

    def close():
        window.worker.shutdown()
        window.close()
    request.addfinalizer(close)
    window.show()
    return window


class TestGeometryNeverReads:
    """Changing how the chapter is shown (layout, window size, zoom) is
    not reading it: no read mark, no tracker update, no removal."""

    @pytest.mark.parametrize("layout", ["single", "double"])
    def test_switching_onto_an_unread_tall_last_page_marks_nothing(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, layout):
        from memanga.gui.pages import reader_layout as rl
        app_window.config.set("reader.remove_after_read", True)
        sizes = STRIP_SIZES[:-1] + [(400, 6000)]
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(sizes), mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[7] + 100)
        # The last page fills the window, its end is far below.
        offsets, heights = reader._page_offsets, reader._page_heights
        viewport_h = reader._viewport_height()
        assert rl.dominant_page(offsets, heights, bar.value(),
                                viewport_h) == 7
        assert not rl.strip_read(offsets, heights, bar.value(), viewport_h)

        reader._set_view_mode(layout)
        assert reader._current_view() == reader._views[-1] == (7, 7)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and reader._pending_removal is None

        # Turning forward from the last view is reading it.
        reader._page_step(+1)
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        reader._page_step(+1)
        assert asked == [(title, ["1"])]

    @pytest.mark.parametrize("action", FORWARD_ACTIONS)
    def test_growing_the_window_at_the_end_marks_nothing(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, action):
        from memanga.gui.pages import reader_layout as rl
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]

        # The last page's bottom 60 px below the window.
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        before = bar.value()
        assert last_bottom > (before + reader._viewport_height()
                              + rl.READ_TOLERANCE)

        app_window.resize(app_window.width(), app_window.height() + 300)
        # The window grows (Qt may clamp the value to the smaller range;
        # the end panel below the pages can leave room)...
        qtbot.waitUntil(
            lambda: last_bottom <= (bar.value() + reader._viewport_height()
                                    + rl.READ_TOLERANCE),
            timeout=5000)
        _laid_out(qtbot, reader)
        # ...and the end is on screen now, but nobody scrolled to it.
        assert last_bottom <= (bar.value() + reader._viewport_height()
                               + rl.READ_TOLERANCE)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert reader._pending_anchor is None
        # At or past the end of the last page.
        assert bar.value() >= last_bottom - reader._viewport_height()

        # One explicit forward action with the end on screen finishes it,
        # whether or not the scroll bar can move further; once.
        _forward(reader, action)
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        _forward(reader, action)
        assert asked == [(title, ["1"])]

    def test_zooming_out_at_the_end_marks_nothing_until_forward(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        assert not _end_on_screen(reader)

        reader._zoom_out()
        # The held place could not be reached: the view settled at the
        # bottom, nothing is left held, and the end is on screen.
        assert reader._pending_anchor is None
        assert _end_on_screen(reader)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        _key(reader, "Key_Down")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    def test_chapter_that_fits_after_zoom_out_needs_a_forward_action(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz([(400, 300)] * 3),
                                    mode="continuous", pages=3)
        asked = _no_tracker_calls(app_window, monkeypatch)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 0 and not _end_on_screen(reader)

        # Zoom out rung by rung until the pages fit. The end panel below
        # them is not part of the chapter and may still leave a range.
        def last_bottom():
            return reader._page_offsets[-1] + reader._page_heights[-1]

        for _rung in range(6):
            if last_bottom() <= reader._viewport_height():
                break
            reader._zoom_out()
        assert last_bottom() <= reader._viewport_height()
        assert bar.value() == 0 and _end_on_screen(reader)
        assert not state.is_chapter_read(title, "1")

        # Backward actions and a drag down (onto the panel, when there is
        # a range) are not finishing.
        for name in ("Key_Up", "Key_PageUp", "Key_Home"):
            _key(reader, name)
        _wheel(reader, 120)
        _drag(reader, -150)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        _key(reader, "Key_Space")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    def test_forward_key_waits_for_a_pending_restore(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        title = _stage_chapter(app_window, sample_manga,
                               sized_cbz(STRIP_SIZES), pages=8)
        state = app_window.app_state
        state.set_reader_position(
            title, "1", mode="continuous", page_index=7, page_offset=1.0,
            page_count=8)
        asked = _no_tracker_calls(app_window, monkeypatch)
        # The window is not on screen: the range is not real yet, so the
        # restore waits.
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        assert reader._pending_is_restore

        _wheel(reader, -120)  # a forward action that moves nothing
        assert reader._pending_is_restore
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        # The restore applies once shown; the wheel step made while it was
        # waiting never counts, also after it has applied.
        app_window.show()
        _laid_out(qtbot, reader)
        qtbot.waitUntil(lambda: reader._pending_anchor is None,
                        timeout=5000)
        qapp.processEvents()
        assert _end_on_screen(reader)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert state.get_reader_position(title, "1")

        # A fresh forward action finishes it, once.
        _key(reader, "Key_Down")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        artifact = (Path(app_window.config.download_dir) / title
                    / f"{title} - Chapter 1.cbz")
        app_window.show_page("detail", manga=sample_manga)
        assert asked == [(title, ["1"])]
        assert not artifact.exists()

    def test_relayout_at_the_start_keeps_the_top(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        bar = reader._scroll.verticalScrollBar()
        assert bar.value() == 0
        reader._zoom_in()
        assert bar.value() == 0
        reader._zoom_out()
        assert bar.value() == 0
        reader._set_view_mode("single")
        reader._set_view_mode("continuous")
        assert reader._scroll.verticalScrollBar().value() == 0
        assert not app_window.app_state.is_chapter_read(title, "1")


class TestReadRule:
    @pytest.mark.parametrize("layout", ["continuous", "single"])
    def test_restore_never_marks_read(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, layout):
        """A position saved at the end of an unread chapter is shown as
        saved, and marks nothing; the next forward action does, once.
        (Supersedes the earlier rule that such a restore is dropped.)"""
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("gui.reader_view_mode", layout)
        title = _stage_chapter(app_window, sample_manga,
                               sized_cbz(STRIP_SIZES), pages=8)
        state = app_window.app_state
        state.set_reader_position(
            title, "1", mode=layout, page_index=7,
            page_offset=0.9 if layout == "continuous" else None,
            page_count=8)
        asked = _no_tracker_calls(app_window, monkeypatch)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)

        if layout == "continuous":
            assert reader._pending_anchor is None
            assert _top_anchor(reader).page == 7
            assert _end_on_screen(reader)
        else:
            assert reader._current_view() == reader._views[-1] == (7, 7)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert state.get_reader_position(title, "1")["page_index"] == 7

        if layout == "continuous":
            _key(reader, "Key_End")
        else:
            reader._page_step(+1)
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    @pytest.mark.parametrize("how", ["reopen", "restart"])
    def test_unread_end_keeps_its_place(
            self, request, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, how):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        app_window.resize(app_window.width(), app_window.height() + 300)
        _laid_out(qtbot, reader)
        assert _end_on_screen(reader)
        before = _top_anchor(reader)

        window = _reopen(app_window, sample_manga, how, request)
        state = window.app_state
        assert not state.is_chapter_read(title, "1")
        pos = state.get_reader_position(title, "1")
        assert pos["page_index"] == before.page
        assert pos["page_offset"] == pytest.approx(before.offset, abs=0.001)
        assert pos["page_count"] == 8

        asked = _no_tracker_calls(window, monkeypatch)
        window.show_page("reader", manga=sample_manga, chapter="1")
        reader = window._pages["reader"]
        _laid_out(qtbot, reader)
        assert reader._pending_anchor is None
        _same_place(reader, before, _top_anchor(reader))
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        _key(reader, "Key_End")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    @pytest.mark.parametrize("how", ["reopen", "restart"])
    def test_unread_last_view_keeps_its_place(
            self, request, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, how):
        app_window.config.set("reader.remove_after_read", True)
        sizes = STRIP_SIZES[:-1] + [(400, 6000)]
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(sizes), mode="continuous")
        reader._scroll.verticalScrollBar().setValue(
            reader._page_offsets[7] + 100)
        reader._set_view_mode("single")
        assert reader._current_view() == (7, 7)

        window = _reopen(app_window, sample_manga, how, request)
        state = window.app_state
        assert not state.is_chapter_read(title, "1")
        pos = state.get_reader_position(title, "1")
        assert (pos["mode"], pos["page_index"], pos["page_count"]) == (
            "single", 7, 8)

        asked = _no_tracker_calls(window, monkeypatch)
        window.show_page("reader", manga=sample_manga, chapter="1")
        reader = window._pages["reader"]
        _laid_out(qtbot, reader)
        assert reader._view_mode == "single"
        assert reader._current_view() == reader._views[-1] == (7, 7)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert state.get_reader_position(title, "1")["page_index"] == 7

        reader._page_step(+1)
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    def test_one_view_paged_chapter_is_read_on_opening(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("gui.reader_view_mode", "single")
        title = _stage_chapter(app_window, sample_manga, make_cbz, pages=1)
        asked = _no_tracker_calls(app_window, monkeypatch)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    def test_reading_to_the_end_leaves_no_position(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        reader._scroll.verticalScrollBar().setValue(3000)
        _key(reader, "Key_End")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        app_window.show_page("detail", manga=sample_manga)
        assert app_window.app_state.get_reader_position(title, "1") is None

    def test_leaving_from_the_last_view_clears_the_position(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    make_cbz, mode="double", pages=6)
        reader._go_to_page(5)
        assert reader._current_view() == (5, 5)
        assert app_window.app_state.is_chapter_read(title, "1")
        app_window.show_page("detail", manga=sample_manga)
        assert app_window.app_state.get_reader_position(title, "1") is None

    def test_continuous_marks_read_once_at_the_last_page_bottom(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        state = app_window.app_state
        calls = []
        real = state.mark_chapter_read
        monkeypatch.setattr(state, "mark_chapter_read",
                            lambda *a: (calls.append(a), real(*a))[1])
        bar = reader._scroll.verticalScrollBar()
        viewport_h = reader._scroll.viewport().height()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]

        # The old 0.98 scroll ratio, with the last page still below.
        bar.setValue(int(bar.maximum() * 0.98))
        assert last_bottom > bar.value() + viewport_h + 16
        assert calls == []

        bar.setValue(last_bottom - viewport_h - 17)
        assert calls == []
        bar.setValue(last_bottom - viewport_h - 16)
        assert calls == [(title, "1")]
        bar.setValue(bar.maximum())
        bar.setValue(bar.maximum() - 50)
        bar.setValue(bar.maximum())
        assert calls == [(title, "1")]
        track = reader._progress_track
        assert track.value() == track.maximum()  # the slider at its end


# ── What marks a continuous chapter read: explicit forward input, or the
# user carrying the view past the furthest point it has reached ──────────


def _wheel_scroll(reader, delta_y):
    """A real wheel notch on the page: it goes through the reader's filter
    and Qt's wheel handling, and scrolls the view."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    QApplication.sendEvent(reader._scroll.viewport(), QWheelEvent(
        QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(0, delta_y),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False))


def _drag_path(reader, offsets):
    """Press on the page, move through *offsets* (px from the press, down
    is positive), release."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    viewport = reader._scroll.viewport()

    def send(kind, y, button):
        reader.eventFilter(viewport, QMouseEvent(
            kind, QPointF(100, y), QPointF(100, y), button,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    bar = reader._scroll.verticalScrollBar()
    values = []
    send(QEvent.Type.MouseButtonPress, 300, Qt.MouseButton.LeftButton)
    for offset in offsets:
        send(QEvent.Type.MouseMove, 300 + offset, Qt.MouseButton.NoButton)
        values.append(bar.value())
    send(QEvent.Type.MouseButtonRelease, 300 + offsets[-1],
         Qt.MouseButton.LeftButton)
    return values


class TestReadIntent:
    """The end came on screen by geometry or a restore; only an explicit
    forward input, or the user moving the view past the furthest point it
    has been at, finishes the chapter. Checked before and after leaving,
    when remove-after-read acts."""

    @pytest.fixture
    def opened(self, app_window, qapp, qtbot, sample_manga, sized_cbz,
               monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        artifact = (Path(app_window.config.download_dir) / title
                    / f"{title} - Chapter 1.cbz")
        return reader, title, asked, artifact

    @staticmethod
    def _grow_to_the_end(app_window, qtbot, reader, short_by=0):
        """Grow the window so the end of the chapter comes on screen
        without the user moving the view. With *short_by*, the view stays
        that many px above the end of the last page (the scroll value
        where its bottom edge meets the bottom of the window); the end
        panel below the pages is not part of the chapter."""
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 50)
        assert not _end_on_screen(reader)
        grow = 300 if not short_by else 50 - short_by
        app_window.resize(app_window.width(), app_window.height() + grow)
        qtbot.waitUntil(lambda: _end_on_screen(reader), timeout=5000)
        _laid_out(qtbot, reader)
        assert _end_on_screen(reader)
        return bar

    @staticmethod
    def _unread_and_kept(app_window, reader, title, asked, artifact,
                         manga):
        state = app_window.app_state
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        app_window.show_page("detail", manga=manga)
        assert not state.is_chapter_read(title, "1")
        assert asked == []
        assert artifact.exists() and state.is_chapter_downloaded(title, "1")
        assert state.get_reader_position(title, "1") is not None

    @staticmethod
    def _read_once(app_window, reader, title, asked, artifact, manga):
        state = app_window.app_state
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        app_window.show_page("detail", manga=manga)
        assert asked == [(title, ["1"])]
        assert not artifact.exists()
        assert not state.is_chapter_downloaded(title, "1")
        assert state.get_reader_position(title, "1") is None

    def test_wiggle_back_to_the_same_value_marks_nothing(
            self, app_window, qtbot, sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = self._grow_to_the_end(app_window, qtbot, reader)
        start = bar.value()
        moved = _drag_path(reader, [30, 0])  # up 30 px, then back
        assert moved == [start - 30, start]
        assert bar.value() == start
        self._unread_and_kept(app_window, reader, title, asked, artifact,
                              sample_manga)

    def test_wheel_up_marks_nothing(self, app_window, qapp, qtbot,
                                    sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = self._grow_to_the_end(app_window, qtbot, reader)
        start = bar.value()
        _wheel_scroll(reader, 120)
        qapp.processEvents()
        assert bar.value() < start
        self._unread_and_kept(app_window, reader, title, asked, artifact,
                              sample_manga)

    def test_short_forward_drag_past_the_furthest_point_reads(
            self, app_window, qtbot, sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = self._grow_to_the_end(app_window, qtbot, reader, short_by=2)
        page_end = (reader._page_offsets[-1] + reader._page_heights[-1]
                    - reader._viewport_height())
        remaining = page_end - bar.value()
        assert 0 < remaining <= 8
        assert not app_window.app_state.is_chapter_read(title, "1")
        # A drag (past the 6 px drag threshold: up 10 px first) that ends
        # carrying the view forward over the last page's own pixels.
        moved = _drag_path(reader, [10, -remaining])
        assert moved == [bar.value() - remaining - 10, page_end]
        assert bar.value() == page_end
        self._read_once(app_window, reader, title, asked, artifact,
                        sample_manga)

    def test_drag_at_the_bound_marks_nothing_down_key_does(
            self, app_window, qtbot, sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = self._grow_to_the_end(app_window, qtbot, reader)
        # At or past the end of the last page (below it is the end
        # panel, which is not part of the chapter).
        page_end = (reader._page_offsets[-1] + reader._page_heights[-1]
                    - reader._viewport_height())
        assert bar.value() >= page_end
        _drag_path(reader, [-150])  # down onto the panel, or nothing moves
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        _key(reader, "Key_Down")
        self._read_once(app_window, reader, title, asked, artifact,
                        sample_manga)

    def test_restored_end_wheel_up_and_back_then_wheel_down(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        title = _stage_chapter(app_window, sample_manga,
                               sized_cbz(STRIP_SIZES), pages=8)
        state = app_window.app_state
        state.set_reader_position(title, "1", mode="continuous",
                                  page_index=7, page_offset=0.9,
                                  page_count=8)
        asked = _no_tracker_calls(app_window, monkeypatch)
        artifact = (Path(app_window.config.download_dir) / title
                    / f"{title} - Chapter 1.cbz")
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _laid_out(qtbot, reader)
        bar = reader._scroll.verticalScrollBar()
        assert reader._pending_anchor is None and _end_on_screen(reader)
        restored = bar.value()

        _wheel_scroll(reader, 120)
        qapp.processEvents()
        backed = bar.value()
        assert backed < restored
        _drag_path(reader, [-20])  # forward, still short of the restore
        assert backed < bar.value() < restored
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        _wheel_scroll(reader, -120)
        qtbot.waitUntil(lambda: state.is_chapter_read(title, "1"),
                        timeout=5000)
        self._read_once(app_window, reader, title, asked, artifact,
                        sample_manga)

    @pytest.mark.parametrize("device", ["wheel", "key", "drag"])
    def test_reading_forward_reads_once(
            self, app_window, qapp, qtbot, sample_manga, opened, device):
        reader, title, asked, artifact = opened
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 200)
        for _step in range(40):
            if state.is_chapter_read(title, "1"):
                break
            if device == "wheel":
                _wheel_scroll(reader, -120)
                qapp.processEvents()
            elif device == "key":
                _key(reader, "Key_Down")
            else:
                _drag_path(reader, [-40])
        self._read_once(app_window, reader, title, asked, artifact,
                        sample_manga)

    def test_relayout_restarts_the_furthest_point(
            self, app_window, qapp, qtbot, sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        # Zooming in moves every value up: the furthest point restarts at
        # the new place instead of staying at the old, lower number.
        reader._zoom_in()
        assert bar.value() > last_bottom - reader._viewport_height() - 60
        assert reader._furthest == bar.value()
        reader._zoom_out()  # back to 100 %
        assert reader._furthest == bar.value()
        reader._zoom_out()  # 90 %: the end comes on screen
        assert reader._furthest == bar.value()
        assert _end_on_screen(reader)
        after_zoom = bar.value()
        _wheel_scroll(reader, 120)  # back
        qapp.processEvents()
        assert bar.value() < after_zoom
        _drag_path(reader, [bar.value() - after_zoom])  # forward, same spot
        assert bar.value() == after_zoom
        self._unread_and_kept(app_window, reader, title, asked, artifact,
                              sample_manga)


# ── Rendering: rasters, previews, zoom input and Retry ───────────────────


def _request_spy(reader, monkeypatch):
    """Record every decode request (page, raster w, raster h, source)."""
    calls = []
    real = reader._page_loader.request

    def spy(index, ref, target_w, target_h):
        calls.append((index, target_w, target_h, ref.source))
        return real(index, ref, target_w, target_h)
    monkeypatch.setattr(reader._page_loader, "request", spy)
    return calls


def _zoom_wheel_at(reader, x, y, delta=120):
    """A Ctrl+wheel event at viewport point (x, y)."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    reader.eventFilter(reader._scroll.viewport(), QWheelEvent(
        QPointF(x, y), QPointF(x, y), QPoint(0, 0), QPoint(0, delta),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase, False))


def _settled_zoom(qtbot, reader):
    qtbot.waitUntil(lambda: not reader._zoom_settle_timer.isActive(),
                    timeout=5000)
    _settle(qtbot, reader)


def _all_show_pixels(reader):
    return all(not w.pixmap().isNull() for w in reader._page_labels)


def _point_in_viewport(reader, widget, fx, fy):
    from PySide6.QtCore import QPoint
    corner = widget.mapTo(reader._scroll.viewport(), QPoint(0, 0))
    return (corner.x() + fx * widget.width(),
            corner.y() + fy * widget.height())


class TestRasterAndPreview:
    def test_hidpi_raster_is_one_pixel_per_device_pixel(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        from memanga.gui.pages import reader_layout as rl
        from memanga.gui.pages.reader_page_widget import PageWidget
        reader = app_window._pages["reader"]
        monkeypatch.setattr(reader, "_device_ratio", lambda: 2.0)
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(2000, 3000)] * 3),
                                mode="single", pages=3)
        _settle(qtbot, reader)
        widget = reader._page_labels[0]
        assert isinstance(widget, PageWidget)
        expected = rl.raster_size(widget.size().toTuple(), (2000, 3000), 2.0)
        assert reader._page_rasters[0] == expected
        assert widget.pixmap().size().toTuple() == expected
        assert widget.pixmap().devicePixelRatio() == 1.0
        assert widget.state() == "sharp"
        # The widget shows the cache's own pixmap, not a copy.
        cached = reader._page_cache.get((0, *expected))
        assert cached.cacheKey() == widget.pixmap().cacheKey()

    def test_reader_never_scales_pixmaps_on_the_gui_thread(self):
        from memanga.gui.pages import (reader, reader_page_widget,
                                        reader_view_modes)
        for module in (reader, reader_page_widget, reader_view_modes):
            source = Path(module.__file__).read_text(encoding="utf-8")
            assert "setScaledContents" not in source
            assert ".scaled(" not in source

    def test_zooming_a_page_capped_at_natural_size_decodes_nothing(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=6)
        _settle(qtbot, reader)
        assert reader._page_rasters[0] == (400, 600)  # natural size
        calls = _request_spy(reader, monkeypatch)
        reader._zoom_in()
        _settled_zoom(qtbot, reader)
        first, last, _step = reader._visible_page_range()
        assert not [c for c in calls if first <= c[0] <= last]
        assert all(reader._page_slots[i].state() == "sharp"
                   for i in range(first, last + 1))

    def test_zoom_burst_keeps_pixels_and_asks_once_after(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1600, 2400)] * 6),
                                mode="continuous", pages=6)
        _settle(qtbot, reader)
        showing = sorted(reader._shown_pages)
        assert showing
        calls = _request_spy(reader, monkeypatch)
        for _step in range(5):
            reader._zoom_in()
            # Never blank while the zoom settles.
            assert all(not reader._page_slots[i].pixmap().isNull()
                       for i in showing)
        assert calls == []  # nothing decoded during the burst
        _settled_zoom(qtbot, reader)
        first, last, _step = reader._visible_page_range()
        for index in range(first, last + 1):
            assert len([c for c in calls if c[0] == index]) <= 1
            assert reader._page_slots[index].state() == "sharp"

    @pytest.mark.parametrize("layout", ["single", "double"])
    def test_paged_zoom_resize_and_fit_never_blank_the_view(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            layout):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 6),
                                mode=layout, pages=6)
        reader._go_to_page(1)
        _settle(qtbot, reader)
        assert _all_show_pixels(reader)
        reader._zoom_in()
        assert _all_show_pixels(reader)
        app_window.resize(app_window.width() + 150,
                          app_window.height() + 100)
        _laid_out(qtbot, reader)
        assert _all_show_pixels(reader)
        _key(reader, "Key_W")
        assert _all_show_pixels(reader)

    def test_resize_then_page_turn_shows_the_page_at_once(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 6),
                                mode="single", pages=6)
        _settle(qtbot, reader)
        app_window.resize(app_window.width() + 150,
                          app_window.height() + 100)
        reader._page_step(+1)  # inside the resize debounce
        assert reader._current_page == 1
        assert _all_show_pixels(reader)
        _laid_out(qtbot, reader)
        assert _all_show_pixels(reader)
        _settle(qtbot, reader)
        assert reader._page_labels[0].state() == "sharp"

    def test_no_request_while_zoom_settles_or_after_leaving(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        make = sized_cbz([(1600, 2400)] * 4)
        _stage_chapter(app_window, sample_manga, make, pages=4, chapter="2")
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    make, mode="continuous", pages=4)
        _settle(qtbot, reader)
        old_source = reader._images[0].source
        calls = _request_spy(reader, monkeypatch)
        reader._zoom_in()
        assert reader._zoom_settle_timer.isActive()
        qtbot.wait(30)
        assert calls == []
        reader._go_next_chapter()  # leaves while the zoom settles
        assert not reader._zoom_settle_timer.isActive()
        qtbot.wait(reader.ZOOM_SETTLE_MS * 2)
        assert not [c for c in calls if c[3] == old_source]

    def test_previews_are_released_outside_the_reading_window(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1600, 2400)] * 12),
                                mode="continuous", pages=12)
        _settle(qtbot, reader)
        reader._zoom_in()  # new rasters: the pages on screen are previews
        assert reader._preview_pages
        assert 0 in reader._preview_pages
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[10])
        assert 0 not in reader._preview_pages
        assert reader._page_slots[0].pixmap().isNull()
        assert reader._page_slots[0].state() == "empty"

    def test_ratio_change_rerasters_and_keeps_pixels(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication
        from memanga.gui.pages import reader_layout as rl
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1600, 2400)] * 4),
                                mode="continuous", pages=4)
        _settle(qtbot, reader)
        before = reader._page_rasters[0]
        size = reader._page_targets[0]
        monkeypatch.setattr(reader, "_device_ratio", lambda: 2.0)
        event_type = getattr(QEvent.Type, "DevicePixelRatioChange", None)
        if event_type is not None:
            QApplication.sendEvent(reader, QEvent(event_type))
        else:
            reader._on_ratio_changed()
        assert reader._layout_ratio == 2.0
        assert reader._page_targets[0] == size  # same layout, new raster
        assert reader._page_rasters[0] == rl.raster_size(size, (1600, 2400),
                                                          2.0)
        assert reader._page_rasters[0] != before
        assert not reader._page_slots[0].pixmap().isNull()
        _settle(qtbot, reader)
        assert reader._page_slots[0].state() == "sharp"
        assert reader._page_slots[0].pixmap().size().toTuple() == \
            reader._page_rasters[0]

    def test_older_raster_previews_an_empty_page_only(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        from PySide6.QtGui import QImage
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=4)
        _settle(qtbot, reader)
        widget = reader._page_slots[0]
        raster = reader._page_rasters[0]
        token = reader._page_loader.token
        older = QImage(raster[0] // 2, raster[1] // 2,
                       QImage.Format.Format_RGB32)
        older.fill(0)
        reader._on_page_ready(token, 0, older.width(), older.height(),
                              400, 600, older, "ok")
        # Sharp page: the older raster is cached, not shown.
        assert widget.state() == "sharp"
        assert widget.pixmap().size().toTuple() == raster
        assert (0, older.width(), older.height()) in reader._page_cache
        # Empty page: it beats the placeholder, as a preview.
        widget.release()
        reader._shown_pages.discard(0)
        reader._on_page_ready(token, 0, older.width() - 1,
                              older.height() - 1, 400, 600,
                              older.copy(0, 0, older.width() - 1,
                                         older.height() - 1), "ok")
        assert widget.state() == "preview"
        assert (0, older.width() - 1, older.height() - 1) in \
            reader._page_cache


class TestZoomInput:
    def test_ctrl_wheel_counts_whole_notches(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=4)
        now = [100.0]
        monkeypatch.setattr(reader, "_clock", lambda: now[0])
        _zoom_wheel_at(reader, 100, 100, 60)
        assert reader._zoom_level == pytest.approx(1.0)
        _zoom_wheel_at(reader, 100, 100, 60)
        assert reader._zoom_level == pytest.approx(1.10)
        _zoom_wheel_at(reader, 100, 100, 60)
        now[0] += 0.5  # a pause restarts the count
        _zoom_wheel_at(reader, 100, 100, 60)
        assert reader._zoom_level == pytest.approx(1.10)
        now[0] += 1
        _zoom_wheel_at(reader, 100, 100, 120)
        _zoom_wheel_at(reader, 100, 100, -120)
        assert reader._zoom_level == pytest.approx(1.10)
        now[0] += 1
        _zoom_wheel_at(reader, 100, 100, 240)
        assert reader._zoom_level == pytest.approx(1.50)

    def test_wheel_zoom_keeps_the_strip_point_under_the_cursor(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        from memanga.gui.pages import reader_layout as rl
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(STRIP_SIZES), mode="continuous")
        monkeypatch.setattr(reader, "_clock", lambda: 100.0)
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[3] + 500)
        vx, vy = 150, 300
        point = rl.capture_anchor(reader._page_offsets, reader._page_heights,
                                  bar.value() + vy)

        def under_cursor():
            return (rl.resolve_anchor(reader._page_offsets,
                                      reader._page_heights, point)
                    - bar.value())
        _settle(qtbot, reader)
        showing = sorted(reader._shown_pages)
        assert showing
        _zoom_wheel_at(reader, vx, vy)
        assert abs(under_cursor() - vy) <= 2
        # The cursor zoom keeps the pixels on screen while it settles.
        assert all(not reader._page_slots[i].pixmap().isNull()
                   for i in showing)
        for _step in range(6):  # one gesture: the first step's pin
            _zoom_wheel_at(reader, vx, vy)
        assert reader._zoom_level > 2.0
        assert abs(under_cursor() - vy) <= 2
        assert reader._pending_anchor is None

    @staticmethod
    def _page_point(reader, vx, vy):
        """(page, fx, fy) of the page point at viewport (vx, vy)."""
        viewport = reader._scroll.viewport()
        widget = next(w for w in reader._page_labels
                      if w.geometry().contains(
                          w.parentWidget().mapFrom(viewport,
                                                   _qpoint(vx, vy))))
        x, y = _point_in_viewport(reader, widget, 0, 0)
        return (widget.index(), (vx - x) / widget.width(),
                (vy - y) / widget.height())

    @pytest.mark.parametrize("layout", ["single", "double"])
    def test_wheel_zoom_keeps_the_page_point_under_the_cursor(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, layout):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 6),
                                mode=layout, pages=6)
        monkeypatch.setattr(reader, "_clock", lambda: 100.0)
        reader._go_to_page(1)
        hbar = reader._scroll.horizontalScrollBar()
        vbar = reader._scroll.verticalScrollBar()
        # Zoom until both axes scroll well, then put the view mid-range,
        # so the pin is not held back by a scroll bound on either axis.
        for _rung in range(9):
            if hbar.maximum() >= 200 and vbar.maximum() >= 200:
                break
            reader._zoom_in()
        assert hbar.maximum() >= 200 and vbar.maximum() >= 200
        assert reader._zoom_level < 4.0
        hbar.setValue(hbar.maximum() // 2)
        vbar.setValue(vbar.maximum() // 2)
        _settled_zoom(qtbot, reader)
        qapp.processEvents()
        viewport = reader._scroll.viewport()
        vx, vy = int(viewport.width() * 0.6), int(viewport.height() * 0.6)
        page, fx, fy = self._page_point(reader, vx, vy)
        for _step in range(2):  # one gesture, while rungs remain
            _zoom_wheel_at(reader, vx, vy)
            assert _all_show_pixels(reader)  # never blank
            qapp.processEvents()
            assert 0 < hbar.value() < hbar.maximum()
            assert 0 < vbar.value() < vbar.maximum()
            px, py = _point_in_viewport(reader, reader._page_slots[page],
                                        fx, fy)
            assert abs(px - vx) <= 2
            assert abs(py - vy) <= 2

    def test_wheel_zoom_on_a_page_narrower_than_the_window_clamps(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 6),
                                mode="single", pages=6)
        reader._go_to_page(1)
        _settle(qtbot, reader)
        qapp.processEvents()
        viewport = reader._scroll.viewport()
        vx, vy = int(viewport.width() * 0.6), int(viewport.height() * 0.6)
        page, fx, fy = self._page_point(reader, vx, vy)
        _zoom_wheel_at(reader, vx, vy)
        assert _all_show_pixels(reader)
        qapp.processEvents()
        hbar = reader._scroll.horizontalScrollBar()
        vbar = reader._scroll.verticalScrollBar()
        # Horizontally the page still fits: the pin can't hold there, and
        # the view stays at the bound (the page stays centred).
        assert hbar.maximum() == 0 and hbar.value() == 0
        # Vertically the page now scrolls and the pin holds.
        assert 0 < vbar.value() <= vbar.maximum()
        _px, py = _point_in_viewport(reader, reader._page_slots[page],
                                     fx, fy)
        assert abs(py - vy) <= 2

    @staticmethod
    def _h_centre(reader):
        bar = reader._scroll.horizontalScrollBar()
        return ((bar.value() + bar.pageStep() / 2)
                / (bar.maximum() + bar.pageStep()))

    def test_keyboard_zoom_centres_a_strip_that_becomes_wider(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz([(800, 1200)] * 8),
                                    mode="continuous")
        hbar = reader._scroll.horizontalScrollBar()
        assert hbar.maximum() == 0  # fits the width at 100 %
        reader._scroll.verticalScrollBar().setValue(
            reader._page_offsets[3] + 300)
        before = _top_anchor(reader)
        for _step in range(2):
            _key(reader, "Key_Plus")
            # The top line holds, and the strip's middle stays in the
            # middle of the window instead of the view sticking left.
            _same_place(reader, before, _top_anchor(reader))
            assert abs(self._h_centre(reader) - 0.5) <= 0.01
        assert hbar.maximum() > 0
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_keyboard_zoom_keeps_the_horizontal_centre_of_a_wide_strip(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz([(800, 1200)] * 8),
                                    mode="continuous")
        hbar = reader._scroll.horizontalScrollBar()
        for _rung in range(3):
            _key(reader, "Key_Plus")
        assert hbar.maximum() > 100  # scrolls sideways before and after
        reader._scroll.verticalScrollBar().setValue(
            reader._page_offsets[3] + 300)
        hbar.setValue(int(hbar.maximum() * 0.3))  # off centre
        centre = self._h_centre(reader)
        before = _top_anchor(reader)
        for key in ("Key_Plus", "Key_Plus", "Key_Minus"):
            _key(reader, key)
            assert 0 < hbar.value() < hbar.maximum()
            assert abs(self._h_centre(reader) - centre) <= 0.01
            _same_place(reader, before, _top_anchor(reader))
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_wheel_zoom_waits_for_a_pending_restore(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        from memanga.gui.pages import reader_layout as rl
        title = _stage_chapter(app_window, sample_manga,
                               sized_cbz(STRIP_SIZES), pages=8)
        state = app_window.app_state
        state.set_reader_position(title, "1", mode="continuous",
                                  page_index=5, page_offset=0.5,
                                  page_count=8)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        assert reader._pending_is_restore
        _zoom_wheel_at(reader, 100, 100)
        assert reader._zoom_level == pytest.approx(1.10)
        assert reader._pending_is_restore
        assert reader._pending_anchor == rl.Anchor(5, 0.5)
        app_window.show()
        _laid_out(qtbot, reader)
        qtbot.waitUntil(lambda: reader._pending_anchor is None,
                        timeout=5000)
        anchor = _top_anchor(reader)
        assert anchor.page == 5
        assert abs(anchor.offset - 0.5) * reader._page_heights[5] <= 1
        assert not state.is_chapter_read(title, "1")

    def test_wheel_zoom_out_at_the_end_never_reads(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        _zoom_wheel_at(reader, 150, 300, -120)
        _zoom_wheel_at(reader, 150, 300, -120)
        assert reader._zoom_level < 1.0
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        _key(reader, "Key_End")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_position_saved_after_wheel_zoom_reopens_the_same(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[3] + 800)
        _zoom_wheel_at(reader, 150, 250)
        saved = _top_anchor(reader)
        app_window.show_page("detail", manga=sample_manga)
        pos = app_window.app_state.get_reader_position(title, "1")
        assert pos["page_index"] == saved.page
        assert pos["page_offset"] == pytest.approx(saved.offset, abs=0.001)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        _laid_out(qtbot, reader)
        assert reader._zoom_level == pytest.approx(1.0)
        reopened = _top_anchor(reader)
        assert reopened.page == saved.page
        assert abs(reopened.offset - saved.offset) * \
            reader._page_heights[saved.page] <= 1


def _qpoint(x, y):
    from PySide6.QtCore import QPoint
    return QPoint(x, y)


class TestRetry:
    @staticmethod
    def _broken(monkeypatch, members):
        from PySide6.QtGui import QImage
        from memanga.gui.pages import reader_pages
        real = reader_pages.decode_page

        def decode(ref, *args, **kwargs):
            if ref.member in members:
                return QImage()
            return real(ref, *args, **kwargs)
        monkeypatch.setattr(reader_pages, "decode_page", decode)

    def test_page_over_the_limit_is_known_at_layout_and_never_decoded(
            self, app_window, qapp, qtbot, sample_manga, tmp_path,
            declared_png, monkeypatch):
        def cbz(pages, name):
            out = tmp_path / name
            with zipfile.ZipFile(out, "w") as zf:
                zf.writestr("page000.jpg", _jpg((400, 600)))
                zf.writestr("page001.png", declared_png(2048, 65536))
            return out
        _stage_chapter(app_window, sample_manga, cbz, pages=2)
        reader = app_window._pages["reader"]
        calls = _request_spy(reader, monkeypatch)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        widget = reader._page_slots[1]
        assert widget.state() == "too_large"
        assert widget.retry_button().isHidden()
        _settle(qtbot, reader)
        reader._retry_page(1)
        _key(reader, "Key_R")
        _settle(qtbot, reader)
        assert not [c for c in calls if c[0] == 1]
        assert widget.state() == "too_large"

    def test_failed_page_retries_once_per_request(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        broken = {"page001.jpg", "page004.jpg"}
        self._broken(monkeypatch, broken)
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=5)
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[1])
        _settle(qtbot, reader)
        widget = reader._page_slots[1]
        assert widget.state() == "failed"
        assert not widget.retry_button().isHidden()
        assert widget.retry_button().focusPolicy() == Qt_TabFocus()

        calls = _request_spy(reader, monkeypatch)
        widget.retry_button().click()
        _settle(qtbot, reader)
        assert [c[0] for c in calls] == [1]
        assert widget.state() == "failed"  # no automatic retry

        broken.discard("page001.jpg")
        broken.discard("page004.jpg")
        _key(reader, "Key_R")  # retries the failed pages on screen only
        _settle(qtbot, reader)
        assert [c[0] for c in calls] == [1, 1]
        assert widget.state() == "sharp"
        assert reader._page_slots[4].state() == "failed"

    def test_retry_keeps_the_reading_position(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        sizes = [(400, 600)] * 2 + [(12, 12)] + [(400, 600)] * 5
        self._broken(monkeypatch, {"page002.jpg"})
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(sizes), mode="continuous")
        _settle(qtbot, reader)
        widget = reader._page_slots[2]
        assert widget.state() == "failed"
        assert widget.height() > 12  # grown for the message and Retry
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[5] + 100)
        before = _top_anchor(reader)
        reader._retry_page(2)
        assert widget.height() == 12
        _same_place(reader, before, _top_anchor(reader))
        # It fails again: the slot grows back, the place still holds.
        _settle(qtbot, reader)
        assert widget.state() == "failed"
        assert widget.height() > 12
        _same_place(reader, before, _top_anchor(reader))

    def test_stale_raster_failure_keeps_the_page(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        from PySide6.QtGui import QImage
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=4)
        _settle(qtbot, reader)
        widget = reader._page_slots[0]
        raster = reader._page_rasters[0]
        token = reader._page_loader.token
        # A failure for a raster no longer wanted (an older zoom).
        reader._on_page_ready(token, 0, raster[0] // 2, raster[1] // 2,
                              0, 0, QImage(), "failed")
        assert widget.state() == "sharp"
        assert 0 not in reader._failed_pages
        # A failure for the raster wanted now is a failure.
        reader._on_page_ready(token, 0, raster[0], raster[1], 0, 0,
                              QImage(), "failed")
        assert widget.state() == "failed"
        assert 0 in reader._failed_pages


def Qt_TabFocus():
    from PySide6.QtCore import Qt
    return Qt.FocusPolicy.TabFocus
