"""The reader's pointer input as numbers (no Qt): how far a wheel event
scrolls, the Ctrl+wheel step counter, the pinch's rung and the pan's
place (the widget reader's ``_zoom_wheel``, ``_handle_pinch`` and drag
pan). The view-model feeds them what the page's handlers report and
decides what moves."""

from __future__ import annotations

from ...pages.reader_layout import nearest_zoom

# A wheel notch scrolls this many px per line of the platform's
# wheelScrollLines (3 by default: 60 px).
WHEEL_LINE_PX = 20
# Ctrl+wheel: each 120 units in one direction is one rung; the count
# restarts after a pause this long or when the direction changes.
WHEEL_ZOOM_UNITS = 120
WHEEL_ZOOM_RESET_S = 0.4
# A left press becomes a pan only this far from the press point.
DRAG_THRESHOLD_PX = 6


def wheel_pixels(angle: float, pixel: float, lines: int) -> float:
    """How far one wheel event moves the content towards its positive
    delta: the event's pixels when it has them (high-resolution
    touchpads), else its notches times the platform's lines."""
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

    def end(self) -> None:
        self._start = None
