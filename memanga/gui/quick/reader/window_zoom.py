"""The page window's zoom (the widget reader's ``_zoom_top``,
``_apply_zoom``, ``_capture_zoom_pin``, ``_relayout_for_zoom`` and
``_on_zoom_settled``).

A zoom lays the chapter out at once, holding one pin: the point under
the pointer for a wheel or pinch step (one pin for a whole gesture),
else the keyboard rule (the strip's top anchor and horizontal centre, a
paged view's centre). Nothing is decoded until the steps stop for
``ZOOM_SETTLE_MS``: the pages on screen stay, stretched, until then.

A mixin of :class:`window.PageWindow`, which holds ``zoom``, the settle
timer, the gesture pin and the clock, and provides ``_lay_out``,
``_hold_position``, ``_keep_centre``, ``_update`` and ``_announce``.
"""

from __future__ import annotations

import logging

from ...pages.reader_layout import ZOOM_LADDER, max_strip_zoom, zoom_step
from . import zoom as zooming
from .strip import STRIP_GAPS, column_width

logger = logging.getLogger("memanga.gui.quick")


class ZoomMixin:
    """Zoom steps and the view's range of the page window."""

    def zoom_top(self) -> float:
        """The highest zoom now: the ladder's top, or lower in a long strip
        (item positions stay exact only so far)."""
        if not self.paged and self.pages:
            width = self._viewport[0] if self._viewport is not None else 0
            return max_strip_zoom(self.page_sizes, column_width(width, self.strip_width),
                                  STRIP_GAPS.get(self.page_gap, 0))
        return ZOOM_LADDER[-1]

    def can_zoom(self) -> tuple[bool, bool]:
        """(out, in): whether a step either way would change the zoom;
        neither without a laid-out chapter."""
        if not self.pages or self.geometry is None:
            return (False, False)
        return zooming.can_step(self.zoom, self.zoom_top())

    def step_zoom(self, direction: int, cursor: tuple[float, float] | None = None, *,
                  gesture: bool = False) -> bool:
        """One rung in (``direction`` > 0) or out."""
        return self.set_zoom(zoom_step(self.zoom, direction, self.zoom_top()), cursor,
                             gesture=gesture)

    def set_zoom(self, level: float, cursor: tuple[float, float] | None = None, *,
                 gesture: bool = False) -> bool:
        """Zoom to ``level`` (clamped), holding the point under ``cursor``
        (view coordinates) or the keyboard rule. Without a laid-out
        chapter the level waits for the first layout. False when the
        level does not change."""
        level = max(ZOOM_LADDER[0], min(float(level), self.zoom_top()))
        if abs(level - self.zoom) < 1e-6:
            return False
        if not self.pages or self.geometry is None or self._viewport is None:
            self.zoom = level
            return True
        if not gesture:
            self._gesture_pin = None
        # Behind a panel the view keeps its centre (nothing is under the
        # pointer).
        pin = None if self.boundary is not None else self._zoom_pin(cursor, gesture)
        self.zoom = level
        self._resize_timer.stop()
        self._zoom_timer.start()
        if pin is None:
            if self.paged:
                self._keep_centre(self._lay_out)
            else:
                self._hold_position(self._lay_out)
            return True
        self._lay_out()
        if isinstance(pin, zooming.PagedPin):
            self.x, self.y = zooming.place_paged(self.geometry, pin, self.zoom, self._viewport)
        else:
            self.x, self.y = zooming.place_strip(self.geometry, pin, self.zoom, self._viewport)
        self._last_window = None
        self._announce_geometry()
        self.place_requested.emit(self.x, self.y)
        self._update()
        self._announce()
        return True

    def clamp(self, x: float, y: float) -> tuple[float, float]:
        """(``x``, ``y``) inside the view's scroll range; (0, 0) without a
        layout or a view."""
        if self.geometry is None or self._viewport is None:
            return (0.0, 0.0)
        return (float(max(0.0, min(self.max_x(), x))), float(max(0.0, min(self.maximum(), y))))

    # ── internals ───────────────────────────────────────────────────

    def _zoom_pin(self, cursor, gesture: bool):
        """The pin under ``cursor``: None without one or outside the view.
        A gesture's later steps keep its first pin while they come fast
        and at the same place."""
        if cursor is None or self._viewport is None or self.geometry is None:
            return None
        vx, vy = float(cursor[0]), float(cursor[1])
        if not (0 <= vx < self._viewport[0] and 0 <= vy < self._viewport[1]):
            return None
        now = self._clock()
        if gesture and self._gesture_pin is not None:
            at, (gx, gy), pin = self._gesture_pin
            if (now - at < zooming.ZOOM_GESTURE_S
                    and abs(gx - vx) < zooming.ZOOM_GESTURE_PX
                    and abs(gy - vy) < zooming.ZOOM_GESTURE_PX
                    and isinstance(pin, zooming.PagedPin) == self.paged):
                self._gesture_pin = (now, (gx, gy), pin)
                return pin
        if self.paged:
            pin = zooming.capture_paged(self.geometry, self.x, self.y, vx, vy, self.zoom)
        else:
            pin = zooming.capture_strip(self.geometry, self.x, self.y, vx, vy, self.zoom)
        self._gesture_pin = (now, (vx, vy), pin) if gesture and pin is not None else None
        return pin

    def _on_zoom_settled(self) -> None:
        """The steps stopped: ask for the sharp pages now."""
        try:
            if self.pages and self.geometry is not None:
                self._last_window = None
                self._update()
                self._announce()
        except Exception:
            logger.exception("The reader could not decode the pages after a zoom")
