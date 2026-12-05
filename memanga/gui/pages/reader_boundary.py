"""
Reader page turning and the chapter boundary for ReaderPage: the one
paged turn every input goes through, the end and start panels, the
second key press that crosses into the next or previous chapter, and the
continuous "press again" arming at the bottom of the strip.
"""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from .. import theme as T
from . import reader_layout as rl

# Input classes. A key press that is not auto-repeat may show a panel and,
# as a second press, cross; an auto-repeated one never does either; a
# pointer input (wheel turn, zone click, mouse Back/Forward) may show a
# panel but never crosses.
KEY = "key"
REPEAT = "repeat"
POINTER = "pointer"

TAB_REASONS = (Qt.FocusReason.TabFocusReason,
               Qt.FocusReason.BacktabFocusReason)


class _StripFocusReveal(QObject):
    """Filter on the Tab stops inside the page area (panel and Retry
    buttons): one that gets focus from Tab or Shift+Tab, also from the
    bars outside the area, is brought into view, so the focus ring is
    always on screen. Focus for any other reason moves nothing. Never
    consumes the event."""

    def __init__(self, reader):
        super().__init__(reader)
        self._reader = reader

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.FocusIn
                and event.reason() in TAB_REASONS):
            self._reader._reveal_focused(obj)
        return False


