"""The reader's zoom (no Qt): the label and steps of the ladder, and the
pins that keep a point of the content under the pointer through a zoom
(the widget reader's ``_capture_zoom_pin``, ``_relayout_for_zoom``,
``_strip_h_centre`` and ``_place_strip_h_centre``).

A pin's horizontal offset (and a paged pin's vertical one) is measured
from the content's centre and stored at 100 %: the pages are centred in
a content area at least as large as the view, so the same offset times
the new zoom is the same point of the page.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...pages.reader_layout import (ZOOM_LADDER, Anchor, capture_anchor, centred_pin,
                                     strip_pin_scroll, zoom_step)

ZOOM_SETTLE_MS = 150
# Steps of one wheel or pinch gesture closer than this in time, with the
# pointer within ZOOM_GESTURE_PX, keep the gesture's first pin.
ZOOM_GESTURE_S = 0.4
ZOOM_GESTURE_PX = 4

__all__ = ["ZOOM_GESTURE_PX", "ZOOM_GESTURE_S", "ZOOM_LADDER", "ZOOM_SETTLE_MS", "PagedPin",
           "StripPin", "can_step", "capture_paged", "capture_strip", "clamp", "h_centre",
           "label", "place_h_centre", "place_paged", "place_strip"]


def label(level: float) -> str:
    """The zoom as the bar shows it ("110%")."""
    return f"{round(level * 100)}%"


def can_step(level: float, top: float) -> tuple[bool, bool]:
    """Whether a step out and a step in would change ``level`` (at most
    ``top``)."""
    return (abs(zoom_step(level, -1, top) - level) > 1e-6,
            abs(zoom_step(level, +1, top) - level) > 1e-6)


@dataclass(frozen=True)
class StripPin:
    point: Anchor  # the strip point under the pointer
    vy: float  # the pointer's height in the view
    dx: float  # from the content's centre, at 100 %
    vx: float


@dataclass(frozen=True)
class PagedPin:
    dx: float  # from the content's centre, at 100 %
    dy: float
    vx: float
    vy: float


def _within(value: float, half: float) -> float:
    return max(-half, min(half, value))


def capture_strip(geometry, x: float, y: float, vx: float, vy: float,
                  zoom: float) -> StripPin | None:
    """The strip point under the view point (``vx``, ``vy``) with the
    view's top left at (``x``, ``y``); None for a strip without pages."""
    if not geometry.offsets:
        return None
    point = capture_anchor(geometry.offsets, geometry.heights, y + vy)
    half = geometry.sizes[point.page][0] / 2
    dx = _within(x + vx - geometry.content_width / 2, half)
    return StripPin(point, float(vy), dx / max(zoom, 1e-9), float(vx))


def capture_paged(geometry, x: float, y: float, vx: float, vy: float,
                  zoom: float) -> PagedPin:
    """The view point under (``vx``, ``vy``), kept inside the view's
    pages."""
    sizes = list(geometry.sizes.values())
    half_w = sum(width for width, _height in sizes) / 2
    half_h = max((height for _width, height in sizes), default=0) / 2
    zoom = max(zoom, 1e-9)
    dx = _within(x + vx - geometry.content_width / 2, half_w)
    dy = _within(y + vy - geometry.content_height / 2, half_h)
    return PagedPin(dx / zoom, dy / zoom, float(vx), float(vy))


def clamp(geometry, viewport: tuple[int, int], x: float, y: float) -> tuple[float, float]:
    """(``x``, ``y``) inside the scroll range of ``geometry`` in
    ``viewport``."""
    max_x = max(0, geometry.content_width - int(viewport[0]))
    max_y = max(0, geometry.content_height - int(viewport[1]))
    return (float(max(0, min(max_x, x))), float(max(0, min(max_y, y))))


def place_strip(geometry, pin: StripPin, zoom: float,
                viewport: tuple[int, int]) -> tuple[float, float]:
    """The view's top left that puts the pinned point back under the
    pointer in the strip laid out at ``zoom``."""
    y = strip_pin_scroll(geometry.offsets, geometry.heights, pin.point, pin.vy)
    x = centred_pin(geometry.content_width, pin.dx * zoom, pin.vx)
    return clamp(geometry, viewport, x, y)


def place_paged(geometry, pin: PagedPin, zoom: float,
                viewport: tuple[int, int]) -> tuple[float, float]:
    """The same for a paged view."""
    x = centred_pin(geometry.content_width, pin.dx * zoom, pin.vx)
    y = centred_pin(geometry.content_height, pin.dy * zoom, pin.vy)
    return clamp(geometry, viewport, x, y)


def h_centre(x: float, viewport_width: float, content_width: float) -> float | None:
    """The content fraction at the view's horizontal centre; None without
    content."""
    if content_width <= 0:
        return None
    return (x + viewport_width / 2) / content_width


def place_h_centre(fraction: float, viewport_width: float, content_width: float) -> float:
    """The view's left edge that puts ``fraction`` back at its centre."""
    maximum = max(0, int(content_width) - int(viewport_width))
    value = int(round(fraction * content_width - viewport_width / 2))
    return float(max(0, min(maximum, value)))
