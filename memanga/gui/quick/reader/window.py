"""Which pages of the open chapter are decoded, kept and shown, in each
layout.

The widget reader's page window (``_window_plan``, ``_update_page_window``,
``_on_page_ready``, the size corrections and the raster rules) and its
layouts (``_set_view_mode``, ``_go_to_view``, the paged relayout). In the
continuous strip the kept range has rows (``rows()``); in a paged layout
(one page, or two-page spreads) only the current view's pages do, and the
views around it are decoded at the size they will be shown at
(``window_plan``). Pages are decoded on the worker pool of the reused
``PageLoader``; only shown pages hold pixels besides the cache.

A chapter opens at its saved place (``open(pages, saved)``), resolved at
the first layout in the strip, as a view in a paged layout. A page that
could not be loaded keeps a slot of at least ``FAILED_SLOT``
(``TOO_LARGE_SLOT`` without Retry) for its message; a slot that grew is
laid out again with the place held. The window asks for places in two
dimensions (``place_requested``) and is told every scroll (``scrolled``).

A chapter read online opens before all its pages are there: a ``pending``
page has a slot in the shape of the page before it and is never asked of
the loader; ``page_arrived`` gives it its file and its shape with the place
held, and ``settle`` ends the wait (a page that never arrived shows as
failed, and only opening the chapter again can bring it).

The zoom (``window_zoom``) multiplies every layout; it is kept from
chapter to chapter, and while its steps keep coming nothing is decoded.
At the chapter's ends a paged layout shows a panel instead of the view,
and the strip has room under its last page for one (``window_boundary``).
"""

from __future__ import annotations

import logging
import time
from typing import Callable, Collection

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from ....image_limits import exceeds_pixel_limit
from .layout import (Anchor, capture_anchor, dominant_page, raster_size,
                                     resolve_anchor, view_index, visible_range)
from .page_files import DECODE_TOO_LARGE, FilesInUse, PageLoader, PageRef
from . import paged
from .image_cache import ImageCache
from .options import BUILT_INS, PAGED_MODES, VIEW_MODES
from .position import PagedPlace, Saved
from .retired import retire
from .strip import (StripGeometry, column_width, lay_out, set_shape, shape_size, shape_sizes,
                    with_minimums)
from .window_boundary import BoundaryMixin
from .window_layouts import LayoutsMixin
from .window_plan import paged_plan, strip_plan
from .window_zoom import ZoomMixin
from .zoom import ZOOM_SETTLE_MS, h_centre, place_h_centre
from .window_rows import (EMPTY, FAILED, PREVIEW, SHARP, TOO_LARGE, page_description,
                          page_message, page_tiles)

logger = logging.getLogger("memanga.gui.quick")

PAGE_CACHE_BYTES = 192 * 1024 * 1024
RESIZE_DEBOUNCE_MS = 120
# The smallest slot of a page that could not be loaded: its message over a
# Retry button, or the message alone for a page too large to show.
FAILED_SLOT = (240, 96)
TOO_LARGE_SLOT = (240, 64)


def _defer(fn: Callable[[], None]) -> None:
    QTimer.singleShot(0, fn)


