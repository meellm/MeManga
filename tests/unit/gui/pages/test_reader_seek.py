"""
Seeking in the reader: the bottom bar's slider (preview while held, one
jump on release, mirrored for right-to-left), go to page, the display
bounds, the 2 s position autosave and the direction of travel the page
prefetch follows. A jump is never reading: it marks nothing.
"""

import pytest

from ..components.test_components import (
    _point_between, _slider_geometry, _step_pos,
)
from .test_reader_boundary import (
    _artifact, _open_reader, _tracker_spy, _wheel,
)
from .test_reader_view_options import (
    PORTRAIT, _activate, _focus, _focused, _key, _open, _press, _stage, _x,
)

WIDE = (1200, 600)


def _drag_slider(reader, units):
    """Hold the handle, move it through *units*, let go: the same signals
    a mouse drag gives (pressed, moved per position, released)."""
    slider = reader._progress_track
    slider.setSliderDown(True)
    seen = []
    for unit in units:
        slider.setSliderPosition(unit)
        seen.append(reader._page_indicator.text())
    slider.setSliderDown(False)
    return seen


def _requests(reader, monkeypatch):
    asked = []
    real = reader._page_loader.request

    def spy(index, *args, **kwargs):
        asked.append(index)
        return real(index, *args, **kwargs)

    monkeypatch.setattr(reader._page_loader, "request", spy)
    return asked


def _no_removal(reader):
    return reader._pending_removal is None and not reader._removal_queue


def _type_page(qapp, reader, text, key="Key_Return"):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    entry = reader._page_entry
    assert entry.isVisible() and entry.hasFocus()
    entry.selectAll()
    if text:
        QTest.keyClicks(entry, text)
    else:
        QTest.keyClick(entry, Qt.Key.Key_Delete)
    QTest.keyClick(entry, getattr(Qt.Key, key))
    qapp.processEvents()


# ── Slider: range, preview, one jump, inversion ──────────────────────────


