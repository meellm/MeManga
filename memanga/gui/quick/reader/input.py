"""The reader's input as values: the key map (one action per reading
key), how far a wheel event scrolls, the Ctrl+wheel step counter, the
paged wheel's turns, the click zones, the pinch's rung and the pan's
place (the widget reader's ``keyPressEvent``, ``_reading_key``,
``_zoom_wheel``, ``_paged_wheel``, ``_zone_click``, ``_handle_pinch``
and drag pan). The view-model feeds them what the page reports and runs
what they decide. Keys and modifiers arrive as integers; ``Qt`` gives
their values only.
"""

from __future__ import annotations

from PySide6.QtCore import Qt

from .layout import nearest_zoom
from .turning import KEY, REPEAT

# A wheel notch scrolls this many px per line of the platform's
# wheelScrollLines (3 by default: 60 px).
WHEEL_LINE_PX = 20
# Ctrl+wheel: each 120 units in one direction is one rung; the count
# restarts after a pause this long or when the direction changes.
WHEEL_ZOOM_UNITS = 120
WHEEL_ZOOM_RESET_S = 0.4
# A left press becomes a pan only this far from the press point.
DRAG_THRESHOLD_PX = 6
# Paged wheel: events closer together than this are one gesture; a
# gesture turns at most once per 120 units, a fine one (events under 120)
# only once.
WHEEL_GESTURE_S = 0.25
WHEEL_TURN_UNITS = 120

_K = Qt.Key
_M = Qt.KeyboardModifier
_CHORD = _M.ControlModifier.value | _M.AltModifier.value | _M.MetaModifier.value
FIT_KEYS = {_K.Key_B.value: "page", _K.Key_W.value: "width", _K.Key_H.value: "height",
            _K.Key_O.value: "original"}
# The reader's letters: never held, never with Ctrl, Alt or Meta.
LETTERS = {_K.Key_R.value: ("retry",), _K.Key_N.value: ("next_chapter",),
           _K.Key_P.value: ("prev_chapter",), _K.Key_G.value: ("go_to_page",),
           _K.Key_F.value: ("fullscreen",)}
# A never-held key seen again this soon is its own repeat, whatever the
# platform's flag says (X11 can miss it).
HELD_GAP_S = 0.12
NEVER_HELD = frozenset({*LETTERS, *FIT_KEYS, _K.Key_F11.value, _K.Key_Escape.value})


class HeldKeys:
    """Tells a held key by time as well as by the platform's flag: the
    same key again within ``HELD_GAP_S`` of its last event is held."""

    def __init__(self) -> None:
        self._key: int | None = None
        self._at = 0.0

    def seen(self, key: int, auto_repeat: bool, now: float) -> bool:
        """Whether ``key`` at ``now`` is held. Every event is remembered,
        flagged or not, so a run of repeats keeps the window open; another
        key in between starts over."""
        held = bool(auto_repeat) or (key == self._key and now - self._at < HELD_GAP_S)
        self._key, self._at = key, now
        return held


def key_action(key: int, modifiers: int, auto_repeat: bool, *, paged: bool,
               direction: str) -> tuple | None:
    """What a key does: an action tuple, or None when it is not a reading
    key (or its condition is not met). Letters and F11 act without Ctrl,
    Alt or Meta and never held; the other keys ignore the modifiers (Shift turns
    Space back); a held reading key acts as a press, as ``REPEAT``."""
    modifiers = int(modifiers) & ~_M.KeypadModifier.value
    source = REPEAT if auto_repeat else KEY
    chord = bool(modifiers & _CHORD)
    shift = bool(modifiers & _M.ShiftModifier.value)
    if key == _K.Key_Escape.value:
        return ("back",) if modifiers == 0 and not auto_repeat else None
    if key in (_K.Key_Plus.value, _K.Key_Equal.value):
        return ("zoom", +1)
    if key == _K.Key_Minus.value:
        return ("zoom", -1)
    if key == _K.Key_0.value:
        return ("zoom_reset",) if modifiers & _M.ControlModifier.value else None
    if key == _K.Key_F11.value:
        return None if auto_repeat or chord else ("fullscreen",)
    if key in FIT_KEYS or key in LETTERS:
        if auto_repeat or chord:
            return None
        if key in LETTERS:
            return LETTERS[key]
        return ("fit", FIT_KEYS[key]) if paged else ("none",)
    space = key == _K.Key_Space.value
    if key == _K.Key_PageDown.value or (space and not shift):
        return ("smart" if paged else "screen", +1, source)
    if key == _K.Key_PageUp.value or (space and shift):
        return ("smart" if paged else "screen", -1, source)
    if key in (_K.Key_Left.value, _K.Key_Right.value):
        if not paged:
            return ("pan", -1 if key == _K.Key_Left.value else +1)
        forward = _K.Key_Left.value if direction == "rtl" else _K.Key_Right.value
        return ("turn", +1 if key == forward else -1, source)
    if key == _K.Key_Home.value:
        return ("view", "first") if paged else ("edge", "top")
    if key == _K.Key_End.value:
        return ("view", "last") if paged else ("edge", "bottom")
    if key in (_K.Key_Down.value, _K.Key_Up.value):
        step = +1 if key == _K.Key_Down.value else -1
        return ("inside", step) if paged else ("half", step, source)
    return None


