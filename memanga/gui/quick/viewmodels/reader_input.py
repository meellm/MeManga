"""The reader view-model's zoom and pointer input: the bodies of its
zoom, wheel, pinch and pan slots.

A zoom is the reader's own move (its place reaches the view inside
``_owning``); a wheel scroll and a drag are the user's: their place is
asked for outside it, so the view's scroll reports count for the
autosave and drop a saved place still waiting.

A mixin of :class:`reader.ReaderViewModel`, which holds ``_window``,
``_values``, ``_inputs``, ``_clock`` and ``_lines`` and provides
``_refresh`` and ``placeRequested``.
"""

from __future__ import annotations

from PySide6.QtCore import Qt

from ..reader.input import Pan, Pinch, ZoomWheel, wheel_pixels
from ..reader.session import OPEN

_MODIFIER = Qt.KeyboardModifier
# Ctrl (Command on macOS) or Meta (Control on macOS) makes a wheel zoom.
ZOOM_MODIFIERS = _MODIFIER.ControlModifier.value | _MODIFIER.MetaModifier.value
_KEY = Qt.Key
# The interim page-turn keys of a paged layout: key -> (step, land at the
# bottom); the arrows follow the reading direction (see ``_turn``).
TURN_KEYS = {_KEY.Key_PageDown.value: (1, False), _KEY.Key_PageUp.value: (-1, True)}


class Inputs:
    """The input state of the pages on screen."""

    def __init__(self) -> None:
        self.zoom_wheel = ZoomWheel()
        self.pinch = Pinch()
        self.pan = Pan()

    def reset(self) -> None:
        self.zoom_wheel.reset()
        self.pinch.end()
        self.pan.end()


class ReaderInputMixin:
    """Zoom, wheel, pinch, pan and the interim turn keys of the reader
    view-model."""

    def _is_open(self) -> bool:
        return self._values["state"] == OPEN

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

    def _zoom_key(self, key: int, modifiers: int) -> bool:
        """+ / = and - step the zoom (any modifiers, held or not); Ctrl+0
        is 100 %. True when the key was one of them."""
        if key in (_KEY.Key_Plus.value, _KEY.Key_Equal.value):
            self._zoom_step(+1)
        elif key == _KEY.Key_Minus.value:
            self._zoom_step(-1)
        elif key == _KEY.Key_0.value and modifiers & _MODIFIER.ControlModifier.value:
            self._zoom_reset()
        else:
            return False
        return True

    def _wheel(self, angle_x: float, angle_y: float, pixel_x: float, pixel_y: float,
               modifiers: int, x: float, y: float) -> None:
        """With Ctrl or Meta, every 120 units is a zoom step at the
        pointer; else the view scrolls at once."""
        if not self._is_open():
            return
        window = self._window
        if int(modifiers) & ZOOM_MODIFIERS:
            steps = self._inputs.zoom_wheel.steps(angle_y or pixel_y, self._clock())
            for _step in range(abs(steps)):
                window.step_zoom(1 if steps > 0 else -1, (x, y), gesture=True)
            self._refresh()
            return
        self._wheel_scroll(angle_x, angle_y, pixel_x, pixel_y)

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
        if self._is_open():
            self._inputs.pan.start(self._window.x, self._window.y)

    def _panned(self, dx: float, dy: float) -> None:
        if not self._is_open():
            return
        place = self._inputs.pan.to(dx, dy)
        if place is not None:
            self._user_move(*place)

    def _turn(self, key: int, modifiers: int) -> bool:
        """The interim page-turn keys of a paged layout (an open chapter
        only); True when the key was one of them, moved or not."""
        if not self._window.paged or self._values["state"] != OPEN:
            return False
        modifiers &= ~Qt.KeyboardModifier.KeypadModifier.value
        plain = modifiers == Qt.KeyboardModifier.NoModifier.value
        shift = modifiers == Qt.KeyboardModifier.ShiftModifier.value
        window = self._window
        forward = 1 if window.direction == "ltr" else -1
        if key == _KEY.Key_Right.value and plain:
            moved = window.step(forward)
        elif key == _KEY.Key_Left.value and plain:
            moved = window.step(-forward)
        elif key in TURN_KEYS and plain:
            step, bottom = TURN_KEYS[key]
            moved = window.step(step, land_bottom=bottom)
        elif key == _KEY.Key_Space.value and (plain or shift):
            moved = window.step(-1, land_bottom=True) if shift else window.step(1)
        elif key == _KEY.Key_Home.value and plain:
            moved = window.go_to_view(0)
        elif key == _KEY.Key_End.value and plain:
            moved = window.go_to_view(window.view_count() - 1)
        else:
            return False
        if moved:
            self._session.note_position_change()
            self._refresh()
        return True
