"""The page window's layouts: switching between the continuous strip and
the paged layouts at the same place, and turning views (the widget
reader's ``_set_view_mode``, ``_go_to_view``, ``_go_to_page`` and the
paged relayout that keeps the view's centre).

A mixin of :class:`window.PageWindow`, which holds the state used here
(``mode``, ``views``, ``current_page``, ``geometry``, the viewports and
``x`` / ``y``) and provides ``_lay_out``, ``_update``, ``_announce`` and
``_minimums``.
"""

from __future__ import annotations

from typing import Callable

from ...pages.reader_layout import (Anchor, dominant_page, page_at_fraction, resolve_anchor,
                                     step_view, view_index)
from . import paged
from .options import VIEW_MODES
from .position import Saved
from .strip import StripGeometry, lay_out


class LayoutsMixin:
    """Layout switches and page turns of the page window."""

    def view_count(self) -> int:
        """The number of views of a paged layout (0 in the strip)."""
        return len(self.views) if self.paged else 0

    def view_at(self) -> int:
        """The index of the current view (0 in the strip)."""
        return view_index(self.views, self.current_page) if self.paged and self.views else 0

    def set_layout(self, mode: str) -> bool:
        """Switch to ``mode`` at the same place: from the strip, the view
        of the page filling most of it; to the strip, the top of the
        view's first page. Pixels in memory stay. False when ``mode`` is
        unknown or current."""
        if mode not in VIEW_MODES or mode == self.mode:
            return False
        page = self.current_page if self.paged else self._dominant()
        self.mode = mode
        self._resize_timer.stop()
        self._start = None
        self.restoring = False
        if not self.pages:
            self.views = []
            return True
        self.views = (paged.views_for(self.page_sizes, mode, self.cover_alone)
                      if self.paged else [])
        self.current_page = (self.views[view_index(self.views, page)][0]
                             if self.views else page)
        self._last_window = None
        if self._viewport is None:
            if not self.paged and page > 0:
                self._start = Saved(anchor=Anchor(page, 0.0))
                self.restoring = True
            return True
        self._lay_out()
        self._announce_geometry()
        if self.paged:
            self._place_corner()
        else:
            geometry = self.geometry
            self.travel_page = page
            self.x = 0.0
            self.y = min(float(resolve_anchor(geometry.offsets, geometry.heights,
                                              Anchor(page, 0.0))), self.maximum())
            self.place_requested.emit(self.x, self.y)
        self._update()
        self._announce()
        return True

    def go_to_view(self, index: int, *, land_bottom: bool = False) -> bool:
        """Show view ``index`` (clamped) of a paged layout, from its reading
        corner (the bottom one with ``land_bottom``). It is laid out for
        the viewport the views were decoded for. False when it is the
        current view or nothing is paged."""
        if not self.paged or not self.views:
            return False
        index = max(0, min(len(self.views) - 1, int(index)))
        current = self.view_at()
        if index == current:
            return False
        self.travel = 1 if index > current else -1
        self.current_page = self.views[index][0]
        if self.geometry is not None and self._layout_viewport is not None:
            self._lay_out_view()
            self._announce_geometry()
            self._place_corner(bottom=land_bottom)
            self._update()
        self._announce()
        return True

    def go_to_page(self, page: int) -> bool:
        """Show the view holding ``page``."""
        if not self.pages:
            return False
        page = max(0, min(len(self.pages) - 1, int(page)))
        return self.go_to_view(view_index(self.views, page))

    def step(self, direction: int, *, land_bottom: bool = False) -> bool:
        """Turn one view forward (``direction`` > 0) or back."""
        if not self.paged or not self.views:
            return False
        return self.go_to_view(step_view(self.views, self.view_at(), direction),
                               land_bottom=land_bottom)

    # ── internals ───────────────────────────────────────────────────

    def _saved_page(self, saved: Saved | None) -> int:
        """The page a saved place names, for a paged layout (an older ratio
        record through the strip's heights, as the widget reader does)."""
        if saved is None:
            return 0
        if saved.anchor is not None:
            return saved.anchor.page
        if saved.ratio is not None:
            width = self._viewport[0] if self._viewport is not None else 0
            return page_at_fraction(lay_out(self.page_sizes, width).heights, saved.ratio)
        return 0

    def _dominant(self) -> int:
        """The strip's page filling most of the view (the saved place's
        page while it is being restored)."""
        if self.restoring and self._start is not None and self._start.anchor is not None:
            return self._start.anchor.page
        geometry = self.geometry
        if not isinstance(geometry, StripGeometry) or self._viewport is None:
            return 0
        return dominant_page(geometry.offsets, geometry.heights, int(self.y), self._viewport[1])

    def _lay_out_view(self) -> None:
        """The current view for the recorded viewport."""
        if not self.views:
            self.views = paged.views_for(self.page_sizes, self.mode, self.cover_alone)
        view = self.views[view_index(self.views, self.current_page)]
        self.current_page = view[0]
        self.geometry = paged.lay_out(self.page_sizes, view, self._layout_viewport, self.fit,
                                      self.direction, minimums=self._minimums())

    def _place_corner(self, bottom: bool = False) -> None:
        x, y = paged.reading_corner(self.geometry, self._layout_viewport, self.direction,
                                    bottom)
        self.x, self.y = float(x), float(y)
        self.place_requested.emit(self.x, self.y)

    def _keep_centre(self, change: Callable[[], None]) -> None:
        """Run ``change`` (a new paged layout) keeping the point at the
        view's centre (an axis at its start stays there)."""
        before = self._layout_viewport
        content = (self.content_width, self.content_height)
        centre = paged.capture_centre(self.x, self.y, before, content)
        change()
        x, y = paged.restore_centre(centre, self._layout_viewport,
                                    (self.content_width, self.content_height))
        self.x, self.y = float(x), float(y)
        self._announce_geometry()
        self.place_requested.emit(self.x, self.y)
        self._update()
        self._announce()