class TestSeekSlider:
    def test_range_follows_the_views(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        sizes = [PORTRAIT] * 5 + [WIDE] + [PORTRAIT] * 18  # 24 pages
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="double",
                                      sizes=sizes, chapters=("1",))
        slider = reader._progress_track
        assert slider.maximum() == len(reader._views) - 1
        assert slider.isEnabled()
        reader._set_option("cover_alone", False)
        assert slider.maximum() == len(reader._views) - 1
        for mode in ("single", "continuous"):
            reader._set_view_mode(mode)
            assert slider.maximum() == 23
        assert slider.accessibleName() == "Reading progress"

    def test_drag_previews_only_then_jumps_once_on_release(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=24,
                                      chapters=("1",))
        reader._go_to_page(2)
        bar = reader._scroll.verticalScrollBar()
        scroll = bar.value()
        asked = _requests(reader, monkeypatch)
        slider = reader._progress_track
        slider.setSliderDown(True)
        assert reader._page_indicator.text() == "3 / 24"
        for unit in range(3, 23):
            slider.setSliderPosition(unit)
            assert reader._page_indicator.text() == f"{unit + 1} / 24"
            assert reader._current_page == 2
            assert bar.value() == scroll
        assert asked == []
        slider.setSliderDown(False)
        assert reader._current_page == 22
        assert reader._page_indicator.text() == "23 / 24"
        assert slider.value() == 22
        # Only the destination's window is asked for (forward: 22, 23,
        # then one behind); nothing passed over on the way.
        assert asked and set(asked) <= {21, 22, 23}

    def test_groove_click_jumps_there(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=24,
                                      chapters=("1",))
        slider = reader._progress_track
        assert not slider.invertedAppearance()  # left to right
        QTest.mouseClick(slider, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier,
                         QPoint(slider.width() - 4, slider.height() // 2))
        assert reader._current_page >= 20
        assert slider.value() == reader._current_page

    def test_right_to_left_mirrors_the_slider(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="double",
                                      direction="rtl", pages=24,
                                      chapters=("1",))
        slider = reader._progress_track
        assert slider.invertedAppearance()
        QTest.mouseClick(slider, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier,
                         QPoint(4, slider.height() // 2))
        assert reader._current_view() == reader._views[-1]
        reader._set_option("direction", "ltr")
        assert not slider.invertedAppearance()
        reader._set_option("direction", "rtl")
        assert slider.invertedAppearance()
        reader._set_view_mode("continuous")
        assert not slider.invertedAppearance()

    def test_the_accent_stays_on_the_read_side(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        # The theme draws the accent left of the handle; a slider mirrored
        # for right-to-left reading carries mirrored=true, which swaps it
        # to the read side. Set and cleared with the inversion.
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="double",
                                      direction="rtl", pages=12,
                                      chapters=("1",))
        slider = reader._progress_track
        assert slider.invertedAppearance()
        assert slider.property("mirrored") is True
        reader._set_option("direction", "ltr")
        assert not slider.invertedAppearance()
        assert slider.property("mirrored") is False
        reader._set_option("direction", "rtl")
        assert slider.property("mirrored") is True
        reader._set_view_mode("continuous")
        assert slider.property("mirrored") is False
        # The styled handle keeps its size with the focus rim.
        width = _slider_geometry(slider)[4].width()
        _activate(app_window, qtbot)
        _focus(qtbot, slider)
        assert _slider_geometry(slider)[4].width() == width

    def test_a_release_from_an_earlier_chapter_does_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=6)
        slider = reader._progress_track
        slider.setSliderDown(True)
        slider.setSliderPosition(4)
        reader._go_next_chapter()  # the chapter changes under the press
        assert str(reader._chapter) == "2"
        slider.setSliderDown(False)
        assert reader._current_page == 0
        assert reader._page_indicator.text() == "1 / 6"
        assert slider.value() == 0

    def test_keys_on_the_slider_read_and_the_wheel_is_ignored(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QApplication
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=6,
                                      chapters=("1",))
        _activate(app_window, qtbot)
        slider = reader._progress_track
        assert slider.focusPolicy() == Qt.FocusPolicy.TabFocus
        _focus(qtbot, slider)
        _press(slider, "Key_Right")  # left to right: forward
        assert reader._current_page == 1 and slider.value() == 1
        _press(slider, "Key_End")
        assert reader._current_page == 5 and slider.value() == 5
        _press(slider, "Key_Return")  # nothing
        assert reader._current_page == 5
        assert _focused() is slider
        QApplication.sendEvent(slider, QWheelEvent(
            QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False))
        assert reader._current_page == 5 and slider.value() == 5


# ── Real clicks on the groove, between two steps ─────────────────────────


def _count_jumps(reader, monkeypatch):
    """Record every jump the reader makes, by unit."""
    jumps = []
    for name in ("_jump_to_view", "_jump_to_page"):
        real = getattr(reader, name)

        def record(unit, real=real):
            jumps.append(unit)
            return real(unit)

        monkeypatch.setattr(reader, name, record)
    return jumps


def _at_unit(reader, unit):
    """The reader shows *unit*: that view (paged), or that page's top at
    the top of the window (continuous; or the bar at its end)."""
    from memanga.gui.pages import reader_layout as rl
    if reader._view_mode in reader.PAGED_MODES:
        return rl.view_index(reader._views, reader._current_page) == unit
    bar = reader._scroll.verticalScrollBar()
    return (abs(bar.value() - reader._page_offsets[unit]) <= 1
            or bar.value() == bar.maximum())


def _click(slider, point):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    QTest.mouseClick(slider, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, point)


class TestGrooveClicks:
    @pytest.mark.parametrize("mode, direction, pages", [
        ("single", "ltr", 4),        # a short range: steps far apart
        ("single", "rtl", 24),       # mirrored
        ("double", "rtl", 24),       # 13 views, mirrored
        ("double", "ltr", 7),
        ("continuous", "ltr", 24),
        ("continuous", "rtl", 6),    # continuous is never mirrored
    ])
    def test_every_click_between_steps_jumps_once(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, mode, direction, pages):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode=mode,
                                     direction=direction, pages=pages,
                                     chapters=("1",))
        asked = _tracker_spy(app_window, monkeypatch)
        slider = reader._progress_track
        top = slider.maximum()
        assert top >= 3
        assert slider.invertedAppearance() == (
            mode != "continuous" and direction == "rtl")
        jumps = _count_jumps(reader, monkeypatch)
        handle = _slider_geometry(slider)[4]
        for count, unit in enumerate(
                [top // 2, 1, top - 1, top // 3, 2], start=1):
            point = _point_between(slider, unit, unit + 1)
            spacing = abs(_step_pos(slider, unit + 1)
                          - _step_pos(slider, unit))
            if spacing > handle.width() * 1.5:
                # Off the handle even after it snapped there: the case
                # that only moved the handle before.
                assert abs(point.x() - _step_pos(slider, unit)) > \
                    handle.width() / 2
            _click(slider, point)
            assert len(jumps) == count and jumps[-1] == unit
            assert _at_unit(reader, unit)
            assert not slider.isSliderDown()
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == []

    def test_same_spot_twice_jumps_twice_and_a_turn_never_jumps(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="double",
                                      direction="rtl", pages=24,
                                      chapters=("1",))
        slider = reader._progress_track
        jumps = _count_jumps(reader, monkeypatch)
        point = _point_between(slider, 5, 6)
        _click(slider, point)
        _click(slider, point)
        assert jumps == [5, 5]
        assert _at_unit(reader, 5)
        # The reader moving the handle itself (a turn) is no jump.
        _key(reader, "Key_Left")
        assert slider.value() == 6
        assert jumps == [5, 5]

    def test_held_click_previews_then_a_drag_ends_in_one_jump(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=24,
                                      chapters=("1",))
        slider = reader._progress_track
        jumps = _count_jumps(reader, monkeypatch)
        QTest.mousePress(slider, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier,
                         _point_between(slider, 4, 5))
        assert slider.isSliderDown()
        assert reader._page_indicator.text() == "5 / 24"  # preview only
        assert reader._current_page == 0 and jumps == []
        qtbot.wait(700)  # held past the auto-repeat delay: still nothing
        assert reader._current_page == 0 and jumps == []
        QTest.mouseMove(slider, _point_between(slider, 15, 16))
        assert reader._page_indicator.text() == "16 / 24"
        assert reader._current_page == 0 and jumps == []
        QTest.mouseRelease(slider, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier,
                           _point_between(slider, 15, 16))
        assert jumps == [15]
        assert reader._current_page == 15
        assert reader._page_indicator.text() == "16 / 24"

    def test_a_click_leaves_focus_where_it_was(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=12,
                                      chapters=("1",))
        _activate(app_window, qtbot)
        _focus(qtbot, reader)
        slider = reader._progress_track
        _click(slider, _point_between(slider, 7, 8))
        assert reader._current_page == 7
        assert _focused() is reader  # a Tab-only control


# ── Jumps never read ─────────────────────────────────────────────────────


class TestJumpsNeverRead:
    @pytest.mark.parametrize("how", ["slider", "go_to_page"])
    def test_paged_jump_to_the_last_view_leaves_it_unread(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, how):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=6)
        asked = _tracker_spy(app_window, monkeypatch)
        if how == "slider":
            _drag_slider(reader, [5])
        else:
            _activate(app_window, qtbot)
            _key(reader, "Key_G")
            _type_page(qapp, reader, "999")
        assert reader._current_page == 5
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        _key(reader, "Key_Right")  # one reading action marks it, once
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        assert str(reader._chapter) == "1"

    def test_continuous_jump_to_the_end_leaves_it_unread(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode="continuous",
                                     pages=8, chapters=("1",))
        asked = _tracker_spy(app_window, monkeypatch)
        _drag_slider(reader, [7])
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        assert last_bottom <= bar.value() + reader._viewport_height() + 16
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        _key(reader, "Key_Down")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_a_jump_leaves_the_end_panel(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=3)
        for _ in range(3):
            _key(reader, "Key_Right")
        assert reader._boundary == "end"
        assert reader._progress_track.value() == 2  # the adjacent view
        _drag_slider(reader, [0])
        assert reader._boundary is None
        assert reader._current_page == 0
        assert reader._page_labels

    def test_continuous_jump_puts_the_page_top_at_the_top(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        sizes = [(400, 600), (400, 2400), (400, 1200), (400, 3000),
                 (400, 900), (400, 1800), (400, 600), (400, 2000)]
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode="continuous",
                                     sizes=sizes, chapters=("1",))
        asked = _tracker_spy(app_window, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        _drag_slider(reader, [6])
        top = reader._page_offsets[6]
        assert abs(bar.value() - top) <= 1 or bar.value() == bar.maximum()
        assert reader._furthest == bar.value()  # restarted
        _key(reader, "Key_Up")
        _wheel(reader, 120)
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == []


# ── Go to page ───────────────────────────────────────────────────────────


class TestGoToPage:
    def test_g_opens_the_field_and_enter_jumps(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=8,
                                      chapters=("1",))
        _activate(app_window, qtbot)
        _focus(qtbot, reader)
        reader._go_to_page(2)
        width = reader._page_field.width()
        _key(reader, "Key_G")
        entry = reader._page_entry
        assert entry.isVisible() and not reader._page_indicator.isVisible()
        assert entry.text() == "3" and entry.selectedText() == "3"
        assert entry.width() == width
        _type_page(qapp, reader, "999")
        assert reader._current_page == 7
        assert not entry.isVisible() and reader._page_indicator.isVisible()
        assert _focused() is reader
        _key(reader, "Key_G")
        _type_page(qapp, reader, "0")
        assert reader._current_page == 0

    def test_empty_input_and_esc_change_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=8)
        _activate(app_window, qtbot)
        _focus(qtbot, reader)
        reader._go_to_page(3)
        _key(reader, "Key_G")
        _type_page(qapp, reader, "")
        assert reader._current_page == 3
        _key(reader, "Key_G")
        _type_page(qapp, reader, "6", key="Key_Escape")
        assert reader._current_page == 3
        assert app_window._current_page == "reader"
        assert not reader._page_entry.isVisible()
        assert _focused() is reader

    def test_the_open_field_owns_every_key(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=8)
        _activate(app_window, qtbot)
        _focus(qtbot, reader)
        reader._go_to_page(3)
        _key(reader, "Key_G")
        entry = reader._page_entry
        for key in (Qt.Key.Key_Space, Qt.Key.Key_N, Qt.Key.Key_Left,
                    Qt.Key.Key_PageDown, Qt.Key.Key_P):
            QTest.keyClick(entry, key)
        QTest.keyClick(entry, Qt.Key.Key_K,
                       Qt.KeyboardModifier.ControlModifier)
        assert reader._current_page == 3
        assert str(reader._chapter) == "1"
        assert app_window._current_page == "reader"
        assert entry.isVisible() and entry.hasFocus()
        QTest.keyClick(entry, Qt.Key.Key_Escape)
        assert not entry.isVisible()

    def test_keyboard_activation_returns_focus_to_the_field(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=8)
        _activate(app_window, qtbot)
        button = reader._page_indicator
        assert button.accessibleName() == "Go to page"
        _focus(qtbot, button)
        _press(button, "Key_Return")
        assert reader._page_entry.hasFocus()
        _type_page(qapp, reader, "5", key="Key_Escape")
        assert _focused() is button
        _press(button, "Key_Space")
        _type_page(qapp, reader, "5")
        assert reader._current_page == 4
        assert _focused() is button

    def test_two_page_opens_the_view_holding_the_page(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="double",
                                      pages=20, chapters=("1",))
        _activate(app_window, qtbot)
        _key(reader, "Key_G")
        _type_page(qapp, reader, "12")
        first, last = reader._current_view()
        assert first <= 11 <= last

    def test_a_chapter_change_closes_the_field(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=4)
        _activate(app_window, qtbot)
        _key(reader, "Key_G")
        assert reader._page_entry.isVisible()
        reader._go_next_chapter()
        assert not reader._page_entry.isVisible()
        assert reader._page_indicator.isVisible()
        assert not reader._page_entry_open


# ── Display bounds and a still bar ───────────────────────────────────────


def _bottom(reader):
    track = reader._progress_track
    return (track.minimum(), track.maximum(), track.value(),
            track.isEnabled(), reader._page_indicator.text(),
            reader._progress_pct.text())


class TestDisplayBounds:
    def test_paged_views_and_panels(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="double", pages=7)
        # Views of 7 pages: (0), (1, 2), (3, 4), (5, 6).
        assert _bottom(reader) == (0, 3, 0, True, "1 / 7", "14%")
        _key(reader, "Key_Right")
        assert _bottom(reader) == (0, 3, 1, True, "2–3 / 7", "42%")
        _key(reader, "Key_End")
        assert _bottom(reader) == (0, 3, 3, True, "6–7 / 7", "100%")
        _key(reader, "Key_Right")
        assert reader._boundary == "end"
        assert _bottom(reader) == (0, 3, 3, True, "6–7 / 7", "100%")
        assert reader._page_indicator.accessibleDescription() == \
            "Pages 6–7 of 7"

    def test_continuous_read_rule_puts_the_slider_at_its_end(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8, chapters=("1",))
        assert _bottom(reader)[:4] == (0, 7, 0, True)
        assert reader._progress_pct.text() == "12%"
        _key(reader, "Key_End")
        track = reader._progress_track
        assert track.value() == track.maximum()
        assert reader._progress_pct.text() == "100%"

    def test_one_unit_and_an_unopenable_chapter(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=1,
                                     chapters=("1", "2", "3"))
        assert _bottom(reader) == (0, 0, 0, False, "1 / 1", "100%")
        _artifact(app_window, title, "2").unlink()  # still listed
        reader._go_next_chapter()
        assert str(reader._chapter) == "2"
        assert reader._images == []
        assert _bottom(reader) == (0, 0, 0, False, "— / —", "0%")
        assert not reader._page_indicator.isEnabled()
        reader._go_next_chapter()
        assert str(reader._chapter) == "3"
        assert reader._page_indicator.isEnabled()

    def test_nothing_in_either_bar_moves(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.config.set("reader.direction", "ltr")
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 7,
               chapters=("1",))
        _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 40,
               chapters=("2",))
        reader = _open(app_window, qapp, qtbot, sample_manga)
        _activate(app_window, qtbot)
        controls = [reader._prev_btn, reader._next_btn, reader._view_btn,
                    reader._zoom_out_btn, reader._zoom_in_btn,
                    reader._progress_track, reader._page_field,
                    reader._progress_pct]
        widths = [c.width() for c in controls]

        def where():
            qapp.processEvents()
            return [_x(reader, c) for c in controls]

        start = where()
        _key(reader, "Key_Right")
        assert where() == start
        _drag_slider(reader, [5])
        assert where() == start
        _key(reader, "Key_G")
        assert where() == start
        _type_page(qapp, reader, "2", key="Key_Escape")
        assert where() == start
        reader._go_next_chapter()
        assert len(reader._images) == 40
        assert where() == start
        assert [c.width() for c in controls] == widths


# ── Autosave ─────────────────────────────────────────────────────────────


class TestAutosave:
    def _fast(self, reader):
        assert reader._autosave_timer.interval() == 2000
        assert reader._autosave_timer.isSingleShot()
        reader._autosave_timer.setInterval(80)

    def test_a_turn_is_saved_within_the_interval_without_a_flush(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=8, chapters=("1",))
        self._fast(reader)
        state = app_window.app_state
        # Only the app's own flush timer may write the file; stopped here
        # so any save seen below would be the autosave's.
        app_window._flush_timer.stop()
        saves = []
        monkeypatch.setattr(state, "save", lambda *a: saves.append(a))
        starts = []
        real_start = reader._autosave_timer.start
        monkeypatch.setattr(reader._autosave_timer, "start",
                            lambda *a: (starts.append(1), real_start(*a)))
        for _ in range(3):
            _key(reader, "Key_Right")  # three turns, one pending save
        assert starts == [1]  # a throttle: not restarted while it runs
        qtbot.waitUntil(lambda: state.get_reader_position(title, "1")
                        is not None, timeout=3000)
        assert state.get_reader_position(title, "1")["page_index"] == 3
        assert state._dirty and saves == []

    def test_resting_on_the_first_view_writes_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=8, chapters=("1",))
        self._fast(reader)
        qtbot.wait(300)
        assert not reader._autosave_timer.isActive()
        assert app_window.app_state.get_reader_position(title, "1") is None

    def test_scrolling_inside_one_tall_page_saves(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode="continuous",
                                     sizes=[(400, 8000)] * 2,
                                     chapters=("1",))
        self._fast(reader)
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(int(reader._viewport_height() * 1.5))
        assert reader._autosave_timer.isActive()
        state = app_window.app_state
        qtbot.waitUntil(lambda: state.get_reader_position(title, "1")
                        is not None, timeout=3000)
        record = state.get_reader_position(title, "1")
        assert record["mode"] == "continuous"
        assert record["page_index"] == 0 and record["page_offset"] > 0

    def test_teardown_never_writes_for_an_old_or_finished_chapter(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, pages=4)
        state = app_window.app_state
        timer = reader._autosave_timer

        # Marking read: the timer stops, the slot writes nothing.
        _key(reader, "Key_Right")
        assert timer.isActive()
        _key(reader, "Key_End")  # the last view marks
        assert state.is_chapter_read(title, "1")
        assert not timer.isActive()
        reader._autosave()
        assert state.get_reader_position(title, "1") is None

        # A chapter change: stopped; the slot leaves chapter 1 alone.
        reader._go_next_chapter()
        _key(reader, "Key_Right")
        assert timer.isActive()
        reader._go_prev_chapter()
        assert not timer.isActive()
        before = state.get_reader_position(title, "2")
        reader._autosave()
        assert state.get_reader_position(title, "2") == before

        # Leaving: stopped; the slot writes nothing.
        _key(reader, "Key_Right")
        assert timer.isActive()
        app_window.show_page("detail", manga=sample_manga)
        assert not timer.isActive()
        saved = state.get_reader_position(title, "1")
        reader._autosave()
        assert state.get_reader_position(title, "1") == saved

        # Shutting down: stopped and closed for good.
        app_window.show_page("reader", manga=sample_manga, chapter="2")
        _key(reader, "Key_Right")
        assert timer.isActive()
        reader.shutdown_page_loader()
        assert not timer.isActive()
        record = state.get_reader_position(title, "2")
        reader._autosave()
        assert state.get_reader_position(title, "2") == record


# ── Direction of travel ──────────────────────────────────────────────────


class TestTravel:
    def test_backward_turns_lead_the_prefetch_behind(
            self, app_window, qapp, qtbot, tmp_path, sample_manga):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, pages=12,
                                      chapters=("1",))
        reader._go_to_page(6)
        assert reader._travel == 1
        plan, _keep = reader._window_plan()
        assert [i for i, _size in plan] == [6, 7, 8, 9, 5]
        _key(reader, "Key_Left")
        _key(reader, "Key_Left")
        assert reader._current_page == 4 and reader._travel == -1
        plan, keep = reader._window_plan()
        assert [i for i, _size in plan] == [4, 3, 2, 1, 5]
        assert keep == (0, 6)
        _key(reader, "Key_Right")
        assert reader._travel == 1
