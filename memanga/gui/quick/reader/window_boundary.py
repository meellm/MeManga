"""The page window at the chapter's ends: the paged layouts' end and start
panels, the room under the strip's last page for its end panel, and what
the read rule asks of the strip (the widget reader's ``_enter_boundary``,
``_leave_boundary``, ``_at_strip_bottom`` and ``layout``'s
``strip_read`` and ``page_end``).

While a paged panel shows (``boundary``), the window shows no pages and
its content is the viewport; the view stays current underneath, so
leaving the panel shows it again from its reading corner. The strip's
``tail`` is the end panel's room: content, never chapter (the read rule
and the progress count pages only).

A mixin of :class:`window.PageWindow`, which holds ``boundary``,
``tail``, ``geometry``, the viewport and ``x`` / ``y`` and provides
``_place_corner``, ``_hold_position``, ``_update`` and ``_announce``.
"""

from __future__ import annotations

from .layout import page_end as layout_page_end
from .layout import strip_read as layout_strip_read
from .strip import StripGeometry

BOUNDARIES = ("start", "end")


class BoundaryMixin:
    """Panels, the strip's tail and the read rule's measures."""

    def set_boundary(self, kind: str | None, *, land_bottom: bool = False) -> bool:
        """Show the ``kind`` panel ("start" or "end") of a paged layout in
        place of the view, or (None) the view again from its reading
        corner (the bottom one with ``land_bottom``). False when nothing
        changes."""
        if kind is not None and (kind not in BOUNDARIES or not self.paged or not self.views):
            return False
        if kind == self.boundary:
            return False
        self.boundary = kind
        if self.geometry is not None and self._layout_viewport is not None:
            self._announce_geometry()
            self._place_corner(bottom=land_bottom)
            self._update()
        self._announce()
        return True

    def set_tail(self, height: float) -> None:
        """The room under the strip's last page (its end panel and the gap
        above it), holding the place; a view at the bottom stays at the
        bottom, so the panel growing (its read mark) never leaves the next
        forward key short of the arming."""
        height = max(0, int(round(height)))
        if height == self.tail:
            return
        if self.paged or not self.pages or self.geometry is None:
            self.tail = height
            return

        def change() -> None:
            self.tail = height

        self._hold_position(change, keep_bottom=self.at_bottom())

    def strip_end(self) -> int:
        """The bottom of the strip's last page (0 otherwise)."""
        geometry = self._strip()
        if geometry is None or not geometry.offsets:
            return 0
        return int(geometry.offsets[-1] + geometry.heights[-1])

    def strip_read(self) -> bool:
        """The strip's read rule: the last page's bottom is on screen, and
        no page is still to come."""
        geometry = self._strip()
        if geometry is None or self._viewport is None or self.restoring or self.pending:
            return False
        return layout_strip_read(geometry.offsets, geometry.heights, int(self.y),
                                 self._viewport[1])

    def page_end(self) -> int:
        """The scroll position that shows the last page's bottom (the
        panel under it is not part of the chapter)."""
        geometry = self._strip()
        if geometry is None or self._viewport is None:
            return 0
        return layout_page_end(geometry.offsets, geometry.heights, self._viewport[1])

    def at_bottom(self) -> bool:
        """The strip is at the end of its range (the panel included)."""
        if self._strip() is None or self._viewport is None or self.restoring:
            return False
        return self.y >= self.maximum() - 0.5

    def reveal(self, top: float, bottom: float, margin: int = 50) -> bool:
        """The smallest vertical move that shows content ``top`` to
        ``bottom`` with ``margin`` around it (its top first when it is
        taller than the view), as the reader's own place. False when it
        is already shown."""
        height = self.viewport_height()
        if self.geometry is None or height <= 0:
            return False
        low, high = float(top) - margin, float(bottom) + margin
        y = self.y
        if low < y or high - low > height:
            y = low
        elif high > y + height:
            y = high - height
        y = max(0.0, min(self.maximum(), y))
        if abs(y - self.y) < 0.5:
            return False
        self.y = y
        self.place_requested.emit(self.x, self.y)
        return True

    # ── internals ───────────────────────────────────────────────────

    def _strip(self) -> StripGeometry | None:
        """The strip's layout while there is one with pages."""
        geometry = self.geometry
        if self.paged or not self.pages or not isinstance(geometry, StripGeometry):
            return None
        return geometry
