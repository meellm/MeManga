"""Which pages of the open chapter are decoded, kept and shown.

The widget reader's page window (``_window_plan``, ``_update_page_window``,
``_on_page_ready``, the size corrections and the raster rules), for the
continuous strip: the visible pages, ``PAGE_PREFETCH_AHEAD`` ahead and
``PAGE_PREFETCH_BEHIND`` behind in the direction of travel, one page of
slack each side. Pages are decoded on the worker pool of the reused
``PageLoader``; only the kept range has rows (``rows()``), and only shown
pages hold pixels besides the cache.

A chapter opens at its saved place (``open(pages, saved)``), resolved at
the first layout. A page that could not be loaded keeps a slot of at least
``FAILED_SLOT`` (``TOO_LARGE_SLOT`` without Retry) for its message; a slot
that grew is restacked with the reading position held.
"""

from __future__ import annotations

import logging
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from ....image_limits import exceeds_pixel_limit
from ...pages.reader_layout import (Anchor, capture_anchor, dominant_page, prefetch_window,
                                     raster_size, resolve_anchor, visible_range)
from ...pages.reader_pages import DECODE_TOO_LARGE, FilesInUse, PageLoader, PageRef
from ..providers.page_maths import page_id, tile_rects
from .image_cache import ImageCache
from .position import Saved
from .strip import StripGeometry, column_width, lay_out, shape_sizes, with_minimums

logger = logging.getLogger("memanga.gui.quick")

PAGE_PREFETCH_AHEAD = 3
PAGE_PREFETCH_BEHIND = 1
PAGE_CACHE_BYTES = 192 * 1024 * 1024
RESIZE_DEBOUNCE_MS = 120
EMPTY, SHARP, PREVIEW, FAILED, TOO_LARGE = "empty", "sharp", "preview", "failed", "tooLarge"
DESCRIPTIONS = {EMPTY: "Loading", SHARP: "Shown", PREVIEW: "Shown, sharpening",
                FAILED: "Couldn't be loaded", TOO_LARGE: "Too large to show"}
PAGE_SOURCE = "image://page/"
# The smallest slot of a page that could not be loaded: its message over a
# Retry button, or the message alone for a page too large to show.
FAILED_SLOT = (240, 96)
TOO_LARGE_SLOT = (240, 64)


def _defer(fn: Callable[[], None]) -> None:
    QTimer.singleShot(0, fn)