class PageWindow(LayoutsMixin, ZoomMixin, BoundaryMixin, QObject):
    """The pages around the reading position of one open chapter."""

    rows_changed = Signal()  # rows() differs
    geometry_changed = Signal()  # the content size differs
    place_requested = Signal(float, float)  # put the view's top left at (x, y)

    def __init__(self, files: FilesInUse | None, parent: QObject | None = None, *,
                 loader: PageLoader | None = None, cache: ImageCache | None = None,
                 defer: Callable[[Callable[[], None]], object] | None = None,
                 clock: Callable[[], float] | None = None) -> None:
        super().__init__(parent)
        # A loader made here is retired on shutdown (see retired.py).
        self._owns_loader = loader is None
        self._loader = loader if loader is not None else PageLoader(parent=self, files=files)
        self._loader.page_ready.connect(self._on_page_ready)
        self._cache = cache if cache is not None else ImageCache(PAGE_CACHE_BYTES)
        self._defer = defer if defer is not None else _defer
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(RESIZE_DEBOUNCE_MS)
        self._resize_timer.timeout.connect(self._on_resize_timeout)
        # The zoom stays from chapter to chapter (not in _reset_state), and
        # so does the room of the strip's end panel.
        self.zoom = 1.0
        self.tail = 0
        self._clock = clock if clock is not None else time.monotonic
        # (time, cursor, pin) of the wheel or pinch gesture under way.
        self._gesture_pin: tuple | None = None
        self._zoom_timer = QTimer(self)
        self._zoom_timer.setSingleShot(True)
        self._zoom_timer.setInterval(ZOOM_SETTLE_MS)
        self._zoom_timer.timeout.connect(self._on_zoom_settled)
        self._viewport: tuple[int, int] | None = None
        # The viewport the current paged view was laid out for (a turn
        # keeps it; a resize lays out again after the debounce).
        self._layout_viewport: tuple[int, int] | None = None
        self._ratio = 1.0
        self._announced_rows: list[tuple] = []
        self._announced_size = (0, 0)
        self._set_options(BUILT_INS)
        self._reset_state()

    # ── what the view-model reads ───────────────────────────────────

    @property
    def serial(self) -> int:
        """The loader's token: page ids of an older chapter name another."""
        return self._loader.token

    @property
    def paged(self) -> bool:
        return self.mode in PAGED_MODES

    @property
    def content_width(self) -> int:
        if self.geometry is None:
            return 0
        if self.boundary is not None:
            return self.viewport_width()
        return self.geometry.content_width

    @property
    def content_height(self) -> int:
        """The layout's height; the viewport's while a panel shows, and
        the strip's with the room of its end panel."""
        if self.geometry is None:
            return 0
        if self.boundary is not None:
            return self.viewport_height()
        if not self.paged and self.pages:
            return self.geometry.content_height + self.tail
        return self.geometry.content_height

    def rows(self) -> list[tuple]:
        """One row per page shown (the roles of ``models.reader_window``):
        the kept range in the strip, the current view's pages when paged."""
        if self.geometry is None or self.boundary is not None:
            return []
        low, high = self._shown_range()
        return [self._row(page) for page in range(low, high + 1)]

    def viewport_height(self) -> int:
        return self._viewport[1] if self._viewport is not None else 0

    def viewport_width(self) -> int:
        return self._viewport[0] if self._viewport is not None else 0

    def maximum(self) -> float:
        """The largest vertical scroll position: the content less the
        viewport."""
        if self.geometry is None or self._viewport is None:
            return 0.0
        return float(max(0, self.content_height - self._viewport[1]))

    def max_x(self) -> float:
        """The largest horizontal scroll position (0 while the content
        fits the view's width)."""
        if self.geometry is None or self._viewport is None:
            return 0.0
        return float(max(0, self.content_width - self._viewport[0]))

    def anchor(self) -> Anchor | None:
        """The page at the top of the strip and the fraction of it scrolled
        past; while restoring, the saved place (None for an older ratio
        record not yet resolved, and in a paged layout)."""
        if self.paged:
            return None
        if self.restoring:
            return self._start.anchor if self._start is not None else None
        geometry = self.geometry
        if geometry is None or not self.pages:
            return None
        return capture_anchor(geometry.offsets, geometry.heights, self.y)

    def place(self) -> tuple[int, float] | None:
        """(anchor page, scroll position) in the strip; None without one
        and in a paged layout (turns, not scrolls, move its place)."""
        anchor = self.anchor()
        if anchor is None or self.geometry is None:
            return None
        return (anchor.page, self.y)

    def position(self):
        """What a save needs. In the strip: the anchor, its scroll
        position, the largest scroll position and whether the saved place
        is still being restored; in a paged layout a :class:`PagedPlace`.
        None when there is no place."""
        if not self.pages:
            return None
        if self.paged:
            if not self.views:
                return None
            return PagedPlace(self.mode, tuple(self.views), self.current_page)
        if self.restoring:
            anchor = self._start.anchor if self._start is not None else None
            return (anchor or Anchor(0, 0.0), 0.0, 0.0, True)
        anchor = self.anchor()
        if anchor is None:
            return None
        geometry = self.geometry
        y = float(resolve_anchor(geometry.offsets, geometry.heights, anchor))
        return (anchor, y, self.maximum(), False)

    def image(self, serial: int, page: int, width: int, height: int) -> QImage | None:
        """The pixels of ``page`` at a ``width`` x ``height`` raster of
        chapter ``serial``: what the page shows, else the cache's."""
        if serial != self._loader.token:
            return None
        key = (page, width, height)
        shown = self.shown.get(page)
        if shown is not None and shown[0] == key:
            return shown[1]
        return self._cache.get(key)

    # ── requests ────────────────────────────────────────────────────

    def open(self, pages: list[PageRef], saved: Saved | None = None, *,
             options: dict | None = None, pending: Collection[int] = ()) -> None:
        """Show ``pages`` (a new chapter) from its start, or from ``saved``,
        with ``options`` (``options.resolve``; the built-ins when None).
        The pages of ``pending`` are still to come (:meth:`page_arrived`,
        :meth:`settle`)."""
        self._loader.reset()
        self._cache.clear()
        self._resize_timer.stop()
        self._zoom_timer.stop()
        self._gesture_pin = None
        self._reset_state()
        self._set_options(options if options is not None else BUILT_INS)
        self.pages = list(pages)
        self.pending = set(pending)
        self.page_sizes = shape_sizes(self.pages, self.pending)
        # A page whose header declares more than the pixel limit is never
        # decoded: it shows its message from the start.
        self.too_large = {i for i, ref in enumerate(self.pages)
                          if exceeds_pixel_limit(ref.width, ref.height)}
        self.failed = set(self.too_large)
        if self.paged:
            self.views = paged.views_for(self.page_sizes, self.mode, self.cover_alone)
            if self.views:
                self.current_page = self.views[view_index(self.views,
                                                          self._saved_page(saved))][0]
        elif saved is not None and (saved.ratio is not None or (
                saved.anchor is not None and (saved.anchor.page, saved.anchor.offset) != (0, 0.0))):
            self._start = saved
            self.restoring = True
        if self._viewport is not None and (self.pages or not self.paged):
            self._first_layout(always_place=True)
        self._announce()

    def page_arrived(self, page: int, ref: PageRef) -> None:
        """The pending ``page`` is there: it takes its shape (the pending
        pages after it stand in with the same) with the place held (a
        strip view at the bottom stays at the bottom), and is asked for
        when it is near the reading position."""
        if page not in self.pending:
            return
        keep = self._keeps_bottom()
        self.pending.discard(page)
        self.pages[page] = ref
        if exceeds_pixel_limit(ref.width, ref.height):
            self.too_large.add(page)
            self.failed.add(page)
        set_shape(self.page_sizes, page, shape_size(ref), self.pending)
        self._sizes_changed(keep_bottom=keep)

    def settle(self, never_arrived: Collection[int] = ()) -> None:
        """No page is pending any more. Those of ``never_arrived`` could
        not be loaded; having no file, :meth:`retry` cannot bring them
        (a strip view at the bottom stays at the bottom)."""
        keep = self._keeps_bottom()
        self.never_arrived = self.pending & set(never_arrived)
        self.pending = set()
        self.failed |= self.never_arrived
        if not self._restack(keep_bottom=keep):
            self._announce()

    def close(self) -> None:
        """No chapter: no rows, no pixels, no content."""
        self._clear()
        self._announce()

    def shutdown(self) -> None:
        """Application close: :meth:`close` without signals, and the
        workers stop. The loader is retired: a worker still finishing an
        emit never meets a deleted object."""
        self._clear()
        self._loader.shutdown()
        if self._owns_loader:
            self._owns_loader = False
            retire(self._loader, self._loader.page_ready, self._on_page_ready)

    def set_viewport(self, width: float, height: float, ratio: float) -> None:
        """The view's size and the screen's pixel ratio. A size of 0
        forgets the viewport (the view is gone)."""
        width, height = int(width), int(height)
        ratio = float(ratio) if ratio and ratio > 0 else 1.0
        if width <= 0 or height <= 0:
            self._viewport = None
            self._resize_timer.stop()
            return
        old = self._viewport
        self._viewport = (width, height)
        ratio_changed = abs(ratio - self._ratio) > 1e-6
        self._ratio = ratio
        if not self.pages:
            return
        if old is None or self.geometry is None:
            self._first_layout(always_place=False)
            self._announce()
            return
        if self.paged:
            if (width, height) != self._layout_viewport:
                # Fitted again once the size settles, holding the centre.
                self._resize_timer.start()
        elif column_width(width, self.strip_width) != self.geometry.column:
            # Laid out again once the size settles, holding the position.
            self._resize_timer.start()
        elif width != old[0]:
            # Same column, another width: the pages are centred again; the
            # offsets (and so the position) do not change.
            self._lay_out()
            self._announce_geometry()
        if ratio_changed:
            self._refresh_rasters()
        self._update()
        self._announce()

    def scrolled(self, x: float, y: float, by_user: bool = False) -> None:
        """The view's top left is at (``x``, ``y``) (``by_user``: not the
        reader's own move). In the strip, returns at once when neither the
        visible pages nor the travel changed; the user scrolling before
        the saved place could be resolved wins over it."""
        if by_user and self._start is not None:
            self._start = None
            self.restoring = False
        self.x, self.y = float(x), float(y)
        geometry = self.geometry
        if self.paged or geometry is None or self._viewport is None:
            return
        top, height = int(self.y), self._viewport[1]
        visible = visible_range(geometry.offsets, geometry.heights, top, height)
        # Travel follows the dominant page rising or falling; a scroll
        # inside one page does not flip it.
        page = dominant_page(geometry.offsets, geometry.heights, top, height)
        if page != self.travel_page:
            self.travel = 1 if page > self.travel_page else -1
            self.travel_page = page
        if (visible, self.travel) == self._last_window:
            return
        self._update()
        self._announce()

    def retry(self, page: int) -> bool:
        """Try a page that could not be loaded once more: back to its
        stand-in at its layout size (laid out again with the place held
        when its slot had grown), one request. Never a page too large to
        show or one that never arrived. True when asked."""
        if (page not in self.failed or page in self.too_large or page in self.never_arrived
                or not 0 <= page < len(self.pages)):
            return False
        self.failed.discard(page)
        self.shown.pop(page, None)
        if not self._restack():
            self._announce()
        raster = self.rasters.get(page)
        if raster is not None:
            self._loader.request(page, self.pages[page], raster[0], raster[1])
        return True

    def retry_visible(self) -> int:
        """Retry every such page on screen; how many were asked."""
        visible = self._visible()
        if visible is None:
            return 0
        return sum(self.retry(page) for page in range(visible[0], visible[1] + 1)
                   if page in self.failed and page not in self.too_large)

    # ── internals ───────────────────────────────────────────────────

    def _set_options(self, options: dict) -> None:
        mode = options.get("mode", BUILT_INS["mode"])
        self.mode = mode if mode in VIEW_MODES else BUILT_INS["mode"]
        self.direction = options.get("direction", BUILT_INS["direction"])
        self.fit = options.get("fit", BUILT_INS["fit"])
        self.cover_alone = bool(options.get("cover_alone", BUILT_INS["cover_alone"]))
        self.strip_width = options.get("strip_width", BUILT_INS["strip_width"])
        self.page_gap = options.get("page_gap", BUILT_INS["page_gap"])

    def _reset_state(self) -> None:
        self.pages: list[PageRef] = []
        self.page_sizes: list[tuple[int, int] | None] = []
        # Pages still to come, and (failed too) those that never came.
        self.pending: set[int] = set()
        self.never_arrived: set[int] = set()
        self.too_large: set[int] = set()
        self.failed: set[int] = set()
        self.geometry: StripGeometry | paged.ViewGeometry | None = None
        # The strip before failed pages' slots grew (rasters follow it).
        self._base: StripGeometry | None = None
        self._start: Saved | None = None
        self.restoring = False
        self.views: list[tuple[int, int]] = []
        self.current_page = 0
        # The paged panel shown in place of the view: None, "start", "end".
        self.boundary: str | None = None
        self.rasters: dict[int, tuple[int, int]] = {}
        # page -> (cache key, image) of what its item displays.
        self.shown: dict[int, tuple[tuple, QImage]] = {}
        self.keep = (0, -1)
        self.travel = 1
        self.travel_page = 0
        self.x = 0.0
        self.y = 0.0
        self._last_window: tuple | None = None
        self._fix_serial: int | None = None

    def _clear(self) -> None:
        self._loader.reset()
        self._cache.clear()
        self._resize_timer.stop()
        self._zoom_timer.stop()
        self._gesture_pin = None
        self._reset_state()

    def _first_layout(self, *, always_place: bool) -> None:
        """The first layout for a real viewport: the place is requested
        (always in a paged layout; in the strip on opening, or for a
        saved place)."""
        self._lay_out()
        self._announce_geometry()
        if self.paged:
            self._place_corner()
        elif always_place or self._start is not None:
            # The first decodes are those of the restored place.
            self.place_requested.emit(0.0, self._resolve_start())
        self._update()

    def _lay_out(self) -> None:
        if self.paged:
            self._layout_viewport = self._viewport
            self._lay_out_view()
            return
        self.zoom = min(self.zoom, self.zoom_top())
        self._base = lay_out(self.page_sizes, self._viewport[0], preset=self.strip_width,
                             gap=self.page_gap, zoom=self.zoom)
        self.geometry = with_minimums(self._base, self._minimums())
        self._set_rasters()

    def _minimums(self) -> dict[int, tuple[int, int]]:
        return {page: TOO_LARGE_SLOT if page in self.too_large else FAILED_SLOT
                for page in self.failed}

    def _keeps_bottom(self) -> bool:
        """A strip view at its bottom that stays there through a layout
        change of pages arriving; never one at the top (a chapter shorter
        than the view is at both)."""
        return not self.paged and self.y > 0 and self.at_bottom()

    def _restack(self, keep_bottom: bool = False) -> bool:
        """Lay the slots out again after a page failed or was retried,
        holding the place (in the strip, the bottom with ``keep_bottom``);
        False when no slot changed."""
        if self.geometry is None:
            return False
        if self.paged:
            if self._layout_viewport is None:
                return False
            view = (self.geometry.first, self.geometry.last)
            geometry = paged.lay_out(self.page_sizes, view, self._layout_viewport, self.fit,
                                     self.direction, zoom=self.zoom,
                                     minimums=self._minimums())
            if geometry == self.geometry:
                return False
            self._keep_centre(lambda: setattr(self, "geometry", geometry))
            return True
        if self._base is None:
            return False
        geometry = with_minimums(self._base, self._minimums())
        if geometry == self.geometry:
            return False

        def change() -> None:
            self.geometry = geometry

        self._hold_position(change, keep_bottom=keep_bottom)
        return True

    def _resolve_start(self) -> float:
        """The strip's scroll position of the saved place at the first
        layout (0 without one); the place is then no longer being
        restored."""
        start, self._start = self._start, None
        self.restoring = False
        geometry = self.geometry
        y = 0.0
        if start is not None and geometry is not None:
            anchor = start.anchor
            if anchor is None and start.ratio is not None and self.maximum() > 0:
                # An older record: a fraction of the scroll range.
                anchor = capture_anchor(geometry.offsets, geometry.heights,
                                        start.ratio * self.maximum())
            if anchor is not None and (anchor.page, anchor.offset) != (0, 0.0):
                y = min(float(resolve_anchor(geometry.offsets, geometry.heights, anchor)),
                        self.maximum())
        self.x, self.y = 0.0, y
        if self._viewport is not None and geometry is not None:
            self.travel_page = dominant_page(geometry.offsets, geometry.heights, int(y),
                                             self._viewport[1])
        return y

    def _set_rasters(self) -> None:
        sizes = self._base.sizes
        self.rasters = {i: raster_size(sizes[i], self.page_sizes[i], self._ratio)
                        for i in range(len(sizes))}

    def _refresh_rasters(self) -> None:
        """Another pixel ratio: same layout, new rasters; the pixels on
        screen stay (as previews) until the new ones arrive."""
        if not self.paged and self._base is not None:
            self._set_rasters()
        self._last_window = None

    def _hold_position(self, change: Callable[[], None], keep_bottom: bool = False) -> None:
        """Run ``change`` (a new strip layout) keeping the page at the top
        of the view and the point at its horizontal centre (a view at the
        bottom stays at the new bottom with ``keep_bottom``): geometry,
        then the place, then the window."""
        geometry = self.geometry
        anchor = capture_anchor(geometry.offsets, geometry.heights, self.y)
        width = self.viewport_width()
        centre = h_centre(self.x, width, geometry.content_width) if width else None
        change()
        geometry = self.geometry
        self.x = (0.0 if centre is None
                  else place_h_centre(centre, width, geometry.content_width))
        self.y = (self.maximum() if keep_bottom
                  else float(resolve_anchor(geometry.offsets, geometry.heights, anchor)))
        self._last_window = None
        self._announce_geometry()
        self.place_requested.emit(self.x, self.y)
        self._update()
        self._announce()

    def _relay_out(self) -> None:
        """Lay the chapter out again for the current viewport, holding the
        place (the strip's anchor, a view's centre)."""
        if self.paged:
            self._keep_centre(self._lay_out)
        else:
            self._hold_position(self._lay_out)

    def _on_resize_timeout(self) -> None:
        try:
            if self.pages and self.geometry is not None and self._viewport is not None:
                self._relay_out()
        except Exception:
            logger.exception("The reader could not lay the pages out again")

    def _shown_range(self) -> tuple[int, int]:
        """The pages that have rows."""
        if self.paged:
            if self.geometry is None:
                return (0, -1)
            return (self.geometry.first, self.geometry.last)
        return self.keep

    def _visible(self) -> tuple[int, int] | None:
        """The pages on screen."""
        geometry = self.geometry
        if geometry is None or self._viewport is None or not self.pages:
            return None
        if self.paged:
            return (geometry.first, geometry.last)
        return visible_range(geometry.offsets, geometry.heights, int(self.y),
                             self._viewport[1])

    def _plan(self):
        if self.paged:
            return paged_plan(self.page_sizes, self.views, self.view_at(),
                              self._layout_viewport, self.fit, self._ratio, self.travel,
                              self.zoom)
        geometry = self.geometry
        return strip_plan(geometry.offsets, geometry.heights, int(self.y), self._viewport[1],
                          self.travel, self.rasters)

    def _update(self) -> None:
        """Request the pages around the reading position (those on screen
        first) and let go of the pixels of pages far from it. While zoom
        steps keep coming nothing is requested: what is cached is shown,
        the rest waits for the settle."""
        if (not self.pages or self.geometry is None or self._viewport is None
                or (self.paged and self._layout_viewport is None)):
            return
        plan = self._plan()
        if plan is None:
            return
        hold = self._zoom_timer.isActive()
        self._last_window = (plan.visible, self.travel)
        if self.paged:
            self.rasters = dict(plan.order)
        wanted = []
        for page, raster in plan.order:
            if page in self.failed or page in self.pending:
                continue  # over the limit, failed (Retry asks again) or to come
            key = (page, raster[0], raster[1])
            shown = self.shown.get(page)
            if shown is not None and shown[0] == key:
                continue  # sharp already
            wanted.append(key)
            cached = self._cache.get(key)
            if cached is not None:
                if self._displayed(page, plan.keep):
                    self.shown[page] = (key, cached)
                continue
            if hold:
                continue
            self._loader.request(page, self.pages[page], raster[0], raster[1])
        self._loader.cancel_outside(wanted)
        self.keep = plan.keep
        for page in [p for p in self.shown if not self._displayed(p, plan.keep)]:
            del self.shown[page]
        low, high = self._shown_range()
        for page in range(low, high + 1):
            if page in self.shown or page in self.failed:
                continue
            latest = self._cache.latest_item_for(page)
            if latest is not None:
                self.shown[page] = latest

    def _displayed(self, page: int, keep: tuple[int, int] | None = None) -> bool:
        """Whether ``page`` has an item that shows pixels."""
        if self.paged:
            low, high = self._shown_range()
        else:
            low, high = keep if keep is not None else self.keep
        return low <= page <= high

    def _on_page_ready(self, token: int, page: int, target_w: int, target_h: int,
                       natural_w: int, natural_h: int, image: QImage,
                       reason: str = "") -> None:
        """A worker finished a page (queued from it). The key is the
        raster size it was asked at."""
        try:
            self._page_ready(token, page, target_w, target_h, natural_w, natural_h,
                             image, reason)
        except Exception:
            logger.exception("The reader could not take page %s", page)

    def _page_ready(self, token, page, target_w, target_h, natural_w, natural_h,
                    image, reason) -> None:
        key = (page, target_w, target_h)
        if not self._loader.finish(token, key):
            return  # from a previous chapter
        if image is None or image.isNull():
            current = self.rasters.get(page)
            if (reason != DECODE_TOO_LARGE and current is not None
                    and current != (target_w, target_h)):
                # A failure at a raster no longer wanted says nothing about
                # the page now: the request at the current raster decides.
                return
            self.failed.add(page)
            if reason == DECODE_TOO_LARGE:
                self.too_large.add(page)
            self.shown.pop(page, None)
            if not self._restack():
                self._announce()
            return
        if self._correct_page_size(page, natural_w, natural_h):
            return  # laid out again at the real size; requested anew
        self._cache.put(key, image)
        if page in self.failed or not self._displayed(page):
            return
        if self.rasters.get(page) == (target_w, target_h):
            self.shown[page] = (key, image)
        elif page not in self.shown:
            # An older raster still beats the stand-in; a sharper one on
            # screen is never replaced by it.
            self.shown[page] = (key, image)
        self._announce()

    def _correct_page_size(self, page: int, natural_w: int, natural_h: int) -> bool:
        """The decode shows the page's real size differs from what the
        layout used: store it and lay out again once for all pages that
        report this turn. True when a correction was made (the delivered
        image is then not used)."""
        if natural_w <= 0 or natural_h <= 0 or not 0 <= page < len(self.page_sizes):
            return False
        if self.page_sizes[page] == (natural_w, natural_h):
            return False
        self.page_sizes[page] = (natural_w, natural_h)
        if self._fix_serial is None:
            self._fix_serial = self._loader.token
            self._defer(self._apply_size_corrections)
        return True

    def _apply_size_corrections(self) -> None:
        try:
            serial, self._fix_serial = self._fix_serial, None
            if (serial != self._loader.token or not self.pages or self.geometry is None
                    or self._viewport is None):
                return  # the chapter changed meanwhile
            self._sizes_changed()
        except Exception:
            logger.exception("The reader could not lay the pages out at their real size")

    def _sizes_changed(self, keep_bottom: bool = False) -> None:
        """``page_sizes`` differ: the spreads are made again and the pages
        laid out with the place held (in the strip, the bottom with
        ``keep_bottom``; later, when there is no view yet)."""
        if self.mode == "double":
            # A page found wide is alone now; the view on screen keeps
            # its first page.
            self.views = paged.views_for(self.page_sizes, self.mode, self.cover_alone,
                                         keep_start=self.current_page)
            self.current_page = self.views[view_index(self.views, self.current_page)][0]
        if self.geometry is None or self._viewport is None:
            return
        if self.paged:
            self._keep_centre(self._lay_out_view)
        else:
            self._hold_position(self._lay_out, keep_bottom=keep_bottom)

    def _state(self, page: int) -> str:
        if page in self.failed:
            return TOO_LARGE if page in self.too_large else FAILED
        shown = self.shown.get(page)
        if shown is None:
            return EMPTY
        return SHARP if shown[0][1:] == self.rasters.get(page) else PREVIEW

    def _box(self, page: int) -> tuple[int, int, int, int]:
        geometry = self.geometry
        width, height = geometry.sizes[page]
        if self.paged:
            x, y = geometry.places[page]
            return (x, y, width, height)
        return (geometry.x(page), geometry.offsets[page], width, height)

    def _row(self, page: int) -> tuple:
        state = self._state(page)
        shown = self.shown.get(page)
        tiles = ([] if shown is None or page in self.failed
                 else page_tiles(self._loader.token, page, shown[0][1], shown[0][2]))
        return (str(page), page, *self._box(page), state, tiles, f"Page {page + 1}",
                page_message(page, state, self.pages[page]),
                page_description(page, state, page in self.pending), state == FAILED)

    def _announce_geometry(self) -> None:
        size = (self.content_width, self.content_height)
        if size != self._announced_size:
            self._announced_size = size
            self.geometry_changed.emit()

    def _announce(self) -> None:
        self._announce_geometry()
        rows = self.rows()
        if rows != self._announced_rows:
            self._announced_rows = rows
            self.rows_changed.emit()
