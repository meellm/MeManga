"""
Page turning and the chapter boundary: every input turns through one
function, a chapter is never crossed by accident (end and start panels,
a second separate key press, a 0.4 s dwell, the continuous "press again"
arming), the wheel stops at a page's edge, a click turns only when it is
not a drag, and the end panel survives every relayout.
"""

from pathlib import Path

import pytest

from .test_reader_view_options import (
    PORTRAIT, _activate, _entry, _focus, _focused, _key, _laid_out,
    _last_top, _open, _press, _stage,
)

TALL = (1000, 1500)


class _Clock:
    """The reader's monotonic clock, driven by the test."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def _clocked(reader, monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(reader, "_clock", clock)
    return clock


def _repeat(reader, name):
    """An auto-repeated key press (the key is held)."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress,
                                   getattr(Qt.Key, name),
                                   Qt.KeyboardModifier.NoModifier, "", True))


def _shift(reader, name):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress,
                                   getattr(Qt.Key, name),
                                   Qt.KeyboardModifier.ShiftModifier))


def _wheel(reader, dy, dx=0):
    """A plain wheel event on the page, through the app (so a page that
    can scroll scrolls natively)."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    viewport = reader._scroll.viewport()
    QApplication.sendEvent(viewport, QWheelEvent(
        QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(dx, dy),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False))


def _mouse(reader, kind, x, y, button=None, buttons=None):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    button = button if button is not None else Qt.MouseButton.LeftButton
    buttons = buttons if buttons is not None else button
    reader.eventFilter(reader._scroll.viewport(), QMouseEvent(
        getattr(QEvent.Type, kind), QPointF(x, y), QPointF(x, y), button,
        buttons, Qt.KeyboardModifier.NoModifier))


def _click(reader, fraction, moved=3, y=200):
    """Press at *fraction* of the viewport width, move *moved* px down,
    release."""
    x = reader._scroll.viewport().width() * fraction
    _mouse(reader, "MouseButtonPress", x, y)
    _mouse(reader, "MouseMove", x, y + moved)
    _mouse(reader, "MouseButtonRelease", x, y + moved)


def _tracker_spy(app_window, monkeypatch):
    asked = []
    monkeypatch.setattr(app_window.trackers, "chapter_finished",
                        lambda *a, **k: asked.append(a) or True)
    return asked


def _open_reader(app_window, qapp, qtbot, tmp_path, manga, *,
                 mode="single", direction="ltr", sizes=None, pages=4,
                 chapters=("1", "2"), chapter="1"):
    app_window.config.set("gui.reader_view_mode", mode)
    app_window.config.set("reader.direction", direction)
    title = _stage(app_window, tmp_path, manga,
                   sizes or [PORTRAIT] * pages, chapters=chapters)
    reader = _open(app_window, qapp, qtbot, manga, chapter=chapter)
    return reader, title


def _artifact(app_window, title, chapter):
    return (Path(app_window.config.download_dir) / title
            / f"{title} - Chapter {chapter}.cbz")


# ── Paged: end and start panels ──────────────────────────────────────────


class TestPagedBoundary:
    def test_end_panel_then_a_calm_second_press_crosses(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=3)
        asked = _tracker_spy(app_window, monkeypatch)
        clock = _clocked(reader, monkeypatch)
        _key(reader, "Key_Right")
        _key(reader, "Key_Right")
        assert reader._current_page == 2
        assert app_window.app_state.is_chapter_read(title, "1")
        assert len(asked) == 1
        _key(reader, "Key_Right")
        assert reader._boundary == "end"
        assert reader._current_page == 2
        assert str(reader._chapter) == "1"
        assert reader._end_panel.isVisibleTo(reader)
        assert reader._page_labels == []
        clock.advance(0.2)
        _key(reader, "Key_Right")  # too soon after the panel
        assert str(reader._chapter) == "1"
        assert reader._boundary == "end"
        clock.advance(0.3)
        _key(reader, "Key_Right")
        assert str(reader._chapter) == "2"
        assert reader._boundary is None
        assert len(asked) == 1
        assert not app_window.app_state.is_chapter_read(title, "2")

    def test_held_keys_stop_at_the_first_and_last_view(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=4,
                                     chapters=("1", "2", "3"), chapter="2")
        clock = _clocked(reader, monkeypatch)
        for _ in range(12):
            _repeat(reader, "Key_Right")
            clock.advance(0.5)
        assert reader._current_page == 3
        assert reader._boundary is None
        assert str(reader._chapter) == "2"
        assert app_window.app_state.is_chapter_read(title, "2")
        for _ in range(12):
            _repeat(reader, "Key_Space")
            clock.advance(0.5)
        assert reader._boundary is None and str(reader._chapter) == "2"
        for _ in range(12):
            _repeat(reader, "Key_Left")
            clock.advance(0.5)
        assert reader._current_page == 0
        assert reader._boundary is None
        assert str(reader._chapter) == "2"

    def test_backward_at_the_start_opens_the_previous_at_its_place(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.config.set("reader.direction", "ltr")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 5,
                       chapters=("1", "2"))
        app_window.app_state.set_reader_position(
            title, "1", mode="single", page_index=3, page_count=5)
        reader = _open(app_window, qapp, qtbot, sample_manga, chapter="2")
        clock = _clocked(reader, monkeypatch)
        _key(reader, "Key_Left")
        assert reader._boundary == "start"
        assert str(reader._chapter) == "2"
        assert reader._start_panel.isVisibleTo(reader)
        assert reader._prev_panel_btn.text() == "<< Previous: Chapter 1"
        _key(reader, "Key_Left")  # too soon
        assert str(reader._chapter) == "2"
        clock.advance(0.5)
        _key(reader, "Key_Left")
        assert str(reader._chapter) == "1"
        assert reader._current_page == 3
        assert not app_window.app_state.is_chapter_read(title, "1")
        # A forward turn from the start panel goes back into the chapter.
        reader._go_to_page(0)
        _key(reader, "Key_Left")  # chapter 1 has no previous chapter
        assert reader._boundary is None
        assert str(reader._chapter) == "1"

    def test_start_panel_leaves_forward_to_the_first_view(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, chapter="2")
        _key(reader, "Key_Left")
        assert reader._boundary == "start"
        _key(reader, "Key_Right")
        assert reader._boundary is None
        assert reader._current_page == 0
        assert len(reader._page_labels) == 1

    def test_no_next_chapter_then_a_download_reveals_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=2, chapters=("1",))
        clock = _clocked(reader, monkeypatch)
        _key(reader, "Key_Right")
        _key(reader, "Key_Right")
        assert reader._boundary == "end"
        panel = reader._end_panel
        assert reader._no_next_label.isVisibleTo(reader)
        assert reader._no_next_label.text() == "No next chapter downloaded"
        assert reader._next_footer.isHidden()
        clock.advance(1.0)
        _key(reader, "Key_Right")
        assert str(reader._chapter) == "1"
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 2,
               chapters=("2",))
        reader._on_download_complete({"title": title, "chapter": "2"})
        assert reader._end_panel is panel  # no rebuild
        assert not reader._next_footer.isHidden()
        assert reader._next_footer_btn.text() == "Next: Chapter 2 >>"
        assert reader._no_next_label.isHidden()
        clock.advance(1.0)
        _key(reader, "Key_Right")
        assert str(reader._chapter) == "2"

    def test_restored_unread_last_view_marks_on_the_first_forward(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.config.set("reader.direction", "ltr")
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 4,
                       chapters=("1", "2"))
        app_window.app_state.set_reader_position(
            title, "1", mode="single", page_index=3, page_count=4)
        asked = _tracker_spy(app_window, monkeypatch)
        reader = _open(app_window, qapp, qtbot, sample_manga)
        assert reader._current_page == 3
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == []
        _key(reader, "Key_Right")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert len(asked) == 1
        assert reader._boundary == "end"
        assert str(reader._chapter) == "1"

    @pytest.mark.parametrize("how", ["leave", "cross"])
    def test_remove_after_read_through_the_panel(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, how):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=2)
        asked = _tracker_spy(app_window, monkeypatch)
        clock = _clocked(reader, monkeypatch)
        artifact = _artifact(app_window, title, "1")
        _key(reader, "Key_Right")
        _key(reader, "Key_Right")
        assert reader._boundary == "end"
        assert reader._pending_removal is not None
        assert artifact.exists()  # kept while it is open
        if how == "leave":
            app_window.show_page("detail", manga=sample_manga)
        else:
            clock.advance(0.5)
            _key(reader, "Key_Right")
            assert str(reader._chapter) == "2"
            assert not app_window.app_state.is_chapter_read(title, "2")
        qtbot.waitUntil(lambda: not artifact.exists(), timeout=5000)
        state = app_window.app_state
        assert state.is_chapter_read(title, "1")
        assert not state.is_chapter_downloaded(title, "1")
        assert state.get_reader_position(title, "1") is None
        assert len(asked) == 1
        assert reader._pending_removal is None or how == "cross"

    def test_panel_survives_zoom_fit_and_resize_not_a_layout_switch(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=3)
        for _ in range(3):
            _key(reader, "Key_Right")
        assert reader._boundary == "end"
        panel = reader._end_panel
        reader._zoom_in()
        assert reader._boundary == "end" and panel.isVisibleTo(reader)
        _key(reader, "Key_W")
        assert reader._fit == "width"
        assert reader._boundary == "end" and panel.isVisibleTo(reader)
        app_window.resize(app_window.width() + 120, app_window.height() + 80)
        _laid_out(qtbot, reader)
        assert reader._boundary == "end" and panel.isVisibleTo(reader)
        assert reader._image_layout.indexOf(panel) >= 0
        reader._set_view_mode("double")
        assert reader._boundary is None
        assert not panel.isVisibleTo(reader)
        assert reader._page_labels
        assert reader._current_view() == reader._views[-1]
        assert reader._end_panel is panel

    def test_home_and_end_leave_a_panel_and_never_show_one(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=3, chapter="2",
                                      chapters=("1", "2"))
        _key(reader, "Key_End")
        assert reader._current_page == 2 and reader._boundary is None
        _key(reader, "Key_End")
        assert reader._boundary is None
        _key(reader, "Key_Right")
        assert reader._boundary == "end"
        _key(reader, "Key_Home")
        assert reader._boundary is None and reader._current_page == 0
        assert len(reader._page_labels) == 1


# ── Paged: smart keys and the reading corner ─────────────────────────────


class TestSmartKeys:
    def test_space_scrolls_the_page_then_turns(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, sizes=[TALL] * 3)
        _key(reader, "Key_W")
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 0 and bar.value() == 0
        step = max(40, int(bar.pageStep() * 0.85))
        _key(reader, "Key_Space")
        assert bar.value() == min(bar.maximum(), step)
        assert reader._current_page == 0
        for _ in range(50):
            if bar.value() >= bar.maximum():
                break
            _key(reader, "Key_PageDown")
        assert bar.value() == bar.maximum()
        assert reader._current_page == 0
        _key(reader, "Key_Down")
        _key(reader, "Key_Down")
        assert reader._current_page == 0  # Up/Down never turn
        _key(reader, "Key_Space")
        assert reader._current_page == 1
        assert bar.value() == 0
        _key(reader, "Key_Up")
        assert reader._current_page == 1
        _shift(reader, "Key_Space")
        assert reader._current_page == 0
        assert bar.maximum() > 0 and bar.value() == bar.maximum()
        _shift(reader, "Key_Space")
        assert reader._current_page == 0
        assert bar.value() == bar.maximum() - step

    @pytest.mark.parametrize("direction", ["rtl", "ltr"])
    def test_a_turned_page_starts_at_its_reading_corner(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            direction):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, sizes=[TALL] * 4,
                                      direction=direction, chapters=("1",))
        hbar = reader._scroll.horizontalScrollBar()
        for _ in range(9):
            if hbar.maximum() >= 100:
                break
            reader._zoom_in()
        assert hbar.maximum() >= 100, "test needs a page wider than the view"
        forward = "Key_Left" if direction == "rtl" else "Key_Right"
        _key(reader, forward)
        assert reader._current_page == 1
        expected = hbar.maximum() if direction == "rtl" else 0
        assert hbar.value() == expected
        assert reader._scroll.verticalScrollBar().value() == 0
        if direction == "rtl":
            # A keyboard zoom keeps a view at its right end there.
            reader._zoom_in()
            assert hbar.maximum() > 0 and hbar.value() == hbar.maximum()


# ── Paged: wheel ─────────────────────────────────────────────────────────


class TestPagedWheel:
    def test_wheel_turns_once_per_notch_and_once_per_fine_gesture(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=6)
        clock = _clocked(reader, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() == 0, "test needs pages that fit the view"

        def gesture(*deltas):
            clock.advance(0.3)  # a new gesture
            for delta in deltas:
                _wheel(reader, delta)
                clock.advance(0.05)

        gesture(-120)
        assert reader._current_page == 1
        gesture(-60, -60)
        assert reader._current_page == 2
        gesture(*([-30] * 5))
        assert reader._current_page == 3
        clock.advance(0.05)
        for _ in range(5):  # same gesture: locked
            _wheel(reader, -30)
            clock.advance(0.05)
        assert reader._current_page == 3
        gesture(*([-30] * 4))
        assert reader._current_page == 4
        gesture(-120, -120)  # a notched spin: one view per notch
        assert reader._current_page == 5  # the last view, not past it
        gesture(-120)
        assert reader._boundary == "end"
        assert app_window.app_state.is_chapter_read(title, "1")
        for _ in range(10):
            gesture(-120)
        assert str(reader._chapter) == "1"
        assert reader._boundary == "end"
        gesture(120)  # towards the chapter: leaves the panel
        assert reader._boundary is None
        assert reader._current_page == 5

    def test_wheel_stops_at_the_page_edge_and_turns_after_a_pause(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, sizes=[TALL] * 3,
                                      chapters=("1",))
        _key(reader, "Key_W")
        clock = _clocked(reader, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 0
        for _ in range(400):
            if bar.value() >= bar.maximum():
                break
            _wheel(reader, -120)
            clock.advance(0.05)
        assert bar.value() == bar.maximum()
        assert reader._current_page == 0
        for _ in range(5):  # same gesture, at the edge: no turn
            _wheel(reader, -120)
            clock.advance(0.05)
        assert reader._current_page == 0
        clock.advance(0.3)
        _wheel(reader, -120)
        assert reader._current_page == 1
        assert bar.value() == 0
        clock.advance(0.3)
        _wheel(reader, 120)  # backward from the top: the previous page
        assert reader._current_page == 0
        assert bar.maximum() > 0 and bar.value() == bar.maximum()

    def test_horizontal_wheel_never_turns(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=3)
        clock = _clocked(reader, monkeypatch)
        for _ in range(3):
            clock.advance(0.3)
            _wheel(reader, -40, dx=-120)
        assert reader._current_page == 0


# ── Mouse: click zones, drag threshold, Back / Forward ───────────────────


class TestClicks:
    @pytest.mark.parametrize("direction", ["rtl", "ltr"])
    def test_zones_follow_the_visual_direction(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            direction):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=6,
                                      direction=direction, chapters=("1",))
        forward, backward = (0.1, 0.9) if direction == "rtl" else (0.9, 0.1)
        _click(reader, forward)
        assert reader._current_page == 1
        _click(reader, forward)
        assert reader._current_page == 2
        _click(reader, backward)
        assert reader._current_page == 1
        _click(reader, 0.5)  # the centre does nothing
        assert reader._current_page == 1

    def test_two_fast_clicks_turn_two_views(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=6,
                                      chapters=("1",))
        x = reader._scroll.viewport().width() * 0.9
        _mouse(reader, "MouseButtonPress", x, 200)
        _mouse(reader, "MouseButtonRelease", x, 200)
        _mouse(reader, "MouseButtonDblClick", x, 200)
        _mouse(reader, "MouseButtonRelease", x, 200)
        assert reader._current_page == 2

    def test_a_drag_pans_and_never_turns(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, sizes=[TALL] * 3,
                                      chapters=("1",))
        _key(reader, "Key_W")
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 40
        _click(reader, 0.9, moved=-20)  # in the forward zone
        assert bar.value() == 20
        assert reader._current_page == 0
        before = bar.value()
        x = reader._scroll.viewport().width() * 0.5
        _mouse(reader, "MouseButtonPress", x, 200)
        _mouse(reader, "MouseMove", x, 195)  # 5 px: not a drag yet
        assert bar.value() == before
        _mouse(reader, "MouseButtonRelease", x, 195)
        assert reader._current_page == 0

    def test_click_zones_off_and_continuous_never_turn(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=6)
        app_window.config.set("reader.click_zones", False)
        _click(reader, 0.9)
        _click(reader, 0.1)
        assert reader._current_page == 0
        app_window.config.set("reader.click_zones", True)
        reader._set_view_mode("continuous")
        bar = reader._scroll.verticalScrollBar()
        value = bar.value()
        for fraction in (0.1, 0.9, 0.1, 0.9):
            _click(reader, fraction, moved=0)
        assert bar.value() == value
        assert str(reader._chapter) == "1"

    def test_zone_clicks_show_the_panel_and_never_cross(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=2)
        clock = _clocked(reader, monkeypatch)
        for _ in range(2):
            _click(reader, 0.9)
        assert reader._boundary == "end"
        for _ in range(5):
            clock.advance(1.0)
            _click(reader, 0.9)
        assert str(reader._chapter) == "1"
        _click(reader, 0.1)  # towards the chapter
        assert reader._boundary is None

    def test_mouse_back_and_forward_turn_but_never_cross(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=2, direction="rtl")
        clock = _clocked(reader, monkeypatch)
        forward, back = Qt.MouseButton.ForwardButton, Qt.MouseButton.BackButton
        _mouse(reader, "MouseButtonPress", 300, 200, forward)
        assert reader._current_page == 1
        _mouse(reader, "MouseButtonPress", 300, 200, forward)
        assert reader._boundary == "end"
        for _ in range(3):
            clock.advance(1.0)
            _mouse(reader, "MouseButtonPress", 300, 200, forward)
        assert str(reader._chapter) == "1"
        _mouse(reader, "MouseButtonPress", 300, 200, back)
        assert reader._boundary is None and reader._current_page == 1
        _mouse(reader, "MouseButtonPress", 300, 200, back)
        assert reader._current_page == 0
        reader._set_view_mode("continuous")
        bar = reader._scroll.verticalScrollBar()
        value = bar.value()
        _mouse(reader, "MouseButtonPress", 300, 200, forward)
        _mouse(reader, "MouseButtonPress", 300, 200, back)
        assert bar.value() == value and str(reader._chapter) == "1"


# ── Continuous: keys, arming, the end panel ──────────────────────────────


def _to_bottom(reader):
    _key(reader, "Key_End")
    bar = reader._scroll.verticalScrollBar()
    assert bar.value() == bar.maximum()
    return bar


class TestContinuousBoundary:
    def test_page_keys_move_most_of_a_screen_and_arrows_stay(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        bar = reader._scroll.verticalScrollBar()
        step = max(40, int(bar.pageStep() * 0.85))
        _key(reader, "Key_PageDown")
        assert bar.value() == step
        _key(reader, "Key_Space")
        assert bar.value() == 2 * step
        _shift(reader, "Key_Space")
        assert bar.value() == step
        for key in ("Key_Left", "Key_Right"):
            _key(reader, key)
            assert str(reader._chapter) == "1" and bar.value() == step
        _key(reader, "Key_N")
        assert str(reader._chapter) == "2"
        _key(reader, "Key_P")
        assert str(reader._chapter) == "1"

    def test_press_again_at_the_bottom_crosses(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode="continuous",
                                     pages=8)
        asked = _tracker_spy(app_window, monkeypatch)
        clock = _clocked(reader, monkeypatch)
        _to_bottom(reader)  # End marks, never arms
        assert app_window.app_state.is_chapter_read(title, "1")
        assert reader._armed_at is None
        _key(reader, "Key_Space")
        assert reader._armed_at is not None
        assert reader._hud.isVisible()
        assert reader._hud.text() == "Press again for Chapter 2"
        clock.advance(0.2)
        _key(reader, "Key_Space")  # too soon: stays armed
        assert str(reader._chapter) == "1"
        assert reader._armed_at is not None
        clock.advance(0.3)
        _key(reader, "Key_Space")
        assert str(reader._chapter) == "2"
        assert len(asked) == 1

    @pytest.mark.parametrize("between", [
        "late", "wheel", "scroll", "mouse", "relayout"])
    def test_arming_is_dropped(self, app_window, qapp, qtbot, tmp_path,
                               sample_manga, monkeypatch, between):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        clock = _clocked(reader, monkeypatch)
        bar = _to_bottom(reader)
        _key(reader, "Key_Down")
        assert reader._armed_at is not None
        if between == "late":
            clock.advance(3.1)
        else:
            clock.advance(0.5)
            if between == "wheel":
                _wheel(reader, -120)
            elif between == "scroll":
                bar.setValue(bar.maximum() - 50)
                bar.setValue(bar.maximum())
            elif between == "mouse":
                _mouse(reader, "MouseButtonPress", 100, 100)
                _mouse(reader, "MouseButtonRelease", 100, 100)
            else:
                reader._zoom_in()
                reader._zoom_out()
                _to_bottom(reader)
            assert reader._armed_at is None
        armed = reader._armed_at
        _key(reader, "Key_Down")
        assert str(reader._chapter) == "1"  # arms again instead
        assert reader._armed_at is not None and reader._armed_at != armed

    def test_held_keys_end_and_wheel_never_arm_or_cross(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        clock = _clocked(reader, monkeypatch)
        _to_bottom(reader)
        for _ in range(10):
            clock.advance(0.5)
            _repeat(reader, "Key_Space")
            _repeat(reader, "Key_Down")
            _key(reader, "Key_End")
            _wheel(reader, -120)
        assert reader._armed_at is None
        assert str(reader._chapter) == "1"
        # Armed by a press, then held: the repeats never cross.
        _key(reader, "Key_Space")
        assert reader._armed_at is not None
        for _ in range(10):
            clock.advance(0.2)
            _repeat(reader, "Key_Space")
        assert str(reader._chapter) == "1"

    def test_a_waiting_restore_never_arms(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        clock = _clocked(reader, monkeypatch)
        _to_bottom(reader)
        monkeypatch.setattr(reader, "_pending_is_restore", True)
        for _ in range(3):
            clock.advance(0.5)
            _key(reader, "Key_Space")
        assert reader._armed_at is None
        assert str(reader._chapter) == "1"

    def test_no_next_chapter_never_arms(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode="continuous",
                                     pages=8, chapters=("1",))
        clock = _clocked(reader, monkeypatch)
        _to_bottom(reader)
        for _ in range(3):
            clock.advance(0.5)
            _key(reader, "Key_Space")
        assert reader._armed_at is None
        assert app_window.app_state.is_chapter_read(title, "1")
        assert reader._no_next_label.isVisibleTo(reader)

    def test_chapter_that_fits_marks_on_the_first_press_then_crosses(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # unread although it fits, after the window grew.
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode="continuous",
                                     pages=2)
        asked = _tracker_spy(app_window, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 0, "test needs a strip taller than the view"
        app_window.resize(app_window.width(), 2400)
        _laid_out(qtbot, reader)
        assert bar.maximum() == 0, "test needs the strip to fit now"
        assert not app_window.app_state.is_chapter_read(title, "1")
        clock = _clocked(reader, monkeypatch)
        _key(reader, "Key_Space")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert len(asked) == 1
        assert reader._armed_at is not None
        clock.advance(0.5)
        _key(reader, "Key_Space")
        assert str(reader._chapter) == "2"
        assert len(asked) == 1

    def test_end_panel_survives_every_relayout(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        panel = reader._end_panel
        assert not panel.isVisibleTo(reader)

        def in_strip_once():
            qapp.processEvents()
            layout = reader._image_layout
            found = [i for i in range(layout.count())
                     if layout.itemAt(i).widget() is panel]
            assert len(found) == 1
            assert panel.isVisibleTo(reader)
            last = reader._page_slots[len(reader._images) - 1]
            assert panel.geometry().top() > last.geometry().bottom()
            assert reader._next_footer_btn.text() == "Next: Chapter 2 >>"
            assert not reader._next_footer.isHidden()

        reader._set_view_mode("continuous")
        in_strip_once()
        reader._set_view_mode("double")
        assert not panel.isVisibleTo(reader)
        reader._set_view_mode("continuous")
        in_strip_once()
        reader._zoom_in()
        reader._zoom_in()
        in_strip_once()
        reader._set_option("strip_width", "wide")
        in_strip_once()
        reader._set_option("page_gap", "small")
        in_strip_once()
        assert reader._end_panel is panel


# ── Moving onto the end panel is not reading ─────────────────────────────


def _drag(reader, dy, y=300):
    """Press, drag by *dy* (negative carries the view down) and release."""
    x = reader._scroll.viewport().width() * 0.5
    _mouse(reader, "MouseButtonPress", x, y)
    _mouse(reader, "MouseMove", x, y + dy)
    _mouse(reader, "MouseButtonRelease", x, y + dy)


def _page_end(reader):
    """The scroll value where the last page's bottom meets the window's."""
    last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
    return max(0, last_bottom - reader._viewport_height())


def _no_removal(reader):
    return reader._pending_removal is None and not reader._removal_queue


class TestPanelIsNotReading:
    """The end of the pages came on screen by geometry (unread). Moving
    the view onto the end panel below them, by scroll bar or drag, shows
    no more of the chapter and marks nothing, also after leaving; one
    explicit forward input then reads it, once."""

    def _unread_kept(self, app_window, reader, title, asked, artifact):
        state = app_window.app_state
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert artifact.exists() and state.is_chapter_downloaded(title, "1")

    def _leave_unread_then_read_once(self, app_window, qapp, qtbot,
                                     sample_manga, reader, title, asked,
                                     artifact):
        state = app_window.app_state
        anchor = reader._capture_anchor()
        app_window.show_page("detail", manga=sample_manga)
        qapp.processEvents()
        self._unread_kept(app_window, reader, title, asked, artifact)
        record = state.get_reader_position(title, "1")
        if anchor.page == 0 and anchor.offset < 0.02:
            assert record is None
        else:
            assert record["mode"] == "continuous"
            assert record["page_index"] == anchor.page

        app_window.show_page("reader", manga=sample_manga, chapter="1")
        _laid_out(qtbot, reader)
        qtbot.waitUntil(lambda: reader._pending_anchor is None, timeout=5000)
        assert not state.is_chapter_read(title, "1")
        assert asked == []
        _key(reader, "Key_End")  # one explicit forward input
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        app_window.show_page("detail", manga=sample_manga)
        qtbot.waitUntil(lambda: not artifact.exists(), timeout=5000)
        assert asked == [(title, ["1"])]
        assert not state.is_chapter_downloaded(title, "1")
        assert state.get_reader_position(title, "1") is None

    def test_pages_that_fit_with_a_panel_range(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode="continuous",
                                     sizes=[(400, 300)] * 3, chapters=("1",))
        asked = _tracker_spy(app_window, monkeypatch)
        artifact = _artifact(app_window, title, "1")
        bar = reader._scroll.verticalScrollBar()
        assert _page_end(reader) > 0, "test needs pages taller than the view"
        for _rung in range(6):  # zoom out until the pages fit
            if _page_end(reader) == 0:
                break
            reader._zoom_out()
        assert _page_end(reader) == 0 and bar.value() == 0
        assert bar.maximum() > 0, "test needs the end panel to leave a range"
        self._unread_kept(app_window, reader, title, asked, artifact)

        # Scroll-bar route: down onto the panel, back, down again.
        for value in (bar.maximum(), 0, bar.maximum()):
            bar.setValue(value)
            assert bar.value() == value
            self._unread_kept(app_window, reader, title, asked, artifact)
        # Drag route: down onto the panel and back.
        bar.setValue(0)
        _drag(reader, -150)
        assert bar.value() > 0
        self._unread_kept(app_window, reader, title, asked, artifact)
        _drag(reader, 150)
        self._unread_kept(app_window, reader, title, asked, artifact)

        bar.setValue(bar.maximum())  # leave with the panel in view
        self._leave_unread_then_read_once(app_window, qapp, qtbot,
                                          sample_manga, reader, title,
                                          asked, artifact)

    def test_tall_chapter_end_shown_by_a_taller_window(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode="continuous",
                                     pages=8, chapters=("1",))
        asked = _tracker_spy(app_window, monkeypatch)
        artifact = _artifact(app_window, title, "1")
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(_page_end(reader) - 50)
        self._unread_kept(app_window, reader, title, asked, artifact)
        # The window grows: the end of the pages comes on screen.
        app_window.resize(app_window.width(), app_window.height() + 100)
        qtbot.waitUntil(lambda: bar.value() >= _page_end(reader),
                        timeout=5000)
        _laid_out(qtbot, reader)
        start = bar.value()
        assert start >= _page_end(reader)
        assert bar.maximum() > start, "test needs the panel below the view"
        self._unread_kept(app_window, reader, title, asked, artifact)

        _drag(reader, -150)  # down onto the panel
        assert bar.value() > start
        self._unread_kept(app_window, reader, title, asked, artifact)
        _drag(reader, 150)  # and back
        self._unread_kept(app_window, reader, title, asked, artifact)
        bar.setValue(bar.maximum())
        bar.setValue(start)
        self._unread_kept(app_window, reader, title, asked, artifact)

        self._leave_unread_then_read_once(app_window, qapp, qtbot,
                                          sample_manga, reader, title,
                                          asked, artifact)


# ── Moving keyboard focus is not reading ─────────────────────────────────
#
# Qt scrolls the page area to show a control that gets focus by Tab or
# Shift+Tab (QScrollArea.focusNextPrevChild → ensureWidgetVisible), and
# the reader also reveals a control that Tab brings in from the bars.
# Both scrolls are the reader's own movement. Without the guard around
# them, _on_scroll takes the jump for the user moving past the furthest
# point and marks the chapter read (tracker call, removal on leaving).


def _in_view(reader, widget):
    from PySide6.QtCore import QPoint, QRect
    viewport = reader._scroll.viewport()
    top_left = widget.mapTo(viewport, QPoint(0, 0))
    return viewport.rect().contains(QRect(top_left, widget.size()))


def _back_button(reader):
    from PySide6.QtWidgets import QPushButton
    return next(b for b in reader._end_panel.findChildren(QPushButton)
                if b.text() == "Back to series")


def _focus_quietly(qtbot, widget):
    """Focus *widget* without a Tab reason: nothing is revealed."""
    from PySide6.QtCore import Qt
    widget.setFocus(Qt.FocusReason.OtherFocusReason)
    qtbot.waitUntil(widget.hasFocus, timeout=2000)


def _broken_pages(monkeypatch, members):
    """Decoding *members* fails, so their pages show a Retry button."""
    from PySide6.QtGui import QImage
    from memanga.gui.pages import reader_pages
    real = reader_pages.decode_page

    def decode(ref, *args, **kwargs):
        return (QImage() if ref.member in members
                else real(ref, *args, **kwargs))

    monkeypatch.setattr(reader_pages, "decode_page", decode)


class TestFocusIsNotReading:
    """Fixture: continuous, never-read chapter taller than the window,
    remove-after-read on, window active."""

    def _open(self, app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
              chapters=("1", "2"), sizes=None, mode="continuous"):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     manga, mode=mode, chapters=chapters,
                                     sizes=sizes or [PORTRAIT] * 8)
        _activate(app_window, qtbot)
        asked = _tracker_spy(app_window, monkeypatch)
        return reader, title, asked, _artifact(app_window, title, "1")

    @staticmethod
    def _unread(app_window, reader, title, asked, artifact):
        state = app_window.app_state
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert artifact.exists() and state.is_chapter_downloaded(title, "1")

    def _leave_unread(self, app_window, qapp, reader, title, asked,
                      artifact, manga):
        """Leave to the series page: still unread, file kept, and the
        position stored by the normal exit rules."""
        anchor = reader._capture_anchor()
        app_window.show_page("detail", manga=manga)
        qapp.processEvents()
        self._unread(app_window, reader, title, asked, artifact)
        record = app_window.app_state.get_reader_position(title, "1")
        if anchor.page == 0 and anchor.offset < 0.02:
            assert record is None
        else:
            assert record["mode"] == "continuous"
            assert record["page_index"] == anchor.page

    def _reopen_read_once(self, app_window, qapp, qtbot, reader, title,
                          asked, artifact, manga):
        """One explicit forward input reads it, once; leaving
        removes it once."""
        state = app_window.app_state
        app_window.show_page("reader", manga=manga, chapter="1")
        _laid_out(qtbot, reader)
        qtbot.waitUntil(lambda: reader._pending_anchor is None, timeout=5000)
        assert not state.is_chapter_read(title, "1") and asked == []
        _key(reader, "Key_End")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        app_window.show_page("detail", manga=manga)
        qtbot.waitUntil(lambda: not artifact.exists(), timeout=5000)
        assert asked == [(title, ["1"])]
        assert not state.is_chapter_downloaded(title, "1")
        assert state.get_reader_position(title, "1") is None

    def test_tab_between_the_end_panel_buttons(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The real Tab path. Without any guard, Qt's own
        # reveal of "Back to series" jumps the view from 0 to the end as
        # a user scroll past the furthest mark, and marks the chapter.
        # (With only the traversal guard or only the entry reveal it still
        # passes; the next test and test_tab_into_the_strip_reveals_the_control
        # isolate each.)
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        nxt, back = reader._next_footer_btn, _back_button(reader)
        _focus_quietly(qtbot, nxt)
        assert bar.value() == 0 and not _in_view(reader, nxt)
        moves = reader._view_moves
        _press(nxt, "Key_Tab")
        assert _focused() is back and _in_view(reader, back)
        assert bar.value() > 0
        self._unread(app_window, reader, title, asked, artifact)
        assert reader._furthest == bar.value()
        assert reader._view_moves > moves
        assert not reader._autosave_timer.isActive()
        self._leave_unread(app_window, qapp, reader, title, asked, artifact,
                           sample_manga)
        self._reopen_read_once(app_window, qapp, qtbot, reader, title, asked,
                               artifact, sample_manga)

    def test_qt_focus_scroll_alone_is_guarded(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The traversal guard alone: the entry reveal is taken off "Back
        # to series", so Qt's focusNextPrevChild → ensureWidgetVisible is
        # the only scroll. Without the guard it is a user scroll from 0
        # past the pages' end and marks the chapter.
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        nxt, back = reader._next_footer_btn, _back_button(reader)
        back.removeEventFilter(reader._focus_reveal)
        _focus_quietly(qtbot, nxt)
        _press(nxt, "Key_Tab")
        assert _focused() is back and _in_view(reader, back)
        assert bar.value() > 0
        self._unread(app_window, reader, title, asked, artifact)
        self._leave_unread(app_window, qapp, reader, title, asked, artifact,
                           sample_manga)

    def test_tab_out_of_the_strip_is_guarded(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Tab from an off-screen "Back to series" to the slider. Focus
        # leaves the page area, so no entry reveal runs; the scroll area
        # then shows its last focused child (still "Back to series") and
        # scrolls from 0 to the end. Only the traversal guard keeps that
        # from being a user scroll that marks the chapter.
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        back = _back_button(reader)
        _focus_quietly(qtbot, back)
        assert bar.value() == 0 and not _in_view(reader, back)
        _press(back, "Key_Tab")
        assert _focused() is reader._progress_track
        assert bar.value() > 0, "the area shows its last focused child"
        self._unread(app_window, reader, title, asked, artifact)
        self._leave_unread(app_window, qapp, reader, title, asked, artifact,
                           sample_manga)

    def test_shift_tab_back_to_next(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The same through Shift+Tab, view away from the panel.
        # Without a guard the reveal of Next is a user scroll that marks.
        from PySide6.QtCore import Qt
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        nxt, back = reader._next_footer_btn, _back_button(reader)
        _focus_quietly(qtbot, back)
        assert bar.value() == 0
        _press(back, "Key_Backtab", Qt.KeyboardModifier.ShiftModifier)
        assert _focused() is nxt and _in_view(reader, nxt)
        assert bar.value() > 0
        self._unread(app_window, reader, title, asked, artifact)
        self._leave_unread(app_window, qapp, reader, title, asked, artifact,
                           sample_manga)

    def test_tab_from_the_toolbar_to_the_page_field(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # No next chapter, Tab only. Without a
        # guard, the scroll that shows "Back to series" (the entry reveal,
        # or Qt's reveal when Tab moves on) marks the chapter, and leaving
        # trashes the file.
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            chapters=("1",))
        back = _back_button(reader)
        _focus(qtbot, _last_top(reader))
        seen = []
        for _ in range(3):
            _press(_focused(), "Key_Tab")
            seen.append(_focused())
        assert seen == [back, reader._progress_track,
                        reader._page_indicator]
        self._unread(app_window, reader, title, asked, artifact)
        self._leave_unread(app_window, qapp, reader, title, asked, artifact,
                           sample_manga)

    def test_tab_between_retry_buttons(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The last page is short, so showing its Retry also shows
        # the pages' end: without a guard that reveal marks the chapter.
        from .test_reader_lazy_loading import _settle
        _broken_pages(monkeypatch, {"page001.jpg", "page007.jpg"})
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            chapters=("1",), sizes=[PORTRAIT] * 7 + [(400, 300)])
        _settle(qtbot, reader)
        reader._jump_to_page(7)  # decode (and fail) the last page
        _settle(qtbot, reader)
        reader._jump_to_page(0)
        _settle(qtbot, reader)
        first = reader._page_slots[1].retry_button()
        last = reader._page_slots[7].retry_button()
        assert not first.isHidden() and not last.isHidden()
        self._unread(app_window, reader, title, asked, artifact)
        _focus_quietly(qtbot, first)
        _press(first, "Key_Tab")
        assert _focused() is last and _in_view(reader, last)
        self._unread(app_window, reader, title, asked, artifact)
        _key(reader, "Key_End")  # one explicit forward input
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_tab_into_the_strip_reveals_the_control(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The entry reveal. Qt reveals a control only when Tab starts
        # inside the page area; without the entry reveal the Tab from the
        # top bar's last control leaves focus on an off-screen Next and
        # the first assertion fails.
        from PySide6.QtCore import Qt
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        _focus(qtbot, _last_top(reader))
        _press(_last_top(reader), "Key_Tab")
        assert _focused() is reader._next_footer_btn
        assert _in_view(reader, reader._next_footer_btn)
        self._unread(app_window, reader, title, asked, artifact)
        bar.setValue(0)
        slider = reader._progress_track
        _focus(qtbot, slider)
        _press(slider, "Key_Backtab", Qt.KeyboardModifier.ShiftModifier)
        back = _back_button(reader)
        assert _focused() is back and _in_view(reader, back)
        self._unread(app_window, reader, title, asked, artifact)

    def test_reading_inputs_after_a_reveal(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The reveal restarted the furthest mark, so moving
        # back to it or onto the panel is not reading; an explicit
        # forward input is.
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        nxt = reader._next_footer_btn
        _focus_quietly(qtbot, nxt)
        _press(nxt, "Key_Tab")
        revealed = bar.value()
        assert revealed > 200
        bar.setValue(revealed - 200)
        bar.setValue(revealed)
        self._unread(app_window, reader, title, asked, artifact)
        _drag(reader, -150)
        self._unread(app_window, reader, title, asked, artifact)
        _wheel(reader, -120)
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_real_progress_after_a_reveal_still_reads(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # A reveal in the middle, then the user scrolls on to
        # the pages' end: real forward progress reads, once.
        from PySide6.QtCore import Qt
        from .test_reader_lazy_loading import _settle
        _broken_pages(monkeypatch, {"page003.jpg"})
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            chapters=("1",))
        _settle(qtbot, reader)
        reader._jump_to_page(3)
        _settle(qtbot, reader)
        reader._jump_to_page(0)
        _settle(qtbot, reader)
        retry = reader._page_slots[3].retry_button()
        retry.setFocus(Qt.FocusReason.TabFocusReason)
        qtbot.waitUntil(retry.hasFocus, timeout=2000)
        bar = reader._scroll.verticalScrollBar()
        assert _in_view(reader, retry) and bar.value() < _page_end(reader)
        self._unread(app_window, reader, title, asked, artifact)
        bar.setValue(_page_end(reader))
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_a_reveal_voids_a_waiting_wheel_check(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # A wheel step that does not show the end leaves a
        # deferred check; a reveal to the end before it runs is our move
        # (_view_moves), so the check is void. Without that, the check
        # would find the end on screen and mark.
        from PySide6.QtCore import Qt
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        _wheel(reader, -120)
        nxt = reader._next_footer_btn
        nxt.setFocus(Qt.FocusReason.TabFocusReason)
        assert _in_view(reader, nxt)
        qapp.processEvents()
        qapp.processEvents()
        self._unread(app_window, reader, title, asked, artifact)

    def test_a_reveal_never_starts_the_autosave(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The stored record is not rewritten by a
        # reveal; a later user scroll of a screen starts it as before.
        from PySide6.QtCore import Qt
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        timer = reader._autosave_timer
        timer.setInterval(80)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._viewport_height() + 10)
        assert timer.isActive()
        qtbot.waitUntil(lambda: state.get_reader_position(title, "1")
                        is not None, timeout=3000)
        saved = state.get_reader_position(title, "1")
        reader._next_footer_btn.setFocus(Qt.FocusReason.TabFocusReason)
        assert not timer.isActive()
        qtbot.wait(300)
        assert not timer.isActive()
        assert state.get_reader_position(title, "1") == saved
        bar.setValue(bar.value() - reader._viewport_height() - 10)
        assert timer.isActive()
        self._unread(app_window, reader, title, asked, artifact)

    def test_focus_for_another_reason_does_not_scroll(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # G from a focused panel button, then Esc. Focus comes
        # back to the button (not by Tab): the view must not move. A
        # reveal on every focus-in would fail here, and so would hiding
        # the page field while it still has focus: Qt then passes focus
        # on as by Tab, to the first page-area control after the field
        # (Next), and the reveal scrolls to it before focus comes back.
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        back = _back_button(reader)
        _focus_quietly(qtbot, back)
        assert bar.value() == 0
        moves = reader._view_moves
        _press(back, "Key_G")
        assert reader._page_entry.hasFocus()
        assert bar.value() == 0
        QTest.keyClick(reader._page_entry, Qt.Key.Key_Escape)
        assert _focused() is back
        assert bar.value() == 0
        assert reader._view_moves == moves  # no scroll at all, not even ours
        self._unread(app_window, reader, title, asked, artifact)
        self._leave_unread(app_window, qapp, reader, title, asked, artifact,
                           sample_manga)

    def test_go_to_page_from_the_page_keeps_the_view(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # G with focus on the page, part way down, then Esc; then G and
        # Enter on an empty field. Both change nothing: the view, the
        # furthest mark and the held position stay, and focus is back on
        # the page. Before the fix, closing hid the still-focused field,
        # Qt passed focus on as by Tab to Next, and the reveal scrolled
        # the view to the end of the chapter.
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from .test_reader_lazy_loading import _settle
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._viewport_height())
        _settle(qtbot, reader)
        _focus_quietly(qtbot, reader)
        start, anchor = bar.value(), reader._capture_anchor()
        assert 0 < start < _page_end(reader)
        assert not _in_view(reader, reader._next_footer_btn)
        furthest, moves = reader._furthest, reader._view_moves
        entry = reader._page_entry

        def unchanged():
            assert bar.value() == start
            assert reader._capture_anchor() == anchor
            assert (reader._furthest, reader._view_moves) == (furthest,
                                                              moves)
            self._unread(app_window, reader, title, asked, artifact)

        _press(reader, "Key_G")
        assert entry.hasFocus()
        unchanged()
        QTest.keyClick(entry, Qt.Key.Key_Escape)
        assert not entry.isVisible() and _focused() is reader
        unchanged()

        _press(reader, "Key_G")
        assert entry.hasFocus()
        entry.selectAll()
        QTest.keyClick(entry, Qt.Key.Key_Delete)
        QTest.keyClick(entry, Qt.Key.Key_Return)
        assert not entry.isVisible() and _focused() is reader
        unchanged()
        self._leave_unread(app_window, qapp, reader, title, asked, artifact,
                           sample_manga)
        record = app_window.app_state.get_reader_position(title, "1")
        assert record["page_index"] == anchor.page

    def test_paged_panel_and_retry_focus_change_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # In paged layouts a focus scroll never changes the view,
        # the panel state, the read state or the stored position.
        from .test_reader_lazy_loading import _settle
        _broken_pages(monkeypatch, {"page000.jpg"})
        reader, title, asked, artifact = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", sizes=[PORTRAIT] * 3)
        _settle(qtbot, reader)
        retry = reader._page_slots[0].retry_button()
        assert not retry.isHidden()
        _focus(qtbot, _last_top(reader))
        _press(_last_top(reader), "Key_Tab")
        assert _focused() is retry
        assert reader._current_page == 0 and reader._boundary is None
        self._unread(app_window, reader, title, asked, artifact)
        assert app_window.app_state.get_reader_position(title, "1") is None

        for _ in range(3):
            _key(reader, "Key_Right")  # to the end panel (reads it)
        assert reader._boundary == "end"
        state = app_window.app_state
        before = (reader._current_page, state.is_chapter_read(title, "1"),
                  state.get_reader_position(title, "1"), list(asked))
        nxt = reader._next_footer_btn
        _focus_quietly(qtbot, nxt)
        _press(nxt, "Key_Tab")
        assert _focused() is _back_button(reader)
        assert reader._boundary == "end"
        assert (reader._current_page, state.is_chapter_read(title, "1"),
                state.get_reader_position(title, "1"), list(asked)) == before

    def test_the_guard_is_restored(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The traversal restores the guard to what it was.
        reader, _title, _asked, _artifact_path = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        nxt = reader._next_footer_btn
        _focus_quietly(qtbot, nxt)
        _press(nxt, "Key_Tab")
        assert reader._applying_anchor is False
        _focus_quietly(qtbot, nxt)
        reader._applying_anchor = True
        try:
            assert reader._scroll.focusNextPrevChild(True)
            assert reader._applying_anchor is True
        finally:
            reader._applying_anchor = False


# ── Toolbar and panel buttons ────────────────────────────────────────────


class TestBoundaryKeyboard:
    def test_arrows_from_a_layout_button_reach_the_panel_and_cross(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=2)
        _activate(app_window, qtbot)
        clock = _clocked(reader, monkeypatch)
        button, _icon = reader._mode_btns["single"]
        _focus(qtbot, button)
        _press(button, "Key_Right")
        _press(button, "Key_Right")
        assert reader._boundary == "end"
        assert _focused() is button
        assert [m for m, (b, _i) in reader._mode_btns.items()
                if b.isChecked()] == ["single"]
        clock.advance(0.5)
        _press(button, "Key_Right")
        assert str(reader._chapter) == "2"
        assert "reader_mode" not in _entry(app_window, title)

    def test_panel_buttons_take_tab_focus_and_activate_with_return(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import Qt
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=2)
        _activate(app_window, qtbot)
        for _ in range(3):
            _key(reader, "Key_Right")
        assert reader._boundary == "end"
        buttons = [b for b in reader._end_panel.findChildren(
            type(reader._next_footer_btn)) if b.isVisibleTo(reader)]
        assert {b.text() for b in buttons} == {"Next: Chapter 2 >>",
                                               "Back to series"}
        for button in buttons:
            assert button.focusPolicy() == Qt.FocusPolicy.TabFocus
        _focus(qtbot, reader._next_footer_btn)
        _press(reader._next_footer_btn, "Key_Return")
        assert str(reader._chapter) == "2"

    def test_a_click_on_the_next_button_leaves_focus_on_the_page(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=2)
        _activate(app_window, qtbot)
        _focus(qtbot, reader)
        _to_bottom(reader)
        qapp.processEvents()
        QTest.mouseClick(reader._next_footer_btn, Qt.MouseButton.LeftButton)
        assert str(reader._chapter) == "2"
        assert _focused() is reader


class TestClickZonesSetting:
    def test_click_zones_reads_only_a_real_boolean(self, app_window):
        config = app_window.config
        assert config.reader_click_zones is True
        config.set("reader.click_zones", False)
        assert config.reader_click_zones is False
        config.set("reader.click_zones", "no")
        assert config.reader_click_zones is True  # invalid: the default


# ── Retry buttons: made on a page's first failure, in page order ─────────


def _fail(reader, *indexes):
    """The decode of each page fails, in the order given (the reader's
    real failure path, at the raster each page is wanted at)."""
    from PySide6.QtGui import QImage
    for index in indexes:
        raster = reader._page_rasters[index]
        reader._on_page_ready(reader._page_loader.token, index, raster[0],
                              raster[1], 0, 0, QImage(), "failed")


def _tab_walk(qtbot, start, last, backwards=False):
    """Focus *start*, then Tab (or Shift+Tab) until *last* has focus:
    every control reached, in order."""
    from PySide6.QtCore import Qt
    _focus(qtbot, start)
    seen = []
    for _ in range(30):
        if backwards:
            _press(_focused(), "Key_Backtab",
                   Qt.KeyboardModifier.ShiftModifier)
        else:
            _press(_focused(), "Key_Tab")
        seen.append(_focused())
        if seen[-1] is last:
            break
    return seen


def _tab_warnings(qtlog):
    return [record.message for record in qtlog.records
            if "setTabOrder" in record.message
            or "same window" in record.message]


class TestRetryButtonsAndTabOrder:
    def _open(self, app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
              mode="continuous", pages=10, chapters=("1", "2")):
        from .test_reader_lazy_loading import _settle
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     manga, mode=mode, pages=pages,
                                     chapters=chapters)
        _activate(app_window, qtbot)
        _settle(qtbot, reader)
        asked = _tracker_spy(app_window, monkeypatch)
        return reader, title, asked

    @staticmethod
    def _retries(reader, *indexes):
        return [reader._page_slots[i].retry_button() for i in indexes]

    @staticmethod
    def _unread(app_window, reader, title, asked):
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

    def test_a_chapter_opens_without_retry_buttons(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtWidgets import QPushButton
        reader, _title, _asked = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        assert not any(widget.has_retry_button()
                       for widget in reader._page_slots.values())
        buttons = set(reader._scroll.widget().findChildren(QPushButton))
        assert buttons == {reader._next_footer_btn, reader._back_panel_btn,
                           reader._prev_panel_btn}

    def test_the_first_failure_makes_one_button(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QPushButton
        from .test_reader_lazy_loading import _request_spy, _settle
        broken = {"page001.jpg"}
        _broken_pages(monkeypatch, broken)
        reader, _title, _asked = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        widget = reader._page_slots[1]
        assert widget.state() == "failed" and widget.has_retry_button()
        button = widget.retry_button()
        assert not button.isHidden()
        assert button.focusPolicy() == Qt.FocusPolicy.TabFocus
        assert button.accessibleName() == "Retry page 2"
        calls = _request_spy(reader, monkeypatch)
        button.click()
        assert [c[0] for c in calls] == [1]
        _settle(qtbot, reader)
        # Failed again: the same button, no second one.
        assert widget.state() == "failed"
        assert widget.retry_button() is button
        assert widget.findChildren(QPushButton) == [button]
        # A good retry hides it.
        broken.clear()
        reader._retry_page(1)
        _settle(qtbot, reader)
        assert widget.state() == "sharp" and button.isHidden()

    def test_a_page_over_the_limit_gets_no_button(
            self, app_window, qapp, qtbot, sample_manga, tmp_path,
            declared_png):
        import zipfile
        from .test_reader_lazy_loading import (_jpg, _settle,
                                               _stage_chapter)

        def cbz(pages, name):
            out = tmp_path / name
            with zipfile.ZipFile(out, "w") as zf:
                zf.writestr("page000.jpg", _jpg((400, 600)))
                zf.writestr("page001.png", declared_png(2048, 65536))
            return out
        _stage_chapter(app_window, sample_manga, cbz, pages=2)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        widget = reader._page_slots[1]
        assert widget.state() == "too_large"
        assert not widget.has_retry_button()
        _settle(qtbot, reader)
        reader._retry_page(1)
        _key(reader, "Key_R")
        assert not widget.has_retry_button()

    def test_tab_reaches_retry_in_page_order_before_the_panel(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, qtlog):
        # Without the explicit order, buttons made after the page area
        # was built sit after the page field, in the order they were
        # made (8, 3, 2).
        reader, title, asked = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        _fail(reader, 8, 3, 2)
        r2, r3, r8 = self._retries(reader, 2, 3, 8)
        forward = [r2, r3, r8, reader._next_footer_btn,
                   reader._back_panel_btn, reader._progress_track,
                   reader._page_indicator]
        assert _tab_walk(qtbot, _last_top(reader),
                         reader._page_indicator) == forward
        assert _tab_walk(qtbot, reader._page_indicator, _last_top(reader),
                         backwards=True) == (forward[-2::-1]
                                             + [_last_top(reader)])
        self._unread(app_window, reader, title, asked)
        assert _tab_warnings(qtlog) == []

    def test_the_order_holds_through_relayouts_and_late_failures(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, qtlog):
        from .test_reader_lazy_loading import _settle
        reader, title, asked = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        _fail(reader, 8, 3, 2)

        def expected(*indexes):
            return (self._retries(reader, *indexes)
                    + [reader._next_footer_btn, reader._back_panel_btn,
                       reader._progress_track, reader._page_indicator])

        reader._set_option("strip_width", "narrow")
        _laid_out(qtbot, reader)
        assert _tab_walk(qtbot, _last_top(reader),
                         reader._page_indicator) == expected(2, 3, 8)
        reader._set_view_mode("single")
        reader._set_view_mode("continuous")
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        assert all(reader._page_slots[i].has_retry_button()
                   for i in (2, 3, 8))
        assert _tab_walk(qtbot, _last_top(reader),
                         reader._page_indicator) == expected(2, 3, 8)
        _fail(reader, 5)
        assert _tab_walk(qtbot, _last_top(reader),
                         reader._page_indicator) == expected(2, 3, 5, 8)
        self._unread(app_window, reader, title, asked)
        assert _tab_warnings(qtlog) == []

    def test_paged_retry_and_end_panel_order(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, qtlog):
        from .test_reader_lazy_loading import _settle
        _broken_pages(monkeypatch, {"page000.jpg"})
        reader, _title, _asked = self._open(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=2)
        (retry,) = self._retries(reader, 0)
        assert _tab_walk(qtbot, _last_top(reader),
                         reader._page_indicator) == [
            retry, reader._progress_track, reader._page_indicator]
        # A zoom relayout rebuilds the failed page: same order, and its
        # new button is ordered once it is in the page area.
        reader._zoom_in()
        _settle(qtbot, reader)
        (retry,) = self._retries(reader, 0)
        assert _tab_walk(qtbot, _last_top(reader),
                         reader._page_indicator) == [
            retry, reader._progress_track, reader._page_indicator]
        reader._reset_zoom()
        _key(reader, "Key_Right")
        _key(reader, "Key_Right")
        assert reader._boundary == "end"
        assert _tab_walk(qtbot, _last_top(reader),
                         reader._page_indicator) == [
            reader._next_footer_btn, reader._back_panel_btn,
            reader._progress_track, reader._page_indicator]
        assert _tab_warnings(qtlog) == []


# ── Focus on a control that is hidden or deleted ─────────────────────────
#
# A Retry button is hidden when its page is retried or emptied, and page
# widgets and panels are hidden or deleted by a relayout and a chapter
# change. Qt moves focus off a hidden control as if by Tab, and the reader
# reveals where it lands: the view jumps (Space on a Retry used to land at
# the end panel). Focus goes to the reader page first instead.


def _open_parking(app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
                  broken=(), failed=(), mode="continuous", pages=10,
                  chapters=("1", "2"), sizes=None):
    """Remove-after-read on, window active, every page delivered. Pages
    whose member is in the returned *broken* set fail to decode (the set
    may be changed later); *failed* pages show their failure now."""
    from .test_reader_lazy_loading import _settle
    app_window.config.set("reader.remove_after_read", True)
    broken = set(broken)
    _broken_pages(monkeypatch, broken)
    reader, title = _open_reader(app_window, qapp, qtbot, tmp_path, manga,
                                 mode=mode, pages=pages, chapters=chapters,
                                 sizes=sizes)
    _activate(app_window, qtbot)
    _settle(qtbot, reader)
    _fail(reader, *failed)
    asked = _tracker_spy(app_window, monkeypatch)
    return reader, title, asked, broken


def _reveal_spy(reader, monkeypatch):
    """Every control the reader brings into view for a Tab focus."""
    revealed = []
    real = reader._reveal_focused
    monkeypatch.setattr(reader, "_reveal_focused",
                        lambda widget: (revealed.append(widget),
                                        real(widget))[1])
    return revealed


def _outgoing_values(reader, monkeypatch):
    """The outgoing page area's scroll value each time a chapter's body
    is handed over for deletion (the chapter is being replaced)."""
    values = []
    disposer = reader._body_disposer
    real = disposer.take

    def take(body):
        values.append(reader._scroll.verticalScrollBar().value())
        return real(body)
    monkeypatch.setattr(disposer, "take", take)
    return values


def _unread_kept(app_window, reader, title, asked):
    TestFocusIsNotReading._unread(app_window, reader, title, asked,
                                  _artifact(app_window, title, "1"))


class TestFocusParking:
    def _retry_with_key(self, app_window, qapp, qtbot, tmp_path, manga,
                        monkeypatch, key, fails):
        """Continuous, pages 3 and 9 failed, focus on Retry 3 by Tab
        (brought into view), *key*; the decode fails again or not."""
        from .test_reader_lazy_loading import _request_spy, _settle
        reader, title, asked, broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
            broken={"page002.jpg", "page008.jpg"}, failed=(2, 8))
        widget = reader._page_slots[2]
        retry = widget.retry_button()
        assert not reader._page_slots[8].retry_button().isHidden()
        _focus(qtbot, retry)
        bar = reader._scroll.verticalScrollBar()
        start = bar.value()
        revealed = _reveal_spy(reader, monkeypatch)
        calls = _request_spy(reader, monkeypatch)
        if not fails:
            broken.discard("page002.jpg")
        _press(retry, key)
        assert _focused() is reader
        assert bar.value() == start
        assert [c[0] for c in calls] == [2]
        _settle(qtbot, reader)
        assert bar.value() == start
        assert _focused() is reader
        assert [c[0] for c in calls] == [2]
        assert revealed == []
        _unread_kept(app_window, reader, title, asked)
        if fails:
            # Shown again, not focused again.
            assert widget.state() == "failed"
            assert widget.retry_button() is retry
            assert not retry.isHidden() and not retry.hasFocus()
        else:
            assert widget.state() == "sharp" and retry.isHidden()

    def test_space_on_a_retry_that_fails_again(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        self._retry_with_key(app_window, qapp, qtbot, tmp_path,
                             sample_manga, monkeypatch, "Key_Space",
                             fails=True)

    def test_space_on_a_retry_that_succeeds(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        self._retry_with_key(app_window, qapp, qtbot, tmp_path,
                             sample_manga, monkeypatch, "Key_Space",
                             fails=False)

    @pytest.mark.parametrize("fails", [True, False],
                             ids=["fails-again", "succeeds"])
    def test_r_with_a_retry_focused(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, fails):
        self._retry_with_key(app_window, qapp, qtbot, tmp_path,
                             sample_manga, monkeypatch, "Key_R",
                             fails=fails)

    def test_r_leaves_a_focused_panel_button(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Only the retried page's own Retry is parked: R with focus on
        # the end panel's Next hides nothing focused.
        from .test_reader_lazy_loading import _request_spy, _settle
        reader, _title, _asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        _to_bottom(reader)
        _settle(qtbot, reader)  # the pages the jump asked for are back
        _fail(reader, 9)
        nxt = reader._next_footer_btn
        _focus_quietly(qtbot, nxt)
        calls = _request_spy(reader, monkeypatch)
        _press(nxt, "Key_R")
        assert _focused() is nxt
        assert [c[0] for c in calls] == [9]
        _settle(qtbot, reader)
        assert _focused() is nxt
        assert reader._page_slots[9].state() == "sharp"

    def test_zoom_with_a_paged_retry_focused(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The relayout deletes the page widget holding the focused Retry:
        # focus is on the page, so the next key still reads.
        from .test_reader_lazy_loading import _settled_zoom
        reader, _title, _asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            broken={"page000.jpg"}, mode="single", pages=3)
        retry = reader._page_slots[0].retry_button()
        assert not retry.isHidden()
        _focus(qtbot, retry)
        _press(retry, "Key_Plus")
        assert reader._zoom_level > 1.0
        assert app_window.focusWidget() is reader
        assert _focused() is reader
        _settled_zoom(qtbot, reader)
        assert _focused() is reader
        new_retry = reader._page_slots[0].retry_button()
        assert new_retry is not retry and not new_retry.hasFocus()
        _press(_focused(), "Key_Right")
        assert reader._current_page == 1

    def test_strip_relayout_returns_focus_to_the_panel(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from .test_reader_lazy_loading import (_same_place, _settle,
                                               _top_anchor)
        reader, title, asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            pages=8)
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._viewport_height())
        _settle(qtbot, reader)
        nxt = reader._next_footer_btn
        _focus_quietly(qtbot, nxt)
        assert not _in_view(reader, nxt)
        revealed = _reveal_spy(reader, monkeypatch)

        # (a) From the menu: the pages are resized in place.
        before = _top_anchor(reader)
        reader._set_option("strip_width", "narrow")
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        assert _focused() is nxt
        _same_place(reader, before, _top_anchor(reader))

        # (b) A full rebuild: the panel is taken out, hidden and shown
        # again with the new pages; focus goes back to Next.
        before = _top_anchor(reader)
        with monkeypatch.context() as patch:
            patch.setattr(reader, "_resize_continuous_pages",
                          lambda: False)
            reader._rebuild_images()
        assert _focused() is nxt
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        assert _focused() is nxt
        _same_place(reader, before, _top_anchor(reader))
        assert revealed == []
        _unread_kept(app_window, reader, title, asked)

    def test_leaving_a_paged_panel_parks_on_the_page(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The panel is hidden by the turn back: focus goes to the page,
        # not on to the seek slider.
        reader, _title, _asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=3)
        for _ in range(3):
            _key(reader, "Key_Right")
        assert reader._boundary == "end"
        back = reader._back_panel_btn
        _focus_quietly(qtbot, back)
        _key(reader, "Key_Left")
        assert reader._boundary is None
        assert reader._current_page == 2
        assert _focused() is reader
        assert app_window.focusWidget() is reader

    def test_chapter_change_with_a_retry_focused(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from .test_reader_lazy_loading import _settle
        reader, title, asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            broken={"page002.jpg", "page008.jpg"}, failed=(2, 8),
            chapters=("1", "2", "3"))
        retry = reader._page_slots[2].retry_button()
        _focus(qtbot, retry)
        start = reader._scroll.verticalScrollBar().value()
        revealed = _reveal_spy(reader, monkeypatch)
        outgoing = _outgoing_values(reader, monkeypatch)
        # N from the focused Retry: the old body never scrolls before it
        # is replaced.
        _press(retry, "Key_N")
        assert str(reader._chapter) == "2"
        assert outgoing == [start]
        assert revealed == []
        assert _focused() is reader
        _unread_kept(app_window, reader, title, asked)

        # Return on the end panel's Next, focused.
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        nxt = reader._next_footer_btn
        _focus_quietly(qtbot, nxt)
        start = reader._scroll.verticalScrollBar().value()
        outgoing.clear()
        _press(nxt, "Key_Return")
        assert str(reader._chapter) == "3"
        assert outgoing == [start]
        assert revealed == []
        assert _focused() is reader

    def test_parking_moves_no_guard(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Parking itself changes none of the reading guards; a parked
        # relayout leaves them as a relayout does.
        from .test_reader_lazy_loading import _settle
        reader, title, asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            broken={"page002.jpg"}, failed=(2,))
        retry = reader._page_slots[2].retry_button()
        _focus(qtbot, retry)
        bar = reader._scroll.verticalScrollBar()

        def guards():
            return (bar.value(), reader._view_moves, reader._furthest,
                    reader._applying_anchor,
                    reader._autosave_timer.isActive(),
                    reader._pending_anchor, reader._pending_is_restore,
                    reader._armed_at)

        before = guards()
        assert reader._park_focus_from_page_area() is retry
        assert _focused() is reader
        assert guards() == before
        assert reader._park_focus_from_page_area() is None
        assert guards() == before

        _focus_quietly(qtbot, retry)
        revealed = _reveal_spy(reader, monkeypatch)
        with monkeypatch.context() as patch:
            patch.setattr(reader, "_resize_continuous_pages",
                          lambda: False)
            reader._rebuild_images()
        assert _focused() is reader
        assert reader._applying_anchor is False
        assert not reader._autosave_timer.isActive()
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        assert _focused() is reader
        assert reader._applying_anchor is False
        assert not reader._autosave_timer.isActive()
        assert revealed == []
        _unread_kept(app_window, reader, title, asked)

    def test_inactive_window_is_parked_too(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # With another window active the application has no focus
        # widget, but the reader window still has one: it is parked too,
        # and activating the window again moves nothing.
        from PySide6.QtWidgets import QApplication, QWidget
        from .test_reader_lazy_loading import _request_spy, _settle
        reader, title, asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            broken={"page002.jpg"}, failed=(2,))
        retry = reader._page_slots[2].retry_button()
        _focus(qtbot, retry)
        bar = reader._scroll.verticalScrollBar()
        start = bar.value()
        other = QWidget()
        qtbot.addWidget(other)
        other.resize(200, 100)
        other.show()
        other.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is other,
                        timeout=5000)
        assert app_window.focusWidget() is retry
        assert QApplication.focusWidget() is not retry
        revealed = _reveal_spy(reader, monkeypatch)
        calls = _request_spy(reader, monkeypatch)
        _press(retry, "Key_Space")
        assert [c[0] for c in calls] == [2]
        assert app_window.focusWidget() is reader
        _settle(qtbot, reader)
        assert not retry.isHidden()  # failed again
        other.hide()
        _activate(app_window, qtbot)
        assert _focused() is reader
        assert bar.value() == start
        assert revealed == []
        _unread_kept(app_window, reader, title, asked)


class TestRetryKeys:
    @pytest.mark.parametrize("mode", ["single", "continuous"])
    def test_arrows_read(self, app_window, qapp, qtbot, tmp_path,
                         sample_manga, monkeypatch, mode):
        # A focused button would move focus with the arrows; on a Retry
        # they read, as on every other reader control.
        if mode == "single":
            reader, _title, _asked, _broken = _open_parking(
                app_window, qapp, qtbot, tmp_path, sample_manga,
                monkeypatch, broken={"page000.jpg"}, mode="single",
                pages=3)
            retry = reader._page_slots[0].retry_button()
            _focus(qtbot, retry)
            _press(retry, "Key_Right")
            assert reader._current_page == 1
            # The turn deleted the page with the Retry: parked.
            assert _focused() is reader
        else:
            reader, _title, _asked, _broken = _open_parking(
                app_window, qapp, qtbot, tmp_path, sample_manga,
                monkeypatch, broken={"page002.jpg"}, failed=(2,))
            retry = reader._page_slots[2].retry_button()
            _focus(qtbot, retry)
            bar = reader._scroll.verticalScrollBar()
            value = bar.value()
            _press(retry, "Key_Down")
            assert bar.value() > value
            assert _focused() is retry
            _press(retry, "Key_Up")
            assert bar.value() == value
            assert _focused() is retry

    def test_return_activates_once(self, app_window, qapp, qtbot, tmp_path,
                                   sample_manga, monkeypatch):
        from .test_reader_lazy_loading import _request_spy, _settle
        reader, _title, _asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            broken={"page000.jpg"}, mode="single", pages=3)
        widget = reader._page_slots[0]
        retry = widget.retry_button()
        calls = _request_spy(reader, monkeypatch)
        _focus(qtbot, retry)
        _press(retry, "Key_Return")
        assert [c[0] for c in calls] == [0]
        assert _focused() is reader
        _settle(qtbot, reader)
        assert widget.state() == "failed" and not retry.isHidden()
        _focus(qtbot, retry)
        _press(retry, "Key_Enter")
        assert [c[0] for c in calls] == [0, 0]
        _settle(qtbot, reader)

    def test_auto_repeat_return_does_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QApplication
        from .test_reader_lazy_loading import _request_spy
        reader, _title, _asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            broken={"page000.jpg"}, mode="single", pages=3)
        retry = reader._page_slots[0].retry_button()
        calls = _request_spy(reader, monkeypatch)
        _focus(qtbot, retry)
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QApplication.sendEvent(retry, QKeyEvent(
                QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier,
                "", True))
        assert calls == []
        assert _focused() is retry and not retry.isHidden()

    def test_no_button_is_made_for_a_healthy_page(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Parking, the restore, R, the notice and a chapter change never
        # make a Retry button for a page that has not failed.
        from .test_reader_lazy_loading import _settle

        def made(reader):
            return [i for i, w in reader._page_slots.items()
                    if w.has_retry_button()]

        reader, _title, _asked, _broken = _open_parking(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            chapters=("1", "2", "3"))
        assert made(reader) == []
        _focus_quietly(qtbot, reader._next_footer_btn)
        with monkeypatch.context() as patch:
            patch.setattr(reader, "_resize_continuous_pages",
                          lambda: False)
            reader._rebuild_images()
        assert _focused() is reader._next_footer_btn
        _key(reader, "Key_R")
        reader._retry_page(0)
        assert reader._park_focus_from_page_area() is (
            reader._next_footer_btn)
        reader._show_hud("Notice")
        assert made(reader) == []
        _key(reader, "Key_N")
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        assert str(reader._chapter) == "2"
        assert made(reader) == []


class TestHudPlacement:
    def test_arming_notice_sits_above_the_end_panel(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import QPoint, QRect
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        _clocked(reader, monkeypatch)
        _to_bottom(reader)
        _key(reader, "Key_Space")
        hud = reader._hud
        assert reader._armed_at is not None and hud.isVisible()
        slot = reader._body_slot
        panel = reader._end_panel
        shown = QRect(panel.mapTo(slot, QPoint(0, 0)),
                      panel.size()).intersected(slot.rect())
        notice = hud.geometry()
        assert not shown.isEmpty()
        message = (f"notice {notice.getRect()}, panel on screen "
                   f"{shown.getRect()}, slot height {slot.height()}")
        assert not notice.intersects(shown), message
        assert notice.bottom() < shown.top(), message
        assert notice.top() >= 12, message

    def test_plain_inset_elsewhere(self, app_window, qapp, qtbot, tmp_path,
                                   sample_manga):
        # Continuous with the end panel off screen, and a paged panel
        # (paged notices keep the plain inset): 24 px from the bottom.
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        hud, slot = reader._hud, reader._body_slot
        reader._show_hud("Notice")
        assert slot.height() - (hud.y() + hud.height()) == 24
        reader._set_view_mode("single")
        _laid_out(qtbot, reader)
        for _ in range(8):
            _key(reader, "Key_Right")
        assert reader._boundary == "end"
        assert reader._end_panel.isVisible()
        reader._show_hud("Left to right")
        assert slot.height() - (hud.y() + hud.height()) == 24

    def test_never_above_the_top_margin(self, app_window, qapp, qtbot,
                                        tmp_path, sample_manga,
                                        monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        monkeypatch.setattr(reader, "_hud_inset", lambda: 100_000)
        reader._show_hud("Notice")
        assert reader._hud.y() == 12


class TestArmingNotice:
    @pytest.mark.parametrize("between", ["wheel", "mouse", "scroll", "up"])
    def test_disarm_hides_the_notice(self, app_window, qapp, qtbot,
                                     tmp_path, sample_manga, monkeypatch,
                                     between):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        clock = _clocked(reader, monkeypatch)
        bar = _to_bottom(reader)
        _key(reader, "Key_Space")
        hud = reader._hud
        assert reader._armed_at is not None and hud.isVisible()
        assert hud.text() == "Press again for Chapter 2"
        clock.advance(0.5)
        if between == "wheel":
            _wheel(reader, -120)
        elif between == "mouse":
            _mouse(reader, "MouseButtonPress", 100, 100)
            _mouse(reader, "MouseButtonRelease", 100, 100)
        elif between == "scroll":
            bar.setValue(bar.maximum() - 50)
        else:
            _key(reader, "Key_Up")
        assert reader._armed_at is None
        assert not hud.isVisible()
        if between in ("scroll", "up"):
            _to_bottom(reader)
        _key(reader, "Key_Space")
        assert reader._armed_at is not None and hud.isVisible()
        assert hud.text() == "Press again for Chapter 2"
        assert str(reader._chapter) == "1"

    def test_another_notice_is_not_hidden_by_disarm(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        _clocked(reader, monkeypatch)
        _to_bottom(reader)
        _key(reader, "Key_Space")
        assert reader._armed_at is not None
        reader._show_hud("Saved as default")
        reader._disarm()
        assert reader._armed_at is None
        assert reader._hud.isVisible()
        assert reader._hud.text() == "Saved as default"


# ── Right to left: a new chapter opens at the right edge ─────────────────

SQUARE = (1000, 1000)


def _entered(qapp, qtbot, reader, chapter):
    """The chapter is open, laid out, and its page area shows the
    vertical scroll bar (Qt shows it from a queued call)."""
    _laid_out(qtbot, reader)
    qtbot.waitUntil(lambda: (str(reader._chapter) == chapter
                             and reader._scroll is not None
                             and reader._scroll.verticalScrollBar()
                             .isVisible()),
                    timeout=5000)
    qapp.processEvents()
    return (reader._scroll.horizontalScrollBar(),
            reader._scroll.verticalScrollBar())


class TestRightEdgeOnEntry:
    def test_entry_reaches_the_right_edge(self, app_window, qapp, qtbot,
                                          tmp_path, sample_manga,
                                          monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single",
                                      direction="rtl", sizes=[SQUARE] * 2,
                                      chapters=("1", "2", "3"))
        _activate(app_window, qtbot)
        reader._apply_zoom(2.0)
        _laid_out(qtbot, reader)
        # The handler off (only it: the fixture's own patches stay): the
        # entry shows the gap this fix is for.
        with monkeypatch.context() as patch:
            patch.setattr(type(reader), "_on_horizontal_range",
                          lambda *args: None)
            reader._go_next_chapter()
            hbar, vbar = _entered(qapp, qtbot, reader, "2")
            assert reader._zoom_level == pytest.approx(2.0)
            off = (hbar.value(), hbar.maximum(), vbar.width())
            assert hbar.maximum() > 0 and hbar.value() < hbar.maximum(), (
                f"handler off: value {off[0]} of maximum {off[1]}, "
                f"vertical bar {off[2]} px wide: no gap shown")
        # The handler on: the next entry is at the right edge.
        reader._go_next_chapter()
        hbar, vbar = _entered(qapp, qtbot, reader, "3")
        assert hbar.maximum() > 0
        assert hbar.value() == hbar.maximum(), (
            f"handler on: value {hbar.value()} of maximum "
            f"{hbar.maximum()} (handler off was {off[0]} of {off[1]}, "
            f"vertical bar {vbar.width()} px)")

    def test_other_cases_are_left_alone(self, app_window, qapp, qtbot,
                                        tmp_path, sample_manga):
        from PySide6.QtWidgets import QScrollArea
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single",
                                      direction="rtl", sizes=[SQUARE] * 2)
        reader._apply_zoom(2.0)
        _laid_out(qtbot, reader)
        scroll = reader._scroll
        hbar = scroll.horizontalScrollBar()

        def after(value, previous, maximum, area=None):
            hbar.setValue(value)
            reader._on_horizontal_range(
                area if area is not None else scroll, previous, maximum)
            return hbar.value()

        top = hbar.maximum()
        assert top > 2
        # What it is for: at the old right edge, the range grew.
        assert after(top - 1, top - 1, top) == top
        # In the middle of the page: stays.
        assert after(top // 2, top - 1, top) == top // 2
        # No room before (a page that fitted, then zoomed): stays.
        assert after(0, 0, top) == 0
        # Another page area (a body being replaced): stays.
        assert after(top - 1, top - 1, top, QScrollArea()) == top - 1
        # Left to right: stays.
        reader._set_option("direction", "ltr")
        _laid_out(qtbot, reader)
        top = hbar.maximum()
        assert top > 2
        assert after(top - 1, top - 1, top) == top - 1
        # Continuous: stays.
        reader._set_option("direction", "rtl")
        reader._set_view_mode("continuous")
        _laid_out(qtbot, reader)
        scroll = reader._scroll
        hbar = scroll.horizontalScrollBar()
        hbar.setRange(0, 100)
        assert after(99, 99, 100) == 99