class ReaderBoundaryMixin:
    """Paged turns, chapter panels and the chapter-crossing rules.

    ReaderPage initialises the state used here (``_boundary``,
    ``_boundary_at``, ``_armed_at`` and the panel handles) and provides
    ``_go_to_view``, ``_rebuild_page_widgets``, ``_update_progress_display``,
    ``_navigation_neighbor``, ``_go_next_chapter``, ``_go_prev_chapter``,
    ``_show_hud`` and ``_clock``.

    Paged boundary state: None, ``"start"`` or ``"end"``. While it is set
    the body shows that panel instead of the view; the current page, the
    progress and the saved position stay those of the adjacent view. It
    lives in memory only."""

    # A crossing key press must come this long after the panel was shown
    # (or the strip was armed), so a burst of presses never crosses.
    CROSS_DWELL_S = 0.4
    # Continuous: how long the "press again" arming lasts.
    ARM_WINDOW_S = 3.0
    # Space / Page Down / Page Up move this share of the viewport.
    SMART_STEP = 0.85
    SMART_STEP_MIN_PX = 40

    # ── Turning (paged) ───────────────────────────────────────────────

    def _page_step(self, direction: int, source: str = KEY,
                   land_bottom: bool = False):
        """Turn one view in *direction* (+1 towards the end of the
        chapter) for an input of class *source*. A backward turn with
        *land_bottom* (Page Up, Shift+Space, the wheel) shows the new
        view from its bottom. At the chapter's edges this shows the end
        or start panel, and a second, separate key press on it crosses.
        Never marks the chapter read except as before: a forward turn
        that arrives on the last view, or forward on the last view."""
        if self._view_mode not in self.PAGED_MODES or not self._views:
            return
        boundary = self._boundary
        if boundary is not None:
            towards_chapter = (direction < 0 if boundary == "end"
                               else direction > 0)
            if towards_chapter:
                self._leave_boundary(land_bottom)
            elif (source == KEY and self._clock() - self._boundary_at
                  >= self.CROSS_DWELL_S):
                self._cross(direction)
            return
        index = rl.view_index(self._views, self._current_page)
        last = len(self._views) - 1
        if direction > 0 and index == last:
            # Forward on the last view: the reader is done with it, even
            # when a layout switch or a restore brought it here.
            self._update_progress_display()
            if source != REPEAT and self._read_marked:
                self._enter_boundary("end")
            return
        if direction < 0 and index == 0:
            if (source != REPEAT
                    and self._navigation_neighbor(-1) is not None):
                self._enter_boundary("start")
            return
        self._go_to_view(rl.step_view(self._views, index, direction),
                         land_bottom=land_bottom)

    def _smart_page(self, direction: int, source: str):
        """Space / Page Down (+1), Shift+Space / Page Up (-1) in paged:
        scroll the page by most of a screen while it can still scroll
        that way, else turn (backward lands at the bottom)."""
        scroll = self._scroll
        if self._boundary is None and scroll is not None:
            try:
                bar = scroll.verticalScrollBar()
                step = self._smart_step(bar)
                if direction > 0 and bar.value() < bar.maximum():
                    bar.setValue(bar.value() + step)
                    return
                if direction < 0 and bar.value() > bar.minimum():
                    bar.setValue(bar.value() - step)
                    return
            except RuntimeError:
                return
        self._page_step(direction, source, land_bottom=direction < 0)

    def _smart_step(self, bar) -> int:
        return max(self.SMART_STEP_MIN_PX,
                   int(bar.pageStep() * self.SMART_STEP))

    def _place_reading_corner(self, bottom: bool = False):
        """A paged view starts at its reading corner: the top (the bottom
        with *bottom*), and the left edge, or the right edge under right
        to left. Set after the ranges are settled."""
        if self._scroll is None:
            return
        self._settle_scroll()
        try:
            vbar = self._scroll.verticalScrollBar()
            hbar = self._scroll.horizontalScrollBar()
            vbar.setValue(vbar.maximum() if bottom else 0)
            hbar.setValue(hbar.maximum() if self._direction == "rtl" else 0)
        except RuntimeError:
            pass

    def _enter_boundary(self, kind: str):
        """Show the end or start panel in place of the view. Marks
        nothing; the view stays the current one underneath."""
        self._boundary = kind
        self._boundary_at = self._clock()
        if kind == "start":
            self._refresh_prev_panel()
        if self._scroll is None:
            return
        self._rebuild_page_widgets(measure=False)
        self._place_reading_corner()
        self._update_progress_display(mark=False)

    def _leave_boundary(self, land_bottom: bool = False):
        """Back from a panel to the adjacent view."""
        self._boundary = None
        if self._scroll is None:
            return
        self._rebuild_page_widgets(measure=False)
        self._place_reading_corner(bottom=land_bottom)
        self._update_progress_display(mark=False)

    def _cross(self, direction: int):
        """Open the next (or previous) chapter exactly as N (or P) does,
        when there is one."""
        if direction > 0:
            if self._navigation_neighbor(+1) is not None:
                self._go_next_chapter()
        elif self._navigation_neighbor(-1) is not None:
            self._go_prev_chapter()

    def _reset_turn_state(self):
        """A chapter load starts with no panel, no arming, no wheel
        gesture and no press in progress."""
        self._boundary = None
        self._boundary_at = 0.0
        self._armed_at = None
        self._wheel_at = -1e9
        self._wheel_turn_accum = 0
        self._wheel_scrolled = False
        self._wheel_locked = False
        self._press_pending = False
        self._pan_active = False

    # ── Continuous: the bottom of the strip ───────────────────────────

    def _at_strip_bottom(self) -> bool:
        """Continuous, before a key acts: the view is at the end of the
        scroll range, the range is real and no resume position waits."""
        if (self._view_mode != "continuous" or self._scroll is None
                or not self._images or not self._page_offsets
                or self._pending_is_restore):
            return False
        try:
            bar = self._scroll.verticalScrollBar()
            maximum = bar.maximum()
            at_end = bar.value() >= maximum
            viewport_h = self._viewport_height()
        except RuntimeError:
            return False
        return at_end and self._range_is_real(maximum, viewport_h)

    def _strip_forward_key(self, step, source: str):
        """Space, Page Down or Down in continuous: *step* scrolls (and
        marks through the read rule). A key press (not auto-repeat) that
        found the view already at the bottom arms the next chapter, or,
        armed long enough, crosses."""
        at_bottom = self._at_strip_bottom()
        step()
        if at_bottom and source == KEY:
            self._strip_forward_at_bottom()

    def _strip_forward_at_bottom(self):
        now = self._clock()
        armed = self._armed_at
        if armed is not None:
            age = now - armed
            if age < self.CROSS_DWELL_S:
                return  # too soon: stays armed
            if age <= self.ARM_WINDOW_S:
                self._armed_at = None
                self._cross(+1)
                return
        next_ch = self._navigation_neighbor(+1)
        # Only a finished chapter is left this way: the forward key has
        # just marked it if the read rule holds at the bottom.
        if next_ch is None or not self._read_marked:
            self._armed_at = None
            return
        self._armed_at = now
        self._show_hud(f"Press again for Chapter {next_ch}",
                       int(self.ARM_WINDOW_S * 1000))
        self._hud_arming = True

    def _disarm(self):
        """Drop the arming, and its notice with it (any other notice on
        screen stays)."""
        self._armed_at = None
        if getattr(self, "_hud_arming", False):
            self._hide_hud()

    # ── Chapter panels ────────────────────────────────────────────────

    def _build_chapter_panels(self, parent: QWidget, title: str):
        """The end panel (every chapter with pages) and the start panel
        (paged use) of this chapter's body. They are kept for the life of
        the body and placed by _render_images: the end panel below the
        last page in continuous, a panel instead of the view in paged."""
        next_ch = self._navigation_neighbor(+1, title)

        end = self._panel_frame(parent, f"End of Chapter {self._chapter}")
        layout = end.layout()
        row = QWidget(end)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        next_btn = self._panel_button(
            row, self._next_footer_label(next_ch), self._go_next_chapter,
            accent=True)
        next_btn.setAccessibleName(self._next_panel_name(next_ch))
        row_layout.addWidget(next_btn)
        layout.addWidget(row, 0, Qt.AlignmentFlag.AlignHCenter)
        row.setVisible(next_ch is not None)
        no_next = QLabel("No next chapter downloaded", end)
        no_next.setProperty("role", "hint")
        no_next.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(no_next, 0, Qt.AlignmentFlag.AlignHCenter)
        no_next.setVisible(next_ch is None)
        back = self._panel_button(end, "Back to series",
                                  self._go_back_to_series, ghost=True)
        layout.addWidget(back, 0, Qt.AlignmentFlag.AlignHCenter)

        start = self._panel_frame(parent,
                                  f"Start of Chapter {self._chapter}")
        prev_btn = self._panel_button(start, "<< Previous chapter",
                                      self._go_prev_chapter, accent=True)
        # Named like its text; both name the chapter once the panel is
        # shown (_refresh_prev_panel).
        prev_btn.setAccessibleName(self._prev_panel_name(None))
        start.layout().addWidget(prev_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        self._end_panel = end
        self._next_footer = row
        self._next_footer_btn = next_btn
        self._no_next_label = no_next
        self._back_panel_btn = back
        self._start_panel = start
        self._prev_panel_btn = prev_btn

    def _panel_frame(self, parent: QWidget, heading: str) -> QFrame:
        panel = QFrame(parent)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(T.PAD_XL, T.PAD_XL, T.PAD_XL, T.PAD_XL)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label = QLabel(heading, panel)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setProperty("role", "card_title")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label, 0, Qt.AlignmentFlag.AlignHCenter)
        panel.setVisible(False)
        return panel

    def _panel_button(self, parent: QWidget, text: str, action,
                      accent: bool = False, ghost: bool = False):
        """A panel button: Tab-only focus (a click leaves focus on the
        page), and the toolbar's key rule (arrows read, Return and Enter
        activate)."""
        btn = QPushButton(text, parent)
        if accent:
            btn.setProperty("class", "accent")
            btn.setFixedHeight(40)
            btn.setMinimumWidth(250)
        if ghost:
            btn.setProperty("variant", "ghost")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn.clicked.connect(lambda checked=False: action())
        keys = getattr(self, "_toolbar_keys", None)
        if keys is not None:
            btn.installEventFilter(keys)
        btn.installEventFilter(self._focus_reveal)
        return btn

    def _reveal_focused(self, widget):
        """Show *widget*, a page-area control that got focus by Tab, with
        Qt's own margins (so the scroll area's own reveal right after
        finds it in view). The scroll is our movement: it never marks the
        chapter read or starts the autosave; it restarts the furthest mark
        and voids pending wheel checks. A position still waiting to be
        applied is left alone."""
        scroll = self._scroll
        if scroll is None:
            return
        try:
            content = scroll.widget()
            if content is None or not content.isAncestorOf(widget):
                return
            with self._own_scroll():
                scroll.ensureWidgetVisible(widget)
        except RuntimeError:
            pass

    def _refresh_prev_panel(self):
        """The start panel names the previous chapter as it is now."""
        button = self._prev_panel_btn
        if button is None:
            return
        prev_ch = self._navigation_neighbor(-1)
        try:
            button.setText(f"<< Previous: Chapter {prev_ch}"
                           if prev_ch is not None else "<< Previous chapter")
            button.setAccessibleName(self._prev_panel_name(prev_ch))
        except RuntimeError:
            pass

    @staticmethod
    def _prev_panel_name(prev_chapter) -> str:
        """The start panel button's name (its text's arrows are
        decoration)."""
        if prev_chapter is not None:
            return f"Previous chapter: Chapter {prev_chapter}"
        return "Previous chapter"

    def _boundary_panel(self):
        """The panel shown instead of the view (paged), or None."""
        if self._boundary == "end":
            return self._end_panel
        if self._boundary == "start":
            return self._start_panel
        return None

    def _is_chapter_panel(self, widget) -> bool:
        return widget is not None and (widget is self._end_panel
                                       or widget is self._start_panel)
