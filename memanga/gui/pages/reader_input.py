"""
Reader input: keyboard shortcuts, zoom, click-and-drag pan and touchpad
pinch for ReaderPage.
"""

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeyEvent

from . import reader_layout as rl
from .reader_boundary import KEY, POINTER, REPEAT

# Paged wheel: events closer together than this are one gesture; a
# gesture turns at most once per 120 units, and a fine-resolution one
# (events under 120) only once.
WHEEL_GESTURE_S = 0.25
WHEEL_TURN_UNITS = 120
# A left press becomes a pan only once the pointer is this far from the
# press point; a release before that is a click.
DRAG_THRESHOLD_PX = 6

# Sent when the window's screen changes its pixel ratio (Qt 6.6 and
# later); None on older Qt, where a resize or relayout notices instead.
_RATIO_CHANGE_EVENT = getattr(QEvent.Type, "DevicePixelRatioChange", None)

# Paged fit keys: B "best" fits the whole page, W the width, H the
# height, O shows the original size.
FIT_KEYS = {
    Qt.Key.Key_B: "page",
    Qt.Key.Key_W: "width",
    Qt.Key.Key_H: "height",
    Qt.Key.Key_O: "original",
}


class ReaderInputMixin:
    """Keyboard, wheel, mouse and gesture handling for ReaderPage.

    Must precede the QWidget base so these Qt event handlers override
    it. ReaderPage initialises the state used here (zoom, pan and pinch
    fields, ``_scroll``) and provides the page, layout and chapter
    navigation methods the shortcuts call."""

    def keyPressEvent(self, event: QKeyEvent):
        key = event.key()
        if key == Qt.Key.Key_Escape:
            # One level per press: the page field and the View options
            # menu take Esc themselves, then fullscreen, then the reader.
            if self._fullscreen:
                self._leave_fullscreen()
                return
            if self._manga:
                self.app.show_page("detail", manga=self._manga)
            return
        if (key == Qt.Key.Key_0
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            # Ctrl/Cmd+0 → back to 100% (issue #396).
            self._reset_zoom()
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self._zoom_in()
        elif key == Qt.Key.Key_Minus:
            self._zoom_out()
        elif key in (Qt.Key.Key_F, Qt.Key.Key_F11):
            # Fullscreen, in every layout; a held key does nothing, and
            # F with Ctrl, Alt or Meta is not this key.
            held = event.isAutoRepeat()
            chorded = event.modifiers() & (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.MetaModifier)
            if not held and (key == Qt.Key.Key_F11 or not chorded):
                self._toggle_fullscreen()
        elif key in FIT_KEYS:
            # Fit applies to the paged layouts only; ignored elsewhere.
            if self._view_mode in self.PAGED_MODES:
                self._set_fit(FIT_KEYS[key])
        elif key == Qt.Key.Key_R:
            # Retry the pages on screen that couldn't be loaded.
            self._retry_visible_failed()
        elif key == Qt.Key.Key_N:
            self._go_next_chapter()
        elif key == Qt.Key.Key_P:
            self._go_prev_chapter()
        elif key == Qt.Key.Key_G:
            # Go to page: the page field becomes a number entry.
            self._open_page_entry()
        elif not self._reading_key(event):
            super().keyPressEvent(event)

    def _reading_key(self, event: QKeyEvent) -> bool:
        """The page keys. A held key (auto-repeat) turns and scrolls like
        a press but never shows a chapter panel, arms or crosses. True
        when *event* was one of them."""
        key = event.key()
        source = REPEAT if event.isAutoRepeat() else KEY
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        paged = self._view_mode in self.PAGED_MODES
        forward_page = (key == Qt.Key.Key_PageDown
                        or (key == Qt.Key.Key_Space and not shift))
        backward_page = (key == Qt.Key.Key_PageUp
                         or (key == Qt.Key.Key_Space and shift))
        if forward_page:
            if paged:
                self._smart_page(+1, source)
            else:
                self._strip_forward_key(
                    lambda: self._scroll_screen(+1), source)
        elif backward_page:
            if paged:
                self._smart_page(-1, source)
            else:
                self._disarm()
                self._scroll_screen(-1)
        elif paged and key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            # Left/Right follow the reading direction: right to left
            # reads forward with Left.
            forward = (Qt.Key.Key_Left if self._direction == "rtl"
                       else Qt.Key.Key_Right)
            self._page_step(+1 if key == forward else -1, source)
        elif paged and key == Qt.Key.Key_Home:
            self._go_to_page(0)
        elif paged and key == Qt.Key.Key_End:
            self._go_to_page(len(self._images) - 1)
        # Continuous mode: the usual document keys (issue #396).
        elif key == Qt.Key.Key_Home:
            self._scroll_to_edge(end=False)
        elif key == Qt.Key.Key_End:
            self._scroll_to_edge(end=True)
        elif key == Qt.Key.Key_Down:
            if paged:
                self._scroll_vertical(+1)  # inside the page, never turns
            else:
                self._strip_forward_key(
                    lambda: self._scroll_vertical(+1), source)
        elif key == Qt.Key.Key_Up:
            self._disarm()
            self._scroll_vertical(-1)
        elif key == Qt.Key.Key_Right:
            self._arrow_horizontal(+1)
        elif key == Qt.Key.Key_Left:
            self._arrow_horizontal(-1)
        else:
            return False
        return True

    # ── Arrow-key navigation (issue #43) ──────────────────────────────
    # The page itself holds keyboard focus (StrongFocus + setFocus in
    # on_show), so the QScrollArea never sees arrow keys natively —
    # they must be handled here alongside the other shortcuts.

    def _scroll_vertical(self, direction: int):
        """Up/Down: scroll half a viewport per press."""
        if self._scroll is None:
            return
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.value() + direction * max(40, bar.pageStep() // 2))
        if direction > 0:
            self._forward_at_end()

    def _scroll_screen(self, direction: int):
        """Page Up/Down and Space in continuous mode: most of a viewport
        (85 %), so the last lines stay in view."""
        if self._scroll is None:
            return
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.value() + direction * self._smart_step(bar))
        if direction > 0:
            self._forward_at_end()

    def _scroll_to_edge(self, end: bool):
        """Home/End in continuous mode: top or bottom of the chapter."""
        if self._scroll is None:
            return
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.maximum() if end else bar.minimum())
        if end:
            self._forward_at_end()

    def _arrow_horizontal(self, direction: int):
        """Left/Right in continuous mode: pan when zoomed content
        overflows horizontally, otherwise nothing. They never change the
        chapter (N and P do). Paged modes never reach here — their
        Left/Right turn pages (issue #32)."""
        if self._scroll is not None:
            bar = self._scroll.horizontalScrollBar()
            if bar.maximum() > 0:
                bar.setValue(bar.value() + direction * max(40, bar.pageStep() // 2))

    def _zoom_in(self, cursor=None, gesture: bool = False):
        """Next rung up (keys, toolbar; or a wheel/pinch with *cursor*)."""
        self._apply_zoom(rl.zoom_step(self._zoom_level, +1, self._zoom_top()),
                         cursor, gesture)

    def _zoom_out(self, cursor=None, gesture: bool = False):
        self._apply_zoom(rl.zoom_step(self._zoom_level, -1, self._zoom_top()),
                         cursor, gesture)

    def _reset_zoom(self):
        self._apply_zoom(1.0)

    def _zoom_wheel(self, delta: int, cursor):
        """Ctrl+wheel: each 120 units in one direction is one rung, pinned
        at the cursor. The count restarts after a pause or when the
        direction changes, so fine-resolution wheels and touchpads step
        rungs as a normal wheel does."""
        now = self._clock()
        if (now - self._wheel_zoom_at > self.WHEEL_ZOOM_RESET_S
                or (self._wheel_zoom_accum
                    and (delta > 0) != (self._wheel_zoom_accum > 0))):
            self._wheel_zoom_accum = 0
        self._wheel_zoom_at = now
        self._wheel_zoom_accum += delta
        steps = int(self._wheel_zoom_accum / self.WHEEL_ZOOM_UNITS)
        self._wheel_zoom_accum -= steps * self.WHEEL_ZOOM_UNITS
        for _step in range(abs(steps)):
            if steps > 0:
                self._zoom_in(cursor, gesture=True)
            else:
                self._zoom_out(cursor, gesture=True)

    # ── Ctrl+wheel zoom (issue #16) ──────────────────────────────────────
    # The scroll area's viewport eats wheel events for native scrolling.
    # We install ourselves as an event filter on the viewport AFTER the
    # scroll area is created in _load_chapter, so we can peek at wheel
    # events and consume them when Ctrl is held. Otherwise we let them
    # fall through to the scroll area's default page-scroll handling.

    def eventFilter(self, obj, event):
        et = event.type()
        if obj is not None and obj is self._scroll:
            # The scroll area itself: only its size matters here.
            # Mouse events it gets are ones its viewport passed up, and
            # were already seen on the viewport.
            if et == QEvent.Type.Resize:
                self._schedule_relayout()
            return super().eventFilter(obj, event)
        if et == QEvent.Type.Wheel:
            mods = event.modifiers()
            is_ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            # On macOS, Cmd+wheel is the conventional zoom trigger.
            # KeyboardModifier.MetaModifier is Cmd on macOS, Win key on
            # other OSes — both unusual enough to safely treat as zoom.
            is_cmd = bool(mods & Qt.KeyboardModifier.MetaModifier)
            if is_ctrl or is_cmd:
                # angleDelta().y() is in 1/8 degree units; positive = up.
                # We also fall back to pixelDelta for high-precision
                # touchpads (some Apple drivers fire pixelDelta only).
                delta = event.angleDelta().y()
                if delta == 0:
                    delta = event.pixelDelta().y()
                # The point under the cursor stays put, when the wheel is
                # over the page area.
                cursor = None
                if (self._scroll is not None
                        and obj is self._scroll.viewport()):
                    cursor = event.position()
                if delta:
                    self._zoom_wheel(delta, cursor)
                event.accept()
                return True  # consumed — don't let viewport scroll too
            if self._view_mode in self.PAGED_MODES:
                # Paged: scroll inside the page, else turn (edge stop).
                if self._paged_wheel(event):
                    event.accept()
                    return True
                return super().eventFilter(obj, event)
            # Continuous: a wheel never arms or crosses, and drops an
            # arming.
            self._disarm()
            # A plain wheel step towards the end is a forward action: with
            # the end of the chapter on screen it finishes the chapter
            # (continuous). The event is not consumed. Checked now, for a
            # wheel at the end that moves nothing (scrolling down can't
            # take the end off screen), and once more after the viewport
            # has scrolled, for a step that brings the end into view.
            # A step that can't count now (a resume position still
            # waiting, chapter already read) never counts later; and the
            # second check is void if the reader moved the view itself in
            # between (restore applied, relayout, clamp) or the chapter
            # changed.
            delta = event.angleDelta().y()
            if delta == 0:
                delta = event.pixelDelta().y()
            if delta < 0 and not self._forward_blocked():
                self._forward_at_end()
                token = self._page_loader.token
                moves = self._view_moves
                QTimer.singleShot(
                    0, lambda: (token == self._page_loader.token
                                and moves == self._view_moves
                                and self._forward_at_end()))

        # ── Click-and-drag pan (issue #21), clicks and mouse buttons ────
        # When zoomed in, let users drag the page around to navigate
        # parts that don't fit the viewport. Works in both directions —
        # vertical pan complements wheel scroll, horizontal pan is the
        # only way to reach off-screen content when ZOOM is >= ~1.0.
        # A drag starts only past DRAG_THRESHOLD_PX; a press released
        # before that is a click (a zone click in paged). Presses that a
        # child control takes (Retry, panel buttons) never get here.
        elif et in (QEvent.Type.MouseButtonPress,
                    QEvent.Type.MouseButtonDblClick):
            if self._scroll is not None and obj is self._scroll.viewport():
                # A mouse press drops a continuous arming.
                self._disarm()
                button = event.button()
                if button == Qt.MouseButton.LeftButton:
                    # A double click is the second press of two clicks.
                    self._press_pending = True
                    self._pan_active = False
                    self._pan_start_x = event.position().x()
                    self._pan_start_y = event.position().y()
                    self._pan_start_h = self._scroll.horizontalScrollBar().value()
                    self._pan_start_v = self._scroll.verticalScrollBar().value()
                    # Don't consume — let the press through in case child
                    # widgets want it.
                elif (button in (Qt.MouseButton.BackButton,
                                 Qt.MouseButton.ForwardButton)
                      and et == QEvent.Type.MouseButtonPress
                      and self._view_mode in self.PAGED_MODES):
                    # Mouse Back / Forward: one view backward / forward
                    # (logical, not visual). Never crosses a chapter.
                    self._page_step(
                        -1 if button == Qt.MouseButton.BackButton else +1,
                        POINTER)
                    event.accept()
                    return True
        elif et == QEvent.Type.MouseMove:
            if (self._press_pending
                    and not event.buttons() & Qt.MouseButton.LeftButton):
                # The release happened elsewhere: no drag, no click.
                self._press_pending = False
                if self._pan_active and self._scroll is not None:
                    self._scroll.viewport().setCursor(self._idle_cursor())
                self._pan_active = False
            if self._press_pending and self._scroll is not None:
                dx = event.position().x() - self._pan_start_x
                dy = event.position().y() - self._pan_start_y
                if (not self._pan_active
                        and max(abs(dx), abs(dy)) >= DRAG_THRESHOLD_PX):
                    self._pan_active = True
                    self._scroll.viewport().setCursor(
                        Qt.CursorShape.ClosedHandCursor)
                if self._pan_active:
                    # The pan's origin is the press point.
                    hbar = self._scroll.horizontalScrollBar()
                    vbar = self._scroll.verticalScrollBar()
                    hbar.setValue(int(self._pan_start_h - dx))
                    vbar.setValue(int(self._pan_start_v - dy))
                    event.accept()
                    return True
        elif et == QEvent.Type.MouseButtonRelease:
            if (self._press_pending
                    and event.button() == Qt.MouseButton.LeftButton):
                self._press_pending = False
                if self._pan_active:
                    self._pan_active = False
                    if self._scroll is not None:
                        self._scroll.viewport().setCursor(self._idle_cursor())
                elif (event.modifiers() == Qt.KeyboardModifier.NoModifier
                      and self._scroll is not None
                      and obj is self._scroll.viewport()):
                    self._zone_click(event.position().x(),
                                     self._scroll.viewport().width())

        return super().eventFilter(obj, event)

    # ── Paged wheel and click zones ───────────────────────────────────

    def _paged_wheel(self, event) -> bool:
        """A plain, mostly vertical wheel event in paged: True when it was
        used as a turn (or swallowed at an edge), False to let the page
        scroll natively.

        A gesture is a run of events less than WHEEL_GESTURE_S apart. An
        event the page can scroll is native, and the gesture then never
        turns: the wheel stops at the page's edge, and only the next
        gesture turns. At the edge, deltas add up to one turn per 120;
        a gesture of finer events turns once. One event never turns
        more than one view, and a wheel never crosses a chapter."""
        dx = event.angleDelta().x()
        dy = event.angleDelta().y()
        if dy == 0 or abs(dy) < abs(dx):
            return False  # horizontal: native
        now = self._clock()
        if now - self._wheel_at >= WHEEL_GESTURE_S:
            self._wheel_turn_accum = 0
            self._wheel_scrolled = False
            self._wheel_locked = False
        self._wheel_at = now
        direction = +1 if dy < 0 else -1  # down is forward
        if self._boundary is None and self._scroll is not None:
            try:
                bar = self._scroll.verticalScrollBar()
                can_scroll = (bar.value() < bar.maximum() if direction > 0
                              else bar.value() > bar.minimum())
            except RuntimeError:
                return False
            if can_scroll:
                self._wheel_scrolled = True
                self._wheel_turn_accum = 0
                return False
        if self._wheel_scrolled or self._wheel_locked:
            return True
        if self._wheel_turn_accum and (self._wheel_turn_accum > 0) != (dy > 0):
            self._wheel_turn_accum = 0
        self._wheel_turn_accum += dy
        if abs(self._wheel_turn_accum) >= WHEEL_TURN_UNITS:
            self._wheel_turn_accum = 0
            if abs(dy) < WHEEL_TURN_UNITS:
                self._wheel_locked = True
            self._page_step(direction, POINTER, land_bottom=direction < 0)
        return True

    def _zone_click(self, x: float, width: int):
        """A click on the page (paged, with click zones on): the left
        third turns to the view on the left, the right third to the view
        on the right; under right to left, left is forward. The centre
        does nothing. Read from the config at each click."""
        if (self._view_mode not in self.PAGED_MODES or width <= 0
                or not self.app.config.reader_click_zones):
            return
        if x < width / 3:
            visual_left = True
        elif x >= width * 2 / 3:
            visual_left = False
        else:
            return
        forward = visual_left == (self._direction == "rtl")
        self._page_step(+1 if forward else -1, POINTER)

    def _idle_cursor(self):
        """OpenHand when content overflows (panning available), else
        ArrowCursor (no point hinting at drag if there's nothing to pan).
        Blank while fullscreen hides the cursor (reader_fullscreen).
        """
        if getattr(self, "_fs_cursor_hidden", False):
            return Qt.CursorShape.BlankCursor
        if self._scroll is None:
            return Qt.CursorShape.ArrowCursor
        h = self._scroll.horizontalScrollBar()
        v = self._scroll.verticalScrollBar()
        if h.maximum() > 0 or v.maximum() > 0:
            return Qt.CursorShape.OpenHandCursor
        return Qt.CursorShape.ArrowCursor

    # ── Touchpad pinch zoom (issue #16) ──────────────────────────────────
    # Two delivery paths converge here:
    #   1. QGestureEvent (Windows/Linux + Qt's gesture framework) — fires
    #      via grabGesture(PinchGesture) in __init__. Pinch.totalScaleFactor
    #      is multiplicative: 1.10 = 10% bigger than gesture start.
    #   2. QNativeGestureEvent (macOS trackpad) — fires per OS gesture
    #      tick. event.value() is a small additive delta (~0.04 per tick).
    # Both step along the zoom ladder, pinned at the gesture's position.

    def event(self, ev):
        if (_RATIO_CHANGE_EVENT is not None
                and ev.type() == _RATIO_CHANGE_EVENT):
            self._on_ratio_changed()
        if ev.type() == QEvent.Type.Gesture:
            from PySide6.QtWidgets import QGesture
            pinch = ev.gesture(Qt.GestureType.PinchGesture)
            if pinch is not None:
                self._handle_pinch(pinch)
                ev.accept()
                return True
        elif ev.type() == QEvent.Type.NativeGesture:
            # macOS trackpad gestures
            try:
                gt = ev.gestureType()
            except AttributeError:
                gt = None
            # Qt.NativeGestureType.ZoomNativeGesture is the pinch on Mac.
            if gt == Qt.NativeGestureType.ZoomNativeGesture:
                self._pinch_accum += float(ev.value())
                self._flush_pinch_accum(self._viewport_point(ev))
                ev.accept()
                return True
        return super().event(ev)

    def _handle_pinch(self, pinch):
        """Snap a PinchGesture's `totalScaleFactor` to the nearest rung of
        the zoom ladder, pinned at the gesture's centre. Starts fresh on
        each gesture, so steps stay deterministic across pinches."""
        state = pinch.state()
        if state == Qt.GestureState.GestureStarted:
            self._pinch_baseline = self._zoom_level
            return
        # On Update/Finished, compute target from baseline * totalScaleFactor.
        if state in (Qt.GestureState.GestureUpdated, Qt.GestureState.GestureFinished):
            try:
                factor = float(pinch.totalScaleFactor())
            except Exception:
                factor = 1.0
            baseline = getattr(self, "_pinch_baseline", self._zoom_level)
            rung = rl.nearest_zoom(baseline * factor, self._zoom_top())
            if abs(rung - self._zoom_level) > 1e-6:
                cursor = None
                try:
                    if self._scroll is not None:
                        cursor = self._scroll.viewport().mapFromGlobal(
                            pinch.centerPoint().toPoint())
                except (AttributeError, RuntimeError, TypeError):
                    cursor = None
                self._apply_zoom(rung, cursor, gesture=True)

    def _viewport_point(self, ev):
        """A gesture event's position in the scroll viewport, if any."""
        try:
            if self._scroll is None:
                return None
            return self._scroll.viewport().mapFrom(
                self, ev.position().toPoint())
        except (AttributeError, RuntimeError, TypeError):
            return None

    def _flush_pinch_accum(self, cursor=None):
        """Drain the macOS native-gesture accumulator one rung at a time."""
        # value() is additive per tick on macOS; positive = zoom in.
        step = self.NATIVE_ZOOM_STEP
        while self._pinch_accum >= step:
            self._zoom_in(cursor, gesture=True)
            self._pinch_accum -= step
        while self._pinch_accum <= -step:
            self._zoom_out(cursor, gesture=True)
            self._pinch_accum += step
