"""The reader view-model's input: the bodies of its key, zoom, wheel,
pinch, pan, click and mouse-button slots.

Every key goes through the key map (``input.key_action``); the action it
names runs here. A zoom is the reader's own move (its place reaches the
view inside ``_owning``); a key scroll, a wheel scroll and a drag are the
user's: their place is asked for outside it, so the view's scroll
reports count for the autosave and drop a saved place still waiting. A
page turn notes a position change itself.

The reader's own moves happen inside ``_owning``; ``_note_move`` starts
the autosave for the user's.

A mixin of :class:`reader.ReaderViewModel`, which holds ``_window``,
``_values``, ``_session``, ``_controller``, ``_inputs``, ``_turning``,
``_own``, ``_base``, ``_clock``, ``_lines``, ``_geometry_announcing``,
``_geometry_again`` and ``_place_waiting`` and provides ``back``,
``setOption``, ``_refresh``, ``placeRequested``, ``geometryChanged``,
``pageEntryRequested``, the chapter ends (``reader_chapters``:
``_change_chapter``, ``_forward_at_end``) and fullscreen
(``reader_fullscreen``: ``_toggle_fullscreen``, ``_leave_fullscreen``,
``_fs_activity``) and the online retry (``reader_online``:
``_retry_online``).
"""

from __future__ import annotations

import logging
from contextlib import contextmanager

from PySide6.QtCore import Qt

from ..reader.input import (NEVER_HELD, HeldKeys, PagedWheel, Pan, Pinch, ZoomWheel,
                             key_action, wheel_pixels, zone)
from ..reader.options import FIT_NAMES
from ..reader.session import OPEN
from ..reader.turning import POINTER
from .reader_values import ANNOUNCE_ROUNDS

logger = logging.getLogger("memanga.gui.quick")

_MODIFIER = Qt.KeyboardModifier
# Ctrl (Command on macOS) or Meta (Control on macOS) makes a wheel zoom.
ZOOM_MODIFIERS = _MODIFIER.ControlModifier.value | _MODIFIER.MetaModifier.value
# The reading moves: action name -> the ``Turning`` call with its values.
READING = {
    "turn": lambda turning, step, source: turning.page_step(step, source),
    "smart": lambda turning, step, source: turning.smart_page(step, source),
    "inside": lambda turning, step: turning.inside(step),
    "view": lambda turning, which: turning.view(which == "last"),
    "screen": lambda turning, step, source: turning.screen(step, source),
    "half": lambda turning, step, source: turning.half(step, source),
    "edge": lambda turning, which: turning.edge(which == "bottom"),
    "pan": lambda turning, step: turning.pan(step),
}
# Actions that act on an open chapter only (and are used without one).
NEEDS_OPEN = {"fit", "retry", "go_to_page", *READING}


class Inputs:
    """The input state of the pages on screen."""

    def __init__(self) -> None:
        self.zoom_wheel = ZoomWheel()
        self.paged_wheel = PagedWheel()
        self.pinch = Pinch()
        self.pan = Pan()
        self.held_keys = HeldKeys()

    def reset(self) -> None:
        # ``held_keys`` stays: a key held down goes on across a chapter
        # change.
        self.zoom_wheel.reset()
        self.paged_wheel.reset()
        self.pinch.end()
        self.pan.end()


