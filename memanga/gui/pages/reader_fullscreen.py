"""
Reader fullscreen for ReaderPage: the window without the sidebar and the
offline banner, the reader's two bars floating over the page (shown near
the window's edges, while one of their controls is in use, or for Tab;
a bar that would lie over the page control with keyboard focus is
withheld), the cursor hidden while the pointer rests on the page, and
the one way out every route takes.
"""

from typing import Optional

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtWidgets import QApplication

from .. import theme as T


class _BarPlacer(QObject):
    """Resize filter on the reader's chrome: in fullscreen the floating
    bars follow its width and its bottom edge. Never consumes the
    event."""

    def __init__(self, reader):
        super().__init__(reader)
        self._reader = reader

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.Resize
                and self._reader._fullscreen):
            self._reader._place_bars()
        return False


class ReaderFullscreenMixin:
    """Fullscreen state, floating bars, pointer poll and cursor.

    ReaderPage initialises the state used here (``_fullscreen``,
    ``_fs_bars_shown``, ``_fs_wanted_at``, ``_fs_pointer_at``,
    ``_fs_last_pos``, ``_fs_cursor_hidden``, ``_fs_cursor_on``,
    ``_pointer_pos``, ``_fs_timer``, ``_fs_placer``, ``_hud_fullscreen``)
    and provides the chrome (``_chrome``, ``_top_bar``, ``_bottom_bar``,
    ``_body_slot``, ``_view_menu``, ``_progress_track``,
    ``_fullscreen_btn``), ``_close_page_entry``, ``_idle_cursor``,
    ``_show_hud``, ``_hide_hud``, ``_follow_hud``, ``_page_focus_rect``
    and ``_clock``.

    Fullscreen lives in memory only. Showing or hiding the bars changes
    no layout: while floating they are in no layout, so the page area
    keeps its size and nothing is laid out, scrolled or decoded. Entering
    and leaving resize the page area once each, through the reader's
    usual relayout. While a control in the page area has keyboard focus,
    the bar that would lie over it is withheld (computed each time, never
    stored); the other bar behaves as usual, and a pinned bar is shown."""

    # The pointer poll, the edge band that wants the bars, how long the
    # bars stay after they were last wanted and how long the pointer
    # rests on the page before the cursor hides.
    FS_POLL_MS = 100
    FS_EDGE_PX = 48
    FS_BARS_HIDE_S = 1.5
    FS_CURSOR_HIDE_S = 2.5
    FS_NOTICE = "Fullscreen. Esc to leave."
    # Room kept around the focused page control (its focus ring included).
    FS_FOCUS_CLEAR_PX = 2

    # ── Entering and leaving ──────────────────────────────────────────

    def _toggle_fullscreen(self):
        """F, F11 and the toolbar button."""
        if self._fullscreen:
            self._leave_fullscreen()
        else:
            self._enter_fullscreen()
        # A click toggles the checkable button by itself: the state
        # decides, also when entering was not possible.
        self._refresh_fullscreen_button()

    def _enter_fullscreen(self):
        """The window goes fullscreen without the sidebar and the
        banner; the bars float over the page, hidden unless wanted."""
        if (self._fullscreen or self._chrome is None
                or not self.isVisible()):
            return
        self._close_page_entry(commit=False)
        self._fullscreen = True
        layout = self._chrome.layout()
        layout.removeWidget(self._top_bar)
        layout.removeWidget(self._bottom_bar)
        app = getattr(self.app, "set_reader_fullscreen", None)
        if app is not None:
            app(True)
        self._place_bars()
        now = self._clock()
        self._fs_pointer_at = now
        self._fs_wanted_at = now
        self._fs_last_pos = None
        self._set_bars_shown(self._bars_pinned())
        self._fs_timer.start()
        self._refresh_fullscreen_button()
        # Placed for the body as it is now; the window manager may apply
        # the fullscreen size later, and the notice follows the body's
        # resize then (_HudPlacer).
        self._show_hud(self.FS_NOTICE)
        self._hud_fullscreen = True

    def _leave_fullscreen(self):
        """The one way out (F, F11, the button, Esc, leaving the reader,
        closing the app, the window manager): cursor shown, bars back in
        the layout and shown, the window as before. Does nothing when
        not in fullscreen."""
        if not self._fullscreen:
            return
        self._fullscreen = False  # first: a nested call does nothing
        self._fs_timer.stop()
        self._set_cursor_hidden(False)
        # The entry notice ends with fullscreen; another notice on screen
        # stays, and follows the body's resize to its windowed place.
        if self._hud_fullscreen:
            self._hide_hud()
        try:
            layout = self._chrome.layout()
            layout.insertWidget(0, self._top_bar)
            layout.addWidget(self._bottom_bar)
            self._top_bar.show()
            self._bottom_bar.show()
        except RuntimeError:
            pass  # the reader is being torn down
        self._fs_bars_shown = False
        self._refresh_fullscreen_button()
        app = getattr(self.app, "set_reader_fullscreen", None)
        if app is not None:
            app(False)

    def _refresh_fullscreen_button(self):
        """The button's checked state and icon follow the state."""
        if self._chrome is None:
            return
        from ..assets.icons import icon as _ic
        try:
            button = self._fullscreen_btn
            button.setChecked(self._fullscreen)
            name = "fullscreen_exit" if self._fullscreen else "fullscreen"
            button.setIcon(_ic(name, T.tokens()["text.t_2"],
                               self.ICON_SIZE))
        except RuntimeError:
            pass

    # ── Floating bars ─────────────────────────────────────────────────

    def _place_bars(self):
        """Top bar at the chrome's top edge, bottom bar at its bottom
        edge, full width, at their own heights."""
        chrome = self._chrome
        if chrome is None or not self._fullscreen:
            return
        try:
            width = chrome.width()
            top_h = self._top_bar.sizeHint().height()
            bottom_h = self._bottom_bar.sizeHint().height()
            self._top_bar.setGeometry(0, 0, width, top_h)
            self._bottom_bar.setGeometry(0, chrome.height() - bottom_h,
                                         width, bottom_h)
            self._top_bar.raise_()
            self._bottom_bar.raise_()
        except RuntimeError:
            pass

    def _set_bars_shown(self, shown: bool):
        """Show or hide the bars. The only place that hides them: it
        refuses while they are pinned. Shown bars still withhold the one
        that would lie over the focused page control (_apply_bars).
        Changes no size."""
        if not self._fullscreen:
            return
        shown = bool(shown)
        if not shown and self._bars_pinned():
            return
        self._fs_bars_shown = shown
        self._apply_bars()

    def _focus_cover(self) -> Optional[QRect]:
        """Chrome rectangle of the page-area control with keyboard focus,
        with clearance; None when there is none or a bar is in use
        (pinned)."""
        if self._chrome is None or self._bars_pinned():
            return None
        return self._page_focus_rect(self._chrome)

    def _apply_bars(self, force: bool = False):
        """Each bar is visible when the bars are shown and it would not
        lie over the focused page control; *force* shows both (a Tab
        traversal, whose bar controls must be Tab stops). Shows and hides
        only; a notice on screen follows the bottom bar."""
        if not self._fullscreen or self._chrome is None:
            return
        try:
            cover = (None if force or not self._fs_bars_shown
                     else self._focus_cover())
            bottom_was_hidden = self._bottom_bar.isHidden()
            for bar in (self._top_bar, self._bottom_bar):
                show = self._fs_bars_shown and not (
                    cover is not None and cover.intersects(bar.geometry()))
                if bar.isHidden() == show:
                    bar.setVisible(show)
                if show:
                    bar.raise_()
            moved = self._bottom_bar.isHidden() != bottom_was_hidden
        except RuntimeError:
            return
        if moved:
            # A notice on screen clears the bottom bar while it is shown.
            self._follow_hud()

    def _bars_pinned(self) -> bool:
        """A bar is in use: focus on one of its controls, the View
        options menu open, the page field open, the slider held, or a
        chapter that cannot be opened (the bars are its only controls)."""
        if self._chrome is None:
            return False
        try:
            focus = self.window().focusWidget()
            if focus is not None and (self._top_bar.isAncestorOf(focus)
                                      or self._bottom_bar.isAncestorOf(
                                          focus)):
                return True
            return bool(self._view_menu.isVisible()
                        or self._page_entry_open
                        or self._progress_track.isSliderDown()
                        or self._open_state == "failed")
        except RuntimeError:
            return False

    def _pointer_over_bar(self, pos) -> bool:
        """*pos* (reader coordinates) is over a shown bar."""
        try:
            point = self._chrome.mapFrom(self, pos)
            return any(bar.isVisible() and bar.geometry().contains(point)
                       for bar in (self._top_bar, self._bottom_bar))
        except RuntimeError:
            return False

    def focusNextPrevChild(self, next):
        """Tab and Shift+Tab in fullscreen show both bars first (hidden
        widgets are no Tab stops), move focus as usual, then withhold the
        bar that lies over a page control that got focus, in the same
        event. A notice that is on is placed again for the new focus in
        the same event, windowed too. Makes no widget."""
        if not self._fullscreen:
            try:
                return super().focusNextPrevChild(next)
            finally:
                self._follow_hud()
        self._fs_wanted_at = self._clock()
        self._fs_bars_shown = True
        self._apply_bars(force=True)
        try:
            return super().focusNextPrevChild(next)
        finally:
            self._apply_bars()
            self._follow_hud()

    # ── Pointer poll and cursor ───────────────────────────────────────

    def _fs_tick(self):
        """Every FS_POLL_MS in fullscreen: show the bars while wanted,
        hide them FS_BARS_HIDE_S after, and hide the cursor while the
        pointer rests on the page. Shows, hides and sets a cursor;
        nothing else."""
        if not self._fullscreen:
            self._fs_timer.stop()
            return
        now = self._clock()
        try:
            pos = self.mapFromGlobal(self._pointer_pos())
            inside = self.rect().contains(pos)
            height = self.height()
        except RuntimeError:
            return
        moved = pos != self._fs_last_pos
        self._fs_last_pos = pos
        if moved:
            self._fs_pointer_at = now
        over_bar = self._fs_bars_shown and self._pointer_over_bar(pos)
        edge = self.FS_EDGE_PX
        wanted = (self._bars_pinned() or over_bar
                  or (inside and (pos.y() < edge
                                  or pos.y() >= height - edge)))
        if wanted:
            self._fs_wanted_at = now
            self._set_bars_shown(True)
        elif (self._fs_bars_shown
              and now - self._fs_wanted_at >= self.FS_BARS_HIDE_S):
            self._set_bars_shown(False)
        else:
            # Lingering or unchanged: the focused page control may have
            # moved under a bar (scroll, resize, a focus restore).
            self._apply_bars()
        self._set_cursor_hidden(
            self.window().isActiveWindow() and inside and not over_bar
            and not moved
            and now - self._fs_pointer_at >= self.FS_CURSOR_HIDE_S
            and not self._view_menu.isVisible()
            and QApplication.mouseButtons() == Qt.MouseButton.NoButton
            and self._pointer_in_body(pos))

    def _pointer_in_body(self, pos) -> bool:
        try:
            slot = self._body_slot
            return slot.rect().contains(slot.mapFrom(self, pos))
        except RuntimeError:
            return False

    def _cursor_target(self):
        """The widget whose cursor the page shows: the page area's
        viewport, or the body itself when it is a message."""
        try:
            if self._scroll is not None:
                return self._scroll.viewport()
            return self._content
        except RuntimeError:
            return None

    def _set_cursor_hidden(self, hidden: bool):
        """Blank cursor on the page while *hidden*. The page area takes
        it through _idle_cursor (so a range change keeps it); a message
        body gets it directly. No override cursor."""
        hidden = bool(hidden)
        target = self._cursor_target()
        if hidden == self._fs_cursor_hidden and target is self._fs_cursor_on:
            return
        self._fs_cursor_hidden = hidden
        self._fs_cursor_on = target
        if target is None:
            return
        try:
            if self._scroll is not None:
                target.setCursor(self._idle_cursor())
            elif hidden:
                target.setCursor(Qt.CursorShape.BlankCursor)
            else:
                target.unsetCursor()
        except RuntimeError:
            pass
