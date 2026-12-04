"""
The continuous strip without a widget per page in the open: pages near
the reading position get their widget when the strip is laid out, every
other page is held by a stand-in of its exact size, and a fill (or a
scroll coming near a page) replaces the stand-ins by widgets. The page
model is complete from the first pass, so the geometry, anchors, read
rule, decode window, seek and zoom are those of the strip built whole.

The app_window fixture builds every page in the call (a reach of
1,000,000); these tests set the product reach and compare against the
same chapter built whole in the same window.
"""

import zipfile
from pathlib import Path

import pytest

from .test_reader_boundary import (_fail, _no_removal, _tab_walk,
                                   _tab_warnings, _tracker_spy)
from .test_reader_lazy_loading import (_request_spy, _same_place, _settle,
                                       _top_anchor)
from .test_reader_open import _file, _go, _record, _untouched
from .test_reader_view_options import (PORTRAIT, _activate, _key, _laid_out,
                                       _last_top, _stage)

PAGES = 40


PRODUCT_REACH = 1  # ReaderPage.STRIP_BUILD_REACH; test_the_strip_constants


def _product_reach(monkeypatch):
    """The strip's build reach as the product defines it (the window
    fixture replaced it before the test)."""
    from memanga.gui.pages.reader import ReaderPage
    monkeypatch.setattr(ReaderPage, "STRIP_BUILD_REACH", PRODUCT_REACH)


def _whole_reach(monkeypatch):
    from memanga.gui.pages.reader import ReaderPage
    monkeypatch.setattr(ReaderPage, "STRIP_BUILD_REACH", 1_000_000)


def _pause_fill(reader):
    """Stop the fill's timer (test-only), leaving its state as it is."""
    reader._fill_timer.stop()


def _open(app_window, qapp, qtbot, manga, chapter="1"):
    """Open the chapter, then lay it out. The fill's timer is stopped
    right after show_page returns, before any event-loop turn, so the
    fill runs only when a test runs it. Returns the reader and the
    stand-in pages as show_page left them."""
    reader = _go(app_window, manga, chapter)
    at_open = set(reader._strip_unbuilt)
    _pause_fill(reader)
    qapp.processEvents()
    _laid_out(qtbot, reader)
    return reader, at_open


def _open_stand_ins(app_window, qapp, qtbot, manga, chapter="1"):
    """_open for a chapter that must have stand-ins: show_page left some,
    and laying the strip out (with the fill paused) built only around
    the position, so some are still there."""
    reader, at_open = _open(app_window, qapp, qtbot, manga, chapter)
    assert at_open, "show_page left no stand-in"
    assert PAGES - 1 in at_open
    assert reader._strip_unbuilt, "the stand-ins were built without the fill"
    assert not reader._fill_timer.isActive()
    return reader


def _leave(app_window, manga):
    app_window.show_page("detail", manga=manga)


def _drain_fill(reader, qtbot, limit=200):
    """Run fill ticks by hand until nothing is left; each tick's count.
    Waits first for a previous chapter's body to be deleted (the fill
    holds for it; that hold has its own test), and takes the wait for
    the first page shown as over (also tested on its own). Every tick
    must build something."""
    qtbot.waitUntil(lambda: not reader._body_disposer.busy(), timeout=10000)
    assert not reader._zoom_settle_timer.isActive()
    assert not reader._relayout_timer.isActive()
    reader._fill_started = reader._clock() - 3600
    counts = []
    for _ in range(limit):
        if not reader._strip_unbuilt:
            break
        before = len(reader._strip_unbuilt)
        reader._fill_tick()
        counts.append(before - len(reader._strip_unbuilt))
        assert counts[-1] > 0, "a fill tick built nothing"
    assert not reader._strip_unbuilt
    return counts


def _geometry(reader):
    """Everything the strip's place on screen consists of."""
    reader._settle_scroll()
    reader._image_layout.activate()
    vbar = reader._scroll.verticalScrollBar()
    hbar = reader._scroll.horizontalScrollBar()
    content = reader._scroll.widget()
    hint = reader._image_layout.sizeHint()
    return {
        "offsets": list(reader._page_offsets),
        "heights": list(reader._page_heights),
        "targets": [reader._page_targets[i] for i in range(PAGES)],
        "v_range": (vbar.minimum(), vbar.maximum()),
        "h_range": (hbar.minimum(), hbar.maximum()),
        "content": (content.width(), content.height()),
        "hint": (hint.width(), hint.height()),
    }


def _built_at_offsets(reader):
    """Each built page widget sits at its model offset."""
    reader._image_layout.activate()
    return all(widget.y() == reader._page_offsets[index]
               for index, widget in reader._page_slots.items())


def _check_invariants(reader):
    """Invariants 1 to 5 of the strip, with the stand-ins' sizes."""
    from PySide6.QtCore import QSize
    total = len(reader._images)
    slots, unbuilt = set(reader._page_slots), reader._strip_unbuilt
    assert slots | unbuilt == set(range(total)) and not slots & unbuilt
    layout = reader._image_layout
    gap = max(0, layout.spacing())
    for index in range(total):
        item = layout.itemAt(index)
        if index in slots:
            assert item.widget() is reader._page_slots[index]
            assert (reader._page_heights[index]
                    == reader._page_slots[index].height())
        else:
            spacer = item.spacerItem()
            assert spacer is not None
            width, height = reader._page_targets[index]
            assert spacer.sizeHint() == QSize(width, height + gap)
            assert reader._page_heights[index] == height
        assert index in reader._page_targets
        assert index in reader._page_rasters
        assert reader._page_heights[index] > 0
    assert [w.index() for w in reader._page_labels] == sorted(slots)


