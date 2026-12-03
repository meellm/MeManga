"""
Reader page - Built-in manga reader with keyboard shortcuts and zoom.
Three layouts: continuous vertical scroll, single page, two-up spreads.
"""

import time
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QScrollArea, QWidget,
)
from PySide6.QtGui import QPixmap, QShortcut
from PySide6.QtCore import (Qt, QByteArray, QBuffer, QObject, QRect,
                            QTimer)

from ...image_limits import exceeds_pixel_limit
from .base import BasePage
from .reader_input import ReaderInputMixin
from .reader_navigation import ReaderNavigationMixin
from .reader_view_modes import ReaderViewModeMixin
from .reader_pages import (DECODE_TOO_LARGE, PageLoader, PageRef,
                           PixmapCache, index_chapter_file,
                           index_chapter_folder)
from .reader_page_widget import PageWidget
from . import reader_layout as rl
from .. import theme as T
from .. import trash


def _is_inside_download_dir(candidate: Path, download_dir: Path) -> bool:
    """True when *candidate* resolves to a location strictly inside
    *download_dir*.

    Validates that the candidate resolves strictly inside the download
    directory. The download root itself does not qualify. Either path
    may be non-existent; resolution is done without requiring existence.
    """
    try:
        resolved = candidate.resolve()
        root = download_dir.resolve()
    except OSError:
        return False
    return resolved != root and resolved.is_relative_to(root)


