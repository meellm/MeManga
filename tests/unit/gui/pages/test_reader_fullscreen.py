"""
Reader fullscreen: F, F11 or the toolbar button make the window
fullscreen without the sidebar and the offline banner; the reader's bars
float over the page and show near the edges, while one of their controls
is in use, or for Tab; the cursor hides while the pointer rests on the
page. Every way out gives the window back as it was, and none of it ever
reads, moves or saves anything.

Window state is read from windowState() and isHidden(); time goes
through the reader's _clock and the pointer through _pointer_pos.
"""

import pytest

from .test_reader_boundary import (_artifact, _broken_pages, _clocked, _fail,
                                   _focus_quietly, _no_removal, _open_reader,
                                   _reveal_spy, _to_bottom, _tracker_spy)
from .test_reader_lazy_loading import (_request_spy, _same_place, _settle,
                                       _top_anchor)
from .test_reader_view_options import (PORTRAIT, _activate, _esc, _focus,
                                       _focused, _key, _laid_out, _last_top,
                                       _open, _press, _stage,
                                       _with_menu_open)

NOTICE = "Fullscreen. Esc to leave."


class _Pointer:
    """The pointer, in reader coordinates (the centre unless placed)."""

    def __init__(self, reader):
        self._reader = reader
        self.local = None

    def at(self, x, y):
        from PySide6.QtCore import QPoint
        self.local = QPoint(int(x), int(y))

    def centre(self):
        self.local = None

    def __call__(self):
        local = (self.local if self.local is not None
                 else self._reader.rect().center())
        return self._reader.mapToGlobal(local)


def _pointer(reader, monkeypatch):
    pointer = _Pointer(reader)
    monkeypatch.setattr(reader, "_pointer_pos", pointer)
    return pointer


def _full_bit():
    from PySide6.QtCore import Qt
    return Qt.WindowState.WindowFullScreen


def _enter(qtbot, reader):
    _key(reader, "Key_F")
    assert reader._fullscreen
    _laid_out(qtbot, reader)


def _fullscreen_reader(app_window, qapp, qtbot, tmp_path, manga,
                       monkeypatch, **kwargs):
    """A chapter open in an active window, the pointer resting in the
    middle of the reader, then fullscreen and its relayout done."""
    reader, title = _open_reader(app_window, qapp, qtbot, tmp_path, manga,
                                 **kwargs)
    _activate(app_window, qtbot)
    _settle(qtbot, reader)
    pointer = _pointer(reader, monkeypatch)
    _enter(qtbot, reader)
    _settle(qtbot, reader)
    return reader, title, pointer


def _floating(app_window, reader):
    """Fullscreen is on: window, sidebar, banner, bars and poll."""
    layout = reader._chrome.layout()
    assert reader._fullscreen and app_window._reader_fullscreen
    assert app_window.windowState() & _full_bit()
    assert app_window._sidebar.isHidden()
    assert app_window._offline_banner._suppressed
    assert layout.indexOf(reader._top_bar) == -1
    assert layout.indexOf(reader._bottom_bar) == -1
    assert reader._top_bar.parent() is reader._chrome
    assert reader._bottom_bar.parent() is reader._chrome
    assert reader._fullscreen_btn.isChecked()
    assert reader._fs_timer.isActive()


def _left(app_window, reader):
    """Fullscreen is off and everything is back."""
    from PySide6.QtCore import Qt
    layout = reader._chrome.layout()
    assert not reader._fullscreen and not app_window._reader_fullscreen
    assert not app_window.windowState() & _full_bit()
    assert not app_window._sidebar.isHidden()
    assert not app_window._offline_banner._suppressed
    assert layout.indexOf(reader._top_bar) == 0
    assert layout.indexOf(reader._bottom_bar) == layout.count() - 1
    assert not reader._top_bar.isHidden()
    assert not reader._bottom_bar.isHidden()
    assert not reader._fullscreen_btn.isChecked()
    assert not reader._fs_timer.isActive()
    assert not reader._fs_cursor_hidden
    assert reader._idle_cursor() != Qt.CursorShape.BlankCursor


def _bars_hidden(reader):
    return reader._top_bar.isHidden() and reader._bottom_bar.isHidden()


def _bars_shown(reader):
    return not reader._top_bar.isHidden() and not reader._bottom_bar.isHidden()


def _chrome_rect(reader, widget, clear=2):
    """*widget*'s rectangle in the chrome's coordinates (the floating
    bars' own), grown by *clear* px on each side (its focus ring)."""
    from PySide6.QtCore import QPoint, QRect
    return QRect(widget.mapTo(reader._chrome, QPoint(0, 0)),
                 widget.size()).adjusted(-clear, -clear, clear, clear)


def _slot_rect(reader, widget, clear=2):
    """*widget*'s rectangle in the body slot's coordinates (the notice's
    own), grown by *clear* px on each side (its focus ring)."""
    from PySide6.QtCore import QPoint, QRect
    return QRect(widget.mapTo(reader._body_slot, QPoint(0, 0)),
                 widget.size()).adjusted(-clear, -clear, clear, clear)


def _covered_by(reader, widget):
    """The bars on screen that lie over *widget* (2 px clearance),
    computed here from the rectangles, not by the reader. A bar's own
    controls are in it, not under it."""
    rect = _chrome_rect(reader, widget)
    return [bar for bar in (reader._top_bar, reader._bottom_bar)
            if not bar.isHidden() and not bar.isAncestorOf(widget)
            and bar.geometry().intersects(rect)]


def _under(reader, widget, bar):
    """*bar*'s placed geometry lies over *widget*, shown or not: the
    case is really one where the bar would cover it."""
    return bar.geometry().intersects(_chrome_rect(reader, widget))


def _inside_viewport(reader, widget):
    """*widget* is wholly inside the page area's viewport (on screen)."""
    from PySide6.QtCore import QPoint, QRect
    viewport = reader._scroll.viewport()
    area = QRect(viewport.mapTo(reader._chrome, QPoint(0, 0)),
                 viewport.size())
    return area.contains(_chrome_rect(reader, widget, clear=0))


def _in_reader(reader, widget, point):
    """*point* of *widget* (inside the reader) in reader coordinates."""
    return widget.mapTo(reader, point)


def _warnings(monkeypatch):
    """The window's warnings and close questions, recorded instead of
    shown; every close question is answered "Keep MeManga open"."""
    from memanga.gui import app as app_mod
    shown = []

    class _Box:
        @staticmethod
        def warning(*args):
            shown.append(args)
    monkeypatch.setattr(app_mod, "QMessageBox", _Box)
    monkeypatch.setattr(app_mod, "ask_close_without_saving",
                        lambda *args: shown.append(args) or False)
    return shown


def _unread_kept(app_window, reader, title, asked):
    state = app_window.app_state
    assert not state.is_chapter_read(title, "1")
    assert asked == [] and _no_removal(reader)
    assert not reader._removal_queue
    assert _artifact(app_window, title, "1").exists()
    assert state.is_chapter_downloaded(title, "1")


# ── Entering and leaving ─────────────────────────────────────────────────