class PageWindow(QObject):
    """The pages around the reading position of one open chapter."""

    rows_changed = Signal()  # rows() differs
    geometry_changed = Signal()  # the content size differs
    scroll_requested = Signal(float)  # put the strip's top at this y

    def __init__(self, files: FilesInUse | None, parent: QObject | None = None, *,
                 loader: PageLoader | None = None, cache: ImageCache | None = None,
                 defer: Callable[[Callable[[], None]], object] | None = None) -> None:
        super().__init__(parent)
        self._loader = loader if loader is not None else PageLoader(parent=self, files=files)
        self._loader.page_ready.connect(self._on_page_ready)
        self._cache = cache if cache is not None else ImageCache(PAGE_CACHE_BYTES)
        self._defer = defer if defer is not None else _defer
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(RESIZE_DEBOUNCE_MS)
        self._resize_timer.timeout.connect(self._on_resize_timeout)
        self._viewport: tuple[int, int] | None = None
        self._ratio = 1.0
        self._announced_rows: list[tuple] = []
        self._announced_size = (0, 0)
        self._reset_state()

    # ── what the view-model reads ───────────────────────────────────

    @property
    def serial(self) -> int:
        """The loader's token: page ids of an older chapter name another."""
        return self._loader.token

    @property
    def content_width(self) -> int:
        return self.geometry.content_width if self.geometry is not None else 0

    @property
    def content_height(self) -> int:
        return self.geometry.content_height if self.geometry is not None else 0

    def rows(self) -> list[tuple]:
        """One row per page of the kept range, in page order (the roles of
        ``models.reader_window``)."""
        geometry = self.geometry
        low, high = self.keep
        if geometry is None:
            return []
        return [self._row(page, geometry) for page in range(low, high + 1)]

    def viewport_height(self) -> int:
        return self._viewport[1] if self._viewport is not None else 0

    def maximum(self) -> float:
        """The largest scroll position: the content less the viewport."""
        if self.geometry is None or self._viewport is None:
            return 0.0
        return float(max(0, self.geometry.content_height - self._viewport[1]))

    def anchor(self) -> Anchor | None:
        """The page at the top of the view and the fraction of it scrolled
        past; while restoring, the saved place (None for an older ratio
        record not yet resolved)."""
        if self.restoring:
            return self._start.anchor if self._start is not None else None
        geometry = self.geometry
        if geometry is None or not self.pages:
            return None
        return capture_anchor(geometry.offsets, geometry.heights, self.y)

    def place(self) -> tuple[int, float] | None:
        """(anchor page, scroll position) of the view; None without one."""
        anchor = self.anchor()
        if anchor is None or self.geometry is None:
            return None
        return (anchor.page, self.y)

    def position(self) -> tuple[Anchor, float, float, bool] | None:
        """What a save needs: the anchor, its scroll position, the largest
        scroll position and whether the saved place is still being
        restored. None when there is no place."""
        if not self.pages:
            return None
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

    def open(self, pages: list[PageRef], saved: Saved | None = None) -> None:
        """Show ``pages`` (a new chapter) from its top, or from ``saved``
        once the first layout can resolve it."""
        self._loader.reset()
        self._cache.clear()
        self._resize_timer.stop()
        self._reset_state()
        self.pages = list(pages)
        if saved is not None and (saved.ratio is not None or (
                saved.anchor is not None and (saved.anchor.page, saved.anchor.offset) != (0, 0.0))):
            self._start = saved
            self.restoring = True
        self.page_sizes = shape_sizes(self.pages)
        # A page whose header declares more than the pixel limit is never
        # decoded: it shows its message from the start.
        self.too_large = {i for i, ref in enumerate(self.pages)
                          if exceeds_pixel_limit(ref.width, ref.height)}
        self.failed = set(self.too_large)
        if self._viewport is not None:
            self._lay_out()
            self._announce_geometry()
            # The first decodes are those of the restored place.
            self.scroll_requested.emit(self._resolve_start())
            self._update()
        self._announce()

    def close(self) -> None:
        """No chapter: no rows, no pixels, no content."""
        self._clear()
        self._announce()

    def shutdown(self) -> None:
        """Application close: :meth:`close` without signals, and the
        workers stop."""
        self._clear()
        self._loader.shutdown()

    def set_viewport(self, width: float, height: float, ratio: float) -> None:
        """The strip's size and the screen's pixel ratio. A size of 0
        forgets the viewport (the strip is gone)."""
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
            self._lay_out()
            self._announce_geometry()
            if self._start is not None:
                self.scroll_requested.emit(self._resolve_start())
            self._update()
            self._announce()
            return
        if column_width(width) != self.geometry.column:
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

    def scrolled(self, y: float, by_user: bool = False) -> None:
        """The strip's top is at ``y`` (``by_user``: not the reader's own
        move). Returns at once when neither the visible pages nor the
        travel changed. The user scrolling before the saved place could be
        resolved wins over it."""
        if by_user and self._start is not None:
            self._start = None
            self.restoring = False
        self.y = float(y)
        geometry = self.geometry
        if geometry is None or self._viewport is None:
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
        stand-in at its layout size (restacked with the position held when
        its slot had grown), one request. Never a page too large to show.
        True when asked."""
        if (page not in self.failed or page in self.too_large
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
        geometry = self.geometry
        if geometry is None or self._viewport is None or not self.pages:
            return 0
        visible = visible_range(geometry.offsets, geometry.heights, int(self.y),
                                self._viewport[1])
        if visible is None:
            return 0
        return sum(self.retry(page) for page in range(visible[0], visible[1] + 1)
                   if page in self.failed and page not in self.too_large)

    # ── internals ───────────────────────────────────────────────────

    def _reset_state(self) -> None:
        self.pages: list[PageRef] = []
        self.page_sizes: list[tuple[int, int] | None] = []
        self.too_large: set[int] = set()
        self.failed: set[int] = set()
        self.geometry: StripGeometry | None = None
        # The layout before failed pages' slots grew (rasters follow it).
        self._base: StripGeometry | None = None
        self._start: Saved | None = None
        self.restoring = False
        self.rasters: dict[int, tuple[int, int]] = {}
        # page -> (cache key, image) of what its item displays.
        self.shown: dict[int, tuple[tuple, QImage]] = {}
        self.keep = (0, -1)
        self.travel = 1
        self.travel_page = 0
        self.y = 0.0
        self._last_window: tuple | None = None
        self._fix_serial: int | None = None

    def _clear(self) -> None:
        self._loader.reset()
        self._cache.clear()
        self._resize_timer.stop()
        self._reset_state()

    def _lay_out(self) -> None:
        self._base = lay_out(self.page_sizes, self._viewport[0])
        self.geometry = with_minimums(self._base, self._minimums())
        self._set_rasters()

    def _minimums(self) -> dict[int, tuple[int, int]]:
        return {page: TOO_LARGE_SLOT if page in self.too_large else FAILED_SLOT
                for page in self.failed}

    def _restack(self) -> bool:
        """Lay the slots out again after a page failed or was retried,
        holding the position; False when no slot changed."""
        if self._base is None or self.geometry is None:
            return False
        geometry = with_minimums(self._base, self._minimums())
        if geometry == self.geometry:
            return False

        def change() -> None:
            self.geometry = geometry

        self._hold_position(change)
        return True

    def _resolve_start(self) -> float:
        """The scroll position of the saved place at the first layout
        (0 without one); the place is then no longer being restored."""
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
        self.y = y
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
        if self._base is not None:
            self._set_rasters()
            self._last_window = None

    def _hold_position(self, change: Callable[[], None]) -> None:
        """Run ``change`` (a new layout) keeping the page at the top of the
        view: geometry, then the scroll request, then the window."""
        geometry = self.geometry
        anchor = capture_anchor(geometry.offsets, geometry.heights, self.y)
        change()
        geometry = self.geometry
        self.y = float(resolve_anchor(geometry.offsets, geometry.heights, anchor))
        self._last_window = None
        self._announce_geometry()
        self.scroll_requested.emit(self.y)
        self._update()
        self._announce()

    def _on_resize_timeout(self) -> None:
        try:
            if self.pages and self.geometry is not None and self._viewport is not None:
                self._hold_position(self._lay_out)
        except Exception:
            logger.exception("The reader could not lay the pages out again")

    def _update(self) -> None:
        """Request the pages around the reading position (visible ones
        first) and let go of the pixels of pages far from it."""
        geometry = self.geometry
        if not self.pages or geometry is None or self._viewport is None:
            return
        top, height = int(self.y), self._viewport[1]
        visible = visible_range(geometry.offsets, geometry.heights, top, height)
        if visible is None:
            return
        self._last_window = (visible, self.travel)
        order, keep = prefetch_window(visible[0], visible[1], len(self.pages),
                                         PAGE_PREFETCH_AHEAD, PAGE_PREFETCH_BEHIND,
                                         self.travel)
        wanted = []
        for page in order:
            if page in self.failed:
                continue  # over the limit, or failed (Retry asks again: S52)
            raster = self.rasters[page]
            key = (page, raster[0], raster[1])
            shown = self.shown.get(page)
            if shown is not None and shown[0] == key:
                continue  # sharp already
            wanted.append(key)
            cached = self._cache.get(key)
            if cached is not None:
                self.shown[page] = (key, cached)
                continue
            self._loader.request(page, self.pages[page], raster[0], raster[1])
        self._loader.cancel_outside(wanted)
        self.keep = keep
        low, high = keep
        for page in [p for p in self.shown if not low <= p <= high]:
            del self.shown[page]
        for page in range(low, high + 1):
            if page in self.shown or page in self.failed:
                continue
            latest = self._cache.latest_item_for(page)
            if latest is not None:
                self.shown[page] = latest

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
        low, high = self.keep
        if page in self.failed or not low <= page <= high:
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
            self._hold_position(self._lay_out)
        except Exception:
            logger.exception("The reader could not lay the pages out at their real size")

    def _state(self, page: int) -> str:
        if page in self.failed:
            return TOO_LARGE if page in self.too_large else FAILED
        shown = self.shown.get(page)
        if shown is None:
            return EMPTY
        return SHARP if shown[0][1:] == self.rasters.get(page) else PREVIEW

    def _message(self, page: int, state: str) -> str:
        if state == TOO_LARGE:
            ref = self.pages[page]
            if exceeds_pixel_limit(ref.width, ref.height):
                return (f"Page {page + 1} is too large to show "
                        f"({ref.width} x {ref.height} pixels).")
            return f"Page {page + 1} is too large to show."
        if state == FAILED:
            return f"Page {page + 1} couldn't be loaded."
        return ""

    def _tiles(self, page: int) -> list[dict]:
        shown = self.shown.get(page)
        if shown is None or page in self.failed:
            return []
        _page, width, height = shown[0]
        serial = self._loader.token
        return [{"source": PAGE_SOURCE + page_id(serial, page, width, height, index),
                 "fx": x / width, "fy": y / height, "fw": w / width, "fh": h / height}
                for index, (x, y, w, h) in enumerate(tile_rects(width, height))]

    def _row(self, page: int, geometry: StripGeometry) -> tuple:
        state = self._state(page)
        width, height = geometry.sizes[page]
        return (str(page), page, geometry.x(page), geometry.offsets[page], width, height,
                state, self._tiles(page), f"Page {page + 1}", self._message(page, state),
                DESCRIPTIONS[state], state == FAILED)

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