class ReaderPage(ReaderInputMixin, ReaderNavigationMixin,
                 ReaderViewModeMixin, BasePage):
    """Manga reader with continuous / single-page / two-up layouts,
    keyboard shortcuts and zoom. Input handling lives in reader_input,
    chapter Prev/Next and prefetch in reader_navigation, the layouts and
    page turning in reader_view_modes, page indexing and decoding in
    reader_pages."""

    # Zoom moves along reader_layout.ZOOM_LADDER (50-400 %).
    ZOOM_MIN = rl.ZOOM_LADDER[0]
    ZOOM_MAX = rl.ZOOM_LADDER[-1]
    # Zoom asks for sharp pages only once its steps have stopped for this
    # long; meanwhile the pages on screen are shown stretched.
    ZOOM_SETTLE_MS = 150
    # Wheel and pinch zoom steps keep the first step's pin while they
    # come this close together, in time (s) and cursor travel (px).
    ZOOM_GESTURE_S = 0.4
    ZOOM_GESTURE_PX = 4
    # Ctrl+wheel: wheel units per rung, and the pause that resets the
    # count. macOS pinch: accumulated value per rung.
    WHEEL_ZOOM_UNITS = 120
    WHEEL_ZOOM_RESET_S = 0.4
    NATIVE_ZOOM_STEP = 0.0625
    # Page geometry (fit, spreads, strip, position anchor, read rule)
    # comes from reader_layout. A viewport size change re-fits the pages
    # once it has stopped changing for this long.
    RESIZE_DEBOUNCE_MS = 120
    # Issue #389: pages (or spreads, in two-up) decoded ahead of and
    # behind the visible ones, and the memory budget for scaled pages
    # kept around for quick revisits. Everything else stays undecoded.
    PAGE_PREFETCH_AHEAD = 3
    PAGE_PREFETCH_BEHIND = 1
    PAGE_CACHE_BYTES = 192 * 1024 * 1024
    # Longest the UI waits for a page decode that is still reading a
    # finished chapter's file when leaving it. Past that, remove-after-read
    # is kept and retried every REMOVAL_RETRY_MS until the file is free.
    REMOVAL_WAIT_S = 2.0
    REMOVAL_RETRY_MS = 250

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self._manga = None
        self._chapter = None
        # Issue #104: concrete file/folder the current chapter was loaded
        # from, recorded in _find_and_load_chapter so the "remove after
        # reading" cleanup deletes exactly what the reader opened.
        self._artifact_path: Optional[Path] = None
        # Issue #389: the open chapter's pages as lightweight refs (order
        # + natural size). Pixels are decoded lazily off the UI thread.
        self._images: List[PageRef] = []
        self._page_labels: list = []
        # Issue #389: worker-thread decoding. Results come back through a
        # queued connection, so _on_page_ready always runs on the GUI
        # thread. The slot map ties a page index to its on-screen label;
        # the offsets are each continuous-mode label's top edge.
        self._page_loader = PageLoader(self)
        self._page_loader.page_ready.connect(
            self._on_page_ready, Qt.ConnectionType.QueuedConnection)
        self._page_cache = PixmapCache(self.PAGE_CACHE_BYTES)
        self._page_slots: Dict[int, PageWidget] = {}
        # Layout size each page widget was built for, and the raster size
        # its pixels are wanted at (the cache and request key).
        self._page_targets: Dict[int, Tuple[int, int]] = {}
        self._page_rasters: Dict[int, Tuple[int, int]] = {}
        # Device pixel ratio the current layout's rasters are for.
        self._layout_ratio = 1.0
        # Pages showing pixels of another size than wanted, and the
        # pixmaps a paged rebuild carries into its new widgets.
        self._preview_pages: Set[int] = set()
        self._carry: Dict[int, QPixmap] = {}
        # Widest a page or spread may be (failure messages wrap to it).
        self._page_target_w = rl.STRIP_DEFAULT_WIDTH
        self._page_offsets: List[int] = []
        self._page_heights: List[int] = []
        self._page_keep: Tuple[int, int] = (0, -1)
        self._strip_margins = None
        # The layout model's inputs: each page's natural size (None when
        # unknown or over the pixel limit, until a decode says otherwise),
        # the views (one page, or a spread in two-up) and the viewport
        # size the current layout was computed for.
        self._page_sizes: List[Optional[Tuple[int, int]]] = []
        self._views: List[Tuple[int, int]] = []
        self._layout_viewport: Tuple[int, int] = (0, 0)
        # Reading position held across a relayout (continuous), applied
        # once the scroll range can hold it; a user scroll drops it.
        self._pending_anchor: Optional[rl.Anchor] = None
        self._pending_is_restore = False
        self._applying_anchor = False
        # Last continuous scroll value seen, and whether the latest range
        # change made Qt clamp it (geometry, not a user scroll).
        self._last_scroll_value = 0
        self._range_clamped = False
        # Furthest scroll value the view has reached in the current
        # continuous layout. Only a user change that passes it can mark
        # the chapter read (besides an explicit forward input). Every
        # movement the reader makes itself, and Qt's clamp, reset it to
        # the current value. _view_moves counts those resets, so a check
        # queued before one can tell that the view was moved under it.
        self._furthest = 0
        self._view_moves = 0
        # A resume position saved as a scroll ratio by older versions,
        # converted once the continuous layout is built.
        self._restore_anchor: Optional[rl.Anchor] = None
        self._restore_ratio: Optional[float] = None
        self._size_fix_token: Optional[int] = None
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(self.RESIZE_DEBOUNCE_MS)
        self._relayout_timer.timeout.connect(self._on_viewport_resized)
        self._shown_pages: Set[int] = set()
        self._failed_pages: Set[int] = set()
        # Failed pages that are over the pixel limit: never decoded, no
        # Retry. Also in _failed_pages.
        self._too_large_pages: Set[int] = set()
        # Zoom: decode requests wait for this after the last step; the
        # pin of the current wheel/pinch gesture; Ctrl+wheel accumulator.
        self._zoom_settle_timer = QTimer(self)
        self._zoom_settle_timer.setSingleShot(True)
        self._zoom_settle_timer.setInterval(self.ZOOM_SETTLE_MS)
        self._zoom_settle_timer.timeout.connect(self._on_zoom_settled)
        self._gesture_pin = None
        self._wheel_zoom_accum = 0
        self._wheel_zoom_at = -1e9
        self._clock = time.monotonic
        # Issue #389: remove-after-read for a finished chapter, deferred
        # until the reader leaves it: (title, chapter, artifact path).
        self._pending_removal: Optional[Tuple[str, str, Path]] = None
        # Left chapters whose file a page decode was still reading at the
        # deadline; the timer retries them, deleting only once idle.
        self._removal_queue: List[Tuple[str, str, Path]] = []
        self._removal_timer = QTimer(self)
        self._removal_timer.setInterval(self.REMOVAL_RETRY_MS)
        self._removal_timer.timeout.connect(self._retry_pending_removals)
        self._zoom_level = 1.0
        # Continuous: the column follows the window (True) or stays at
        # the default width. Paged layouts use the fit mode instead,
        # resolved per manga from its ``reader_fit``.
        self._fit_width = True
        self._fit = rl.DEFAULT_FIT
        # Issue #32: reader layout — "continuous" (vertical scroll, all
        # pages stacked), "single" (one page at a time) or "double"
        # (two-up spreads, one spread at a time). Resolved per manga in
        # _load_chapter; this is just the cold default.
        self._view_mode = "continuous"
        # First page of the view on screen in the paged modes.
        self._current_page = 0
        self._content: Optional[QWidget] = None
        self._scroll = None
        self._image_layout = None
        self._page_indicator = None
        self._mode_btns = {}
        # Issue #45: set once the current chapter has been marked read,
        # so the scroll handler only fires the state write + event once.
        self._read_marked = False
        # Issue #107: reader prefetch of the next manual-mode chapter.
        # Handles to the Next controls live here so a prefetched
        # download finishing mid-read can reveal them without reloading
        # the chapter; _prefetch_fallback_key marks a prefetch that is
        # waiting on a forced source lookup (cache-miss fallback).
        self._next_btn = None
        self._next_footer = None
        self._next_footer_btn = None
        # Issue #104/#107: navigation needs a stable anchor while the
        # current chapter remains visible after remove-after-read drops it
        # from downloaded-state. New downloads are merged into this list so
        # dynamic Next controls still reveal prefetched successors.
        self._navigation_chapters: List[str] = []
        self._prefetch_fallback_key = None
        self._prefetch_fallback_attempted_key = None
        self.app.events.subscribe("download_complete",
                                  self._on_download_complete)
        self.app.events.subscribe("check_complete", self._on_check_complete)

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # ── Touchpad pinch zoom (issue #16) ──────────────────────────────
        # Grab the high-level PinchGesture on Windows/Linux. On macOS the
        # OS sends NativeGesture events instead — those are caught in
        # event() below. Both paths converge on _apply_zoom().
        self.grabGesture(Qt.GestureType.PinchGesture)
        # Pinch accumulator: native-gesture deltas are tiny per-tick so we
        # batch them up, NATIVE_ZOOM_STEP per rung of the zoom ladder.
        self._pinch_accum = 0.0

        # ── Click-and-drag pan state (issue #21) ─────────────────────────
        self._pan_active = False
        self._pan_start_x = 0
        self._pan_start_y = 0
        self._pan_start_h = 0
        self._pan_start_v = 0

    def on_show(self, **kwargs):
        manga = kwargs.get("manga")
        chapter = kwargs.get("chapter")
        if manga:
            self._manga = manga
        if chapter:
            self._chapter = chapter
        self._zoom_level = 1.0
        self._fit_width = True
        if self._manga and self._chapter:
            self._load_chapter()
            title = self._manga.get("title", "")
            if title:
                # Cursor (most-recent) tracking (issue #18). The
                # per-chapter read set is only updated once the user
                # scrolls to the end of the chapter (issue #45) — see
                # _mark_current_read.
                self.app.app_state.set_reading_progress(title, str(self._chapter))
        self.setFocus()

    def on_hide(self):
        # Issue #106: any navigation away from the reader (Back button,
        # Escape, sidebar — everything routed through show_page) is a
        # save point for the in-chapter resume position.
        self.save_reading_position()
        self._reset_page_loading()
        self._finish_pending_removal()
        self._images.clear()
        self._page_labels.clear()

    def _rebuild_images(self, to_page_start: bool = False):
        """Lay the open chapter out again for the current viewport, fit
        and zoom, keeping the reading position: continuous holds the page
        and offset at the top of the viewport, the paged layouts keep the
        view and its centre (zoom, resize). With *to_page_start* (a fit
        change) a paged view starts again at its top-left corner, so the
        reader never lands in the middle of the page. Never marks the
        chapter read by itself."""
        if not self._scroll or not self._images:
            return

        if self._view_mode == "continuous":
            anchor = self._capture_anchor()
            # A resume position still waiting stays a restore: it wins
            # over the relayout and keeps its guards.
            restore = (self._pending_is_restore
                       and anchor is self._pending_anchor)
            # Issue #389: zoom / fit-width only changes page sizes, so
            # the placeholders are resized in place. Recreating every
            # page widget of a long chapter stalled the UI.
            if not self._resize_continuous_pages():
                self._rebuild_page_widgets()
            self._hold_anchor(anchor, restore=restore)
            # Request pages for where the position now is.
            self._update_page_window()
        else:
            centre = (None, None) if to_page_start else self._capture_centre()
            self._rebuild_page_widgets()
            self._settle_scroll()
            if to_page_start:
                self._scroll.verticalScrollBar().setValue(0)
                self._scroll.horizontalScrollBar().setValue(0)
            else:
                self._restore_centre(centre)

        self._show_zoom_label()
        self._update_progress_display(mark=False)

    def _show_zoom_label(self):
        label = getattr(self, "_zoom_label", None)
        if label:
            try:
                label.setText(f"{round(self._zoom_level * 100)}%")
            except RuntimeError:
                pass

    # ── Zoom (ladder, settle, pins) ───────────────────────────────────

    def _zoom_top(self) -> float:
        """Highest zoom allowed now: the top rung, or lower in continuous
        when a long strip would exceed Qt's widget size limit."""
        if self._view_mode == "continuous" and self._page_sizes:
            spacing = 1
            if self._image_layout is not None:
                try:
                    spacing = max(0, self._image_layout.spacing())
                except RuntimeError:
                    pass
            return rl.max_strip_zoom(self._page_sizes, self._strip_column(),
                                     spacing)
        return rl.ZOOM_LADDER[-1]

    def _apply_zoom(self, level: float, cursor=None, gesture: bool = False):
        """Zoom to *level* (clamped to the ladder and the strip limit).
        The layout changes at once, held by one pin: a resume position
        still waiting wins; else the page point under *cursor* (wheel,
        pinch; viewport coordinates); else the keyboard rule (top edge in
        continuous, centre in paged). Decode requests wait for the settle
        timer, so the pages on screen stay, stretched, until then."""
        level = max(rl.ZOOM_LADDER[0], min(level, self._zoom_top()))
        if abs(level - self._zoom_level) < 1e-6:
            return
        if not self._scroll or not self._images:
            self._zoom_level = level
            return
        if not gesture:
            self._gesture_pin = None
        pin = self._capture_zoom_pin(cursor, gesture)
        self._zoom_level = level
        self._zoom_settle_timer.start()
        self._relayout_for_zoom(pin)

    def _on_zoom_settled(self):
        """Zoom steps stopped: ask for the sharp pages now."""
        self._update_page_window()

    def _capture_zoom_pin(self, cursor, gesture: bool):
        """The content point under *cursor*, as a pin that survives the
        zoom: (``"strip"``, page point, vy, dx at 100 %, vx) in continuous,
        (``"paged"``, dx, dy at 100 %, vx, vy) in paged. dx/dy are offsets
        from the content's centre. None when the keyboard rule applies."""
        if cursor is None or self._scroll is None or not self._images:
            return None
        if self._pending_anchor is not None:
            return None  # a held or resume position wins
        try:
            viewport = self._scroll.viewport()
            vx, vy = float(cursor.x()), float(cursor.y())
            if not (0 <= vx < viewport.width()
                    and 0 <= vy < viewport.height()):
                return None
            hbar = self._scroll.horizontalScrollBar()
            vbar = self._scroll.verticalScrollBar()
        except (AttributeError, RuntimeError):
            return None
        now = self._clock()
        if gesture and self._gesture_pin is not None:
            at, (gx, gy), pin = self._gesture_pin
            if (now - at < self.ZOOM_GESTURE_S
                    and abs(gx - vx) < self.ZOOM_GESTURE_PX
                    and abs(gy - vy) < self.ZOOM_GESTURE_PX):
                self._gesture_pin = (now, (gx, gy), pin)
                return pin
        zoom = max(self._zoom_level, 1e-9)
        h_extent = hbar.maximum() + hbar.pageStep()
        dx = hbar.value() + vx - h_extent / 2
        if self._view_mode == "continuous":
            if not self._page_offsets:
                return None
            point = rl.capture_anchor(self._page_offsets, self._page_heights,
                                      vbar.value() + vy)
            half = self._page_targets.get(point.page, (0, 0))[0] / 2
            dx = max(-half, min(half, dx))
            pin = ("strip", point, vy, dx / zoom, vx)
        else:
            v_extent = vbar.maximum() + vbar.pageStep()
            dy = vbar.value() + vy - v_extent / 2
            first, last = self._current_view()
            sizes = [self._page_targets.get(i, (0, 0))
                     for i in range(first, last + 1)]
            half_w = sum(w for w, _h in sizes) / 2
            half_h = max((h for _w, h in sizes), default=0) / 2
            dx = max(-half_w, min(half_w, dx))
            dy = max(-half_h, min(half_h, dy))
            pin = ("paged", dx / zoom, dy / zoom, vx, vy)
        self._gesture_pin = (now, (vx, vy), pin) if gesture else None
        return pin

    def _relayout_for_zoom(self, pin):
        """Lay out at the new zoom, holding *pin* (or the keyboard rule
        when None). Every scroll the reader sets here goes through the
        held-position guards: it never marks the chapter read, and it
        restarts the furthest point."""
        if pin is None:
            # Keyboard and toolbar zoom (or a held position): continuous
            # holds the top anchor vertically and the content fraction at
            # the viewport's horizontal centre; paged keeps its centre.
            h_centre = (self._strip_h_centre()
                        if self._view_mode == "continuous" else None)
            self._rebuild_images()
            if h_centre is not None:
                self._place_strip_h_centre(h_centre)
            return
        hbar = self._scroll.horizontalScrollBar()
        vbar = self._scroll.verticalScrollBar()
        if pin[0] == "strip":
            _kind, point, vy, dx, vx = pin
            if not self._resize_continuous_pages():
                self._rebuild_page_widgets()
            self._settle_scroll()
            y = rl.strip_pin_scroll(self._page_offsets, self._page_heights,
                                    point, vy)
            self._hold_anchor(rl.capture_anchor(
                self._page_offsets, self._page_heights, y))
            self._place_centred(hbar, dx * self._zoom_level, vx)
            self._update_page_window()
        else:
            _kind, dx, dy, vx, vy = pin
            self._rebuild_page_widgets()
            self._settle_scroll()
            self._place_centred(hbar, dx * self._zoom_level, vx)
            self._place_centred(vbar, dy * self._zoom_level, vy)
        self._show_zoom_label()
        self._update_progress_display(mark=False)

    def _strip_h_centre(self) -> Optional[float]:
        """Continuous: the content fraction at the viewport's horizontal
        centre (0.5 while the strip fits the width)."""
        try:
            bar = self._scroll.horizontalScrollBar()
            span = bar.maximum() + bar.pageStep()
        except (AttributeError, RuntimeError):
            return None
        if span <= 0:
            return None
        return (bar.value() + bar.pageStep() / 2) / span

    def _place_strip_h_centre(self, fraction: float):
        """Put content fraction *fraction* back at the viewport's
        horizontal centre (clamped by the range). Horizontal only, so the
        vertical guards (furthest point, deferred wheel checks) are not
        involved."""
        try:
            bar = self._scroll.horizontalScrollBar()
            span = bar.maximum() + bar.pageStep()
            bar.setValue(int(round(fraction * span - bar.pageStep() / 2)))
        except (AttributeError, RuntimeError):
            pass

    @staticmethod
    def _place_centred(bar, offset: float, viewport_pos: float):
        """Scroll *bar* so the point *offset* px from the centred
        content's middle is at *viewport_pos* (clamped by the range)."""
        try:
            extent = bar.maximum() + bar.pageStep()
            bar.setValue(rl.centred_pin(extent, offset, viewport_pos))
        except RuntimeError:
            pass

    # ── Rasters and device pixel ratio ────────────────────────────────

    def _device_ratio(self) -> float:
        """Device pixel ratio of the screen the reader is on."""
        try:
            widget = (self._scroll.viewport() if self._scroll is not None
                      else self)
            ratio = float(widget.devicePixelRatioF())
        except (AttributeError, RuntimeError):
            return 1.0
        return ratio if ratio > 0 else 1.0

    def _raster_for(self, index: int, size: Tuple[int, int]) -> Tuple[int, int]:
        """Raster size of page *index* laid out at *size*: one pixel per
        device pixel, capped at its natural size and the pixel budget."""
        natural = (self._page_sizes[index]
                   if 0 <= index < len(self._page_sizes) else None)
        return rl.raster_size(size, natural, self._layout_ratio)

    def _on_ratio_changed(self):
        """The window moved to a screen with another pixel ratio: same
        layout, new rasters; the pages show stretched until then."""
        if getattr(self, "_scroll", None) is None or not self._images:
            return
        if abs(self._device_ratio() - self._layout_ratio) < 1e-6:
            return
        self._refresh_rasters()

    def _refresh_rasters(self):
        self._layout_ratio = self._device_ratio()
        for index, widget in list(self._page_slots.items()):
            size = self._page_targets.get(index)
            if size is None:
                continue
            raster = self._raster_for(index, size)
            if raster == self._page_rasters.get(index):
                continue
            self._page_rasters[index] = raster
            try:
                widget.set_raster(raster)
            except RuntimeError:
                continue
            if index in self._failed_pages:
                continue
            self._shown_pages.discard(index)
            cached = self._page_cache.get((index, raster[0], raster[1]))
            if cached is not None:
                self._set_page_pixmap(index, widget, cached)
        self._update_page_window()

    # ── Failed pages: Retry ───────────────────────────────────────────

    def _retry_page(self, index: int):
        """Retry one failed page (button or R): back to the placeholder at
        its layout size, the reading position held, one decode request.
        Pages over the pixel limit are never retried."""
        if (index not in self._failed_pages or index in self._too_large_pages
                or not 0 <= index < len(self._images)):
            return
        widget = self._page_slots.get(index)
        self._failed_pages.discard(index)
        size = self._page_targets.get(index)
        raster = self._page_rasters.get(index)
        if widget is not None and size is not None:
            anchor = self._capture_anchor()
            try:
                resized = (widget.width(), widget.height()) != size
                widget.set_empty()
                widget.setFixedSize(size[0], size[1])
            except RuntimeError:
                resized = False
            if resized:
                self._after_page_resized(anchor)
        if raster is None:
            return
        self._page_loader.request(index, self._images[index],
                                  raster[0], raster[1])

    def _retry_visible_failed(self):
        """R: retry every failed page that is on screen."""
        visible = self._visible_page_range()
        if visible is None:
            return
        first, last, _step = visible
        for index in range(first, last + 1):
            if (index in self._failed_pages
                    and index not in self._too_large_pages):
                self._retry_page(index)

    # ── Layout model inputs and the held reading position ─────────────

    def _layout_viewport_size(self) -> Tuple[int, int]:
        """Viewport size the pages are laid out for: the scroll area's
        viewport as if no scroll bar were shown, so a bar appearing
        after a zoom never feeds back into the layout."""
        if self._scroll is None:
            return (0, 0)
        try:
            size = self._scroll.maximumViewportSize()
        except RuntimeError:
            return (0, 0)
        return (size.width(), size.height())

    def _viewport_height(self) -> int:
        """Height of the viewport as the scroll range sees it. Qt sets the
        vertical range and page step together from one viewport size, so
        ``maximum + pageStep`` is always the content's height; the
        viewport widget itself can be resized later (a scroll bar shown or
        hidden) before the range follows. Read rule, visible pages and
        the restore check use this one value, so they agree with what the
        scroll bar can reach."""
        try:
            bar = self._scroll.verticalScrollBar()
            step = bar.pageStep()
            return step if step > 0 else self._scroll.viewport().height()
        except (AttributeError, RuntimeError):
            return 0

    def _anchor_y(self, anchor: rl.Anchor) -> int:
        """Scroll position for *anchor*. The top of the first page is the
        top of the chapter: scroll position 0, margin included, so a
        relayout at the start never moves the view down by the margin."""
        if anchor.page <= 0 and anchor.offset <= 0.0:
            return 0
        return rl.resolve_anchor(self._page_offsets, self._page_heights,
                                 anchor)

    def _scrollbar_extents(self) -> Tuple[int, int]:
        """(vertical bar width, horizontal bar height)."""
        try:
            return (self._scroll.verticalScrollBar().sizeHint().width(),
                    self._scroll.horizontalScrollBar().sizeHint().height())
        except (AttributeError, RuntimeError):
            return (0, 0)

    def _page_shape_sizes(self) -> List[Optional[Tuple[int, int]]]:
        """Natural size of each page as far as the layout may use it:
        None when the header gave none or declares more than the pixel
        limit (such a page is never shown, so its size mustn't stretch
        the layout either)."""
        sizes = []
        for ref in self._images:
            usable = (ref.width > 0 and ref.height > 0
                      and not exceeds_pixel_limit(ref.width, ref.height))
            sizes.append((ref.width, ref.height) if usable else None)
        return sizes

    def _build_views(self, keep_start: Optional[int] = None):
        return rl.build_views(self._page_sizes, self._view_mode,
                              cover_alone=True, keep_start=keep_start)

    def _current_view(self) -> Tuple[int, int]:
        if not self._views:
            return (self._current_page, self._current_page)
        return self._views[rl.view_index(self._views, self._current_page)]

    def _view_sizes(self, view: Tuple[int, int]) -> Dict[int, Tuple[int, int]]:
        """Display size of each page of a paged view, for the viewport
        the current layout was computed for."""
        inner, _pad = rl.paged_viewport(self._layout_viewport)
        first, last = view
        sizes = rl.view_sizes(
            [self._page_sizes[i] for i in range(first, last + 1)],
            inner, self._fit, self._zoom_level, self._scrollbar_extents())
        return dict(zip(range(first, last + 1), sizes))

    def _strip_column(self) -> int:
        return rl.strip_column_width(self._layout_viewport[0],
                                     self._fit_width)

    def _strip_page_sizes(self) -> List[Tuple[int, int]]:
        column = self._strip_column()
        return [rl.strip_page_size(size, column, self._zoom_level)
                for size in self._page_sizes]

    def _settle_scroll(self):
        """Bring the scroll ranges up to date with the page widgets now.
        QScrollArea.setWidgetResizable recomputes the content size and
        both ranges synchronously; without it the ranges follow only
        when a posted layout request is processed."""
        if self._scroll is None:
            return
        try:
            self._scroll.setWidgetResizable(True)
        except RuntimeError:
            pass

    def _capture_anchor(self) -> Optional[rl.Anchor]:
        """The continuous reading position: a position still waiting to
        be applied wins over the scroll bar, which may be mid-relayout."""
        if self._pending_anchor is not None:
            return self._pending_anchor
        if self._scroll is None or not self._page_offsets:
            return None
        try:
            y = self._scroll.verticalScrollBar().value()
        except RuntimeError:
            return None
        return rl.capture_anchor(self._page_offsets, self._page_heights, y)

    def _hold_anchor(self, anchor: Optional[rl.Anchor],
                     restore: bool = False):
        """Put *anchor* back at the top of the viewport after a relayout,
        now if the scroll range already holds it, else as soon as it
        does (scroll bar rangeChanged). *restore* marks a resume
        position: it is dropped instead if it would show the end of the
        chapter, and it never scrolls part way."""
        self._pending_anchor = anchor
        self._pending_is_restore = restore and anchor is not None
        self._settle_scroll()
        self._apply_pending_anchor()
        # A relayout is the reader's own movement: the furthest mark
        # starts again from wherever the view now is.
        self._reset_furthest()

    def _reset_furthest(self):
        self._view_moves += 1
        try:
            self._furthest = self._scroll.verticalScrollBar().value()
        except (AttributeError, RuntimeError):
            self._furthest = 0

    def _clear_pending_anchor(self):
        self._pending_anchor = None
        self._pending_is_restore = False

    def _apply_pending_anchor(self, *_args):
        anchor = self._pending_anchor
        if anchor is None or self._scroll is None or not self._page_offsets:
            return
        if self._view_mode != "continuous":
            self._clear_pending_anchor()
            return
        try:
            bar = self._scroll.verticalScrollBar()
            viewport_h = self._viewport_height()
            maximum = bar.maximum()
        except RuntimeError:
            self._clear_pending_anchor()
            return
        y = self._anchor_y(anchor)
        if (self._pending_is_restore
                and not self._range_is_real(maximum, viewport_h)):
            # A restore waits while the range is still provisional; it
            # never marks the chapter read (issue #45/#106), even when it
            # shows the end: applying runs with _applying_anchor set.
            return
        # The range is real: the anchor, or the closest bound when the
        # range cannot hold it (zoomed out near the end, a taller window),
        # becomes the position, and nothing stays held.
        self._applying_anchor = True
        try:
            bar.setValue(min(y, maximum))
        except RuntimeError:
            pass
        finally:
            self._applying_anchor = False
        self._clear_pending_anchor()
        self._reset_furthest()

    def _range_is_real(self, maximum: int, viewport_h: int) -> bool:
        """Whether the scroll range describes the laid-out strip: the
        reader is on screen, and a strip taller than the viewport has a
        range to scroll."""
        if not self.isVisible() or not self._page_offsets:
            return False
        strip_bottom = self._page_offsets[-1] + self._page_heights[-1]
        return not (maximum <= 0 and strip_bottom > viewport_h)

    def _forward_at_end(self):
        """An explicit forward action in continuous (Down, Page Down,
        Space, End, wheel down) after it has done its scrolling: with the
        end of the last page on screen, the reader is done with the
        chapter. This is how a chapter whose end came into view by a
        layout change alone (a taller window, zooming out) is finished;
        that change itself never marks it. A drag never counts, and
        neither does anything while a resume position is still waiting
        to be applied."""
        if self._forward_blocked():
            return
        # A held relayout position gives way to the user's input.
        self._clear_pending_anchor()
        try:
            top = self._scroll.verticalScrollBar().value()
        except RuntimeError:
            return
        if rl.strip_read(self._page_offsets, self._page_heights, top,
                         self._viewport_height()):
            self._mark_current_read()

    def _forward_blocked(self) -> bool:
        """A forward action can't finish the chapter now: not continuous,
        already read, nothing laid out, or a resume position still
        waiting to be applied."""
        return (self._view_mode != "continuous" or self._read_marked
                or not self._images or not self._page_offsets
                or self._scroll is None or self._pending_is_restore)

    def _capture_centre(self) -> Tuple[Optional[float], Optional[float]]:
        """Point at the viewport centre, as fractions of the content, per
        axis. An axis at its start (value 0: the top or left edge) is
        None and stays at the start after the relayout, so a page that
        was read from its top is not moved off it."""
        def fraction(bar):
            if bar.value() <= 0:
                return None
            span = bar.maximum() + bar.pageStep()
            if span <= 0:
                return None
            return (bar.value() + bar.pageStep() / 2) / span
        try:
            return (fraction(self._scroll.horizontalScrollBar()),
                    fraction(self._scroll.verticalScrollBar()))
        except (AttributeError, RuntimeError):
            return (None, None)

    def _restore_centre(self, centre: Tuple[Optional[float],
                                            Optional[float]]):
        def place(bar, frac):
            if frac is None:
                bar.setValue(0)
                return
            span = bar.maximum() + bar.pageStep()
            bar.setValue(int(round(frac * span - bar.pageStep() / 2)))
        try:
            place(self._scroll.horizontalScrollBar(), centre[0])
            place(self._scroll.verticalScrollBar(), centre[1])
        except (AttributeError, RuntimeError):
            pass

    def _schedule_relayout(self):
        """A viewport size change: re-fit once it settles."""
        if self._scroll is not None and self._images:
            self._relayout_timer.start()

    def _on_viewport_resized(self):
        if self._scroll is None or not self._images:
            return
        if self._layout_viewport_size() == self._layout_viewport:
            # Same size as the current layout: nothing to lay out, but a
            # resume position waiting for a real range may apply now, and
            # a new screen may want other rasters.
            self._apply_pending_anchor()
            self._on_ratio_changed()
            return
        self._rebuild_images()

    def _rebuild_page_widgets(self, measure: bool = True):
        # Pixels on screen are carried into the new widgets as previews,
        # so a relayout of the same pages never blanks them.
        self._carry = {}
        for index, widget in self._page_slots.items():
            try:
                if not widget.pixmap().isNull():
                    self._carry[index] = widget.pixmap()
            except RuntimeError:
                pass
        # Drain the layout completely — labels AND the dual-page HBox
        # spread layouts. Previously we only deleted labels, which left
        # orphaned QHBoxLayout items behind on every dual<->single flip.
        for lbl in self._page_labels:
            try:
                lbl.deleteLater()
            except Exception:
                pass
        self._page_labels.clear()
        if self._image_layout is not None:
            i = self._image_layout.count() - 1
            while i >= 0:
                item = self._image_layout.itemAt(i)
                w = item.widget() if item else None
                if w:
                    w.deleteLater()
                    self._image_layout.removeWidget(w)
                elif item and item.layout():
                    self._clear_sub_layout(item.layout())
                    self._image_layout.removeItem(item)
                elif item:
                    self._image_layout.removeItem(item)
                i -= 1

        try:
            self._render_images(measure)
        finally:
            self._carry = {}

    def _clear_sub_layout(self, layout):
        """Recursively drain a layout's children + delete widgets."""
        while layout.count():
            it = layout.takeAt(0)
            w = it.widget() if it else None
            if w:
                w.deleteLater()
            elif it and it.layout():
                self._clear_sub_layout(it.layout())

    def _on_scroll(self, _value):
        """Continuous scroll: refresh the page window and the progress,
        and mark the chapter read when the user reaches its end."""
        # A value Qt clamped because the range shrank (the window grew,
        # pages got smaller) is geometry, not the user scrolling.
        clamped, self._range_clamped = self._range_clamped, False
        self._last_scroll_value = _value
        # Issue #32: in the paged layouts scrolling only moves within
        # the current page — progress is tracked per view in
        # _update_progress_display instead.
        if self._view_mode in self.PAGED_MODES:
            return
        by_user = not self._applying_anchor and not clamped
        if self._pending_anchor is not None and by_user:
            # The user scrolled before a held position could be applied:
            # their position wins.
            self._clear_pending_anchor()
        self._update_page_window()
        # Issue #45: a scroll marks the chapter read only when it carries
        # the view further forward than it has been in this layout. A
        # relayout, restore or clamp moves it as the reader's own doing
        # and restarts the furthest mark; moving back, or forward again
        # without passing the mark (a wiggle, a drag back to the end the
        # window had already shown), marks nothing. Explicit forward
        # inputs mark through _forward_at_end.
        advanced = by_user and _value > self._furthest
        if not by_user:
            self._view_moves += 1
        if not by_user or advanced:
            self._furthest = _value
        self._update_progress_display(
            mark=advanced and self._pending_anchor is None)

    def _on_vertical_range(self, _minimum: int, maximum: int):
        """Before Qt re-bounds the scroll value to a new range: note
        whether that will clamp it, so _on_scroll can tell the clamp
        from a scroll the user made."""
        self._range_clamped = self._last_scroll_value > maximum

    def _update_progress_display(self, mark: bool = True):
        """Sync the page indicator + bottom progress bar to the reading
        position: the dominant page in continuous, the view in the paged
        modes (issue #32). With *mark*, reaching the end marks the
        chapter read: the view holding the last page (paged), or the last
        page's bottom edge inside the viewport (continuous)."""
        total = len(self._images)
        if not total:
            return
        if self._view_mode in self.PAGED_MODES:
            first, last = self._current_view()
            pages = (f"{first + 1}" if first == last
                     else f"{first + 1}–{last + 1}")
            label = (f"Page {pages} of {total}" if first == last
                     else f"Pages {pages} of {total}")
            self._show_progress(f"{pages} / {total}", label,
                                (last + 1) / total)
            if mark and last >= total - 1:
                self._mark_current_read()
            return
        if self._scroll is None or not self._page_offsets:
            return
        try:
            top = self._scroll.verticalScrollBar().value()
            viewport_h = self._viewport_height()
        except RuntimeError:
            return  # scroll area torn down
        dominant = rl.dominant_page(self._page_offsets, self._page_heights,
                                    top, viewport_h)
        read = rl.strip_read(self._page_offsets, self._page_heights, top,
                             viewport_h)
        ratio = 1.0 if read else (dominant + 1) / total
        self._show_progress(f"{dominant + 1} / {total}",
                            f"Page {dominant + 1} of {total}", ratio)
        if mark and read:
            self._mark_current_read()

    def _show_progress(self, indicator: str, label: str, ratio: float):
        try:
            if self._page_indicator:
                self._page_indicator.setText(indicator)
            self._progress_left.setText(label)
            self._progress_track.setValue(int(ratio * 1000))
            self._progress_pct.setText(f"{int(ratio * 100)}%")
        except (AttributeError, RuntimeError):
            pass

    def _mark_current_read(self):
        """Mark the current chapter read (issue #45: only called when the
        user reaches the end). The per-chapter set powers the Library's
        "X/N read" sub-line and the Detail chapter row badge (issue #18).
        """
        if self._read_marked or not self._manga or not self._chapter:
            return
        title = self._manga.get("title", "")
        if not title:
            return
        self._read_marked = True
        newly_read = self.app.app_state.mark_chapter_read(title, str(self._chapter))
        # Tracker updates: only a chapter read for the first time counts;
        # reopening a finished chapter sends nothing. The service marks
        # in memory and does every request on its own thread.
        trackers = getattr(self.app, "trackers", None)
        if newly_read and trackers is not None:
            trackers.chapter_finished(title, [str(self._chapter)])
        # Issue #106: a finished chapter should reopen from its first
        # page, not keep resuming at the saved end-of-chapter position.
        self.app.app_state.clear_reader_position(title, str(self._chapter))
        # Issue #104: optionally discard the local file now that the
        # chapter is finished. Issue #389: pages are decoded from that
        # file on demand, so the deletion waits until the reader leaves
        # the chapter (_finish_pending_removal). The read set is already
        # updated, so read progress survives even if the deletion fails.
        if (self.app.config.reader_remove_after_read
                and self._artifact_path is not None):
            self._pending_removal = (title, str(self._chapter),
                                     self._artifact_path)
        # Tell other pages (Library, Detail) to repaint without
        # waiting for the next navigation.
        self.app.events.publish("chapter_read", {
            "title": title, "chapter": str(self._chapter),
        })

    def _remove_after_read(self, title: str, chapter: str,
                           path: Optional[Path]):
        """Move the just-read chapter's local artifact to the system trash
        and drop it from downloaded-state when the "remove chapters after
        reading" setting is on (issue #104).

        Read-state is intentionally left intact — only the downloaded
        record and the on-disk file/folder go away, so the Detail row
        returns to the Download state. Issue #393: the file goes to the
        trash, never deleted for good, so a chapter finished by accident
        can be restored. If the trash can't take it, the file is kept,
        the chapter stays marked downloaded and a notification is logged
        instead of desyncing state from disk or crashing the reader.
        """
        if not self.app.config.reader_remove_after_read:
            return
        if path is None:
            return
        # If the file is already gone, treat that as success and let the
        # downloaded-state removal below reconcile with disk.
        if path.exists() or path.is_symlink():
            try:
                location = trash.move_to_trash(path)
            except OSError as exc:
                self.app.app_state.add_notification(
                    "error",
                    f"Couldn't move {title} Chapter {chapter} to the "
                    f"{trash.trash_name()} after reading, so it was kept: "
                    f"{exc}",
                )
                return
            self.app.app_state.add_notification(
                "system",
                f"Moved {title} Chapter {chapter} to the "
                f"{trash.trash_name()} after reading.",
                f"Now in the {trash.trash_name()} at: {location}"
                if location else None,
            )
        if self._artifact_path == path:
            self._artifact_path = None
        self.app.app_state.remove_downloaded_chapter(title, chapter)
        # Issue #389: the removal can finish after the reader was left
        # (a page decode still held the file), so pages already showing
        # the chapter as downloaded must hear about it.
        self.app.events.publish("chapter_removed", {
            "title": title, "chapter": chapter,
        })

    def _mark_read_if_unscrollable(self):
        """A chapter that fits entirely in the viewport never scrolls, so
        the end-of-scroll threshold can't fire — but the user is already
        seeing all of it, which is as "finished" as it gets."""
        # Paged layouts (issue #32) mark read from the page index in
        # _update_progress_display — a single fitting page there just
        # means the user is on ONE page, not done with the chapter.
        if self._view_mode in self.PAGED_MODES:
            return
        if (self._read_marked or self._scroll is None or not self._images
                or not self._page_offsets
                or self._pending_anchor is not None):
            return
        try:
            top = self._scroll.verticalScrollBar().value()
            viewport_h = self._viewport_height()
        except RuntimeError:
            return
        if (top == 0 and viewport_h > 0
                and rl.strip_read(self._page_offsets, self._page_heights,
                                  0, viewport_h)):
            self._mark_current_read()

    # ── In-chapter resume position (issue #106) ───────────────────────
    # Separate from the chapter cursor (`reading_progress.last_chapter`)
    # and the read set (issue #45): remembers *where inside* a chapter
    # the user stopped, so reopening that chapter picks up there. Saved
    # on every way out of the reader — Back/Escape/sidebar via on_hide,
    # Prev/Next via _navigate_chapter, app close via MeMangaApp.closeEvent
    # — and cleared once the chapter is finished, so completed chapters
    # reopen from the start instead of forever near the end.

    def save_reading_position(self):
        """Persist (or clear) the resume position for the open chapter
        as a page anchor: the view's first page in the paged modes;
        the page at the top of the viewport and the fraction of it
        scrolled past in continuous, plus the scroll ratio older versions
        read. The start is the default, so a position there clears. An
        unread chapter keeps its place even at its end (the end of a tall
        last page shown by a taller window, the last view reached by a
        layout switch); a chapter read in this visit was cleared when it
        was marked and is not saved again."""
        if not self._manga or not self._chapter or not self._images:
            return
        title = self._manga.get("title", "")
        if not title:
            return
        if self._read_marked:
            return
        state = self.app.app_state
        chapter = str(self._chapter)
        total = len(self._images)

        if self._view_mode in self.PAGED_MODES:
            index = rl.view_index(self._views, self._current_page)
            if not self._views or index == 0:
                state.clear_reader_position(title, chapter)
                return
            state.set_reader_position(title, chapter, mode=self._view_mode,
                                      page_index=self._views[index][0],
                                      page_count=total)
            return

        if self._scroll is None:
            return
        if self._pending_is_restore:
            return  # the saved position was never left: keep it as is
        anchor = self._capture_anchor()
        try:
            maximum = self._scroll.verticalScrollBar().maximum()
        except RuntimeError:
            return  # scroll area already torn down
        if anchor is None:
            return
        if anchor.page == 0 and anchor.offset < 0.02:
            state.clear_reader_position(title, chapter)
            return
        y = self._anchor_y(anchor)
        # Older versions read only the ratio; it exists only with a range.
        ratio = min(1.0, y / maximum) if maximum > 0 else None
        state.set_reader_position(title, chapter, mode="continuous",
                                  page_index=anchor.page,
                                  scroll_ratio=ratio,
                                  page_offset=anchor.offset,
                                  page_count=total)

    def _restore_reader_position(self):
        """Read the saved in-chapter position (issue #106) for the chapter
        being opened. The paged modes jump to the saved view before the
        first render; continuous keeps it for _begin_restore, which
        applies it once the layout can hold it.

        ``page_index`` wins (with ``page_offset`` in continuous); a
        record from older versions with only ``scroll_ratio`` is
        converted through the real layout. Stale data stays harmless: a
        page count that changed drops the offset, and an index past the
        end is ignored. A position at the end of an unread chapter (its
        last view, the end of its last page) is restored as saved; a
        restore never marks the chapter read."""
        self._restore_anchor = None
        self._restore_ratio = None
        title = (self._manga or {}).get("title", "")
        if not title or not self._images:
            return
        pos = self.app.app_state.get_reader_position(title, str(self._chapter))
        if not isinstance(pos, dict):
            return
        total = len(self._images)

        def number(key, kind):
            try:
                value = kind(pos.get(key))
            except (TypeError, ValueError, OverflowError):
                return None
            return None if value != value else value  # drops NaN

        page_index = number("page_index", int)
        ratio = number("scroll_ratio", float)
        anchor = None
        if page_index is not None:
            if page_index >= total:
                return  # saved against a longer chapter
            offset = number("page_offset", float) or 0.0
            page_count = number("page_count", int)
            if page_count is not None and page_count != total:
                offset = 0.0  # the pages changed: the offset means nothing
            anchor = rl.Anchor(max(0, page_index),
                               min(1.0, max(0.0, offset)))
        elif ratio is None or ratio <= 0.0:
            return

        if self._view_mode in self.PAGED_MODES:
            if anchor is not None:
                page = anchor.page
            else:
                # Saved from continuous by an older version: the page at
                # that fraction of the strip.
                heights = [h for _w, h in self._strip_page_sizes()]
                page = rl.page_at_fraction(heights, ratio)
            index = rl.view_index(self._views, page)
            if index == 0:
                return
            self._current_page = self._views[index][0]
            return
        if anchor is not None:
            self._restore_anchor = anchor
        else:
            self._restore_ratio = min(1.0, ratio)

    def _begin_restore(self):
        """Continuous half of the restore, once the strip is built."""
        anchor = self._restore_anchor
        ratio = self._restore_ratio
        self._restore_anchor = None
        self._restore_ratio = None
        if self._view_mode != "continuous" or self._scroll is None:
            return
        if anchor is None and ratio is not None:
            # Older record: a ratio of the scroll range, as it was saved.
            self._settle_scroll()
            try:
                maximum = self._scroll.verticalScrollBar().maximum()
            except RuntimeError:
                return
            if maximum <= 0:
                return
            anchor = rl.capture_anchor(self._page_offsets,
                                       self._page_heights, ratio * maximum)
        if anchor is not None and (anchor.page, anchor.offset) != (0, 0.0):
            self._hold_anchor(anchor, restore=True)

    # ── Lazy page loading (issue #389) ────────────────────────────────
    # Opening a chapter only indexes it (page order + header sizes).
    # Pages are decoded and scaled on the loader's worker threads, and
    # only around the reading position: the visible pages first, then
    # PAGE_PREFETCH_AHEAD ahead and PAGE_PREFETCH_BEHIND behind. Pages
    # that leave that window drop their pixmap; a byte-bounded cache
    # keeps recent ones for quick revisits. Every chapter load starts a
    # new loader token, so late results from the previous chapter are
    # ignored.

    def _page_label(self, index: int, size: Tuple[int, int]) -> PageWidget:
        """Page widget for one page at its layout *size* (from the layout
        model). Sharp at once when its raster is cached; else it shows any
        pixels of that page still around (carried from the widget it
        replaces, or another raster in the cache) as a preview."""
        widget = PageWidget(index)
        widget.retry_requested.connect(self._retry_page)
        widget.setFixedSize(size[0], size[1])
        raster = self._raster_for(index, size)
        widget.set_raster(raster)
        self._page_slots[index] = widget
        self._page_targets[index] = size
        self._page_rasters[index] = raster
        if index in self._failed_pages:
            self._show_page_failed(widget, index)
            return widget
        cached = self._page_cache.get((index, raster[0], raster[1]))
        if cached is None:
            cached = self._carry.get(index)
        if cached is None:
            cached = self._page_cache.latest_for(index)
        if cached is not None:
            self._set_page_pixmap(index, widget, cached)
        return widget

    def _resize_continuous_pages(self) -> bool:
        """Resize the continuous-mode placeholders for a new zoom, width
        or page size without recreating them. A page whose size is
        unchanged keeps its pixmap. False when the continuous layout
        isn't built (e.g. coming from a paged layout), so the caller
        rebuilds it."""
        if (not self._page_offsets
                or len(self._page_labels) != len(self._images)):
            return False
        self._layout_viewport = self._layout_viewport_size()
        self._layout_ratio = self._device_ratio()
        sizes = self._strip_page_sizes()
        self._page_target_w = int(self._strip_column() * self._zoom_level)
        try:
            for index, widget in enumerate(self._page_labels):
                size = sizes[index]
                raster = self._raster_for(index, size)
                if (self._page_targets.get(index) == size
                        and self._page_rasters.get(index) == raster):
                    continue
                self._page_targets[index] = size
                self._page_rasters[index] = raster
                # Geometry now, pixels later: the pixels on screen stay,
                # stretched, until the sharp raster arrives.
                widget.setFixedSize(size[0], size[1])
                widget.set_raster(raster)
                if index in self._failed_pages:
                    self._show_page_failed(widget, index)
                    continue
                cached = self._page_cache.get((index, raster[0], raster[1]))
                if cached is not None:
                    self._set_page_pixmap(index, widget, cached)
                elif widget.state() != "sharp":
                    self._shown_pages.discard(index)
                    if not widget.pixmap().isNull():
                        self._preview_pages.add(index)
        except RuntimeError:
            return False  # a label is already gone: rebuild instead
        self._recompute_page_offsets()
        return True

    def _visible_page_range(self) -> Optional[Tuple[int, int, int]]:
        """(first, last, step) of the pages on screen; step is the most
        pages one paging move covers, so prefetch walks whole views."""
        if self._view_mode in self.PAGED_MODES:
            first, last = self._current_view()
            step = 2 if self._view_mode == "double" else 1
            return first, last, step
        if not self._page_offsets or self._scroll is None:
            return None
        try:
            top = self._scroll.verticalScrollBar().value()
            viewport_h = self._viewport_height()
        except RuntimeError:
            return None  # scroll area torn down
        found = rl.visible_range(self._page_offsets, self._page_heights,
                                 top, viewport_h)
        if found is None:
            return None
        return found[0], found[1], 1

    def _window_plan(self):
        """Pages to have decoded, in request order with their display
        sizes, and the (low, high) page range whose pixmaps are kept:
        the visible pages, PAGE_PREFETCH_AHEAD views ahead and
        PAGE_PREFETCH_BEHIND behind, plus one view of slack each side
        so a page on the window edge doesn't flip in and out."""
        total = len(self._images)
        if self._view_mode in self.PAGED_MODES:
            if not self._views:
                return [], (0, -1)
            current = rl.view_index(self._views, self._current_page)
            order = ([current]
                     + list(range(current + 1, min(
                         len(self._views),
                         current + 1 + self.PAGE_PREFETCH_AHEAD)))
                     + list(range(current - 1, max(
                         -1, current - 1 - self.PAGE_PREFETCH_BEHIND), -1)))
            plan = []
            for view_at in order:
                plan.extend(self._view_sizes(self._views[view_at]).items())
            lo_view = max(0, current - self.PAGE_PREFETCH_BEHIND - 1)
            hi_view = min(len(self._views) - 1,
                          current + self.PAGE_PREFETCH_AHEAD + 1)
            return plan, (self._views[lo_view][0], self._views[hi_view][1])
        visible = self._visible_page_range()
        if visible is None:
            return [], (0, -1)
        first, last, _step = visible
        ahead_end = min(total, last + 1 + self.PAGE_PREFETCH_AHEAD)
        behind_start = max(0, first - self.PAGE_PREFETCH_BEHIND)
        order = (list(range(first, last + 1))
                 + list(range(last + 1, ahead_end))
                 + list(range(first - 1, behind_start - 1, -1)))
        plan = [(i, self._page_targets[i]) for i in order
                if i in self._page_targets]
        return plan, (max(0, behind_start - 1), ahead_end)

    def _update_page_window(self):
        """Request the pages around the reading position (visible ones
        first) and release the pixmaps of pages far from it."""
        if not self._images or not self._page_slots:
            return
        plan, (keep_lo, keep_hi) = self._window_plan()
        if not plan:
            return
        # While zoom steps are still coming, nothing is decoded: the
        # pages show stretched, and the settle timer asks once.
        hold = self._zoom_settle_timer.isActive()
        wanted = []
        for index, size in plan:
            if index in self._failed_pages:
                continue  # over the limit, or failed: Retry asks again
            if self._page_targets.get(index) == size:
                raster = self._page_rasters.get(index)
            else:
                raster = self._raster_for(index, size)
            if raster is None:
                raster = self._raster_for(index, size)
            if (index in self._shown_pages
                    and self._page_rasters.get(index) == raster):
                continue
            key = (index, raster[0], raster[1])
            wanted.append(key)
            cached = self._page_cache.get(key)
            if cached is not None:
                widget = self._page_slots.get(index)
                if (widget is not None
                        and self._page_rasters.get(index) == raster):
                    self._set_page_pixmap(index, widget, cached)
                continue
            if not hold:
                self._page_loader.request(index, self._images[index],
                                          raster[0], raster[1])
        self._page_loader.cancel_outside(wanted)

        self._page_keep = (keep_lo, keep_hi)
        for index in [i for i in self._shown_pages | self._preview_pages
                      if not keep_lo <= i <= keep_hi]:
            self._shown_pages.discard(index)
            self._preview_pages.discard(index)
            widget = self._page_slots.get(index)
            if widget is not None:
                try:
                    widget.release()
                except RuntimeError:
                    pass  # deleted by a rebuild

    def _on_page_ready(self, token: int, index: int, target_w: int,
                       target_h: int, natural_w: int, natural_h: int,
                       image, reason: str = ""):
        """A worker finished a page (GUI thread, via queued signal). The
        key is the raster size it was asked at."""
        key = (index, target_w, target_h)
        if not self._page_loader.finish(token, key):
            return  # from a previous chapter
        widget = self._page_slots.get(index)
        if image.isNull():
            current = self._page_rasters.get(index)
            if (reason != DECODE_TOO_LARGE and widget is not None
                    and current is not None
                    and current != (target_w, target_h)):
                # A failure at a raster no longer wanted (an older zoom)
                # says nothing about the page now: the request at the
                # current raster decides. The pixels on screen stay.
                return
            self._failed_pages.add(index)
            if reason == DECODE_TOO_LARGE:
                self._too_large_pages.add(index)
            self._shown_pages.discard(index)
            self._preview_pages.discard(index)
            if widget is not None:
                anchor = self._capture_anchor()
                if self._show_page_failed(widget, index):
                    self._after_page_resized(anchor)
            return
        if self._correct_page_size(index, natural_w, natural_h):
            return  # laid out again at the real size; requested anew
        pixmap = QPixmap.fromImage(image)
        del image  # the decoded image isn't needed once converted
        self._page_cache.put(key, pixmap)
        keep_lo, keep_hi = self._page_keep
        if (widget is None or index in self._failed_pages
                or not keep_lo <= index <= keep_hi):
            return
        try:
            if self._page_rasters.get(index) == (target_w, target_h):
                self._set_page_pixmap(index, widget, pixmap)
            elif widget.pixmap().isNull():
                # An older raster still beats the placeholder; a sharper
                # one already on screen is never replaced by it.
                self._set_page_pixmap(index, widget, pixmap)
        except RuntimeError:
            pass  # deleted by a rebuild

    def _correct_page_size(self, index: int, natural_w: int,
                           natural_h: int) -> bool:
        """The decode shows a page's real size differs from what the
        layout used (no usable header, a turned image): update the model
        and lay the chapter out again, holding the reading position. In
        two-up the view on screen keeps its first page. True when a
        correction was made; the delivered image is then not used."""
        if natural_w <= 0 or natural_h <= 0:
            return False
        if not 0 <= index < len(self._page_sizes):
            return False
        if self._page_sizes[index] == (natural_w, natural_h):
            return False
        self._page_sizes[index] = (natural_w, natural_h)
        if self._size_fix_token is None:
            # Several pages can correct at once: lay out once for all.
            self._size_fix_token = self._page_loader.token
            QTimer.singleShot(0, self._apply_size_corrections)
        return True

    def _apply_size_corrections(self):
        token, self._size_fix_token = self._size_fix_token, None
        if (token != self._page_loader.token or self._scroll is None
                or not self._images):
            return  # the chapter changed meanwhile
        if self._view_mode == "double":
            self._views = self._build_views(keep_start=self._current_page)
            self._current_page = self._current_view()[0]
        self._rebuild_images()

    def _after_page_resized(self, anchor: Optional[rl.Anchor]):
        """A continuous page widget changed height outside a relayout
        (a failure message that needs more room): restack the pages and
        keep the reading position."""
        if self._view_mode != "continuous":
            return
        self._recompute_page_offsets()
        self._hold_anchor(anchor)

    def _set_page_pixmap(self, index: int, widget: PageWidget,
                         pixmap: QPixmap):
        """Show *pixmap* on the page's widget: sharp when it has the
        wanted raster size, else as a preview."""
        try:
            widget.set_pixmap(pixmap)
            sharp = widget.state() == "sharp"
        except RuntimeError:
            return  # deleted by a rebuild
        if sharp:
            self._shown_pages.add(index)
            self._preview_pages.discard(index)
        else:
            self._shown_pages.discard(index)
            self._preview_pages.add(index)

    def _recompute_page_offsets(self):
        """Restack the continuous pages from their widgets' heights."""
        if self._view_mode != "continuous" or not self._page_offsets:
            return
        spacing = max(0, self._image_layout.spacing())
        heights = []
        for index in range(len(self._page_offsets)):
            label = self._page_slots.get(index)
            try:
                heights.append(label.height() if label is not None else 0)
            except RuntimeError:
                heights.append(0)
        self._page_heights = heights
        self._page_offsets = rl.strip_offsets(heights, spacing,
                                              self._page_offsets[0])

    def _show_page_failed(self, widget: PageWidget, index: int) -> bool:
        """Show why a page is missing: over the pixel limit (no Retry), or
        it couldn't be loaded (Retry). True when its slot had to grow to
        fit the message (the caller restacks continuous pages)."""
        try:
            ref = (self._images[index] if 0 <= index < len(self._images)
                   else None)
            too_large = index in self._too_large_pages
            if (too_large and ref is not None
                    and exceeds_pixel_limit(ref.width, ref.height)):
                text = (f"Page {index + 1} is too large to show "
                        f"({ref.width} x {ref.height} pixels).")
            elif too_large:
                text = f"Page {index + 1} is too large to show."
            else:
                text = f"Page {index + 1} couldn't be loaded."
            widget.show_failure(text, retryable=not too_large)
            # A small page's slot can be too small for the message (and
            # the Retry button): grow it until they fit, the message
            # wrapped to the page width.
            widget.ensurePolished()
            metrics = widget.fontMetrics()
            pad = 16
            width = max(widget.width(), min(
                metrics.horizontalAdvance(text) + pad,
                max(widget.width(), self._page_target_w)))
            extra = 0
            if not too_large:
                width = max(width, widget.retry_width() + pad)
                extra = widget.retry_height()
            box = metrics.boundingRect(
                QRect(0, 0, max(1, width - pad), 10000),
                Qt.TextFlag.TextWordWrap, text)
            height = max(widget.height(), box.height() + pad + extra)
            if (width, height) != (widget.width(), widget.height()):
                widget.setFixedSize(width, height)
                return True
        except RuntimeError:
            pass  # deleted by a rebuild
        return False

    def _reset_page_loading(self):
        """Drop the open chapter's decode jobs, cache and pixmaps."""
        self._page_loader.reset()
        self._page_cache.clear()
        for widget in self._page_slots.values():
            try:
                widget.set_empty()
            except RuntimeError:
                pass
        self._page_slots.clear()
        self._page_targets.clear()
        self._page_rasters.clear()
        self._shown_pages.clear()
        self._preview_pages.clear()
        self._failed_pages.clear()
        self._too_large_pages.clear()
        self._zoom_settle_timer.stop()
        self._gesture_pin = None
        self._wheel_zoom_accum = 0
        self._page_offsets = []
        self._page_heights = []
        self._page_keep = (0, -1)
        self._relayout_timer.stop()
        self._clear_pending_anchor()
        self._size_fix_token = None

    def _finish_pending_removal(
            self, reopening: Optional[Tuple[str, str]] = None):
        """Run the remove-after-read that _mark_current_read deferred,
        now that the reader is letting go of that chapter. Callers cancel
        its page jobs first; a decode still reading the file gets up to
        REMOVAL_WAIT_S to finish. The file is only deleted once no decode
        reads it; past the deadline the removal stays queued and the
        retry timer finishes it. Runs at most once per finished chapter.

        *reopening* is the (title, chapter) about to be opened: a queued
        removal for it is handed back to _pending_removal first, so the
        file stays until that chapter is left again."""
        pending, self._pending_removal = self._pending_removal, None
        if pending is not None and pending not in self._removal_queue:
            self._removal_queue.append(pending)
        if reopening is not None:
            for item in list(self._removal_queue):
                if (item[0], item[1]) == reopening:
                    self._removal_queue.remove(item)
                    self._pending_removal = item
        self._process_removal_queue(self.REMOVAL_WAIT_S, leaving=True)

    def _retry_pending_removals(self):
        """Retry timer (GUI thread): never blocks, only checks."""
        self._process_removal_queue(0, leaving=False)

    def _process_removal_queue(self, wait: float, leaving: bool):
        deadline = time.monotonic() + wait
        for item in list(self._removal_queue):
            title, chapter, path = item
            if not leaving and self._images and path == self._artifact_path:
                # Opened again since: it goes when the reader leaves it.
                self._removal_queue.remove(item)
                if self._pending_removal is None:
                    self._pending_removal = item
                continue
            remaining = max(0.0, deadline - time.monotonic())
            if not self._page_loader.wait_idle(remaining, path):
                continue  # still being read: keep it for the retry
            self._removal_queue.remove(item)
            self._remove_after_read(title, chapter, path)
        if not self._removal_queue:
            self._removal_timer.stop()
        elif not self._removal_timer.isActive():
            self._removal_timer.start()

    def shutdown_page_loader(self):
        """Stop the page decode workers and finish a deferred
        remove-after-read (app close)."""
        self._page_loader.shutdown()
        self._finish_pending_removal()
        self._removal_timer.stop()
        # Nothing can retry after the app closes: the chapter stays on
        # disk and downloaded (state matches disk), and the user is told.
        for title, chapter, _path in self._removal_queue:
            self.app.app_state.add_notification(
                "error",
                f"Couldn't move {title} Chapter {chapter} to the "
                f"{trash.trash_name()} after reading: the file was still "
                "in use, so it was kept.",
            )
        self._removal_queue.clear()

    def _load_chapter(self):
        # Issue #389: no decode job or pixmap of the previous chapter
        # survives into this one, and its deferred remove-after-read runs
        # now that nothing reads its file any more. The chapter being
        # opened keeps its file even when its removal was still queued.
        self._reset_page_loading()
        self._finish_pending_removal(reopening=(
            (self._manga or {}).get("title", ""), str(self._chapter)))
        # Tear down previous content. It is taken out of the reader's
        # layout and hidden now, so the new content is measured against
        # the whole reader rather than sharing it with a widget that only
        # goes away when the deferred deletion runs. The deletion itself
        # stays deferred (signals of the old widgets may still be queued).
        if self._content:
            old = self._content
            self._content = None
            page_layout = self.layout()
            if page_layout is not None:
                page_layout.removeWidget(old)
            old.hide()
            old.deleteLater()
        # The scroll area goes with it: nothing may scroll or measure it.
        self._scroll = None
        self._image_layout = None

        # Issue #45: each chapter load starts with an unread gate, even
        # when navigating Prev/Next within the reader.
        self._read_marked = False
        # Issue #107: the previous chapter's Next controls die with
        # self._content above — drop the handles so a stray refresh
        # can't poke deleted widgets.
        self._next_btn = None
        self._next_footer = None
        self._next_footer_btn = None
        self._prefetch_fallback_key = None
        self._prefetch_fallback_attempted_key = None
        # Issue #32: every chapter opens on its first page, in whatever
        # layout this manga last used (or the global/legacy fallback) —
        # unless a resume position was saved for it (issue #106), which
        # _restore_reader_position re-applies once the images are in.
        self._current_page = 0
        self._view_mode = self._resolve_view_mode()
        self._fit = self._resolve_fit()
        self._page_sizes = []
        self._views = []
        self._restore_anchor = None
        self._restore_ratio = None
        self._last_scroll_value = 0
        self._range_clamped = False
        self._furthest = 0

        self._content = QWidget()
        content_layout = QVBoxLayout(self._content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # Ensure this widget has a layout
        if not self.layout():
            QVBoxLayout(self)
            self.layout().setContentsMargins(0, 0, 0, 0)
            self.layout().setSpacing(0)
        self.layout().addWidget(self._content)

        title = self._manga.get("title", "Unknown")

        # ── Reader header (matches HTML spec.screens.reader.reader_header) ──
        top = QFrame()
        top.setStyleSheet(
            f"background-color: {T.tokens()['surfaces.bg_1']};"
            f"border-bottom: 1px solid {T.tokens()['surfaces.border']};"
        )
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(24, 12, 24, 12)
        top_layout.setSpacing(10)

        # Issue #396: the reader buttons take focus from Tab only. A
        # click leaves focus on the page, so Space, arrows and the
        # other reader keys keep working instead of going to the button
        # just clicked.
        back_btn = QPushButton("‹ Back")
        back_btn.setProperty("variant", "ghost")
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        back_btn.clicked.connect(lambda: self.app.show_page("detail", manga=self._manga))
        top_layout.addWidget(back_btn)

        # Title: '{manga_title} · Chapter {n} — {chapter_title}'
        title_text = (
            f"<b style='color:{T.tokens()['text.t_1']}'>{title}</b>  "
            f"<span style='color:{T.tokens()['text.t_3']}'>·  Chapter {self._chapter}</span>"
        )
        title_label = QLabel(title_text)
        title_label.setStyleSheet(f"font-size: 13pt;")
        top_layout.addWidget(title_label)

        top_layout.addStretch()

        # Chapter navigation
        prev_ch = self._navigation_neighbor(-1, title)
        next_ch = self._navigation_neighbor(+1, title)

        if prev_ch is not None:
            prev_btn = QPushButton("‹ Prev")
            prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            prev_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            prev_btn.clicked.connect(lambda checked=False, c=prev_ch: self._navigate_chapter(c))
            top_layout.addWidget(prev_btn)

        # Issue #107: the Next button always exists (hidden without a
        # successor) so a prefetched chapter finishing mid-read can
        # reveal it via _refresh_next_controls instead of a full reload.
        # It resolves its target on click, so no chapter is captured.
        self._next_btn = QPushButton("Next ›")
        self._next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._next_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._next_btn.clicked.connect(
            lambda checked=False: self._go_next_chapter())
        self._next_btn.setVisible(next_ch is not None)
        top_layout.addWidget(self._next_btn)

        # ── Layout toggle (issues #24, #32) ─────────────────────────────
        # Three iconified buttons (same style as the zoom +/- chip):
        # continuous scroll, single page, two-up. The active layout's
        # icon is accent-tinted in _refresh_mode_btns.
        self._mode_btns = {}
        for mode, icon_name, label, tip in (
            ("continuous", "view_continuous", "Continuous scroll",
             "Continuous vertical scroll"),
            ("single", "view_single", "Single page", "Single page at a time"),
            ("double", "view_dual", "Two-page spread", "Two-page spreads"),
        ):
            btn = QPushButton()
            btn.setFixedSize(36, 28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.setToolTip(tip)
            # Icon-only: the tooltip alone ends up as the description,
            # leaving no name (issue #394).
            btn.setAccessibleName(label)
            btn.clicked.connect(lambda checked=False, m=mode: self._set_view_mode(m))
            self._mode_btns[mode] = (btn, icon_name)
            top_layout.addWidget(btn)
        self._refresh_mode_btns()

        # Zoom chip
        zoom_minus = QPushButton("−")
        zoom_minus.setToolTip("Zoom out")
        zoom_minus.setAccessibleName("Zoom out")
        zoom_minus.setFixedSize(28, 28)
        zoom_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        zoom_minus.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        zoom_minus.clicked.connect(self._zoom_out)
        top_layout.addWidget(zoom_minus)

        self._zoom_label = QLabel("100%")
        self._zoom_label.setStyleSheet(
            f"font-family: 'Geist Mono', monospace; font-size: 10pt;"
            f"color: {T.tokens()['text.t_3']}; padding: 0 8px;"
        )
        top_layout.addWidget(self._zoom_label)

        zoom_plus = QPushButton("+")
        zoom_plus.setToolTip("Zoom in")
        zoom_plus.setAccessibleName("Zoom in")
        zoom_plus.setFixedSize(28, 28)
        zoom_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        zoom_plus.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        zoom_plus.clicked.connect(self._zoom_in)
        top_layout.addWidget(zoom_plus)

        # Page count indicator: '{cur} / {total}' (mono t_3)
        self._page_indicator = QLabel("— / —")
        self._page_indicator.setStyleSheet(
            f"font-family: 'Geist Mono', monospace; font-size: 11pt;"
            f"color: {T.tokens()['text.t_3']}; padding-left: 12px;"
        )
        top_layout.addWidget(self._page_indicator)

        content_layout.addWidget(top)

        # MangaDex chapters credit MangaDex and the scanlation group, and a
        # chapter from a group that asked for removal is not shown.
        from ...downloader import _get_sources_from_manga
        from ...scrapers.mangadex import removed_group_ids
        # The saved file's own group record wins over the cached list,
        # which a later check may have refilled without that group (#400).
        entry = self.app.app_state.get_chapter_groups(title, self._chapter)
        if not entry:
            available = self.app.app_state.get_available_chapters(title)
            entry = next((c for c in available
                          if str(c.get("number")) == str(self._chapter)), {})
        sources = _get_sources_from_manga(self._manga)
        source = entry.get("source") or (sources[0]["source"] if sources else "")
        is_mangadex = source in ("mangadex.org", "api.mangadex.org")
        unavailable = is_mangadex and bool(
            removed_group_ids(self.app.config) & set(entry.get("group_ids", [])))
        if is_mangadex:
            names = entry.get("group_names", [])
            credit = "MangaDex" + (" · " + ", ".join(names) if names else "")
            credit_label = QLabel(credit)
            credit_label.setTextFormat(Qt.TextFormat.PlainText)
            credit_label.setProperty("role", "hint")
            credit_label.setContentsMargins(24, 6, 24, 6)
            content_layout.addWidget(credit_label)

        # ── Load images ──
        self._images = [] if unavailable else self._find_and_load_chapter()
        self._page_labels.clear()

        if not self._images:
            from ...downloader import _sanitize_filename
            download_dir = self.app.config.download_dir
            # Issue #111: report the sanitized folder — the one the
            # downloader actually writes to — not the raw title.
            manga_dir = Path(download_dir) / _sanitize_filename(
                self._manga.get("title", ""))
            empty = QLabel(
                f"Could not load chapter {self._chapter} images.\n\n"
                f"Looked in: {manga_dir}\n"
                f"The file may not have been downloaded yet."
            )
            empty.setStyleSheet(f"color: {T.FG_MUTED}; font-size: {T.FONT_SIZE_SM}pt;")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if unavailable:
                empty.setText("This chapter is unavailable at the scanlation group's request. Recheck the series for current chapters.")
            empty.setWordWrap(True)
            content_layout.addWidget(empty, 1)
            return

        # The layout model's view of the chapter: each page's usable
        # natural size and, for two-up, the spreads built from them.
        self._page_sizes = self._page_shape_sizes()
        self._views = self._build_views()
        # A page whose header declares more than the pixel limit is never
        # decoded: it shows its message from the start, with no Retry.
        self._too_large_pages = {
            i for i, ref in enumerate(self._images)
            if exceeds_pixel_limit(ref.width, ref.height)}
        self._failed_pages |= self._too_large_pages

        # Issue #106: land back where the user left this chapter. Sits
        # after the empty-images bail-out above, so a chapter whose file
        # was cleaned up never touches (or trips over) its stale position.
        self._restore_reader_position()

        self._page_indicator.setText(
            f"{int(self._zoom_level * 100)}%  |  {len(self._images)} pages"
        )

        # ── Scrollable image area (reader_body) ──
        scroll = QScrollArea()
        self._scroll = scroll
        scroll.setWidgetResizable(True)
        # Issue #396: the page keeps keyboard focus and does all the
        # scrolling and page turning itself. A focused scroll area
        # (after a click on the page) would take the arrow keys and
        # scroll instead of turning pages.
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Issue #21: allow horizontal scrollbar when zoomed images
        # overflow the viewport. AsNeeded keeps it hidden at fit-width.
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # Issue #49: no setStyleSheet here. A selector-less widget
        # stylesheet cascades into every descendant and overrode the
        # accent background of the "Next chapter" button, leaving its
        # dark on_primary label invisible on bg_0. The app QSS already
        # paints ReaderPage bg_0 and keeps scroll areas transparent.
        # Issue #16 + #21: intercept Ctrl/Cmd+wheel for zoom AND track
        # mouse press/move for click-and-drag pan. Plain wheel events
        # fall through to default scrolling.
        scroll.viewport().installEventFilter(self)
        # The scroll area's own resize events re-fit the pages.
        scroll.installEventFilter(self)
        # Track movement even when no button is held — needed for the
        # OpenHand-on-hover affordance to update as content overflows.
        scroll.viewport().setMouseTracking(True)
        scroll.viewport().setCursor(self._idle_cursor())
        # Refresh cursor whenever the scrollable area changes size
        # (e.g. after zoom rebuilds the images). Bound to this scroll
        # area, which can still emit while the next chapter replaces it.
        def refresh_cursor(*_args):
            if scroll is self._scroll:
                scroll.viewport().setCursor(self._idle_cursor())
        # First of the range handlers: it must see the value before any
        # of them, or Qt's re-bounding, moves it.
        scroll.verticalScrollBar().rangeChanged.connect(
            lambda low, high: (scroll is self._scroll
                               and self._on_vertical_range(low, high)))
        scroll.horizontalScrollBar().rangeChanged.connect(refresh_cursor)
        scroll.verticalScrollBar().rangeChanged.connect(refresh_cursor)
        # A held reading position is applied as soon as the range can
        # hold it.
        scroll.verticalScrollBar().rangeChanged.connect(
            lambda *_: (scroll is self._scroll
                        and self._apply_pending_anchor()))
        # Issue #389: the layout settling or the window resizing changes
        # which pages are on screen.
        scroll.verticalScrollBar().rangeChanged.connect(
            lambda *_: (scroll is self._scroll
                        and self._update_page_window()))

        scroll_content = QWidget()
        self._image_layout = QVBoxLayout(scroll_content)
        self._image_layout.setSpacing(1)
        self._image_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        # The style's margins frame the continuous strip; the paged
        # layouts use their own padding (reader_layout.PAGED_PADDING).
        self._strip_margins = self._image_layout.contentsMargins()
        scroll.setWidget(scroll_content)
        content_layout.addWidget(scroll, 1)

        # ── Sticky bottom progress (reader_progress) ──
        # Tracks scroll position vs. document height.
        progress_bar = QFrame()
        progress_bar.setStyleSheet(
            f"background-color: {T.tokens()['surfaces.bg_1']};"
            f"border-top: 1px solid {T.tokens()['surfaces.border']};"
        )
        pb_l = QHBoxLayout(progress_bar)
        pb_l.setContentsMargins(24, 10, 24, 10)
        pb_l.setSpacing(12)

        self._progress_left = QLabel(f"Page 1 of {len(self._images)}")
        self._progress_left.setStyleSheet(f"color: {T.tokens()['text.t_2']}; font-size: 11pt;")
        pb_l.addWidget(self._progress_left)

        from PySide6.QtWidgets import QProgressBar
        self._progress_track = QProgressBar()
        self._progress_track.setRange(0, 1000)  # finer granularity for scroll
        self._progress_track.setValue(0)
        self._progress_track.setTextVisible(False)
        self._progress_track.setFixedHeight(4)
        self._progress_track.setAccessibleName("Reading progress")
        pb_l.addWidget(self._progress_track, 1)

        self._progress_pct = QLabel("0%")
        self._progress_pct.setStyleSheet(
            f"font-family: 'Geist Mono', monospace; font-size: 10pt;"
            f"color: {T.tokens()['text.t_3']};"
        )
        pb_l.addWidget(self._progress_pct)

        content_layout.addWidget(progress_bar)

        # Lay the reader out now, so the first page layout is computed
        # for the real viewport rather than a new widget's default size;
        # a later size change re-fits through the resize debounce.
        self._activate_layouts()
        self._render_images()

        # "Next Chapter" button at bottom — continuous mode only: the
        # paged layouts re-render per page, so an in-flow footer would
        # show under every single page rather than after the last one.
        # Issue #107: built even without a successor (hidden) so a
        # prefetch completion can flip it visible without a reload.
        if self._view_mode == "continuous":
            next_frame = QWidget()
            next_frame_layout = QHBoxLayout(next_frame)
            next_frame_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

            next_chapter_btn = QPushButton(
                self._next_footer_label(next_ch))
            next_chapter_btn.setProperty("class", "accent")
            next_chapter_btn.setFixedHeight(40)
            next_chapter_btn.setFixedWidth(250)
            next_chapter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            next_chapter_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            next_chapter_btn.clicked.connect(
                lambda checked=False: self._go_next_chapter()
            )
            next_frame_layout.addWidget(next_chapter_btn)
            self._image_layout.addSpacing(T.PAD_XL)
            self._image_layout.addWidget(next_frame)
            next_frame.setVisible(next_ch is not None)
            self._next_footer = next_frame
            self._next_footer_btn = next_chapter_btn

        # Wire scroll to the progress bar so it updates as the user scrolls.
        sb = scroll.verticalScrollBar()
        sb.valueChanged.connect(self._on_scroll)
        self._settle_scroll()
        self._begin_restore()
        # Initial paint. Opening marks a paged chapter read only when it
        # has a single view (it is all on screen); a restored last view of
        # a longer chapter is not read by being opened. Continuous marks
        # at open only through _mark_read_if_unscrollable.
        self._update_progress_display(
            mark=(self._view_mode in self.PAGED_MODES
                  and len(self._views) == 1))
        # Issue #45: after the layout settles, a chapter short enough to
        # fit the viewport whole is immediately fully visible — the
        # scroll threshold can never fire for it.
        QTimer.singleShot(0, self._mark_read_if_unscrollable)
        # Issue #107: with the chapter on screen, quietly prepare the
        # next one for manual-mode manga (setting-gated, cache-first).
        self._maybe_prefetch_next()

    def _activate_layouts(self):
        """Apply the pending layouts of the page stack, the reader page
        and its content now (Qt otherwise does it from a posted event),
        so the reader has its real size before it is first laid out.

        Only while the reader is on screen: a reader that was never shown
        has no real size yet, and laying it out would give the scroll
        area a provisional one that its viewport and its scroll range
        then pick up at different times."""
        if not self.isVisible():
            return
        self._show_new_content()
        for widget in (self.parentWidget(), self, self._content):
            layout = widget.layout() if widget is not None else None
            if layout is None:
                continue
            try:
                layout.activate()
            except RuntimeError:
                pass

    def _show_new_content(self):
        """Show the reader's freshly built content now, as Qt would one
        event-loop turn later: until then the layouts count it as empty
        and the first page layout would use a provisional size, then jump.
        Widgets hidden on purpose (Next without a successor) stay hidden."""
        content = self._content
        if content is None:
            return
        layout = content.layout()
        widgets = [content] + [
            layout.itemAt(i).widget() for i in range(layout.count())
            if layout.itemAt(i) is not None
            and layout.itemAt(i).widget() is not None]
        for widget in widgets:
            try:
                if (widget.isHidden() and not widget.testAttribute(
                        Qt.WidgetAttribute.WA_WState_ExplicitShowHide)):
                    widget.show()
            except RuntimeError:
                pass

    def _find_and_load_chapter(self) -> List[PageRef]:
        # Issue #111: the downloader saves under the *sanitized* title
        # folder and formats chapter labels for sorting ("2" -> "0002.000",
        # "2 Part 1" -> "0002_Part 01"), so the lookup must mirror those
        # exact conventions. Raw title locations and older label forms
        # ("2", "2.01") are kept as fallbacks for earlier downloads.
        from ...downloader import _sanitize_filename
        from ...downloader.naming import (DEFAULT_NAMING_TEMPLATE,
                                          _chapter_base_name,
                                          _chapter_filename_labels)

        # Reset before resolving so a failed load can't leave a stale path
        # pointing at the previous chapter (issue #104).
        self._artifact_path = None
        title = self._manga.get("title", "")
        ch = str(self._chapter)
        download_dir = Path(self.app.config.download_dir)

        labels = _chapter_filename_labels(ch)

        manga_dirs = []
        for d in (download_dir / _sanitize_filename(title), download_dir / title):
            if (
                d.is_dir()
                and d not in manga_dirs
                and _is_inside_download_dir(d, download_dir)
            ):
                manga_dirs.append(d)

        for manga_dir in manga_dirs:
            for label in labels:
                # Current downloads shorten a long title so the chapter
                # text stays whole (labels[0] is the current form). Older
                # versions sanitized the full "{title} - Chapter {label}"
                # and cut its end at the length cap; keep that for the
                # older label forms (and the raw label it shares).
                bases = []
                if label == labels[0]:
                    bases.append(_chapter_base_name(
                        DEFAULT_NAMING_TEMPLATE, title, label))
                if label != labels[0] or label == ch:
                    bases.append(
                        _sanitize_filename(f"{title} - Chapter {label}"))
                for base in dict.fromkeys(bases):
                    for ext in [".pdf", ".epub", ".cbz", ".zip"]:
                        filepath = manga_dir / f"{base}{ext}"
                        if filepath.exists():
                            self._artifact_path = filepath
                            return index_chapter_file(filepath)

                # The downloader only writes a single-component
                # "Chapter <label>" folder, so require that exact shape
                # before loading legacy image folders.
                folder = manga_dir / f"Chapter {label}"
                if (
                    folder.parent == manga_dir
                    and _is_inside_download_dir(folder, download_dir)
                    and folder.is_dir()
                ):
                    self._artifact_path = folder
                    return index_chapter_folder(folder)

        # Fallback: scan directories for anything chapter-shaped
        for manga_dir in manga_dirs:
            for f in manga_dir.iterdir():
                if f.is_file() and any(
                    f"chapter {label.lower()}" in f.stem.lower() for label in labels
                ):
                    self._artifact_path = f
                    return index_chapter_file(f)
                if f.is_dir() and any(label in f.name for label in labels):
                    self._artifact_path = f
                    return index_chapter_folder(f)

        return []