class ReaderInputMixin:
    """Keys, zoom, wheel, pinch, pan, clicks and mouse buttons of the
    reader view-model."""

    # Above 0 while announcements wait for the end of a change (_holding).
    # Not ``_held``: the seek mixin keeps the slider's held step there.
    _announce_holds = 0

    def _is_open(self) -> bool:
        return self._values["state"] == OPEN

    def _click_zones(self) -> bool:
        """An open paged chapter with the click-zones setting on (only a
        real ``True``)."""
        config = getattr(self._controller, "config", None)
        return (self._session.state == OPEN and self._window.paged
                and getattr(config, "reader_click_zones", False) is True)

    def _turned(self) -> None:
        self._session.note_position_change()
        self._refresh()

    def _user_move(self, x: float, y: float) -> bool:
        """Ask the view to put its top left at (``x``, ``y``), clamped, as
        the user's move. False when that is where it is."""
        window = self._window
        x, y = window.clamp(x, y)
        if abs(x - window.x) < 0.5 and abs(y - window.y) < 0.5:
            return False
        self.placeRequested.emit(float(x), float(y))
        return True

    def _zoom_step(self, direction: int) -> None:
        self._window.step_zoom(direction)
        self._refresh()

    def _zoom_reset(self) -> None:
        self._window.set_zoom(1.0)
        self._refresh()

    def _key(self, key: int, modifiers: int, auto_repeat: bool) -> bool:
        """Run the key map's action for ``key``; True when the key is the
        reader's, moved or not. Esc leaves fullscreen before the reader.
        A never-held key repeated within a moment counts as held whatever
        its flag says; the reading keys keep the flag (a quick double turn
        stays two presses)."""
        window = self._window
        key, auto_repeat = int(key), bool(auto_repeat)
        held = self._inputs.held_keys.seen(key, auto_repeat, self._clock())
        if key in NEVER_HELD:
            auto_repeat = held
        action = key_action(key, int(modifiers), auto_repeat,
                            paged=window.paged, direction=window.direction)
        if action is None:
            return False
        name, values = action[0], action[1:]
        if name == "back":
            if self._fs:
                self._leave_fullscreen()
            else:
                self.back()
        elif name == "fullscreen":
            self._toggle_fullscreen()
        elif name == "zoom":
            self._zoom_step(values[0])
        elif name == "zoom_reset":
            self._zoom_reset()
        elif name == "none":
            pass
        elif name in ("next_chapter", "prev_chapter"):
            self._change_chapter(1 if name == "next_chapter" else -1, say=True)
        elif name not in NEEDS_OPEN:
            return False
        elif name == "retry" and self._retry_online():
            pass  # an online open that failed or broke off is asked again
        elif not self._is_open():
            pass  # a reading key without a chapter: used, nothing moves
        elif name == "fit":
            # One announcement: the relayout and the notice both refresh.
            with self._holding():
                before = window.fit
                self.setOption("fit", values[0])
                if window.fit != before:
                    self._notice.show(FIT_NAMES.get(window.fit, ""))
        elif name == "retry":
            window.retry_visible()
        elif name == "go_to_page":
            if window.pages:
                self.pageEntryRequested.emit()
        else:
            READING[name](self._turning, *values)
        return True

    def _wheel(self, angle_x: float, angle_y: float, pixel_x: float, pixel_y: float,
               modifiers: int, x: float, y: float) -> None:
        """With Ctrl or Meta, every 120 units is a zoom step at the
        pointer. Else the view scrolls at once; in a paged layout, at the
        page's edge, the wheel turns (``PagedWheel``; on a panel it only
        leaves it), and in the strip a step towards the end can mark the
        chapter read."""
        if not self._is_open():
            return
        window = self._window
        if int(modifiers) & ZOOM_MODIFIERS:
            steps = self._inputs.zoom_wheel.steps(angle_y or pixel_y, self._clock())
            for _step in range(abs(steps)):
                window.step_zoom(1 if steps > 0 else -1, (x, y), gesture=True)
            self._refresh()
            return
        if window.paged:
            panel = window.boundary is not None
            verdict = self._inputs.paged_wheel.feed(
                angle_x, angle_y, self._clock(),
                can_forward=not panel and window.y < window.maximum() - 0.5,
                can_back=not panel and window.y > 0.5)
            if verdict == "forward":
                self._turning.page_step(+1, POINTER)
            elif verdict == "back":
                self._turning.page_step(-1, POINTER, land_bottom=True)
            if verdict != "scroll":
                return
            self._wheel_scroll(angle_x, angle_y, pixel_x, pixel_y)
            return
        self._turning.disarm()
        self._wheel_scroll(angle_x, angle_y, pixel_x, pixel_y)
        if (angle_y or pixel_y) < 0:  # towards the end
            self._forward_at_end()

    def _wheel_scroll(self, angle_x: float, angle_y: float, pixel_x: float,
                      pixel_y: float) -> None:
        window, lines = self._window, self._lines()
        self._user_move(window.x - wheel_pixels(angle_x, pixel_x, lines),
                        window.y - wheel_pixels(angle_y, pixel_y, lines))

    def _pinch_started(self) -> None:
        if self._is_open():
            self._inputs.pinch.start(self._window.zoom)

    def _pinch(self, scale: float, x: float, y: float) -> None:
        if not self._is_open():
            return
        window = self._window
        rung = self._inputs.pinch.rung(scale, window.zoom, window.zoom_top())
        if rung is not None:
            window.set_zoom(rung, (x, y), gesture=True)
            self._refresh()

    def _pan_started(self) -> None:
        self._fs_activity()
        if self._is_open():
            self._inputs.pan.start(self._window.x, self._window.y)

    def _panned(self, dx: float, dy: float) -> None:
        self._fs_activity()
        if not self._is_open():
            return
        place = self._inputs.pan.to(dx, dy)
        if place is not None:
            self._user_move(*place)

    def _clicked(self, x: float, width: float, modifiers: int) -> None:
        """A click on the left or right third turns (the left one forward
        right to left), with the setting on and no modifier held."""
        self._fs_activity()
        if int(modifiers) or not self._click_zones():
            return
        side = zone(x, width)
        if side:
            forward = -1 if self._window.direction == "rtl" else 1
            self._turning.page_step(side * forward, POINTER)

    def _mouse_turn(self, direction: int) -> None:
        """The mouse's Back (-1) and Forward (+1) buttons."""
        if self._is_open() and direction:
            self._turning.page_step(1 if direction > 0 else -1, POINTER)

    def _on_geometry_changed(self) -> None:
        """Announce the content size; a size that changes while QML is
        still writing the last one goes out after that delivery ends, as
        ``_refresh`` does for ``changed`` (a nested ``geometryChanged`` is a
        binding loop, and QML drops it)."""
        # A relayout drops the strip's arming.
        self._turning.disarm()
        if self._geometry_announcing:
            self._geometry_again = True  # QML is still writing the last size
            return
        try:
            for _round in range(ANNOUNCE_ROUNDS):
                self._geometry_again = False
                self._geometry_announcing = True
                try:
                    # A new content size may move the strip (clamped): the
                    # reader's own.
                    with self._owning():
                        self.geometryChanged.emit()
                finally:
                    self._geometry_announcing = False
                if not self._geometry_again:
                    break
            else:
                logger.warning("The reader's content size kept changing while announced")
        finally:
            self._geometry_again = False
            place, self._place_waiting = self._place_waiting, None
        if place is not None:
            with self._owning():
                self.placeRequested.emit(*place)
        # A new layout can lower the strip's top zoom.
        self._refresh()

    def _on_place_requested(self, x: float, y: float) -> None:
        if self._geometry_announcing and self._geometry_again:
            # A place before its size would be clamped to the old one.
            self._place_waiting = (float(x), float(y))
            return
        with self._owning():
            self.placeRequested.emit(float(x), float(y))

    @contextmanager
    def _holding(self):
        """No announcement inside; one at the end when a value differs."""
        self._announce_holds += 1
        try:
            yield
        finally:
            self._announce_holds -= 1
            self._refresh()

    @contextmanager
    def _owning(self):
        previous, self._own = self._own, True
        try:
            yield
        finally:
            self._own = previous

    def _note_move(self, by_user: bool) -> None:
        """The widget's ``_note_strip_move``: a user's move to another
        anchor page, or a viewport height or more from the base, starts
        the autosave; the reader's own moves set the base."""
        place = self._window.place()
        if place is None:
            return
        base = self._base
        if not by_user or base is None:
            self._base = place
            return
        if (place[0] != base[0]
                or abs(place[1] - base[1]) >= max(1, self._window.viewport_height())):
            self._session.note_position_change()

    def _on_position_saved(self) -> None:
        self._base = self._window.place()
