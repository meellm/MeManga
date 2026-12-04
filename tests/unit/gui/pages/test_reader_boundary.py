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
    PORTRAIT, _activate, _entry, _focus, _focused, _key, _laid_out, _open,
    _press, _stage,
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