class TestEnterAndLeave:
    def test_f_enters_and_leaves_a_normal_window(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=4)
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        assert not reader._fullscreen_btn.isChecked()
        _key(reader, "Key_F")
        _floating(app_window, reader)
        assert reader._hud.isVisible() and reader._hud.text() == NOTICE
        _key(reader, "Key_F")
        _left(app_window, reader)
        assert not app_window.windowState() & Qt.WindowState.WindowMaximized

    def test_a_maximized_window_is_maximized_again(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        app_window.setWindowState(Qt.WindowState.WindowMaximized)
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        _key(reader, "Key_F")
        _floating(app_window, reader)
        _key(reader, "Key_F")
        _left(app_window, reader)
        assert app_window.windowState() & Qt.WindowState.WindowMaximized

    def test_the_button_is_checked_by_the_state(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        button = reader._fullscreen_btn
        assert button.isCheckable() and button.isEnabled()
        assert button.accessibleName() == "Fullscreen"
        assert button.toolTip() == "Fullscreen (F)"
        assert reader._toolbar_controls[-1] is button
        button.click()
        _floating(app_window, reader)
        reader._set_bars_shown(True)
        button.click()
        _left(app_window, reader)


# ── Every way out ────────────────────────────────────────────────────────


ROUTES = ["F", "F11", "button", "Esc", "Back", "library", "Ctrl+K",
          "outside"]


class TestWaysOut:
    @pytest.mark.parametrize("route", ROUTES)
    def test_every_way_out_restores_the_window(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, route):
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="continuous", pages=4)
        _floating(app_window, reader)
        calls = []
        real = app_window.setWindowState
        monkeypatch.setattr(app_window, "setWindowState",
                            lambda state: (calls.append(state),
                                           real(state))[1])
        if route == "F":
            _key(reader, "Key_F")
        elif route == "F11":
            _key(reader, "Key_F11")
        elif route == "button":
            reader._set_bars_shown(True)
            reader._fullscreen_btn.click()
        elif route == "Esc":
            _key(reader, "Key_Escape")
        elif route == "Back":
            reader._set_bars_shown(True)
            reader._back_btn.click()
        elif route == "library":
            app_window.show_page("library")
        elif route == "Ctrl+K":
            app_window._search_shortcut.activated.emit()
        else:
            # The window manager ends fullscreen itself.
            real(app_window.windowState() & ~_full_bit())
        _left(app_window, reader)
        if route == "outside":
            assert calls == []  # the app sets no state of its own then
        else:
            assert len(calls) == 1
        if route in ("F", "F11", "button", "Esc", "outside"):
            assert app_window._current_page == "reader"
        else:
            assert app_window._current_page != "reader"

    def test_left_from_outside_keeps_that_state(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # From a maximized window; the window manager leaves fullscreen
        # to a normal window: maximized is not asserted again.
        from PySide6.QtCore import Qt
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        app_window.setWindowState(Qt.WindowState.WindowMaximized)
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        _key(reader, "Key_F")
        _floating(app_window, reader)
        calls = []
        real = app_window.setWindowState
        monkeypatch.setattr(app_window, "setWindowState",
                            lambda state: (calls.append(state),
                                           real(state))[1])
        real(Qt.WindowState.WindowNoState)
        _left(app_window, reader)
        assert calls == []
        assert not app_window.windowState() & Qt.WindowState.WindowMaximized

    def test_minimizing_keeps_fullscreen(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=4)
        app_window.setWindowState(app_window.windowState()
                                  | Qt.WindowState.WindowMinimized)
        assert reader._fullscreen and app_window._reader_fullscreen


# ── Closing the app ──────────────────────────────────────────────────────


class TestClose:
    def test_accepted_close_leaves_after_the_saves(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        shown = _warnings(monkeypatch)
        reader, title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="continuous", pages=8)
        reader._jump_to_page(3)
        _settle(qtbot, reader)
        anchor = reader._capture_anchor()
        order = []

        def spy(owner, name, label):
            real = getattr(owner, name)
            monkeypatch.setattr(owner, name,
                                lambda *a, **k: (order.append(label),
                                                 real(*a, **k))[1])
        spy(reader, "save_reading_position", "save")
        spy(reader, "shutdown_page_loader", "shutdown")
        spy(reader, "_leave_fullscreen", "leave")
        spy(app_window.trackers, "shutdown", "trackers")
        assert app_window.close()
        assert order == ["save", "shutdown", "leave", "trackers"]
        assert shown == []
        _left(app_window, reader)
        assert reader._autosave_closed
        record = app_window.app_state.get_reader_position(title, "1")
        assert record["mode"] == "continuous"
        assert record["page_index"] == anchor.page
        # The relayout a late resize may start finds a closed loader.
        qtbot.wait(reader.RESIZE_DEBOUNCE_MS * 3)
        assert not reader._fullscreen

    def test_refused_close_stays_fullscreen_and_working(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        shown = _warnings(monkeypatch)
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="continuous", pages=4)
        with monkeypatch.context() as patch:
            patch.setattr(app_window.config, "flush_pending",
                          lambda *args, **kwargs: False)
            assert not app_window.close()
        assert len(shown) == 1
        _floating(app_window, reader)
        assert app_window.isVisible()
        assert not reader._autosave_closed
        # Esc leaves as usual; closing again (the write works) closes.
        _key(reader, "Key_Escape")
        _left(app_window, reader)
        assert app_window._current_page == "reader"
        assert app_window.close()
        assert not app_window.isVisible()
        assert len(shown) == 1


# ── Esc, one level per press ─────────────────────────────────────────────


class TestEscOrder:
    def test_field_then_fullscreen_then_the_reader(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=4)
        _key(reader, "Key_G")
        assert reader._page_entry_open and reader._page_entry.hasFocus()
        assert _bars_shown(reader)
        QTest.keyClick(reader._page_entry, Qt.Key.Key_Escape)
        assert not reader._page_entry_open
        assert reader._fullscreen
        _key(reader, "Key_Escape")
        assert not reader._fullscreen
        assert app_window._current_page == "reader"
        _key(reader, "Key_Escape")
        assert app_window._current_page == "detail"

    def test_the_menu_takes_esc_first(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=4)
        reader._set_bars_shown(True)
        seen = _with_menu_open(qtbot, reader, reader._view_btn.showMenu,
                               _esc)
        assert seen["closed"] and not seen["guard"]
        assert reader._fullscreen
        _floating(app_window, reader)


# ── Offline banner ───────────────────────────────────────────────────────


class TestBanner:
    def test_hidden_in_fullscreen_and_back_as_the_network_is(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        banner = app_window._offline_banner
        banner.set_online(False)
        assert not banner.isHidden()
        _key(reader, "Key_F")
        assert banner.isHidden()
        _key(reader, "Key_F")
        assert not banner.isHidden()
        # Offline while fullscreen, then online again before leaving.
        banner.set_online(True)
        _key(reader, "Key_F")
        banner.set_online(False)
        assert banner.isHidden()
        _key(reader, "Key_F")
        assert not banner.isHidden()
        _key(reader, "Key_F")
        banner.set_online(True)
        _key(reader, "Key_F")
        assert banner.isHidden()


# ── Floating bars ────────────────────────────────────────────────────────


class TestBars:
    def test_edges_show_and_a_pause_hides(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title, pointer = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="continuous", pages=4)
        reader._fs_timer.stop()  # the test drives the ticks
        clock = _clocked(reader, monkeypatch)
        width = reader.width()
        pointer.centre()
        reader._fs_tick()
        assert _bars_hidden(reader)
        pointer.at(width // 2, 30)
        clock.advance(0.1)
        reader._fs_tick()
        assert _bars_shown(reader)
        pointer.centre()
        clock.advance(1.4)
        reader._fs_tick()
        assert _bars_shown(reader)
        clock.advance(0.2)
        reader._fs_tick()
        assert _bars_hidden(reader)
        pointer.at(width // 2, reader.height() - 10)
        clock.advance(0.1)
        reader._fs_tick()
        assert _bars_shown(reader)

    def test_a_pointer_over_a_shown_bar_keeps_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The edge band made narrow, so only "over the bar" can want it.
        reader, _title, pointer = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="continuous", pages=4)
        reader._fs_timer.stop()
        clock = _clocked(reader, monkeypatch)
        monkeypatch.setattr(reader, "FS_EDGE_PX", 2)
        pointer.at(reader.width() // 2, 0)
        reader._fs_tick()
        assert _bars_shown(reader)
        bar = reader._bottom_bar
        over = _in_reader(reader, reader._chrome, bar.geometry().center())
        assert reader.height() - over.y() > 2
        pointer.at(over.x(), over.y())
        for _ in range(5):
            clock.advance(1.0)
            reader._fs_tick()
        assert _bars_shown(reader)
        pointer.centre()
        clock.advance(1.6)
        reader._fs_tick()
        assert _bars_hidden(reader)

    def test_bars_float_at_the_edges(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="continuous", pages=4)
        chrome = reader._chrome
        top, bottom = reader._top_bar.geometry(), reader._bottom_bar.geometry()
        assert (top.x(), top.y(), top.width()) == (0, 0, chrome.width())
        assert top.height() == reader._top_bar.sizeHint().height()
        assert bottom.width() == chrome.width()
        assert bottom.bottom() == chrome.height() - 1


class TestPinning:
    def _hidden_start(self, app_window, qapp, qtbot, tmp_path, manga,
                      monkeypatch, **kwargs):
        reader, title, pointer = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
            **kwargs)
        reader._fs_timer.stop()
        clock = _clocked(reader, monkeypatch)
        pointer.centre()
        return reader, pointer, clock

    @staticmethod
    def _rest(reader, clock, seconds=5.0):
        """The pointer rests in the middle for *seconds*, ticking."""
        for _ in range(int(seconds * 10)):
            clock.advance(0.1)
            reader._fs_tick()

    def test_focus_in_a_bar_keeps_them(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _pointer_, clock = self._hidden_start(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="continuous", pages=4)
        reader._set_bars_shown(True)
        _focus(qtbot, reader._zoom_in_btn)
        self._rest(reader, clock)
        assert _bars_shown(reader) and reader._zoom_in_btn.hasFocus()
        reader.setFocus()
        qtbot.waitUntil(reader.hasFocus, timeout=2000)
        clock.advance(1.4)
        reader._fs_tick()
        assert _bars_shown(reader)
        clock.advance(0.2)
        reader._fs_tick()
        assert _bars_hidden(reader)

    def test_the_page_field_and_a_held_slider_keep_them(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader, _pointer_, clock = self._hidden_start(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=4)
        assert _bars_hidden(reader)
        _key(reader, "Key_G")
        assert _bars_shown(reader) and reader._page_entry.hasFocus()
        self._rest(reader, clock)
        assert _bars_shown(reader) and reader._page_entry.isVisible()
        QTest.keyClick(reader._page_entry, Qt.Key.Key_Escape)
        assert _focused() is reader
        self._rest(reader, clock, 2.0)
        assert _bars_hidden(reader)
        # A held slider (its signals quiet: holding it is the point).
        slider = reader._progress_track
        reader._set_bars_shown(True)
        slider.blockSignals(True)
        try:
            slider.setSliderDown(True)
            self._rest(reader, clock)
            assert _bars_shown(reader)
            slider.setSliderDown(False)
        finally:
            slider.blockSignals(False)
        self._rest(reader, clock, 2.0)
        assert _bars_hidden(reader)

    def test_the_open_menu_keeps_them(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _pointer_, clock = self._hidden_start(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=4)
        reader._set_bars_shown(True)
        found = {}

        def inside(menu):
            self._rest(reader, clock)
            found["shown"] = _bars_shown(reader)
            _esc(menu)

        seen = _with_menu_open(qtbot, reader, reader._view_btn.showMenu,
                               inside)
        assert seen["closed"] and not seen["guard"]
        assert found["shown"]
        self._rest(reader, clock, 2.0)
        assert _bars_hidden(reader)

    def test_a_chapter_that_cannot_open_keeps_them(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from pathlib import Path
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        path = (Path(app_window.config.download_dir) / title
                / f"{title} - Chapter 1.cbz")
        path.write_bytes(b"not a zip")
        reader = _open(app_window, qapp, qtbot, sample_manga)
        assert reader._open_state == "failed"
        assert reader._fullscreen_btn.isEnabled()
        _activate(app_window, qtbot)
        pointer = _pointer(reader, monkeypatch)
        _enter(qtbot, reader)
        reader._fs_timer.stop()
        clock = _clocked(reader, monkeypatch)
        pointer.centre()
        self._rest(reader, clock)
        assert _bars_shown(reader)
        _key(reader, "Key_F")
        _left(app_window, reader)


# ── Tab and go to page ───────────────────────────────────────────────────


class TestTabAndGoToPage:
    def test_tab_shows_the_bars_and_keeps_the_windowed_order(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=4)
        _activate(app_window, qtbot)
        _settle(qtbot, reader)
        pointer = _pointer(reader, monkeypatch)
        clock = _clocked(reader, monkeypatch)

        def walk(fullscreen):
            """Tab from Back to the page field: every control reached,
            and (fullscreen) after each press a tick 2 s later: the
            focused control is never hidden."""
            if fullscreen:
                reader._set_bars_shown(True)
            _focus(qtbot, reader._back_btn)
            seen = []
            for _ in range(30):
                _press(_focused(), "Key_Tab")
                widget = _focused()
                seen.append(widget)
                if fullscreen:
                    # No shown bar lies over it (isVisible() alone says
                    # nothing about a floating bar on top of it).
                    assert _covered_by(reader, widget) == [], widget
                    clock.advance(2.0)
                    reader._fs_tick()
                    assert widget.isVisible(), widget
                    assert _covered_by(reader, widget) == [], widget
                if widget is reader._page_indicator:
                    break
            return seen

        windowed = walk(False)
        assert windowed[-1] is reader._page_indicator
        _enter(qtbot, reader)
        reader._fs_timer.stop()
        pointer.centre()
        reader.setFocus()
        qtbot.waitUntil(reader.hasFocus, timeout=2000)
        clock.advance(2.0)
        reader._fs_tick()
        assert _bars_hidden(reader)
        _press(reader, "Key_Tab")
        assert _bars_shown(reader)
        assert _focused() is not reader and _focused().isVisible()
        assert walk(True) == windowed
        assert not any(w.has_retry_button()
                       for w in reader._page_slots.values())

    def test_g_shows_the_bars_and_enter_returns_to_the_page(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader, _title, pointer = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=4)
        reader._fs_timer.stop()
        clock = _clocked(reader, monkeypatch)
        reader.setFocus()
        qtbot.waitUntil(reader.hasFocus, timeout=2000)
        clock.advance(2.0)
        reader._fs_tick()
        assert _bars_hidden(reader)
        page = reader._current_page
        _key(reader, "Key_G")
        entry = reader._page_entry
        assert _bars_shown(reader) and entry.hasFocus()
        entry.selectAll()
        QTest.keyClick(entry, Qt.Key.Key_Delete)
        QTest.keyClick(entry, Qt.Key.Key_Return)
        assert not entry.isVisible() and _focused() is reader
        assert reader._current_page == page


# ── Cursor ───────────────────────────────────────────────────────────────


def _rest_point(reader, pointer):
    """The pointer in the middle of the page area (inside the body)."""
    from PySide6.QtCore import QPoint
    viewport = reader._scroll.viewport()
    centre = _in_reader(reader, viewport,
                        QPoint(viewport.width() // 2,
                               viewport.height() // 2))
    pointer.at(centre.x(), centre.y())
    return centre


class TestCursor:
    def _start(self, app_window, qapp, qtbot, tmp_path, manga,
               monkeypatch, **kwargs):
        reader, title, pointer = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
            mode="continuous", pages=4, **kwargs)
        reader._fs_timer.stop()
        clock = _clocked(reader, monkeypatch)
        centre = _rest_point(reader, pointer)
        reader._fs_tick()  # the pointer arrives: a move
        return reader, pointer, clock, centre

    @staticmethod
    def _shape(reader):
        return reader._scroll.viewport().cursor().shape()

    def test_hides_after_a_rest_and_returns_on_a_move(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        from .test_reader_lazy_loading import _settled_zoom
        reader, pointer, clock, centre = self._start(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        blank = Qt.CursorShape.BlankCursor
        clock.advance(2.4)
        reader._fs_tick()
        assert self._shape(reader) != blank
        clock.advance(0.2)
        reader._fs_tick()
        assert reader._fs_cursor_hidden and self._shape(reader) == blank
        # A range change while blank keeps it blank.
        _key(reader, "Key_Plus")
        _settled_zoom(qtbot, reader)
        assert self._shape(reader) == blank
        pointer.at(centre.x() + 1, centre.y())
        reader._fs_tick()
        assert not reader._fs_cursor_hidden
        assert self._shape(reader) == reader._idle_cursor()
        assert self._shape(reader) == Qt.CursorShape.OpenHandCursor

    def test_never_over_a_bar_with_a_menu_or_a_button_down(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        from memanga.gui.pages import reader_fullscreen
        reader, pointer, clock, centre = self._start(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        # Over the shown top bar.
        reader._set_bars_shown(True)
        over = _in_reader(reader, reader._chrome,
                          reader._top_bar.geometry().center())
        pointer.at(over.x(), over.y())
        reader._fs_tick()
        clock.advance(3.0)
        reader._fs_tick()
        assert not reader._fs_cursor_hidden
        # A mouse button down.
        pointer.at(centre.x(), centre.y())
        reader._fs_tick()

        class _Down:
            @staticmethod
            def mouseButtons():
                return Qt.MouseButton.LeftButton

        with monkeypatch.context() as patch:
            patch.setattr(reader_fullscreen, "QApplication", _Down)
            clock.advance(3.0)
            reader._fs_tick()
            assert not reader._fs_cursor_hidden
        # The menu open.
        found = {}

        def inside(menu):
            clock.advance(3.0)
            reader._fs_tick()
            found["hidden"] = reader._fs_cursor_hidden
            _esc(menu)

        reader._set_bars_shown(True)
        seen = _with_menu_open(qtbot, reader, reader._view_btn.showMenu,
                               inside)
        assert seen["closed"] and found == {"hidden": False}

    def test_an_inactive_window_shows_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtWidgets import QApplication, QWidget
        reader, _pointer_, clock, _centre = self._start(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        clock.advance(3.0)
        reader._fs_tick()
        assert reader._fs_cursor_hidden
        other = QWidget()
        qtbot.addWidget(other)
        other.resize(200, 100)
        other.show()
        other.activateWindow()
        qtbot.waitUntil(lambda: QApplication.activeWindow() is other,
                        timeout=5000)
        clock.advance(3.0)
        reader._fs_tick()
        assert not reader._fs_cursor_hidden
        other.hide()
        _activate(app_window, qtbot)

    @pytest.mark.parametrize("route", ["Esc", "leave the reader",
                                       "outside"])
    def test_every_way_out_shows_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, route):
        from PySide6.QtCore import Qt
        reader, _pointer_, clock, _centre = self._start(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        clock.advance(3.0)
        reader._fs_tick()
        assert self._shape(reader) == Qt.CursorShape.BlankCursor
        if route == "Esc":
            _key(reader, "Key_Escape")
        elif route == "leave the reader":
            app_window.show_page("detail", manga=sample_manga)
        else:
            app_window.setWindowState(app_window.windowState()
                                      & ~_full_bit())
        _left(app_window, reader)
        assert self._shape(reader) != Qt.CursorShape.BlankCursor

    def test_a_message_body_takes_it_directly(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from pathlib import Path
        from PySide6.QtCore import Qt
        title = _stage(app_window, tmp_path, sample_manga, [PORTRAIT] * 3)
        path = (Path(app_window.config.download_dir) / title
                / f"{title} - Chapter 1.cbz")
        path.write_bytes(b"not a zip")
        reader = _open(app_window, qapp, qtbot, sample_manga)
        assert reader._open_state == "failed" and reader._scroll is None
        _activate(app_window, qtbot)
        pointer = _pointer(reader, monkeypatch)
        _enter(qtbot, reader)
        reader._fs_timer.stop()
        clock = _clocked(reader, monkeypatch)
        body = reader._content
        centre = _in_reader(reader, body, body.rect().center())
        pointer.at(centre.x(), centre.y())
        reader._fs_tick()
        clock.advance(3.0)
        reader._fs_tick()
        assert body.cursor().shape() == Qt.CursorShape.BlankCursor
        pointer.at(centre.x() + 1, centre.y())
        reader._fs_tick()
        assert body.cursor().shape() != Qt.CursorShape.BlankCursor


# ── Bars shown or hidden change nothing ─────────────────────────────────


class TestBarsChangeNoLayout:
    @pytest.mark.parametrize("mode", ["continuous", "single"])
    def test_showing_and_hiding_the_bars_moves_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, mode):
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode=mode, pages=4)
        reader._fs_timer.stop()
        scroll = reader._scroll
        calls = _request_spy(reader, monkeypatch)

        def layout_now():
            qapp.processEvents()
            return (scroll.viewport().size().toTuple(),
                    reader._layout_viewport,
                    scroll.horizontalScrollBar().value(),
                    scroll.verticalScrollBar().value(),
                    [w.size().toTuple() for w in reader._page_labels])

        before = layout_now()
        for shown in (True, False, True, False):
            reader._set_bars_shown(shown)
            assert _bars_shown(reader) is shown
            assert layout_now() == before
        assert calls == []
        assert not reader._relayout_timer.isActive()


# ── Geometry never reads ─────────────────────────────────────────────────


class TestGeometryNeverReadsFullscreen:
    def _near_the_end(self, app_window, qapp, qtbot, tmp_path, manga,
                      monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     manga, mode="continuous", pages=8,
                                     chapters=("1",))
        _activate(app_window, qtbot)
        _settle(qtbot, reader)
        _pointer(reader, monkeypatch)
        asked = _tracker_spy(app_window, monkeypatch)
        # The top of the last page: its end is below the window.
        reader._jump_to_page(len(reader._images) - 1)
        _settle(qtbot, reader)
        _unread_kept(app_window, reader, title, asked)
        return reader, title, asked

    def test_entering_and_leaving_never_read(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title, asked = self._near_the_end(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        for _ in range(2):  # enter, then leave
            before = _top_anchor(reader)
            _key(reader, "Key_F")
            _laid_out(qtbot, reader)
            _settle(qtbot, reader)
            _unread_kept(app_window, reader, title, asked)
            _same_place(reader, before, _top_anchor(reader))
        assert not reader._fullscreen
        # One explicit forward input at the end reads it, once.
        _key(reader, "Key_F")
        _laid_out(qtbot, reader)
        _to_bottom(reader)
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_paged_keeps_the_view(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                     sample_manga, mode="single", pages=4,
                                     chapters=("1",))
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        asked = _tracker_spy(app_window, monkeypatch)
        _key(reader, "Key_Right")
        _key(reader, "Key_Right")
        assert reader._current_page == 2  # the view before the last
        for _ in range(2):
            _key(reader, "Key_F")
            _laid_out(qtbot, reader)
            assert reader._current_page == 2
            assert not app_window.app_state.is_chapter_read(title, "1")
            assert asked == []

    def test_leaving_the_reader_from_fullscreen_keeps_it_unread(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title, asked = self._near_the_end(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        _key(reader, "Key_F")
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        anchor = reader._capture_anchor()
        app_window.show_page("detail", manga=sample_manga)
        qapp.processEvents()
        _left(app_window, reader)
        _unread_kept(app_window, reader, title, asked)
        record = app_window.app_state.get_reader_position(title, "1")
        assert record["mode"] == "continuous"
        assert record["page_index"] == anchor.page


# ── Chapter changes keep fullscreen ──────────────────────────────────────


class TestChapterChange:
    def test_n_a_crossing_and_the_panel_keep_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=2, chapters=("1", "2", "3", "4"))
        clock = _clocked(reader, monkeypatch)
        _key(reader, "Key_N")
        assert str(reader._chapter) == "2"
        _floating(app_window, reader)
        for _ in range(2):
            _key(reader, "Key_Right")
        assert reader._boundary == "end"
        clock.advance(0.5)
        _key(reader, "Key_Right")  # the second, separate press crosses
        assert str(reader._chapter) == "3"
        _floating(app_window, reader)
        for _ in range(2):
            _key(reader, "Key_Right")
        assert reader._boundary == "end"
        reader._next_footer_btn.click()
        assert str(reader._chapter) == "4"
        _floating(app_window, reader)

    def test_a_chapter_still_opening_keeps_it(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from memanga.gui.pages.reader import ReaderPage
        from .test_reader_open import _HeldIndex, _file
        reader, title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=2, chapters=("1", "2"))
        held = _HeldIndex(monkeypatch)
        monkeypatch.setattr(ReaderPage, "OPEN_GRACE_MS", 0)
        try:
            path = _file(app_window, title, "2")
            _key(reader, "Key_N")
            assert held.started(path)
            assert reader._open_state == "opening"
            _floating(app_window, reader)
            assert reader._fullscreen_btn.isEnabled()
            held.release(path)
            qtbot.waitUntil(lambda: reader._open_state == "open",
                            timeout=10000)
            assert str(reader._chapter) == "2"
            _floating(app_window, reader)
        finally:
            held.release_all()


# ── F and F11 ────────────────────────────────────────────────────────────


def _send_key(reader, name, modifiers=None, repeat=False):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    reader.keyPressEvent(QKeyEvent(
        QEvent.Type.KeyPress, getattr(Qt.Key, name),
        modifiers or Qt.KeyboardModifier.NoModifier, "", repeat))


class TestFKeys:
    def test_f_never_changes_the_fit(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        fit = reader._fit
        _key(reader, "Key_F")
        assert reader._fullscreen and reader._fit == fit
        _key(reader, "Key_F")
        assert not reader._fullscreen and reader._fit == fit
        _key(reader, "Key_W")
        assert reader._fit == "width"
        _key(reader, "Key_B")
        assert reader._fit == "page"

    def test_held_keys_and_ctrl_f_do_nothing(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        fit = reader._fit
        _send_key(reader, "Key_F", repeat=True)
        _send_key(reader, "Key_F11", repeat=True)
        assert not reader._fullscreen
        for modifier in (Qt.KeyboardModifier.ControlModifier,
                         Qt.KeyboardModifier.AltModifier,
                         Qt.KeyboardModifier.MetaModifier):
            _send_key(reader, "Key_F", modifier)
            assert not reader._fullscreen
        assert reader._fit == fit
        _send_key(reader, "Key_F11")
        assert reader._fullscreen
        _send_key(reader, "Key_F", repeat=True)
        assert reader._fullscreen
        _send_key(reader, "Key_F11")
        assert not reader._fullscreen


# ── The notice in fullscreen ─────────────────────────────────────────────


class TestHudInFullscreen:
    def test_the_notice_clears_a_shown_bottom_bar(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import QPoint
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="continuous", pages=8)
        reader._fs_timer.stop()
        hud, slot, bar = reader._hud, reader._body_slot, reader._bottom_bar
        reader._set_bars_shown(True)
        reader._show_hud("Notice")
        bar_top = slot.mapFrom(reader._chrome,
                               bar.geometry().topLeft()).y()
        assert hud.geometry().bottom() < bar_top
        assert reader._hud_inset() == 24 + bar.height()
        reader._set_bars_shown(False)
        reader._show_hud("Notice")
        assert slot.height() - (hud.y() + hud.height()) == 24
        assert hud.mapTo(slot, QPoint(0, 0)).y() >= 12

    def test_disarm_keeps_the_fullscreen_notice(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="continuous",
                                      pages=8)
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        _key(reader, "Key_F")
        assert reader._hud.isVisible() and reader._hud.text() == NOTICE
        reader._disarm()
        assert reader._hud.isVisible() and reader._hud.text() == NOTICE


# ── The notice follows the body ──────────────────────────────────────────
#
# The window manager applies the fullscreen size after the entry notice is
# shown (and the bars leave the layout only at the next layout pass): a
# notice on screen moves with the body, keeping its text and its time.


def _hud_gaps(reader):
    """How far the notice's centre is from the body's centre line, and
    its bottom from the body's bottom, now."""
    hud, slot = reader._hud, reader._body_slot
    centre = abs((hud.x() + hud.width() / 2) - slot.width() / 2)
    return centre, slot.height() - (hud.y() + hud.height())


def _timer_starts(reader, patch):
    """Every start of the notice's timer from now on (forwarded)."""
    starts = []
    real = reader._hud_timer.start
    patch.setattr(reader._hud_timer, "start",
                  lambda *args: (starts.append(args), real(*args))[1])
    return starts


class TestNoticeFollowsTheBody:
    @pytest.mark.parametrize("start", ["normal", "maximized"])
    def test_the_entry_notice_follows_the_fullscreen_resize(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, start):
        from PySide6.QtCore import Qt
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        if start == "maximized":
            app_window.setWindowState(Qt.WindowState.WindowMaximized)
        _activate(app_window, qtbot)
        _laid_out(qtbot, reader)
        if start == "maximized":
            assert app_window.windowState() & Qt.WindowState.WindowMaximized
        _pointer(reader, monkeypatch)
        # The notice outlasts the resize however slow the run is.
        monkeypatch.setattr(reader, "HUD_MS", 60_000)
        hud, slot = reader._hud, reader._body_slot
        page, focus = reader._current_page, _focused()
        _key(reader, "Key_F")
        reader._fs_timer.stop()  # the bars stay hidden: inset 24
        assert hud.isVisible() and hud.text() == NOTICE
        shown_for = slot.size()
        with monkeypatch.context() as patch:
            starts = _timer_starts(reader, patch)
            _laid_out(qtbot, reader)
            # The body changed size after the notice was shown.
            assert slot.size() != shown_for
            assert hud.isVisible() and hud.text() == NOTICE
            assert starts == []  # its time was not started again
        centre, bottom = _hud_gaps(reader)
        assert centre <= 1, (hud.geometry().getRect(), slot.size())
        assert bottom == 24, (hud.geometry().getRect(), slot.size())
        assert reader._hud_timer.isActive()
        assert reader._current_page == page and _focused() is focus

    def test_the_bottom_bar_moves_a_shown_notice(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=4)
        reader._fs_timer.stop()
        monkeypatch.setattr(reader, "HUD_MS", 60_000)
        hud, slot, bar = reader._hud, reader._body_slot, reader._bottom_bar
        reader._set_bars_shown(False)
        reader._show_hud("Notice")
        assert _hud_gaps(reader)[1] == 24
        with monkeypatch.context() as patch:
            starts = _timer_starts(reader, patch)
            reader._set_bars_shown(True)
            centre, bottom = _hud_gaps(reader)
            assert centre <= 1 and bottom == 24 + bar.height()
            bar_top = slot.mapFrom(reader._chrome,
                                   bar.geometry().topLeft()).y()
            assert hud.geometry().bottom() < bar_top
            reader._set_bars_shown(False)
            assert _hud_gaps(reader)[1] == 24
            assert starts == []
        assert hud.isVisible() and hud.text() == "Notice"

    @pytest.mark.parametrize("key", ["Key_F", "Key_Escape"])
    def test_a_quick_leave_takes_the_entry_notice(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, key):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        _activate(app_window, qtbot)
        _pointer(reader, monkeypatch)
        _key(reader, "Key_F")
        assert reader._hud.isVisible() and reader._hud.text() == NOTICE
        _key(reader, key)  # within the notice's time
        assert not reader._fullscreen
        assert not reader._hud.isVisible()
        assert not reader._hud_timer.isActive()
        assert app_window._current_page == "reader"

    def test_another_notice_stays_and_follows_the_leave(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=4)
        reader._fs_timer.stop()
        monkeypatch.setattr(reader, "HUD_MS", 60_000)
        hud, slot = reader._hud, reader._body_slot
        reader._show_hud("Saved as default")
        shown_for = slot.size()
        with monkeypatch.context() as patch:
            starts = _timer_starts(reader, patch)
            _key(reader, "Key_F")
            assert not reader._fullscreen
            assert hud.isVisible() and hud.text() == "Saved as default"
            _laid_out(qtbot, reader)
            assert slot.size() != shown_for
            assert hud.isVisible() and hud.text() == "Saved as default"
            assert starts == []
        centre, bottom = _hud_gaps(reader)
        assert centre <= 1 and bottom == 24
        assert reader._hud_timer.isActive()

    def test_a_windowed_resize_moves_a_shown_notice(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title = _open_reader(app_window, qapp, qtbot, tmp_path,
                                      sample_manga, mode="single", pages=4)
        _activate(app_window, qtbot)
        monkeypatch.setattr(reader, "HUD_MS", 60_000)
        hud, slot = reader._hud, reader._body_slot
        reader._show_hud("Notice")
        shown_for = slot.size()
        with monkeypatch.context() as patch:
            starts = _timer_starts(reader, patch)
            app_window.resize(app_window.width() - 100,
                              app_window.height() - 80)
            _laid_out(qtbot, reader)
            assert slot.size() != shown_for
            assert hud.isVisible() and hud.text() == "Notice"
            assert starts == []
        centre, bottom = _hud_gaps(reader)
        assert centre <= 1 and bottom == 24


# ── The bars never cover the focused page control ───────────────────────
#
# In fullscreen the page area lies under both floating bars. While a
# control in it has keyboard focus, the bar that would lie over it is
# withheld (the other bar behaves as usual); pins win. The bar policy only
# shows and hides: the view moves only by the existing Tab reveal, which
# the steps below keep apart from the policy's own steps.


def _quiet_state(reader):
    """Everything the bar policy must leave alone."""
    scroll = reader._scroll
    vbar = scroll.verticalScrollBar()
    return (vbar.value(), vbar.maximum(), scroll.viewport().size().toTuple(),
            reader._layout_viewport,
            [w.size().toTuple() for w in reader._page_labels],
            reader._relayout_timer.isActive())


def _reading_quiet(app_window, reader, title, asked):
    assert not app_window.app_state.is_chapter_read(title, "1")
    assert asked == [] and _no_removal(reader)
    assert not reader._autosave_timer.isActive()


def _at_the_end(qtbot, reader):
    """The strip at its maximum, as the reader's own movement (End would
    be a forward input and read the chapter)."""
    bar = reader._scroll.verticalScrollBar()
    with reader._own_scroll():
        bar.setValue(bar.maximum())
    _settle(qtbot, reader)
    assert bar.maximum() > 0 and bar.value() == bar.maximum()
    return bar


def _geometry(reader, widget):
    """Rectangles, bar heights and the scroll state, in the chrome's
    coordinates, for a failure message."""
    from PySide6.QtCore import QPoint, QRect
    vbar = reader._scroll.verticalScrollBar()
    viewport = reader._scroll.viewport()
    area = QRect(viewport.mapTo(reader._chrome, QPoint(0, 0)),
                 viewport.size())
    top, bottom = reader._top_bar, reader._bottom_bar
    return (f"widget={_chrome_rect(reader, widget, clear=0).getRect()} "
            f"top_bar={top.geometry().getRect()} hidden={top.isHidden()} "
            f"bottom_bar={bottom.geometry().getRect()} "
            f"hidden={bottom.isHidden()} viewport={area.getRect()} "
            f"chrome={reader._chrome.size().toTuple()} "
            f"scroll={vbar.value()}/{vbar.maximum()}")


def _bands(reader):
    """Where the placed bars reach, in the viewport's coordinates: the
    top bar's last row, the bottom bar's first row, and the viewport's
    height. Measured, so no bar height is assumed."""
    viewport = reader._scroll.viewport()
    chrome = reader._chrome
    top_end = viewport.mapFrom(
        chrome, reader._top_bar.geometry().bottomLeft()).y()
    bottom_start = viewport.mapFrom(
        chrome, reader._bottom_bar.geometry().topLeft()).y()
    return top_end, bottom_start, viewport.height()


def _place_at(reader, widget, y):
    """Scroll, as the reader's own movement (never reading), so that
    *widget*'s top is *y* px below the viewport's top. Returns the value."""
    from PySide6.QtCore import QPoint
    vbar = reader._scroll.verticalScrollBar()
    top = widget.mapTo(reader._scroll.widget(), QPoint(0, 0)).y()
    value = top - y
    assert 0 <= value <= vbar.maximum(), (
        f"cannot put the widget at y={y}: " + _geometry(reader, widget))
    with reader._own_scroll():
        vbar.setValue(value)
    assert vbar.value() == value, _geometry(reader, widget)
    return value


def _in_top_band(reader, widget):
    """A viewport y where *widget* lies wholly in the viewport and half
    under the top bar's placed geometry, whatever that bar's height."""
    top_end, _bottom_start, height = _bands(reader)
    return max(0, min(top_end - widget.height() // 2,
                      height - widget.height()))


def _in_bottom_band(reader, widget):
    """The same against the bottom bar."""
    _top_end, bottom_start, height = _bands(reader)
    return max(0, min(bottom_start - widget.height() // 2,
                      height - widget.height()))


def _clear_of_bands(reader, widget):
    """A viewport y midway between the bars, clear of both (asserted)."""
    top_end, bottom_start, _height = _bands(reader)
    y = (top_end + bottom_start) // 2 - widget.height() // 2
    assert top_end + 3 < y and y + widget.height() + 2 < bottom_start, (
        f"no room between the bars at y={y}: " + _geometry(reader, widget))
    return y


def _withheld_bottom(reader, widget):
    """*widget* has focus and lies under the bottom band: the bottom bar
    is withheld, the top bar is not, and no shown bar covers it."""
    assert _focused() is widget
    assert _under(reader, widget, reader._bottom_bar), (
        "precondition, the bottom band: " + _geometry(reader, widget))
    assert reader._bottom_bar.isHidden(), _geometry(reader, widget)
    assert not reader._top_bar.isHidden(), _geometry(reader, widget)
    assert _covered_by(reader, widget) == [], _geometry(reader, widget)
    assert _inside_viewport(reader, widget), _geometry(reader, widget)


class TestFocusNeverUnderTheBars:
    def _strip(self, app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
               failed=()):
        """Continuous, 8 pages taller than the window, chapters 1–2,
        fullscreen; the poll stopped (ticks by hand), the clock frozen."""
        reader, title, pointer = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
            mode="continuous", pages=8, chapters=("1", "2"))
        reader._fs_timer.stop()
        clock = _clocked(reader, monkeypatch)
        asked = _tracker_spy(app_window, monkeypatch)
        if failed:
            _fail(reader, *failed)
        return reader, title, pointer, clock, asked

    def _back_at_the_end(self, qtbot, reader, monkeypatch):
        """Back to series focused by Tab from Next at the maximum: the
        Tab's reveal cannot move the view there, so the whole step is the
        bar policy's. Returns Back."""
        _at_the_end(qtbot, reader)
        nxt, back = reader._next_footer_btn, reader._back_panel_btn
        _focus_quietly(qtbot, nxt)
        revealed = _reveal_spy(reader, monkeypatch)
        before = _quiet_state(reader)
        with monkeypatch.context() as patch:
            calls = _request_spy(reader, patch)
            _press(nxt, "Key_Tab")
            assert calls == []
        assert _quiet_state(reader) == before
        assert len(revealed) == 1  # the existing reveal, nothing more
        _withheld_bottom(reader, back)
        return back

    def test_tab_from_next_to_back_is_never_covered(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Live case 1: Next revealed from above, then Back lies under the
        # bottom bar. Both Tabs may scroll (the existing reveal).
        reader, title, pointer, clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        nxt, back = reader._next_footer_btn, reader._back_panel_btn
        reader._set_bars_shown(True)
        _focus(qtbot, _last_top(reader))
        assert not _inside_viewport(reader, nxt)  # Next starts off screen
        _press(_last_top(reader), "Key_Tab")
        assert _focused() is nxt
        assert _covered_by(reader, nxt) == []
        assert _inside_viewport(reader, nxt)
        _settle(qtbot, reader)
        _press(nxt, "Key_Tab")
        _withheld_bottom(reader, back)
        _reading_quiet(app_window, reader, title, asked)
        # The policy alone from here: the pointer moving into the bottom
        # band and resting there changes nothing for Back.
        _settle(qtbot, reader)
        before = _quiet_state(reader)
        with monkeypatch.context() as patch:
            calls = _request_spy(reader, patch)
            for y in (40, 30, 20, 10, 10, 10, 10):
                pointer.at(reader.width() // 2, reader.height() - y)
                clock.advance(0.3)
                reader._fs_tick()
                _withheld_bottom(reader, back)
            assert calls == []
        assert _quiet_state(reader) == before
        _reading_quiet(app_window, reader, title, asked)

    def test_back_at_the_very_end_is_never_covered(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Live case 2: at the maximum no scroll can clear the band.
        reader, title, pointer, clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        back = self._back_at_the_end(qtbot, reader, monkeypatch)
        before = _quiet_state(reader)
        over = _in_reader(reader, reader._chrome,
                          reader._bottom_bar.geometry().center())
        pointer.at(over.x(), over.y())
        clock.advance(0.1)
        reader._fs_tick()
        _withheld_bottom(reader, back)
        assert _quiet_state(reader) == before
        _reading_quiet(app_window, reader, title, asked)

    def test_shift_tab_to_a_retry_above_is_never_covered(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The observer's case in two real Shift+Tab traversals from Next.
        # (1) The Retry of a page above is revealed from below by the
        # existing reveal; where it lands against the top bar depends on
        # the platform's bar height (live: under it; offscreen: not
        # established), so only the rule is checked there. (2) The Retry
        # placed half under the top bar's measured geometry, wholly on
        # screen, before the traversal: the reveal leaves it there and
        # the top bar must be withheld.
        from PySide6.QtCore import Qt
        reader, title, _pointer_, _clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            failed=(6,))
        bar = _at_the_end(qtbot, reader)
        retry = reader._page_slots[6].retry_button()
        nxt = reader._next_footer_btn
        top, bottom = reader._top_bar, reader._bottom_bar
        assert not retry.isHidden()
        assert not _inside_viewport(reader, retry), _geometry(reader, retry)

        # (1) Revealed from below.
        _focus_quietly(qtbot, nxt)
        value = bar.value()
        _press(nxt, "Key_Backtab", Qt.KeyboardModifier.ShiftModifier)
        assert _focused() is retry
        assert bar.value() != value, _geometry(reader, retry)
        assert _inside_viewport(reader, retry), _geometry(reader, retry)
        assert _covered_by(reader, retry) == [], _geometry(reader, retry)
        # Each bar is withheld exactly when it lies over the Retry.
        assert top.isHidden() is _under(reader, retry, top), (
            _geometry(reader, retry))
        assert bottom.isHidden() is _under(reader, retry, bottom), (
            _geometry(reader, retry))
        _settle(qtbot, reader)

        # (2) Under the top band before the traversal.
        _focus_quietly(qtbot, nxt)
        placed = _place_at(reader, retry, _in_top_band(reader, retry))
        _settle(qtbot, reader)
        assert _under(reader, retry, top), (
            "precondition, the top band: " + _geometry(reader, retry))
        assert _inside_viewport(reader, retry), _geometry(reader, retry)
        revealed = _reveal_spy(reader, monkeypatch)
        _press(nxt, "Key_Backtab", Qt.KeyboardModifier.ShiftModifier)
        assert _focused() is retry
        assert len(revealed) == 1  # the existing reveal ran
        # It found the Retry on screen and left the view as it was, so
        # the Retry is still under the top bar.
        assert bar.value() == placed, _geometry(reader, retry)
        assert _under(reader, retry, top), _geometry(reader, retry)
        assert top.isHidden(), _geometry(reader, retry)
        assert not bottom.isHidden(), _geometry(reader, retry)
        assert _covered_by(reader, retry) == [], _geometry(reader, retry)
        assert _inside_viewport(reader, retry), _geometry(reader, retry)
        _reading_quiet(app_window, reader, title, asked)

    def test_paged_fit_retry_is_never_covered(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # A fitted failed page has no scroll range; its Retry sits at the
        # page's bottom, inside the bottom band.
        _broken_pages(monkeypatch, {"page000.jpg"})
        reader, title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=4, chapters=("1",))
        reader._fs_timer.stop()
        _clocked(reader, monkeypatch)
        asked = _tracker_spy(app_window, monkeypatch)
        retry = reader._page_slots[0].retry_button()
        assert not retry.isHidden()
        assert reader._scroll.verticalScrollBar().maximum() == 0
        reader._set_bars_shown(True)
        _focus(qtbot, _last_top(reader))
        _settle(qtbot, reader)
        revealed = _reveal_spy(reader, monkeypatch)
        before = _quiet_state(reader)
        with monkeypatch.context() as patch:
            calls = _request_spy(reader, patch)
            _press(_last_top(reader), "Key_Tab")
            assert calls == []
        assert len(revealed) == 1
        assert _quiet_state(reader) == before
        _withheld_bottom(reader, retry)
        _reading_quiet(app_window, reader, title, asked)

    def test_paged_panels_are_never_covered(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        reader, _title, _pointer_ = _fullscreen_reader(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            mode="single", pages=2, chapters=("1", "2", "3"), chapter="2")
        reader._fs_timer.stop()
        clock = _clocked(reader, monkeypatch)
        for _ in range(2):
            _key(reader, "Key_Right")
        assert reader._boundary == "end"

        def tab_to(target, backwards=False):
            if backwards:
                _press(_focused(), "Key_Backtab",
                       Qt.KeyboardModifier.ShiftModifier)
            else:
                _press(_focused(), "Key_Tab")
            assert _focused() is target
            for _ in range(2):  # the Tab's own event, then a tick
                assert _covered_by(reader, target) == [], (
                    _geometry(reader, target))
                if reader._scroll.widget().isAncestorOf(target):
                    assert _inside_viewport(reader, target), (
                        _geometry(reader, target))
                clock.advance(0.1)
                reader._fs_tick()

        reader._set_bars_shown(True)
        _focus(qtbot, _last_top(reader))
        tab_to(reader._next_footer_btn)
        tab_to(reader._back_panel_btn)
        tab_to(reader._next_footer_btn, backwards=True)
        assert reader._boundary == "end"
        _key(reader, "Key_Home")
        _key(reader, "Key_Left")
        assert reader._boundary == "start"
        reader._set_bars_shown(True)
        _focus(qtbot, _last_top(reader))
        tab_to(reader._prev_panel_btn)
        tab_to(_last_top(reader), backwards=True)
        assert reader._boundary == "start"

    def test_tab_on_into_a_bar_shows_and_pins_both(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        reader, _title, _pointer_, clock, _asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        back = self._back_at_the_end(qtbot, reader, monkeypatch)
        _press(back, "Key_Tab")
        assert _focused() is reader._progress_track
        assert _bars_shown(reader)
        for _ in range(50):  # 5 s with the pointer resting mid-page
            clock.advance(0.1)
            reader._fs_tick()
        assert _bars_shown(reader)
        _press(reader._progress_track, "Key_Backtab",
               Qt.KeyboardModifier.ShiftModifier)
        _withheld_bottom(reader, back)

    def test_the_pointer_gets_the_other_bar_only(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title, pointer, clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        back = self._back_at_the_end(qtbot, reader, monkeypatch)
        pointer.centre()
        clock.advance(2.0)
        reader._fs_tick()
        assert _bars_hidden(reader)  # timed out as usual
        before = _quiet_state(reader)
        with monkeypatch.context() as patch:
            calls = _request_spy(reader, patch)
            for y in (10, reader.height() - 10, reader.height() - 20,
                      reader.height() - 20):
                pointer.at(reader.width() // 2, y)
                clock.advance(0.1)
                reader._fs_tick()
                _withheld_bottom(reader, back)
            assert calls == []
        assert _quiet_state(reader) == before
        _reading_quiet(app_window, reader, title, asked)

    def test_the_bar_returns_when_focus_or_the_view_moves(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        reader, title, pointer, clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            failed=(3,))
        self._back_at_the_end(qtbot, reader, monkeypatch)
        pointer.at(reader.width() // 2, reader.height() - 10)
        clock.advance(0.1)
        reader._fs_tick()
        assert reader._bottom_bar.isHidden()
        # (a) Focus leaves the page area: both bars.
        reader.setFocus(Qt.FocusReason.OtherFocusReason)
        qtbot.waitUntil(reader.hasFocus, timeout=2000)
        clock.advance(0.1)
        reader._fs_tick()
        assert _bars_shown(reader)
        # (b) A focused Retry carried into the bottom band and out of it
        # again, by the reader's own scroll (no reading). The positions
        # come from the bars' measured geometry.
        retry = reader._page_slots[3].retry_button()
        _focus_quietly(qtbot, retry)
        in_band = _in_bottom_band(reader, retry)
        clear = _clear_of_bands(reader, retry)
        for y, covered in ((in_band, True), (clear, False),
                           (in_band, True)):
            _place_at(reader, retry, y)
            assert _under(reader, retry, reader._bottom_bar) is covered, (
                "precondition: " + _geometry(reader, retry))
            assert not _under(reader, retry, reader._top_bar), (
                _geometry(reader, retry))
            clock.advance(0.1)
            reader._fs_tick()
            assert _focused() is retry
            assert reader._bottom_bar.isHidden() is covered, (
                _geometry(reader, retry))
            assert not reader._top_bar.isHidden(), _geometry(reader, retry)
            assert _covered_by(reader, retry) == [], (
                _geometry(reader, retry))
        _settle(qtbot, reader)
        _reading_quiet(app_window, reader, title, asked)

    def test_pins_win_over_the_yield(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        reader, title, _pointer_, clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        back = self._back_at_the_end(qtbot, reader, monkeypatch)

        def tick():
            clock.advance(0.1)
            reader._fs_tick()

        # The page field: shown before it takes focus, both bars kept.
        _key(reader, "Key_G")
        entry = reader._page_entry
        assert reader._page_entry_open and entry.hasFocus()
        assert _bars_shown(reader)
        tick()
        assert _bars_shown(reader)
        QTest.keyClick(entry, Qt.Key.Key_Escape)
        assert not reader._page_entry_open
        assert _focused() is back
        tick()
        _withheld_bottom(reader, back)
        # The open menu.
        found = {}

        def inside(menu):
            tick()
            found["shown"] = _bars_shown(reader)
            _esc(menu)

        seen = _with_menu_open(qtbot, reader, reader._view_btn.showMenu,
                               inside)
        assert seen["closed"] and not seen["guard"]
        assert found == {"shown": True}
        _focus_quietly(qtbot, back)
        tick()
        _withheld_bottom(reader, back)
        # A held slider (its signals quiet: holding it is the point).
        slider = reader._progress_track
        slider.blockSignals(True)
        try:
            slider.setSliderDown(True)
            tick()
            assert _bars_shown(reader)
            slider.setSliderDown(False)
        finally:
            slider.blockSignals(False)
        tick()
        _withheld_bottom(reader, back)
        _reading_quiet(app_window, reader, title, asked)

    def test_a_resize_keeps_the_rule(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # The body changes size with Back focused: the series is a
        # MangaDex one (sample_manga), so its credit line is on screen
        # above the page area; hiding it gives the page area that line's
        # height. After the relayout Back is still on screen (a page-area
        # resize keeps the focused control in view), and the next tick
        # applies the bar rule to the new geometry.
        reader, title, _pointer_, clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        back = self._back_at_the_end(qtbot, reader, monkeypatch)
        top, bottom = reader._top_bar, reader._bottom_bar
        credit = reader._credit_label
        assert not credit.isHidden() and credit.text().startswith(
            "MangaDex"), (
            f"precondition, the credit line shown: {credit.text()!r} "
            f"hidden={credit.isHidden()}")
        credit_h = credit.height()
        assert credit_h > 0, f"credit line height {credit_h}"
        height = reader._scroll.viewport().height()
        reader._set_credit("")
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        assert credit.isHidden()
        assert reader._scroll.viewport().height() > height, (
            f"precondition, a resize (credit line {credit_h} px, viewport "
            f"was {height}): " + _geometry(reader, back))
        assert reader._fs_bars_shown  # the bars are still wanted
        clock.advance(0.1)
        reader._fs_tick()
        assert _focused() is back
        assert _inside_viewport(reader, back), _geometry(reader, back)
        # Each bar is withheld exactly when it lies over Back now.
        assert top.isHidden() is _under(reader, back, top), (
            _geometry(reader, back))
        assert bottom.isHidden() is _under(reader, back, bottom), (
            _geometry(reader, back))
        assert _covered_by(reader, back) == [], _geometry(reader, back)
        _reading_quiet(app_window, reader, title, asked)

    @pytest.mark.parametrize("key", ["Key_F", "Key_Escape"])
    def test_leaving_puts_both_bars_back(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, key):
        from PySide6.QtCore import QPoint, QRect
        reader, title, _pointer_, _clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        back = self._back_at_the_end(qtbot, reader, monkeypatch)
        _key(reader, key)
        _left(app_window, reader)
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        assert _focused() is back
        # The settled windowed layout shows the focused control (33 §1.1).
        assert _inside_viewport(reader, back), _geometry(reader, back)
        viewport = reader._scroll.viewport()
        area = QRect(viewport.mapTo(reader._chrome, QPoint(0, 0)),
                     viewport.size())
        # Docked bars sit beside the page area, never over it.
        for bar in (reader._top_bar, reader._bottom_bar):
            assert not bar.isHidden()
            assert not bar.geometry().intersects(area)
        _reading_quiet(app_window, reader, title, asked)

    def test_a_notice_ignores_a_withheld_bar(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Mid-strip (the end panel off screen, so only the bar term can
        # move the notice): a focused Retry in the bottom band, the
        # pointer at the top edge keeping the bars wanted.
        from PySide6.QtCore import Qt
        reader, _title, pointer, clock, _asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            failed=(3,))
        monkeypatch.setattr(reader, "HUD_MS", 60_000)
        hud, bar = reader._hud, reader._bottom_bar
        retry = reader._page_slots[3].retry_button()
        _focus_quietly(qtbot, retry)
        _place_at(reader, retry, _in_bottom_band(reader, retry))
        assert _under(reader, retry, bar), (
            "precondition, the bottom band: " + _geometry(reader, retry))
        assert not _under(reader, retry, reader._top_bar), (
            _geometry(reader, retry))
        assert not _inside_viewport(reader, reader._end_panel)
        pointer.at(reader.width() // 2, 10)
        clock.advance(0.1)
        reader._fs_tick()
        assert bar.isHidden() and not reader._top_bar.isHidden()
        reader._show_hud("Notice")
        # The withheld bar is not cleared (its inset term stays out), and
        # the notice does not lie at gap 24 over the focused Retry (the
        # defect of 33 §1.2): it sits directly above it.
        assert reader._hud_inset() == 24
        cover = _slot_rect(reader, retry)
        assert not hud.isHidden(), _geometry(reader, retry)
        assert not hud.geometry().intersects(cover), (
            f"notice={hud.geometry().getRect()} retry±2={cover.getRect()}")
        assert hud.y() + hud.height() == cover.top()
        with monkeypatch.context() as patch:
            starts = _timer_starts(reader, patch)
            reader.setFocus(Qt.FocusReason.OtherFocusReason)
            qtbot.waitUntil(reader.hasFocus, timeout=2000)
            clock.advance(0.1)
            reader._fs_tick()
            assert not bar.isHidden()  # focus left: the bar is back
            assert _hud_gaps(reader)[1] == 24 + bar.height()
            assert starts == []
        assert hud.isVisible() and hud.text() == "Notice"


# ── The focused page control stays on screen through a resize ───────────
#
# A page-area resize (leaving or entering fullscreen, the window, the
# credit line) holds the top of the view. A page control with keyboard
# focus that was wholly on screen before is shown again afterwards, by the
# existing Tab reveal (the reader's own movement, never reading). With
# focus elsewhere, or on a control already off screen, the held position
# is exactly as before. Every resize and overlap below is measured.


def _content_bottom(reader, widget):
    """*widget*'s bottom edge in the page content's coordinates."""
    from PySide6.QtCore import QPoint
    return (widget.mapTo(reader._scroll.widget(), QPoint(0, 0)).y()
            + widget.height())


def _windowed_strip(app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
                    failed=()):
    """Continuous, 8 pages taller than the window, chapters 1–2, windowed
    and active, every page delivered."""
    reader, title = _open_reader(app_window, qapp, qtbot, tmp_path, manga,
                                 mode="continuous", pages=8,
                                 chapters=("1", "2"))
    _activate(app_window, qtbot)
    _settle(qtbot, reader)
    asked = _tracker_spy(app_window, monkeypatch)
    if failed:
        _fail(reader, *failed)
    return reader, title, asked


class TestFocusStaysOnScreen:
    _strip = TestFocusNeverUnderTheBars._strip
    _back_at_the_end = TestFocusNeverUnderTheBars._back_at_the_end

    def _leave_and_check(self, app_window, qtbot, reader, widget, key,
                         monkeypatch):
        """Leave fullscreen with *widget* focused and on screen; the page
        area shrinks (measured) and the held top alone would leave it
        below (computed from the new layout); it is on screen after."""
        from PySide6.QtCore import QPoint
        scroll = reader._scroll
        assert _focused() is widget
        assert _inside_viewport(reader, widget), _geometry(reader, widget)
        before_h = scroll.viewport().height()
        anchor = _top_anchor(reader)
        revealed = _reveal_spy(reader, monkeypatch)
        _key(reader, key)
        _left(app_window, reader)
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        after_h = scroll.viewport().height()
        assert after_h < before_h, (
            f"precondition, a shrink ({before_h} → {after_h}): "
            + _geometry(reader, widget))
        held = reader._anchor_y(anchor)
        assert _content_bottom(reader, widget) > held + after_h, (
            f"precondition, the held top {held} hides it: "
            + _geometry(reader, widget))
        assert _focused() is widget
        assert _inside_viewport(reader, widget), _geometry(reader, widget)
        vbar = scroll.verticalScrollBar()
        assert vbar.value() > held, _geometry(reader, widget)
        bottom = (widget.mapTo(scroll.viewport(), QPoint(0, 0)).y()
                  + widget.height())
        # Qt's reveal: the least scroll plus its 50 px margin.
        assert (after_h - bottom <= 52
                or vbar.value() == vbar.maximum()), (
            _geometry(reader, widget))
        # Revealed by the resize path, and only this control. The bars'
        # dock and the window manager's size may settle as one burst or
        # two, so once or twice.
        assert revealed and all(w is widget for w in revealed), revealed

    @pytest.mark.parametrize("key", ["Key_F", "Key_Escape"])
    def test_leaving_keeps_focused_back_on_screen(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, key):
        reader, title, _pointer_, _clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        back = self._back_at_the_end(qtbot, reader, monkeypatch)
        self._leave_and_check(app_window, qtbot, reader, back, key,
                              monkeypatch)
        _reading_quiet(app_window, reader, title, asked)

    def test_leaving_keeps_a_focused_retry_on_screen(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # 33 §1.1, the mid-strip case.
        reader, title, _pointer_, _clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            failed=(3,))
        retry = reader._page_slots[3].retry_button()
        _focus_quietly(qtbot, retry)
        _place_at(reader, retry, _in_bottom_band(reader, retry))
        _settle(qtbot, reader)
        assert not _inside_viewport(reader, reader._end_panel)
        self._leave_and_check(app_window, qtbot, reader, retry,
                              "Key_Escape", monkeypatch)
        _reading_quiet(app_window, reader, title, asked)

    def test_a_shrinking_page_area_keeps_it_windowed(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # No window manager: the credit line (shown for this MangaDex
        # series) is hidden, then shown again with Retry focused low.
        reader, title, asked = _windowed_strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            failed=(3,))
        scroll = reader._scroll
        credit = reader._credit_label
        assert not credit.isHidden() and credit.text().startswith(
            "MangaDex"), (
            f"precondition, the credit line shown: {credit.text()!r} "
            f"hidden={credit.isHidden()}")
        text, credit_h = credit.text(), credit.height()
        assert credit_h > 0
        shown_h = scroll.viewport().height()
        reader._set_credit("")
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        grown_h = scroll.viewport().height()
        assert credit.isHidden() and grown_h > shown_h, (
            f"precondition, a growth ({shown_h} → {grown_h})")
        retry = reader._page_slots[3].retry_button()
        _focus_quietly(qtbot, retry)
        _place_at(reader, retry, grown_h - retry.height() - 2)
        _settle(qtbot, reader)
        assert _inside_viewport(reader, retry), _geometry(reader, retry)
        anchor = _top_anchor(reader)
        revealed = _reveal_spy(reader, monkeypatch)
        reader._set_credit(text)
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        after_h = scroll.viewport().height()
        assert not credit.isHidden() and after_h < grown_h, (
            f"precondition, a shrink ({grown_h} → {after_h})")
        held = reader._anchor_y(anchor)
        assert _content_bottom(reader, retry) > held + after_h, (
            f"precondition, the held top {held} hides it: "
            + _geometry(reader, retry))
        assert _focused() is retry
        assert _inside_viewport(reader, retry), _geometry(reader, retry)
        assert revealed and all(w is retry for w in revealed), revealed
        _reading_quiet(app_window, reader, title, asked)

    @pytest.mark.parametrize("key", ["Key_F", "Key_Escape"])
    def test_focus_on_the_page_holds_the_position(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, key):
        from PySide6.QtCore import Qt
        reader, title, _pointer_, _clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        vbar = reader._scroll.verticalScrollBar()
        with reader._own_scroll():
            vbar.setValue(vbar.maximum() // 2)
        _settle(qtbot, reader)
        reader.setFocus(Qt.FocusReason.OtherFocusReason)
        qtbot.waitUntil(reader.hasFocus, timeout=2000)
        before = _top_anchor(reader)
        revealed = _reveal_spy(reader, monkeypatch)
        _key(reader, key)
        _left(app_window, reader)
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        _same_place(reader, before, _top_anchor(reader))
        assert revealed == []
        _reading_quiet(app_window, reader, title, asked)

    def test_a_control_scrolled_away_is_not_brought_back(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        from PySide6.QtCore import QPoint
        reader, title, _pointer_, _clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch,
            failed=(3,))
        retry = reader._page_slots[3].retry_button()
        _focus_quietly(qtbot, retry)
        # Wholly above the viewport.
        _place_at(reader, retry, -retry.height() - 50)
        _settle(qtbot, reader)
        assert (retry.mapTo(reader._scroll.viewport(), QPoint(0, 0)).y()
                + retry.height() < 0), _geometry(reader, retry)
        before = _top_anchor(reader)
        revealed = _reveal_spy(reader, monkeypatch)
        _key(reader, "Key_Escape")
        _left(app_window, reader)
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)
        assert _focused() is retry
        _same_place(reader, before, _top_anchor(reader))
        assert revealed == []
        assert not _inside_viewport(reader, retry)
        _reading_quiet(app_window, reader, title, asked)

    def test_a_waiting_resume_position_wins(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _title, _pointer_, _clock, _asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        back = self._back_at_the_end(qtbot, reader, monkeypatch)
        # Back focused but below the view, so a reveal would scroll.
        _place_at(reader, back, reader._scroll.viewport().height() + 10)
        _settle(qtbot, reader)
        assert not _inside_viewport(reader, back), _geometry(reader, back)
        vbar = reader._scroll.verticalScrollBar()
        value = vbar.value()
        revealed = _reveal_spy(reader, monkeypatch)
        reader._pending_anchor = reader._capture_anchor()
        reader._pending_is_restore = True
        try:
            reader._keep_on_screen(back)
        finally:
            reader._pending_anchor = None
            reader._pending_is_restore = False
        assert revealed == [] and vbar.value() == value
        # Without one waiting, the same call shows Back.
        reader._keep_on_screen(back)
        assert revealed == [back]
        assert _inside_viewport(reader, back), _geometry(reader, back)

    def test_nothing_is_revealed_after_leaving_the_reader(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, title, _pointer_, _clock, asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        self._back_at_the_end(qtbot, reader, monkeypatch)
        revealed = _reveal_spy(reader, monkeypatch)
        app_window.show_page("detail", manga=sample_manga)
        qtbot.wait(reader.RESIZE_DEBOUNCE_MS * 3)
        assert not reader._relayout_timer.isActive()
        assert revealed == []
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == []

    def test_nothing_is_revealed_after_the_app_closed(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Run alone (an accepted close). The relayout after the close is
        # existing behaviour; only the new reveal is checked here.
        reader, _title, _pointer_, _clock, _asked = self._strip(
            app_window, qapp, qtbot, tmp_path, sample_manga, monkeypatch)
        self._back_at_the_end(qtbot, reader, monkeypatch)
        revealed = _reveal_spy(reader, monkeypatch)
        assert app_window.close()
        qtbot.wait(reader.RESIZE_DEBOUNCE_MS * 3)
        assert reader._autosave_closed
        assert revealed == []
        assert reader._focused_control_on_screen() is None


# ── The notice never lies over the focused page control ─────────────────


class TestNoticeClearOfFocus:
    _strip = TestFocusNeverUnderTheBars._strip

    def _open(self, app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
              mode):
        """A continuous strip with page 4 failed, fullscreen (poll
        stopped, clock frozen) or windowed; long notices."""
        if mode == "fullscreen":
            reader, _title, _pointer_, clock, _asked = self._strip(
                app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
                failed=(3,))
        else:
            reader, _title, _asked = _windowed_strip(
                app_window, qapp, qtbot, tmp_path, manga, monkeypatch,
                failed=(3,))
            clock = None
        monkeypatch.setattr(reader, "HUD_MS", 60_000)
        return reader, clock

    def _retry_under_the_notice(self, qtbot, reader):
        """Notice on with focus on the page; Retry scrolled (our own
        movement) so its rectangle ±2 overlaps the notice on both axes.
        Returns (Retry, the notice's rectangle)."""
        from PySide6.QtCore import Qt
        reader.setFocus(Qt.FocusReason.OtherFocusReason)
        qtbot.waitUntil(reader.hasFocus, timeout=2000)
        hud, slot = reader._hud, reader._body_slot
        reader._show_hud("Notice")
        assert not hud.isHidden()
        usual = hud.geometry()
        retry = reader._page_slots[3].retry_button()
        viewport = reader._scroll.viewport()
        top = viewport.mapFrom(slot, usual.topLeft()).y()
        _place_at(reader, retry,
                  top + (usual.height() - retry.height()) // 2)
        cover = _slot_rect(reader, retry)
        assert cover.intersects(usual), (
            f"precondition: notice={usual.getRect()} "
            f"retry±2={cover.getRect()}")
        assert not _inside_viewport(reader, reader._end_panel)
        return retry, usual

    @pytest.mark.parametrize("mode", ["fullscreen", "windowed"])
    def test_the_notice_goes_above_the_focused_control(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, mode):
        from PySide6.QtCore import Qt
        reader, clock = self._open(app_window, qapp, qtbot, tmp_path,
                                   sample_manga, monkeypatch, mode)
        hud = reader._hud
        retry, usual = self._retry_under_the_notice(qtbot, reader)
        with monkeypatch.context() as patch:
            starts = _timer_starts(reader, patch)
            _focus_quietly(qtbot, retry)
            if clock is not None:
                clock.advance(0.1)
                reader._fs_tick()
            reader._follow_hud()

            def directly_above():
                cover = _slot_rect(reader, retry)
                assert not hud.isHidden() and hud.text() == "Notice"
                assert not hud.geometry().intersects(cover), (
                    f"notice={hud.geometry().getRect()} "
                    f"retry±2={cover.getRect()}")
                assert hud.y() + hud.height() == cover.top()
                assert hud.x() == usual.x()

            directly_above()
            if clock is not None:
                assert _covered_by(reader, retry) == []
            vbar = reader._scroll.verticalScrollBar()
            with reader._own_scroll():
                vbar.setValue(vbar.value() + 20)
            reader._follow_hud()
            directly_above()
            # Focus back on the page: the usual place again.
            reader.setFocus(Qt.FocusReason.OtherFocusReason)
            qtbot.waitUntil(reader.hasFocus, timeout=2000)
            reader._follow_hud()
            centre, bottom = _hud_gaps(reader)
            assert centre <= 1 and bottom == reader._hud_inset()
            assert starts == []
        assert reader._hud_timer.isActive()

    def test_the_follow_timer_moves_it_without_a_call(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        reader, _clock = self._open(app_window, qapp, qtbot, tmp_path,
                                    sample_manga, monkeypatch, "windowed")
        hud = reader._hud
        retry, _usual = self._retry_under_the_notice(qtbot, reader)
        _focus_quietly(qtbot, retry)
        qtbot.waitUntil(
            lambda: not hud.geometry().intersects(
                _slot_rect(reader, retry)), timeout=2000)
        assert reader._hud_follow_timer.isActive()
        assert reader._hud_follow_timer.interval() == reader.HUD_FOLLOW_MS
        reader._hide_hud()
        assert not reader._hud_timer.isActive()
        assert not reader._hud_follow_timer.isActive()

    @pytest.mark.parametrize("mode", ["fullscreen", "windowed"])
    def test_tab_places_the_notice_in_the_same_event(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch, mode):
        reader, _clock = self._open(app_window, qapp, qtbot, tmp_path,
                                    sample_manga, monkeypatch, mode)
        # The scroll to the end runs before the notice is shown (a scroll
        # disarms, though this notice is not the arming's); at the
        # maximum Tab's reveal of Back cannot scroll.
        hud = reader._hud
        vbar = _at_the_end(qtbot, reader)
        nxt, back = reader._next_footer_btn, reader._back_panel_btn
        _focus_quietly(qtbot, nxt)
        reader._show_hud("Notice")
        assert not hud.isHidden() and hud.text() == "Notice"
        assert reader._hud_timer.isActive()
        assert reader._hud_follow_timer.isActive()
        records = []
        real = reader._follow_hud
        with monkeypatch.context() as patch:
            patch.setattr(reader, "_follow_hud",
                          lambda: (records.append(_focused()), real())[1])
            starts = _timer_starts(reader, patch)
            _press(nxt, "Key_Tab")
            assert _focused() is back
            assert vbar.value() == vbar.maximum()
            assert records and records[-1] is back
            assert starts == []
        # Still on, shown and clear of Back.
        assert not hud.isHidden() and hud.text() == "Notice", (
            f"notice={hud.geometry().getRect()} "
            + _geometry(reader, back))
        assert reader._hud_timer.isActive()
        assert reader._hud_follow_timer.isActive()
        assert not hud.geometry().intersects(_slot_rect(reader, back)), (
            f"notice={hud.geometry().getRect()} "
            f"back±2={_slot_rect(reader, back).getRect()}")

    def test_a_notice_with_no_room_waits_and_returns(
            self, app_window, qapp, qtbot, tmp_path, sample_manga,
            monkeypatch):
        # Seam, stated: the notice's usual place is pushed to the 12 px
        # limit (_hud_inset patched to the body's height), so "directly
        # above" the control under it has no room.
        #
        # Order matters: any scroll runs _on_scroll, which disarms, and
        # disarming ends an arming notice (by design). So the Retry is
        # put in place by scrolling *before* the notice exists; after the
        # notice is shown and marked as the arming's, only focus changes
        # and placements happen (neither scrolls nor disarms).
        from PySide6.QtCore import QPoint, Qt
        reader, _clock = self._open(app_window, qapp, qtbot, tmp_path,
                                    sample_manga, monkeypatch, "windowed")
        hud, slot = reader._hud, reader._body_slot
        monkeypatch.setattr(reader, "_hud_inset", lambda: slot.height())
        retry = reader._page_slots[3].retry_button()
        viewport = reader._scroll.viewport()
        # The Retry's top 14 px into the body: a notice at the 12 px limit
        # starts above it and overlaps it, whatever the notice's height.
        _place_at(reader, retry,
                  viewport.mapFrom(slot, QPoint(0, 14)).y())
        _settle(qtbot, reader)

        def where():
            return (f"notice={hud.geometry().getRect()} "
                    f"hidden={hud.isHidden()} "
                    f"retry±2={_slot_rect(reader, retry).getRect()} "
                    + _geometry(reader, retry))

        # Shown with focus on the page: visible at the limit, both timers
        # on, marked as the arming's.
        reader.setFocus(Qt.FocusReason.OtherFocusReason)
        qtbot.waitUntil(reader.hasFocus, timeout=2000)
        reader._show_hud("Press again for Chapter 2")
        reader._hud_arming = True
        reader._armed_at = 1000.0
        assert not hud.isHidden() and hud.y() == 12, where()
        assert reader._hud_timer.isActive()
        assert reader._hud_follow_timer.isActive()
        assert _slot_rect(reader, retry).intersects(hud.geometry()), (
            "precondition, the notice over the Retry: " + where())
        with monkeypatch.context() as patch:
            starts = _timer_starts(reader, patch)
            # Focus to the Retry under it (no scroll, no Tab reveal): no
            # room above it, so the notice is not shown for now.
            _focus_quietly(qtbot, retry)
            reader._follow_hud()
            assert hud.isHidden(), where()
            assert reader._hud_timer.isActive()
            assert reader._hud_follow_timer.isActive()
            assert hud.text() == "Press again for Chapter 2"
            assert reader._hud_arming and reader._armed_at == 1000.0
            # Focus back on the page: room again, shown at its place.
            reader.setFocus(Qt.FocusReason.OtherFocusReason)
            qtbot.waitUntil(reader.hasFocus, timeout=2000)
            reader._follow_hud()
            assert not hud.isHidden() and hud.y() == 12, where()
            assert hud.text() == "Press again for Chapter 2"
            assert reader._hud_timer.isActive()
            assert reader._hud_follow_timer.isActive()
            assert reader._hud_arming and reader._armed_at == 1000.0
            assert starts == []  # its time was never started again
        reader._disarm()
        assert hud.isHidden()
        assert not reader._hud_timer.isActive()
        assert not reader._hud_follow_timer.isActive()