def zone(x: float, width: float) -> int:
    """The click zone at ``x``: -1 the left third, +1 the right third, 0
    the centre (and without a width)."""
    if width <= 0:
        return 0
    if x < width / 3:
        return -1
    if x >= width * 2 / 3:
        return +1
    return 0


class PagedWheel:
    """The paged wheel: it scrolls the page while it can, stops at the
    page's edge for the rest of that gesture, then turns one view per
    120 units (a gesture of finer events once)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._at: float | None = None
        self._count = 0.0
        self._scrolled = False
        self._locked = False

    def feed(self, dx: float, dy: float, now: float, *, can_forward: bool,
             can_back: bool) -> str:
        """"scroll", "swallow", "forward" or "back" for one event."""
        if dy == 0 or abs(dy) < abs(dx):
            return "scroll"  # mostly horizontal: never a turn
        if self._at is None or now - self._at >= WHEEL_GESTURE_S:
            self._count = 0.0
            self._scrolled = False
            self._locked = False
        self._at = now
        forward = dy < 0
        if can_forward if forward else can_back:
            self._scrolled = True
            self._count = 0.0
            return "scroll"
        if self._scrolled or self._locked:
            return "swallow"
        if self._count and (self._count > 0) != (dy > 0):
            self._count = 0.0
        self._count += dy
        if abs(self._count) < WHEEL_TURN_UNITS:
            return "swallow"
        self._count = 0.0
        if abs(dy) < WHEEL_TURN_UNITS:
            self._locked = True
        return "forward" if forward else "back"


def wheel_pixels(angle: float, pixel: float, lines: int) -> float:
    """How far one wheel event moves the content towards its positive
    delta: the event's pixels when it has them, else its notches times
    the platform's lines. The page passes pixels only for a touchpad
    gesture (or an event without notches): a wheel's are dropped there."""
    if pixel:
        return float(pixel)
    return angle / 120 * max(1, int(lines)) * WHEEL_LINE_PX


class ZoomWheel:
    """Counts Ctrl+wheel deltas into zoom steps."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._count = 0.0
        self._at: float | None = None

    def steps(self, delta: float, now: float) -> int:
        """The steps ``delta`` completes (positive zooms in)."""
        if (self._at is None or now - self._at > WHEEL_ZOOM_RESET_S
                or (self._count and (delta > 0) != (self._count > 0))):
            self._count = 0.0
        self._at = now
        self._count += delta
        steps = int(self._count / WHEEL_ZOOM_UNITS)
        self._count -= steps * WHEEL_ZOOM_UNITS
        return steps


class Pinch:
    """A pinch zooms to the rung nearest the zoom it began at times its
    scale."""

    def __init__(self) -> None:
        self._start: float | None = None

    def start(self, level: float) -> None:
        self._start = float(level)

    def rung(self, scale: float, level: float, top: float) -> float | None:
        """The rung for ``scale``; None when it is ``level`` already."""
        if scale <= 0:
            return None
        if self._start is None:
            self._start = float(level)
        rung = nearest_zoom(self._start * scale, top)
        return rung if abs(rung - level) > 1e-6 else None

    def end(self) -> None:
        self._start = None


class Pan:
    """A drag moves the view by the pointer's movement since the press,
    the other way."""

    def __init__(self) -> None:
        self._start: tuple[float, float] | None = None

    def start(self, x: float, y: float) -> None:
        self._start = (float(x), float(y))

    def to(self, dx: float, dy: float) -> tuple[float, float] | None:
        """The view's top left for a pointer moved by (``dx``, ``dy``);
        None outside a drag."""
        if self._start is None:
            return None
        return (self._start[0] - dx, self._start[1] - dy)

    def shift(self, dx: float, dy: float) -> None:
        """The view was moved under the drag by (``dx``, ``dy``), holding
        what it shows: the drag goes on from there."""
        if self._start is not None:
            self._start = (self._start[0] + dx, self._start[1] + dy)

    @property
    def active(self) -> bool:
        """A drag is in progress."""
        return self._start is not None

    def end(self) -> None:
        self._start = None