def _stage_long(app_window, tmp_path, manga, sizes=None, chapters=("1",)):
    app_window.config.set("gui.reader_view_mode", "continuous")
    return _stage(app_window, tmp_path, manga, sizes or [PORTRAIT] * PAGES,
                  chapters=chapters)


# ── Product constants ────────────────────────────────────────────────────


def test_the_strip_constants():
    from memanga.gui.pages.reader import ReaderPage
    # The pages on screen and one each side; the fill makes the rest.
    assert ReaderPage.STRIP_BUILD_REACH == PRODUCT_REACH == 1
    assert (ReaderPage.FILL_BATCH, ReaderPage.FILL_INTERVAL_MS,
            ReaderPage.FILL_FIRST_WAIT_MS) == (4, 10, 250)
    assert (ReaderPage.ENTER_GRACE_MS, ReaderPage.OPEN_GRACE_MS) == (0, 50)


# ── Geometry ─────────────────────────────────────────────────────────────


class TestStripGeometry:
    def test_a_long_chapter_opens_with_widgets_only_near_the_view(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        _stage_long(app_window, tmp_path, sample_manga)
        _product_reach(monkeypatch)
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        assert 0 in reader._page_slots
        assert PAGES - 1 in reader._strip_unbuilt
        assert len(reader._page_slots) <= 2 * reader.STRIP_BUILD_REACH + 4
        _check_invariants(reader)

    def test_the_open_builds_the_pages_on_screen_and_one_each_side(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        _stage_long(app_window, tmp_path, sample_manga)
        _product_reach(monkeypatch)
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        first, last, _step = reader._visible_page_range()
        assert set(reader._page_slots) == set(
            range(max(0, first - 1), min(PAGES - 1, last + 1) + 1))
        _check_invariants(reader)

    def test_a_tick_builds_and_asks_for_the_decode_window_first(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The open leaves the decode window's far pages to the fill; its
        # first tick builds them before any other stand-in and asks for
        # their decodes at once, with no scroll.
        _stage_long(app_window, tmp_path, sample_manga)
        _product_reach(monkeypatch)
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        _settle(qtbot, reader)
        window = reader._unbuilt_decode_window()
        assert 0 < len(window) < reader.FILL_BATCH
        requested = _request_spy(reader, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        value = bar.value()
        left = len(reader._strip_unbuilt)
        reader._fill_tick()
        assert bar.value() == value
        assert not set(window) & reader._strip_unbuilt
        assert set(window) <= {c[0] for c in requested}
        assert all(c[0] in reader._page_slots for c in requested)
        # The rest of the batch goes to the nearest other stand-ins.
        assert left - len(reader._strip_unbuilt) == reader.FILL_BATCH
        _check_invariants(reader)

    @pytest.mark.parametrize("gap", ["none", "small"])
    @pytest.mark.parametrize("failed", [False, True])
    def test_mixed_geometry_equals_the_whole_strip(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, gap, failed):
        # A tall failure message on a tiny page in the window, and a
        # non-zero gap, are the cases a wrong stand-in would show.
        sizes = [PORTRAIT, (12, 12)] + [PORTRAIT] * (PAGES - 2)
        _stage_long(app_window, tmp_path, sample_manga, sizes)
        app_window.config.set("reader.page_gap", gap)

        def opened(reach, stand_ins):
            reach(monkeypatch)
            if stand_ins:
                reader = _open_stand_ins(app_window, qapp, qtbot,
                                         sample_manga)
            else:
                reader, at_open = _open(app_window, qapp, qtbot,
                                        sample_manga)
                assert not at_open and not reader._strip_unbuilt
            if failed:
                _fail(reader, 1)
                _laid_out(qtbot, reader)
            return reader

        reader = opened(_whole_reach, stand_ins=False)
        whole = _geometry(reader)
        _leave(app_window, sample_manga)

        reader = opened(_product_reach, stand_ins=True)
        assert reader._strip_unbuilt
        if failed:
            assert reader._page_slots[1].state() == "failed"
            assert reader._page_heights[1] > 12
        assert _geometry(reader) == whole
        assert _built_at_offsets(reader)
        _check_invariants(reader)

        counts = _drain_fill(reader, qtbot)
        assert max(counts) <= 4
        assert _geometry(reader) == whole
        assert _built_at_offsets(reader)

    def test_relayouts_during_the_fill_keep_the_whole_strip_geometry(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        _stage_long(app_window, tmp_path, sample_manga)

        def run(reach, stand_ins):
            reach(monkeypatch)
            if stand_ins:
                reader = _open_stand_ins(app_window, qapp, qtbot,
                                         sample_manga)
            else:
                reader, at_open = _open(app_window, qapp, qtbot,
                                        sample_manga)
                assert not at_open
            kept = dict(reader._page_slots)
            seen = []
            steps = (
                lambda: reader._set_option("page_gap", "small"),
                lambda: reader._set_option("strip_width", "narrow"),
                reader._zoom_in,
                lambda: app_window.resize(app_window.width() - 60,
                                          app_window.height() - 40),
            )
            for step in steps:
                step()
                _laid_out(qtbot, reader)
                qtbot.waitUntil(
                    lambda: not reader._zoom_settle_timer.isActive(),
                    timeout=5000)
                seen.append(_geometry(reader))
                # The in-place path: no page widget was made again.
                assert all(reader._page_slots[i] is widget
                           for i, widget in kept.items())
                if stand_ins:
                    # Still a mixed strip after each relayout (the fill
                    # is paused): the comparison is of stand-ins too.
                    assert reader._strip_unbuilt
                    assert not reader._fill_timer.isActive()
                    _check_invariants(reader)
                    assert _built_at_offsets(reader)
            return reader, seen

        reader, whole = run(_whole_reach, stand_ins=False)
        size = (app_window.width(), app_window.height())
        _leave(app_window, sample_manga)
        app_window.resize(size[0] + 60, size[1] + 40)
        reader._set_option("page_gap", "none")
        reader._set_option("strip_width", "medium")
        reader, mixed = run(_product_reach, stand_ins=True)
        assert mixed == whole

    def test_a_chapter_that_fits_has_no_stand_in(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Two pages: the page on screen and its neighbour, which the
        # reach always builds.
        _stage_long(app_window, tmp_path, sample_manga, [PORTRAIT] * 2)
        _product_reach(monkeypatch)
        # The real timer, not paused: it never starts for this chapter.
        reader = _go(app_window, sample_manga)
        assert not reader._strip_unbuilt
        assert not reader._fill_timer.isActive()
        qapp.processEvents()
        _laid_out(qtbot, reader)
        assert not reader._strip_unbuilt
        assert not reader._fill_timer.isActive()
        assert len(reader._page_slots) == 2


# ── The fill ─────────────────────────────────────────────────────────────


class TestFill:
    def test_each_tick_builds_a_batch_and_moves_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        title = _stage_long(app_window, tmp_path, sample_manga)
        _product_reach(monkeypatch)
        asked = _tracker_spy(app_window, monkeypatch)
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        _settle(qtbot, reader)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        before = (bar.value(), bar.maximum(), reader._furthest,
                  _record(app_window, title, "1"))
        start = len(reader._strip_unbuilt)
        assert start > 4  # more than one tick's worth
        ticks = 0
        while reader._strip_unbuilt:
            left = len(reader._strip_unbuilt)
            reader._fill_tick()
            ticks += 1
            assert 0 < left - len(reader._strip_unbuilt) <= 4
            assert (bar.value(), bar.maximum(), reader._furthest,
                    _record(app_window, title, "1")) == before
            assert not state.is_chapter_read(title, "1")
        assert ticks >= -(-start // 4)
        assert [w.index() for w in reader._page_labels] == list(range(PAGES))
        assert not reader._fill_timer.isActive()
        assert asked == [] and _no_removal(reader)

    def test_the_fill_runs_by_itself_to_the_end(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        _stage_long(app_window, tmp_path, sample_manga)
        _product_reach(monkeypatch)
        # The real timer: right after show_page, before any event-loop
        # turn, stand-ins wait and the fill is running; nothing but the
        # timer builds them all from there (no tick by hand).
        reader = _go(app_window, sample_manga)
        at_open = set(reader._strip_unbuilt)
        assert at_open and PAGES - 1 in at_open
        assert reader._fill_timer.isActive()
        qtbot.waitUntil(lambda: not reader._strip_unbuilt, timeout=20000)
        assert not reader._fill_timer.isActive()
        assert len(reader._page_slots) == PAGES
        assert [w.index() for w in reader._page_labels] == list(range(PAGES))

    def test_failed_pages_first_then_nearest_the_position(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        _stage_long(app_window, tmp_path, sample_manga)
        _product_reach(monkeypatch)
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        _settle(qtbot, reader)
        far = max(reader._strip_unbuilt)
        _fail(reader, far)  # a stand-in page whose decode failed
        assert far in reader._strip_unbuilt
        assert reader._fill_pick()[0] == far
        reader._fill_tick()
        assert far in reader._page_slots
        assert reader._page_slots[far].has_retry_button()

        reader._jump_to_page(25)
        _laid_out(qtbot, reader)
        centre = reader._dominant_page()
        picked = reader._fill_pick()
        others = reader._strip_unbuilt - set(picked)
        assert max(abs(i - centre) for i in picked) <= min(
            (abs(i - centre) for i in others), default=PAGES)

    def test_the_fill_waits(self, app_window, qapp, qtbot, tmp_path,
                            sample_manga, monkeypatch):
        _stage_long(app_window, tmp_path, sample_manga)
        _product_reach(monkeypatch)
        reader = app_window._pages["reader"]
        now = [1000.0]
        monkeypatch.setattr(reader, "_clock", lambda: now[0])
        reader = _go(app_window, sample_manga)
        _pause_fill(reader)
        reader._zoom_settle_timer.stop()
        reader._relayout_timer.stop()
        assert not reader._body_disposer.busy()
        left = len(reader._strip_unbuilt)
        assert left
        # Before the first page is shown, for FILL_FIRST_WAIT_MS.
        reader._shown_pages.clear()
        reader._preview_pages.clear()
        reader._fill_tick()
        assert len(reader._strip_unbuilt) == left
        now[0] += reader.FILL_FIRST_WAIT_MS / 1000 + 0.01
        # While the previous body is deleted: only the stand-in pages of
        # the decode window are built (and asked for), so decoding ahead
        # does not wait for the deletion; nothing else is.
        monkeypatch.setattr(reader._body_disposer, "busy", lambda: True)
        window = reader._unbuilt_decode_window()
        assert 0 < len(window) <= reader.FILL_BATCH
        requested = _request_spy(reader, monkeypatch)
        reader._fill_tick()
        assert not set(window) & reader._strip_unbuilt
        assert len(reader._strip_unbuilt) == left - len(window)
        assert set(window) <= {c[0] for c in requested}
        left = len(reader._strip_unbuilt)
        reader._fill_tick()
        assert len(reader._strip_unbuilt) == left
        # While zoom steps settle or the window is being resized.
        monkeypatch.setattr(reader._body_disposer, "busy", lambda: False)
        for timer in (reader._zoom_settle_timer, reader._relayout_timer):
            timer.start()
            reader._fill_tick()
            assert len(reader._strip_unbuilt) == left
            timer.stop()
        reader._fill_tick()
        assert len(reader._strip_unbuilt) < left

    def test_failures_and_too_large_pages_while_filling(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            declared_png, monkeypatch):
        from .test_reader_lazy_loading import _jpg
        title = sample_manga["title"]
        app_window.config.set("manga", [sample_manga])
        app_window.config.set("gui.reader_view_mode", "continuous")
        dl = Path(app_window.config.download_dir) / title
        dl.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dl / f"{title} - Chapter 1.cbz", "w") as zf:
            for i in range(PAGES):
                data = (declared_png(2048, 65536) if i == 35
                        else _jpg(PORTRAIT))
                zf.writestr(f"page{i:03d}.{'png' if i == 35 else 'jpg'}",
                            data)
        app_window.app_state.add_downloaded_chapter(title, "1")
        _product_reach(monkeypatch)
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        _settle(qtbot, reader)
        assert 35 in reader._too_large_pages
        assert 35 in reader._strip_unbuilt
        bar = reader._scroll.verticalScrollBar()
        before = _top_anchor(reader)

        # A built page fails while others are stand-ins.
        _fail(reader, 1)
        assert reader._page_slots[1].state() == "failed"
        _same_place(reader, before, _top_anchor(reader))

        # The fill builds the too-large page first (it is a failed page):
        # its message, no Retry, the position held; its slot fits the
        # message, so nothing is restacked.
        heights = list(reader._page_heights)
        value = bar.value()
        reader._fill_started = reader._clock() - 3600
        reader._fill_tick()
        widget = reader._page_slots[35]
        assert widget.state() == "too_large"
        assert not widget.has_retry_button()
        assert reader._page_heights == heights
        assert bar.value() == value
        _same_place(reader, before, _top_anchor(reader))

    def test_a_new_layout_chapter_or_close_stops_the_fill(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        _stage_long(app_window, tmp_path, sample_manga, chapters=("1", "2"))
        _product_reach(monkeypatch)
        reader = _go(app_window, sample_manga)
        assert reader._strip_unbuilt and reader._fill_timer.isActive()
        _pause_fill(reader)
        _laid_out(qtbot, reader)

        # A layout switch to single and back: a new strip around the
        # page on screen.
        reader._jump_to_page(20)
        _laid_out(qtbot, reader)
        reader._set_view_mode("single")
        assert not reader._strip_unbuilt
        assert not reader._fill_timer.isActive()
        page = reader._current_page
        reader._set_view_mode("continuous")
        assert reader._fill_timer.isActive()
        _pause_fill(reader)
        assert reader._strip_unbuilt and page in reader._page_slots
        assert 0 not in reader._page_slots
        _check_invariants(reader)

        # A chapter change: the new chapter's strip replaces the old one.
        _key(reader, "Key_N")
        assert str(reader._chapter) == "2"
        _pause_fill(reader)
        _check_invariants(reader)

        # Leaving.
        assert reader._strip_unbuilt
        _leave(app_window, sample_manga)
        assert not reader._strip_unbuilt
        assert not reader._fill_timer.isActive()
        reader._fill_tick()  # acts on nothing
        assert not reader._page_slots
        assert not reader._fill_timer.isActive()

        # Closing.
        reader = _go(app_window, sample_manga)
        assert reader._fill_timer.isActive()
        reader.shutdown_page_loader()
        assert not reader._strip_unbuilt
        assert not reader._fill_timer.isActive()
        qtbot.wait(50)
        assert not reader._fill_timer.isActive()


# ── Building on approach ─────────────────────────────────────────────────


class TestBuildOnApproach:
    def _open_long(self, app_window, qapp, qtbot, tmp_path, manga,
                   monkeypatch):
        title = _stage_long(app_window, tmp_path, manga)
        _product_reach(monkeypatch)
        asked = _tracker_spy(app_window, monkeypatch)
        reader = _open_stand_ins(app_window, qapp, qtbot, manga)
        _settle(qtbot, reader)
        return reader, title, asked

    @pytest.mark.parametrize("how", ["page_field", "slider", "scroll_bar"])
    def test_a_jump_builds_its_destination_and_marks_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, how):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader, title, asked = self._open_long(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        target = PAGES - 1  # the last page: a jump there never marks
        assert target in reader._strip_unbuilt
        calls = _request_spy(reader, monkeypatch)
        if how == "page_field":
            _activate(app_window, qtbot)
            _key(reader, "Key_G")
            entry = reader._page_entry
            entry.selectAll()
            QTest.keyClicks(entry, str(target + 1))
            QTest.keyClick(entry, Qt.Key.Key_Return)
        elif how == "slider":
            slider = reader._progress_track
            slider.setSliderDown(True)
            slider.setSliderPosition(target)
            slider.setSliderDown(False)
        else:
            target = 30
            assert target in reader._strip_unbuilt
            bar = reader._scroll.verticalScrollBar()
            bar.setValue(reader._page_offsets[target])
        # When the call returns the destination has its widget and its
        # decode request.
        assert target in reader._page_slots
        assert target in [c[0] for c in calls]
        assert all(c[0] in reader._page_slots for c in calls)
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

    def test_end_builds_the_end_and_reads_as_with_the_whole_strip(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title, asked = self._open_long(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        assert PAGES - 1 in reader._strip_unbuilt
        _key(reader, "Key_End")
        assert PAGES - 1 in reader._page_slots
        # End is an explicit forward input: it reads the chapter, once,
        # exactly as with every page built.
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_an_unread_end_resumes_the_same_as_the_whole_strip(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        title = _stage_long(app_window, tmp_path, sample_manga)
        state = app_window.app_state

        def saved():
            state.set_reader_position(title, "1", mode="continuous",
                                      page_index=PAGES - 2,
                                      page_offset=0.5, page_count=PAGES)

        saved()
        _whole_reach(monkeypatch)
        reader, at_open = _open(app_window, qapp, qtbot, sample_manga)
        assert not at_open
        whole = _top_anchor(reader)
        _leave(app_window, sample_manga)

        saved()
        _product_reach(monkeypatch)
        asked = _tracker_spy(app_window, monkeypatch)
        reader = _go(app_window, sample_manga)
        # Before any event-loop turn: the end was built in the open call,
        # and the rest of the strip is stand-ins.
        assert PAGES - 1 in reader._page_slots
        assert PAGES - 2 in reader._page_slots
        assert reader._strip_unbuilt
        assert PAGES // 2 in reader._strip_unbuilt
        _pause_fill(reader)
        _laid_out(qtbot, reader)
        assert reader._strip_unbuilt
        _same_place(reader, whole, _top_anchor(reader))
        assert not state.is_chapter_read(title, "1") and asked == []
        _key(reader, "Key_End")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_a_waiting_restore_stays_a_restore_through_a_build(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from memanga.gui.pages import reader_layout as rl
        sizes = [PORTRAIT] * 30 + [(12, 12)] + [PORTRAIT] * (PAGES - 31)
        _stage_long(app_window, tmp_path, sample_manga, sizes)
        _product_reach(monkeypatch)
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        assert 30 in reader._strip_unbuilt
        _fail(reader, 30)  # its widget will grow for the message
        # A resume position that still waits for its range.
        monkeypatch.setattr(reader, "_range_is_real", lambda *a: False)
        anchor = rl.Anchor(10, 0.25)
        reader._hold_anchor(anchor, restore=True)
        assert reader._pending_anchor == anchor
        assert reader._pending_is_restore
        reader._build_pages({30})
        assert reader._page_slots[30].height() > 12
        assert reader._pending_anchor == anchor
        assert reader._pending_is_restore

    def test_zoom_after_a_jump_builds_at_the_new_zoom(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from memanga.gui.pages import reader_layout as rl
        reader, _title, _asked = self._open_long(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        reader._jump_to_page(30)
        reader._zoom_in()
        _laid_out(qtbot, reader)
        column = reader._strip_column()

        def at_zoom(index):
            size = rl.strip_page_size(reader._page_sizes[index], column,
                                      reader._zoom_level)
            return (reader._page_targets[index] == size
                    and reader._page_rasters[index]
                    == reader._raster_for(index, size))

        assert all(at_zoom(i) for i in reader._page_slots)
        # Stand-ins are still there, and already at the new zoom.
        stand_ins = set(reader._strip_unbuilt)
        assert stand_ins
        assert all(at_zoom(i) for i in stand_ins)
        _drain_fill(reader, qtbot)
        assert all(at_zoom(i) for i in range(PAGES))
        assert all(reader._page_slots[i].size().toTuple()
                   == reader._page_targets[i] for i in range(PAGES))

    @pytest.mark.parametrize("travel", [1, -1])
    def test_the_decode_window_is_always_built(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, travel):
        # The jump builds the pages on screen and one each side; the next
        # fill tick, with no scroll, builds the rest of the decode window
        # and asks for it. No page is ever asked for without a widget.
        reader, _title, _asked = self._open_long(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        asked_without_widget = []
        requested = []
        real = reader._page_loader.request

        def request(index, ref, w, h):
            if index not in reader._page_slots:
                asked_without_widget.append(index)
            requested.append(index)
            return real(index, ref, w, h)
        monkeypatch.setattr(reader._page_loader, "request", request)
        bar = reader._scroll.verticalScrollBar()
        for page in ((20, 30, 35) if travel > 0 else (35, 25, 12)):
            reader._jump_to_page(page)
            _laid_out(qtbot, reader)
            # Checked with stand-ins still in the strip.
            assert reader._strip_unbuilt
            assert not reader._fill_timer.isActive()
            first, last, _step = reader._visible_page_range()
            near = range(max(0, first - reader.STRIP_BUILD_REACH),
                         min(PAGES - 1, last + reader.STRIP_BUILD_REACH) + 1)
            assert set(near) <= set(reader._page_slots)
            window = [i for i, _size in reader._window_plan()[0]]
            assert reader._unbuilt_decode_window()  # left to the fill
            requested.clear()
            value = bar.value()
            reader._fill_started = reader._clock() - 3600
            reader._fill_tick()
            assert bar.value() == value
            assert set(window) <= set(reader._page_slots)
            assert reader._unbuilt_decode_window() == []
            for index in window:
                assert (index in requested or index in reader._shown_pages
                        or index in reader._preview_pages), index
        assert asked_without_widget == []

    def test_scrolling_to_the_end_reads_once_where_the_whole_strip_does(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from .test_reader_lazy_loading import _wheel
        title = _stage_long(app_window, tmp_path, sample_manga)
        state = app_window.app_state

        def scroll_to_the_end(reach):
            reach(monkeypatch)
            asked = _tracker_spy(app_window, monkeypatch)
            if reach is _product_reach:
                reader = _open_stand_ins(app_window, qapp, qtbot,
                                         sample_manga)
                # Scrolled while the fill runs: started again on purpose.
                reader._fill_timer.start(reader.FILL_INTERVAL_MS)
            else:
                reader, at_open = _open(app_window, qapp, qtbot,
                                        sample_manga)
                assert not at_open
            bar = reader._scroll.verticalScrollBar()
            read_at = None
            for _ in range(400):
                _wheel(reader, -120)  # the reader's look at the step
                bar.setValue(bar.value() + 120)  # the step itself
                qapp.processEvents()
                if read_at is None and state.is_chapter_read(title, "1"):
                    read_at = bar.value()
                if bar.value() >= bar.maximum():
                    break
            return read_at, asked

        whole_at, asked = scroll_to_the_end(_whole_reach)
        assert whole_at is not None and asked == [(title, ["1"])]
        _leave(app_window, sample_manga)
        state.unmark_chapter_read(title, "1")
        mixed_at, asked = scroll_to_the_end(_product_reach)
        assert mixed_at == whole_at
        assert asked == [(title, ["1"])]


# ── A layout switch to continuous ────────────────────────────────────────


class TestStripSwitch:
    def _single_at_30(self, app_window, qapp, qtbot, tmp_path, manga,
                      monkeypatch):
        title = _stage_long(app_window, tmp_path, manga)
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.app_state.set_reader_position(
            title, "1", mode="single", page_index=30, page_count=PAGES)
        _product_reach(monkeypatch)
        asked = _tracker_spy(app_window, monkeypatch)
        reader, at_open = _open(app_window, qapp, qtbot, manga)
        assert not at_open  # paged: no strip
        assert reader._current_page == 30
        return reader, title, asked

    def test_single_to_continuous_builds_around_the_page(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title, asked = self._single_at_30(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        reader._set_view_mode("continuous")
        assert reader._fill_timer.isActive()
        _pause_fill(reader)
        assert reader._strip_unbuilt and 0 in reader._strip_unbuilt
        assert 30 in reader._page_slots
        assert 0 not in reader._page_slots
        assert all(abs(i - 30) <= reader.STRIP_BUILD_REACH + 4
                   for i in reader._page_slots)
        _laid_out(qtbot, reader)
        assert reader._strip_unbuilt
        assert _top_anchor(reader).page == 30
        assert abs(_top_anchor(reader).offset) < 0.01
        _drain_fill(reader, qtbot)
        assert not reader._strip_unbuilt
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

    def test_retry_buttons_of_the_switch_are_in_page_order(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, qtlog):
        reader, _title, _asked = self._single_at_30(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        _activate(app_window, qtbot)
        reader._set_view_mode("continuous")
        _pause_fill(reader)
        # Page 31, next to the page on screen, is always built by the
        # switch; page 2 is a stand-in.
        assert 2 in reader._strip_unbuilt and 31 in reader._page_slots
        _fail(reader, 31, 2)
        assert 2 in reader._strip_unbuilt
        _drain_fill(reader, qtbot)
        retry2 = reader._page_slots[2].retry_button()
        retry31 = reader._page_slots[31].retry_button()
        walk = _tab_walk(qtbot, _last_top(reader), reader._page_indicator)
        assert walk.index(retry2) < walk.index(retry31)
        assert walk[:2] == [retry2, retry31]
        assert _tab_warnings(qtlog) == []


# ── The body of a strip still filling ────────────────────────────────────


class TestBodyOfAFillingStrip:
    def test_next_while_filling(self, app_window, qapp, qtbot, tmp_path,
                                sample_manga, monkeypatch):
        from .test_reader_open import _pages_of
        title = _stage_long(app_window, tmp_path, sample_manga,
                            chapters=("1", "2"))
        _product_reach(monkeypatch)
        monkeypatch.setattr(type(app_window._pages["reader"]),
                            "TEARDOWN_BATCH", 2)
        asked = _tracker_spy(app_window, monkeypatch)
        records = {c: _record(app_window, title, c) for c in ("1", "2")}
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        # A strip some way into its fill: more built pages than one
        # disposer batch, the rest stand-ins.
        reader._build_pages(range(6))
        body = reader._content
        built = _pages_of(body)
        assert reader._strip_unbuilt and len(built) > 2
        # The reader's clock stands still unless the test moves it, so the
        # first-page wait ends exactly where the test says.
        now = [1000.0]
        monkeypatch.setattr(reader, "_clock", lambda: now[0])

        _key(reader, "Key_N")
        assert str(reader._chapter) == "2"
        # The old body's built pages wait in the disposer, empty.
        assert reader._body_disposer.bodies() == [body]
        assert reader._body_disposer.pending() == len(built)
        assert all(page.pixmap().isNull() for page in built)
        _pause_fill(reader)
        assert reader._body_disposer.busy()
        window = reader._unbuilt_decode_window()
        assert 0 < len(window) <= reader.FILL_BATCH
        left = len(reader._strip_unbuilt)
        # Right after the open, two holds stop every tick, decode-window
        # pages included: the new page area's first resize (sent while
        # _finish_open shows and lays it out) armed the relayout debounce,
        # and no page has been shown yet.
        assert reader._relayout_timer.isActive()
        assert not reader._shown_pages and not reader._preview_pages
        reader._fill_tick()
        assert len(reader._strip_unbuilt) == left
        # The debounce ends while the old body is still being deleted (as
        # it does in use: the deletion takes longer). Its timeout runs here
        # as the timer would run it: the viewport is the one laid out for,
        # so nothing is laid out again.
        assert reader._layout_viewport_size() == reader._layout_viewport
        reader._relayout_timer.stop()
        reader._relayout_timer.timeout.emit()
        assert len(reader._strip_unbuilt) == left
        # Still held until the first page is shown (or its wait is over).
        reader._fill_tick()
        assert len(reader._strip_unbuilt) == left
        now[0] += reader.FILL_FIRST_WAIT_MS / 1000 + 0.01  # that wait ends
        assert not reader._relayout_timer.isActive()
        assert not reader._zoom_settle_timer.isActive()
        assert reader._body_disposer.busy()
        assert reader._unbuilt_decode_window() == window
        # Now one tick builds exactly the decode window's stand-in pages
        # and asks for them; every other stand-in waits for the deletion.
        requested = _request_spy(reader, monkeypatch)
        reader._fill_tick()
        assert not set(window) & reader._strip_unbuilt
        assert len(reader._strip_unbuilt) == left - len(window)
        assert set(window) <= {c[0] for c in requested}
        assert all(c[0] in reader._page_slots for c in requested)
        left = len(reader._strip_unbuilt)
        assert left
        reader._fill_tick()
        assert len(reader._strip_unbuilt) == left
        qtbot.waitUntil(lambda: not reader._body_disposer.busy(),
                        timeout=10000)
        _untouched(app_window, reader, title, ("1", "2"), asked, records)

    def test_remove_after_read_with_a_strip_still_filling(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        title = _stage_long(app_window, tmp_path, sample_manga,
                            chapters=("1", "2"))
        _product_reach(monkeypatch)
        asked = _tracker_spy(app_window, monkeypatch)
        state = app_window.app_state
        a = _file(app_window, title, "1")
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        removed = []
        real_remove = reader._remove_after_read
        monkeypatch.setattr(reader, "_remove_after_read",
                            lambda *args: (removed.append(args),
                                           real_remove(*args)))
        _key(reader, "Key_End")
        assert state.is_chapter_read(title, "1")
        assert reader._strip_unbuilt
        _key(reader, "Key_N")
        assert removed == [(title, "1", a)]
        assert not a.exists()
        qtbot.waitUntil(lambda: not reader._body_disposer.busy(),
                        timeout=10000)
        assert removed == [(title, "1", a)]
        assert asked == [(title, ["1"])]
        assert not state.is_chapter_read(title, "2")


# ── A relayout of a long strip drains in slices ──────────────────────────


def _watch_drain(reader, widgets):
    """A "tick" after each disposer turn and a "gone" each time one of
    *widgets* is destroyed, in order."""
    seen = []
    reader._body_disposer._timer.timeout.connect(lambda: seen.append("tick"))
    for widget in widgets:
        widget.destroyed.connect(lambda *_args: seen.append("gone"))
    return seen


def _gone_per_turn(seen):
    counts, current = [], 0
    for event in seen:
        if event == "tick":
            counts.append(current)
            current = 0
        else:
            current += 1
    counts.append(current)
    return counts


class TestSlicedRelayoutDrain:
    def _open_whole(self, app_window, qapp, qtbot, tmp_path, manga,
                    monkeypatch, pages=PAGES, chapters=("1",)):
        title = _stage_long(app_window, tmp_path, manga,
                            [PORTRAIT] * pages, chapters=chapters)
        asked = _tracker_spy(app_window, monkeypatch)
        reader, at_open = _open(app_window, qapp, qtbot, manga)
        assert not at_open and not reader._strip_unbuilt  # filled strip
        _settle(qtbot, reader)
        return reader, title, asked

    def test_a_long_strip_switch_drains_its_pages_a_batch_per_turn(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title, asked = self._open_whole(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        record = _record(app_window, title, "1")
        old = list(reader._page_labels)
        assert len(old) == PAGES > reader.TEARDOWN_BATCH
        assert 0 in reader._shown_pages  # page 0 has pixels to carry
        seen = _watch_drain(reader, old)

        reader._set_view_mode("single")
        # When the call returns: no old page is deleted yet; every one is
        # out of the layout, hidden, without pixels, and queued.
        assert seen == []
        layout = reader._image_layout
        assert all(layout.indexOf(w) == -1 and w.isHidden()
                   and w.pixmap().isNull() and w.state() == "empty"
                   for w in old)
        assert reader._body_disposer.pending() == PAGES
        assert reader._body_disposer.bodies() == []
        assert reader._body_disposer.busy()
        assert not any(w is new for w in old for new in reader._page_labels)
        # The page on screen and its carried pixels, at once.
        assert reader._current_page == 0
        assert not reader._page_slots[0].pixmap().isNull()

        qtbot.waitUntil(lambda: not reader._body_disposer.busy(),
                        timeout=10000)
        qtbot.waitUntil(lambda: seen.count("gone") == PAGES, timeout=5000)
        assert max(_gone_per_turn(seen)) <= reader.TEARDOWN_BATCH
        assert not reader._body_disposer._timer.isActive()
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert _record(app_window, title, "1") == record

    def test_a_short_strip_switch_deletes_as_before(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title, _asked = self._open_whole(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            pages=6)
        old = list(reader._page_labels)
        assert 1 < len(old) <= reader.TEARDOWN_BATCH
        seen = _watch_drain(reader, old)
        reader._set_view_mode("single")
        assert not reader._body_disposer.busy()
        qtbot.waitUntil(lambda: seen.count("gone") == len(old),
                        timeout=5000)
        assert "tick" not in seen

    def test_focus_in_the_strip_goes_to_the_page_first(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from .test_reader_boundary import _focus_quietly
        from .test_reader_view_options import _focused
        reader, _title, _asked = self._open_whole(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        _activate(app_window, qtbot)
        _fail(reader, 1)
        retry = reader._page_slots[1].retry_button()
        _focus_quietly(qtbot, retry)
        revealed = []
        real_reveal = reader._reveal_focused
        monkeypatch.setattr(reader, "_reveal_focused",
                            lambda widget: (revealed.append(widget),
                                            real_reveal(widget))[1])
        reader._set_view_mode("single")
        # Hiding the focused Retry would have moved focus as if by Tab
        # (and revealed where it landed); it went to the page instead.
        assert _focused() is reader
        assert revealed == []
        assert retry.isHidden()

    def test_focus_outside_the_strip_stays(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from .test_reader_view_options import _focus, _focused
        reader, _title, _asked = self._open_whole(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        _activate(app_window, qtbot)
        _focus(qtbot, reader._zoom_in_btn)
        reader._set_view_mode("single")
        assert _focused() is reader._zoom_in_btn

    def test_a_chapter_change_while_a_relayout_drains(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, caplog):
        import logging
        title = _stage_long(app_window, tmp_path, sample_manga,
                            chapters=("1", "2"))
        _product_reach(monkeypatch)
        monkeypatch.setattr(type(app_window._pages["reader"]),
                            "TEARDOWN_BATCH", 2)
        asked = _tracker_spy(app_window, monkeypatch)
        records = {c: _record(app_window, title, c) for c in ("1", "2")}
        # A strip still filling: some pages built (more than one disposer
        # batch), the rest stand-ins.
        reader = _open_stand_ins(app_window, qapp, qtbot, sample_manga)
        reader._build_pages(range(6))
        built = list(reader._page_labels)
        assert len(built) > 2 and reader._strip_unbuilt
        seen = _watch_drain(reader, built)

        reader._set_view_mode("single")
        assert reader._body_disposer.pending() == len(built)
        assert not reader._strip_unbuilt
        # Before any turn, the chapter changes: its body (which still
        # holds the queued widgets) is queued behind them.
        body = reader._content
        _key(reader, "Key_N")
        assert str(reader._chapter) == "2"
        assert reader._body_disposer.bodies() == [body]

        qtbot.waitUntil(lambda: not reader._body_disposer.busy(),
                        timeout=10000)
        qtbot.waitUntil(lambda: seen.count("gone") == len(built),
                        timeout=5000)
        assert not [r for r in caplog.records
                    if r.levelno >= logging.ERROR]
        assert reader._open_state == "open"
        _untouched(app_window, reader, title, ("1", "2"), asked, records)
