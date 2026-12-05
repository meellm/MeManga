"""
Reader page - Built-in manga reader with keyboard shortcuts and zoom.
Three layouts: continuous vertical scroll, single page, two-up spreads.
"""

import bisect
import logging
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from PySide6.QtWidgets import (
    QVBoxLayout, QLabel,
    QScrollArea, QSizePolicy, QSpacerItem, QWidget,
)
from PySide6.QtGui import QCursor, QPixmap, QShortcut
from PySide6.QtCore import (Qt, QByteArray, QBuffer, QObject, QPoint, QRect,
                            QTimer)

from ...image_limits import exceeds_pixel_limit
from .base import BasePage
from .reader_boundary import ReaderBoundaryMixin, _StripFocusReveal
from .reader_chrome import DIRECTION_NAMES, ReaderChromeMixin
from .reader_fullscreen import ReaderFullscreenMixin, _BarPlacer
from .reader_input import ReaderInputMixin
from .reader_navigation import ReaderNavigationMixin
from .reader_seek import ReaderSeekMixin
from .reader_view_modes import ReaderViewModeMixin
from .reader_pages import (DECODE_TOO_LARGE, ChapterIndexer, FilesInUse,
                           PageLoader, PageRef, PixmapCache, index_chapter)
from .reader_page_widget import PageWidget
from . import reader_layout as rl
from .. import theme as T
from .. import trash

logger = logging.getLogger(__name__)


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


class _PageArea(QScrollArea):
    """The reader's page area. Moving keyboard focus to a control inside
    it (Tab, Shift+Tab, or an arrow key a button turns into a focus move)
    makes Qt scroll the area to show that control. That scroll is the
    reader's own movement, like a relayout: it runs inside the reader's
    "ours" guard, so it never marks the chapter read."""

    def __init__(self, reader):
        super().__init__()
        self._reader = reader

    def focusNextPrevChild(self, next):
        with self._reader._own_scroll():
            return super().focusNextPrevChild(next)


class _BodyDisposer(QObject):
    """Deletes the bodies of chapters the reader has moved on from, a few
    page widgets per event-loop turn, so a long chapter's teardown never
    blocks the window in one piece (the next chapter is opening then).

    A body is handed over detached from the body slot, hidden, its page
    area's scroll bars silenced and its pages emptied. Bodies go in the
    order they were handed over; each turn deletes up to one batch of
    page widgets of the first one (deleteLater, as before), then the body
    itself in a turn of its own. A body with no more page widgets than
    one batch is deleted at once, as before. The batch is
    ReaderPage.TEARDOWN_BATCH.

    A relayout of a long strip hands over its old page widgets the same
    way, without a body (take_widgets): taken out of the layout, hidden
    and emptied, they wait their turn in the same queue."""

    def __init__(self, reader):
        super().__init__(reader)
        self._reader = reader
        self._jobs = deque()  # [body, page widgets still to delete]
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._tick)

    def take(self, body: QWidget):
        try:
            pages = body.findChildren(PageWidget)
        except RuntimeError:
            return  # already gone
        if len(pages) <= self._reader.TEARDOWN_BATCH:
            try:
                body.deleteLater()
            except RuntimeError:
                pass
            return
        self._jobs.append((body, list(pages)))
        if not self._timer.isActive():
            self._timer.start()

    def take_widgets(self, widgets):
        """Page widgets of a relayout (no body): deleted a batch per
        turn, first in, first out with the bodies."""
        widgets = list(widgets)
        if not widgets:
            return
        self._jobs.append((None, widgets))
        if not self._timer.isActive():
            self._timer.start()

    def busy(self) -> bool:
        """Anything still queued (a body's own last turn included)."""
        return bool(self._jobs)

    def pending(self) -> int:
        """Page widgets still waiting, over every queued job."""
        return sum(len(pages) for _body, pages in self._jobs)

    def bodies(self) -> List[QWidget]:
        return [body for body, _pages in self._jobs if body is not None]

    def stop(self):
        """App close: no further turn; what is queued dies with the
        window (the bodies are still children of the body slot)."""
        self._timer.stop()
        self._jobs.clear()

    def _tick(self):
        if self._jobs:
            body, pages = self._jobs[0]
            if pages:
                batch = max(1, self._reader.TEARDOWN_BATCH)
                for _ in range(min(batch, len(pages))):
                    widget = pages.pop()
                    try:
                        widget.deleteLater()
                    except RuntimeError:
                        pass  # already gone
                if body is None and not pages:
                    self._jobs.popleft()  # a relayout's widgets: done
            else:
                # The rest of the body (page area, panels, layouts): the
                # last small slice.
                self._jobs.popleft()
                if body is not None:
                    try:
                        body.deleteLater()
                    except RuntimeError:
                        pass
        if not self._jobs:
            self._timer.stop()


class ReaderPage(ReaderInputMixin, ReaderNavigationMixin,
                 ReaderViewModeMixin, ReaderBoundaryMixin, ReaderSeekMixin,
                 ReaderChromeMixin, ReaderFullscreenMixin, BasePage):
    """Manga reader with continuous / single-page / two-up layouts,
    keyboard shortcuts and zoom. Input handling lives in reader_input,
    chapter Prev/Next and prefetch in reader_navigation, the layouts and
    reading options in reader_view_modes, page turning and the chapter
    panels in reader_boundary, the seek slider, go to page and autosave
    in reader_seek, the toolbar, View options menu and HUD in
    reader_chrome, fullscreen in reader_fullscreen, page indexing and
    decoding in reader_pages."""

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
    # Opening a chapter: its pages are indexed on a worker. One that is
    # done within OPEN_GRACE_MS opens in the same call, as if indexed in
    # place; a slower one opens when the worker reports back, and says
    # "Opening chapter…" once OPENING_NOTICE_MS have passed.
    OPEN_GRACE_MS = 50
    OPENING_NOTICE_MS = 150
    # A chapter entered from another page does not wait at all: the page
    # switch already fills that event-loop turn, and the pages follow as
    # soon as the index reports.
    ENTER_GRACE_MS = 0
    # Page widgets of a left chapter's body deleted per event-loop turn
    # (_BodyDisposer).
    TEARDOWN_BATCH = 8
    # The continuous strip: pages each side of those on screen that get
    # their widget when the strip is laid out or the view moves (the rest
    # are stand-ins of their size); the fill then makes FILL_BATCH more
    # per tick, every FILL_INTERVAL_MS, nearest first, and asks for the
    # decodes of those in the decode window. It waits up to
    # FILL_FIRST_WAIT_MS for the first page to be shown before it starts.
    # Each page widget costs GUI time in the turn that makes it, so the
    # turn makes only what its paint can show.
    STRIP_BUILD_REACH = 1
    FILL_BATCH = 4
    FILL_INTERVAL_MS = 10
    FILL_FIRST_WAIT_MS = 250
    # The toolbar and bars are built once, in an idle turn this long
    # after the reader is made and the window is on screen, so the first
    # chapter opens without building them. Clear of the start-up timers
    # (update check 3 s, cover backfill 5 s, trackers 10 s). None: built
    # by the first chapter open only.
    CHROME_PREBUILD_MS: Optional[int] = 1500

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
        # Chapter files in use by a decode or an index job: one registry,
        # so remove-after-read waits for both.
        self._files_in_use = FilesInUse()
        self._page_loader = PageLoader(self, files=self._files_in_use)
        self._page_loader.page_ready.connect(
            self._on_page_ready, Qt.ConnectionType.QueuedConnection)
        # The chapter being opened is indexed on its own workers; the
        # result comes back through a queued connection too. Open state:
        # None, "opening", "open" or "failed" (memory only).
        self._indexer = ChapterIndexer(self._files_in_use, self)
        self._indexer.indexed.connect(
            self._on_chapter_indexed, Qt.ConnectionType.QueuedConnection)
        self._open_state: Optional[str] = None
        self._open_job = None
        self._open_unavailable = False
        self._opening_label: Optional[QLabel] = None
        self._opening_timer = QTimer(self)
        self._opening_timer.setSingleShot(True)
        self._opening_timer.timeout.connect(self._show_opening_notice)
        # Bodies of chapters left behind, deleted a few pages per turn.
        self._body_disposer = _BodyDisposer(self)
        # Set while on_show opens a chapter (it waits ENTER_GRACE_MS).
        self._entering = False
        # The continuous strip's pages still held by a stand-in, the fill
        # that gives them their widgets, a re-entry guard for building and
        # a one-shot hint of where the next strip layout should start.
        self._strip_unbuilt: Set[int] = set()
        self._fill_timer = QTimer(self)
        self._fill_timer.timeout.connect(self._fill_tick)
        self._fill_started = 0.0
        self._building = False
        self._build_hint: Optional[rl.Anchor] = None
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
        # Seeking (reader_seek): the loader token at a slider press, the
        # go-to-page field, the 2 s position autosave (a throttle) and
        # the direction of travel the page prefetch follows.
        self._seek_token = None
        self._page_entry_open = False
        self._entry_return_focus = None
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(self.AUTOSAVE_MS)
        self._autosave_timer.timeout.connect(self._autosave)
        self._autosave_closed = False
        self._autosave_base = None
        self._travel = 1
        self._travel_page = 0
        self._zoom_level = 1.0
        # Reading options, resolved per chapter in _load_chapter (series
        # value, else global key, else built-in): paged direction, fit,
        # first page alone in spreads, continuous strip width and gap.
        # These are the cold defaults.
        self._direction = "rtl"
        self._fit = rl.DEFAULT_FIT
        self._cover_alone = True
        self._strip_width = "medium"
        self._page_gap = "none"
        # Choices for a series not in the library: kept while the reader
        # stays on that title (_session_title), dropped for another.
        self._session_options = {}
        self._session_title = None
        # The toolbar, credit line, body slot and bottom bar
        # (reader_chrome), built ahead by _prebuild_chrome or else when
        # the first chapter opens.
        self._chrome = None
        self._chrome_prebuild_timer = QTimer(self)
        self._chrome_prebuild_timer.setSingleShot(True)
        self._chrome_prebuild_timer.timeout.connect(self._prebuild_chrome)
        self._arm_chrome_prebuild()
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
        # The chapter panels of the open body (reader_boundary): the end
        # panel holds the Next row above and "Back to series"; the start
        # panel the Previous button.
        self._end_panel = None
        self._start_panel = None
        self._no_next_label = None
        self._back_panel_btn = None
        self._prev_panel_btn = None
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
        # Chapter boundary, arming, wheel gesture and press state
        # (reader_boundary); memory only, reset per chapter.
        self._reset_turn_state()
        # Brings a page-area control (panel or Retry button) into view
        # when Tab or Shift+Tab gives it focus, as our own movement.
        self._focus_reveal = _StripFocusReveal(self)
        # The on-screen notice is the continuous "press again" arming's
        # own, so dropping the arming removes it (and no other notice).
        self._hud_arming = False
        # Fullscreen (reader_fullscreen), memory only: the state, the
        # floating bars, the pointer (read through _pointer_pos), the
        # cursor and the poll, which runs only while it is on.
        self._fullscreen = False
        # The notice on screen is fullscreen's entry notice: leaving
        # fullscreen removes it (and no other notice).
        self._hud_fullscreen = False
        self._fs_bars_shown = False
        self._fs_wanted_at = 0.0
        self._fs_pointer_at = 0.0
        self._fs_last_pos = None
        self._fs_cursor_hidden = False
        self._fs_cursor_on = None
        self._pointer_pos = QCursor.pos
        self._fs_timer = QTimer(self)
        self._fs_timer.setInterval(self.FS_POLL_MS)
        self._fs_timer.timeout.connect(self._fs_tick)
        self._fs_placer = _BarPlacer(self)

    def on_show(self, **kwargs):
        manga = kwargs.get("manga")
        chapter = kwargs.get("chapter")
        if manga:
            self._manga = manga
        if chapter:
            self._chapter = chapter
        self._zoom_level = 1.0
        if self._manga and self._chapter:
            # Entered from another page: no grace wait (ENTER_GRACE_MS).
            self._entering = True
            try:
                self._load_chapter()
            finally:
                self._entering = False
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
        self._close_page_entry(commit=False, restore_focus=False)
        self.save_reading_position()
        self._reset_page_loading()
        self._finish_pending_removal()
        self._images.clear()
        self._page_labels.clear()
        # Last: no chapter state is left when the window changes size.
        self._leave_fullscreen()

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
                self._build_hint = anchor
                self._rebuild_page_widgets()
            self._hold_anchor(anchor, restore=restore)
            # Request pages for where the position now is.
            self._update_page_window()
        else:
            centre = (None, None) if to_page_start else self._capture_centre()
            self._rebuild_page_widgets()
            self._settle_scroll()
            if to_page_start:
                self._place_reading_corner()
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
        self._refresh_zoom_buttons()

    # ── Zoom (ladder, settle, pins) ───────────────────────────────────

    def _zoom_top(self) -> float:
        """Highest zoom allowed now: the top rung, or lower in continuous
        when a long strip would exceed Qt's widget size limit."""
        if self._view_mode == "continuous" and self._page_sizes:
            return rl.max_strip_zoom(self._page_sizes, self._strip_column(),
                                     self._strip_gap())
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
            # No pages yet (a chapter still opening) or none at all: the
            # level waits for the pages, and the label says so already.
            self._zoom_level = level
            self._show_zoom_label()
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
                self._build_hint = point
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
            # Emptying hides its Retry. With focus on it, Qt would move
            # focus as if by Tab and reveal where it lands (another page
            # or the end panel): focus goes to the page instead. Focus
            # anywhere else stays where it is; a Retry that fails again
            # is shown without focus.
            self._park_focus_from_page_area(within=widget)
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
        """R: retry every failed page that is on screen (none while a
        chapter panel is shown)."""
        if self._boundary is not None:
            return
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
                              cover_alone=bool(self._cover_alone),
                              keep_start=keep_start)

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
        """Continuous column: the viewport less the margin, capped by the
        strip width preset (Window: no cap)."""
        return rl.strip_column_width(
            self._layout_viewport[0],
            rl.STRIP_WIDTHS.get(self._strip_width,
                                rl.STRIP_WIDTHS["medium"]))

    def _strip_gap(self) -> int:
        """Pixels between continuous pages for the page gap option."""
        return rl.STRIP_GAPS.get(self._page_gap, 0)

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
        # The reader moved the view itself (a relayout, a held or resume
        # position): a continuous "press again" arming is dropped too.
        self._disarm()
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
        with self._own_scroll():
            try:
                bar.setValue(min(y, maximum))
            except RuntimeError:
                pass
        self._clear_pending_anchor()
        self._reset_furthest()

    @contextmanager
    def _own_scroll(self):
        """The reader's "ours" guard (_applying_anchor) around a scroll
        the reader or its page area makes itself: _on_scroll then treats
        it as our movement (never reading). The guard is restored to its
        previous value, so nested uses keep it set."""
        previous = self._applying_anchor
        self._applying_anchor = True
        try:
            yield
        finally:
            self._applying_anchor = previous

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

    def _capture_centre(self) -> Tuple[object, Optional[float]]:
        """Point at the viewport centre, as fractions of the content, per
        axis. An axis at its start (value 0: the top or left edge) is
        None and stays at the start after the relayout, so a page that
        was read from its top is not moved off it. The horizontal axis
        at its end (the right edge, where a right-to-left page starts) is
        ``"end"`` and stays at the end."""
        def fraction(bar, end_stays=False):
            if bar.value() <= 0:
                return None
            if end_stays and bar.value() >= bar.maximum():
                return "end"
            span = bar.maximum() + bar.pageStep()
            if span <= 0:
                return None
            return (bar.value() + bar.pageStep() / 2) / span
        try:
            return (fraction(self._scroll.horizontalScrollBar(),
                             end_stays=True),
                    fraction(self._scroll.verticalScrollBar()))
        except (AttributeError, RuntimeError):
            return (None, None)

    def _restore_centre(self, centre):
        def place(bar, frac):
            if frac is None:
                bar.setValue(0)
                return
            if frac == "end":
                bar.setValue(bar.maximum())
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
        # A page control with keyboard focus that is on screen now is
        # shown again after the new layout (its held position applied
        # first); any other reading position is held exactly as before.
        seen = self._focused_control_on_screen()
        self._rebuild_images()
        self._keep_on_screen(seen)

    def _focused_control_on_screen(self) -> Optional[QWidget]:
        """Before the pages are laid out for a new page-area size: the
        page-area control with keyboard focus, when it is wholly on
        screen top to bottom in the layout as it still is. The taller of
        the laid-out viewport and the present one counts, so a page area
        that grew is not held against it. None otherwise, while the
        reader is hidden and after the app closed."""
        scroll = self._scroll
        if scroll is None or self._autosave_closed or not self.isVisible():
            return None
        try:
            focus = self.window().focusWidget()
            content = scroll.widget()
            if (focus is None or content is None
                    or not content.isAncestorOf(focus)
                    or not focus.isVisible()):
                return None
            viewport = scroll.viewport()
            top = focus.mapTo(viewport, QPoint(0, 0)).y()
            height = max(self._layout_viewport[1], viewport.height())
            bottom = top + focus.height()
        except RuntimeError:
            return None
        if top >= 0 and bottom <= height:
            return focus
        return None

    def _keep_on_screen(self, widget):
        """After that layout, its held position applied: show *widget*
        again if it still has keyboard focus. Qt's own reveal, as for Tab
        (_reveal_focused): our movement, never reading; it does nothing
        when the control is in view. A resume position still waiting
        wins."""
        if widget is None or self._pending_anchor is not None:
            return
        try:
            if (self.window().focusWidget() is not widget
                    or not widget.isVisible()):
                return
        except RuntimeError:
            return
        self._reveal_focused(widget)

    def _rebuild_page_widgets(self, measure: bool = True):
        # Page widgets are hidden or deleted and panels hidden below.
        # Hiding a focused control would make Qt move focus as if by Tab
        # (and reveal what it lands on), deleting one would leave no
        # focus at all: focus goes to the page first when it is in the
        # page area, and back to a chapter panel button shown again.
        parked = self._park_focus_from_page_area()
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
        if len(self._page_labels) > self.TEARDOWN_BATCH:
            # A long strip: its page widgets leave the layout, hidden and
            # without pixels (any carried above), and are deleted a batch
            # per event-loop turn, so the switch is not one long block.
            leaving = []
            for lbl in self._page_labels:
                try:
                    if self._image_layout is not None:
                        self._image_layout.removeWidget(lbl)
                    lbl.hide()
                    lbl.set_empty()
                except RuntimeError:
                    continue  # already gone
                leaving.append(lbl)
            self._body_disposer.take_widgets(leaving)
        else:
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
                if w and self._is_chapter_panel(w):
                    # The chapter panels outlive every relayout and
                    # layout switch: taken out, not deleted.
                    self._image_layout.removeWidget(w)
                    w.hide()
                elif w:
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
        # New page widgets (Retry buttons) and panel buttons come before
        # the seek slider in the Tab order.
        self._order_bottom_tab()
        self._restore_parked_focus(parked)

    def _park_focus_from_page_area(self, within=None) -> Optional[QWidget]:
        """Give focus to the reader page when it is on a control in the
        page area (or in *within*: one page widget), before that control
        is hidden or deleted. Returns the control it was on, else None.
        Not by Tab, so nothing is revealed or scrolled. The window's own
        focus widget is used: the application has none while the window
        is inactive, but Qt still moves the window's when it is hidden."""
        area = within if within is not None else self._scroll
        if area is None:
            return None
        try:
            focus = self.window().focusWidget()
            if focus is None or not area.isAncestorOf(focus):
                return None
            self.setFocus(Qt.FocusReason.OtherFocusReason)
            return focus
        except RuntimeError:
            return None

    def _restore_parked_focus(self, widget):
        """Give focus back to a chapter panel button parked by a relayout
        when it is shown again in the page area. Only the panel buttons
        outlive a relayout: a page's Retry may still be visible here and
        deleted later, so it never gets focus back. Not by Tab, so
        nothing is revealed or scrolled."""
        if widget is None:
            return
        panels = (self._next_footer_btn, self._back_panel_btn,
                  self._prev_panel_btn)
        if not any(widget is button for button in panels):
            return
        try:
            area = self._scroll
            if (area is not None and widget.isVisible()
                    and area.isAncestorOf(widget)):
                widget.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:
            pass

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
        # Any change of the scroll value drops a continuous "press again"
        # arming: only a press at the same bottom crosses.
        self._disarm()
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
        # inputs mark through _forward_at_end. Progress is counted up to
        # the end of the last page only: scrolling the end panel below it
        # into view shows no more of the chapter. The furthest mark itself
        # stays in raw scroll pixels.
        page_end = rl.page_end(self._page_offsets, self._page_heights,
                               self._viewport_height())
        advanced = by_user and (min(_value, page_end)
                                > min(self._furthest, page_end))
        if not by_user:
            self._view_moves += 1
        if not by_user or advanced:
            self._furthest = _value
        # The prefetch follows the direction the view moves, and a move
        # of the user's starts the position autosave.
        self._note_strip_travel()
        self._note_strip_move(_value, by_user)
        self._update_progress_display(
            mark=advanced and self._pending_anchor is None)

    def _on_vertical_range(self, _minimum: int, maximum: int):
        """Before Qt re-bounds the scroll value to a new range: note
        whether that will clamp it, so _on_scroll can tell the clamp
        from a scroll the user made."""
        self._range_clamped = self._last_scroll_value > maximum

    def _on_horizontal_range(self, scroll, previous: int, maximum: int):
        """Paged, right to left: a view at the right edge of a range that
        grows (a new page area shows its vertical scroll bar after the
        reading corner was placed, so its viewport narrows) is kept at
        the right edge. A view anywhere else, a range that had no room
        before, left to right and continuous are left alone; an explicit
        placement after the ranges settle still decides."""
        if (scroll is not self._scroll
                or self._view_mode not in self.PAGED_MODES
                or self._direction != "rtl"):
            return
        try:
            bar = scroll.horizontalScrollBar()
            if 0 < previous < maximum and bar.value() == previous:
                bar.setValue(maximum)
        except RuntimeError:
            pass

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
            # A chapter panel shows the adjacent view's values.
            self._show_progress(f"{pages} / {total}", label,
                                (last + 1) * 100 // total, len(self._views),
                                rl.view_index(self._views, first))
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
        # The read rule holding puts the slider at its end and 100 %; the
        # page field keeps the dominant page.
        percent = 100 if read else (dominant + 1) * 100 // total
        self._show_progress(f"{dominant + 1} / {total}",
                            f"Page {dominant + 1} of {total}", percent,
                            total, total - 1 if read else dominant)
        if mark and read:
            self._mark_current_read()

    def _show_progress(self, indicator: str, description: str,
                       percent: int, units: int = 0, unit: int = 0,
                       enabled: bool = True):
        """The bottom bar for the reading position: the page field's text
        (with the long form as its description), the slider (range and
        value per unit: view or page) and the percentage. While the user
        holds the slider, its value and the page field's text are left
        alone (the field shows the target). The reader page's own name
        says the chapter and the position."""
        if description:
            name = (f"Chapter {self._chapter}, "
                    f"{description[0].lower()}{description[1:]}")
            if self._boundary == "end":
                name += ", end of chapter"
            elif self._boundary == "start":
                name += ", start of chapter"
            self._set_page_name(name)
        try:
            held = self._progress_track.isSliderDown()
        except (AttributeError, RuntimeError):
            return
        try:
            if not held:
                self._page_indicator.setText(indicator)
            self._page_indicator.setAccessibleDescription(description)
            self._progress_pct.setText(f"{max(0, min(100, percent))}%")
        except (AttributeError, RuntimeError):
            pass
        self._sync_seek(units, unit, enabled)

    def _show_progress_empty(self):
        """No pages (a chapter opening, or one that cannot be opened)."""
        self._show_progress("— / —", "", 0, 0, 0, enabled=False)

    def _set_page_name(self, text: str):
        """The reader page's accessible name, set only when it changes
        (progress updates come with every scroll step)."""
        if text != self.accessibleName():
            self.setAccessibleName(text)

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
        # A pending position autosave must not bring back the record
        # cleared below.
        self._stop_autosave()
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
        # Its Retry button is made on the page's first failure
        # (_show_page_failed).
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
        rebuilds it. A page still held by a stand-in gets its new size
        on the stand-in (its widget is made at that size later)."""
        if (not self._page_offsets or len(self._page_slots)
                + len(self._strip_unbuilt) != len(self._images)):
            return False
        self._layout_viewport = self._layout_viewport_size()
        self._layout_ratio = self._device_ratio()
        sizes = self._strip_page_sizes()
        self._page_target_w = int(self._strip_column() * self._zoom_level)
        # A page gap change takes effect with the new offsets (and is
        # part of every stand-in's height).
        self._image_layout.setSpacing(self._strip_gap())
        spacing = max(0, self._image_layout.spacing())
        stand_ins = False
        try:
            for index in range(len(self._images)):
                size = sizes[index]
                raster = self._raster_for(index, size)
                widget = self._page_slots.get(index)
                if widget is None:
                    item = self._image_layout.itemAt(index)
                    spacer = item.spacerItem() if item is not None else None
                    if spacer is None:
                        return False  # out of step: rebuild instead
                    self._page_targets[index] = size
                    self._page_rasters[index] = raster
                    self._resize_stand_in(spacer, size, spacing)
                    stand_ins = True
                    continue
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
        if stand_ins:
            # Qt: a spacer item's new size needs the layout invalidated.
            self._image_layout.invalidate()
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
        # The window leans the way the reader last moved (_travel):
        # PAGE_PREFETCH_AHEAD units that way, PAGE_PREFETCH_BEHIND the
        # other.
        if self._view_mode in self.PAGED_MODES:
            if not self._views:
                return [], (0, -1)
            current = rl.view_index(self._views, self._current_page)
            order, (lo_view, hi_view) = rl.prefetch_window(
                current, current, len(self._views), self.PAGE_PREFETCH_AHEAD,
                self.PAGE_PREFETCH_BEHIND, self._travel)
            plan = []
            for view_at in order:
                plan.extend(self._view_sizes(self._views[view_at]).items())
            return plan, (self._views[lo_view][0], self._views[hi_view][1])
        visible = self._visible_page_range()
        if visible is None:
            return [], (0, -1)
        first, last, _step = visible
        order, keep = rl.prefetch_window(
            first, last, total, self.PAGE_PREFETCH_AHEAD,
            self.PAGE_PREFETCH_BEHIND, self._travel)
        plan = [(i, self._page_targets[i]) for i in order
                if i in self._page_targets]
        return plan, keep

    def _update_page_window(self, build: bool = True):
        """Request the pages around the reading position (visible ones
        first) and release the pixmaps of pages far from it. Pages of
        the strip still held by a stand-in near the position get their
        widget first (unless *build* is off: the strip was just laid out
        around where the view is going), and a stand-in page is never
        asked for: every page asked for has a widget."""
        if not self._images:
            return
        if build and self._strip_unbuilt:
            self._build_near()
        if not self._page_slots:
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
            if index in self._strip_unbuilt:
                continue  # no widget yet: asked for once it is built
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
        """Restack the continuous pages from their widgets' heights; a
        page still held by a stand-in has its layout size's height."""
        if self._view_mode != "continuous" or not self._page_offsets:
            return
        spacing = max(0, self._image_layout.spacing())
        heights = []
        for index in range(len(self._page_offsets)):
            label = self._page_slots.get(index)
            target = self._page_targets.get(index, (0, 0))[1]
            try:
                heights.append(label.height() if label is not None
                               else target)
            except RuntimeError:
                heights.append(target)
        self._page_heights = heights
        self._page_offsets = rl.strip_offsets(heights, spacing,
                                              self._page_offsets[0])

    # ── The continuous strip: stand-ins, building, the fill ───────────

    _WIDGET_SIZE_MAX = 16_777_215  # QWIDGETSIZE_MAX

    def _stand_in(self, size: Tuple[int, int], spacing: int) -> QSpacerItem:
        """The layout item holding a page's place until its widget is
        made: the page's size, plus one page gap below it (a box layout
        adds its spacing only after non-empty items, and a spacer item is
        always empty), so every widget and the strip's height are where
        they would be with every page built."""
        width, height = self._stand_in_size(size, spacing)
        return QSpacerItem(width, height, QSizePolicy.Policy.Fixed,
                           QSizePolicy.Policy.Fixed)

    def _stand_in_size(self, size: Tuple[int, int],
                       spacing: int) -> Tuple[int, int]:
        top = self._WIDGET_SIZE_MAX
        return (max(0, min(top, int(size[0]))),
                max(0, min(top, int(size[1]) + max(0, spacing))))

    def _resize_stand_in(self, spacer: QSpacerItem, size: Tuple[int, int],
                         spacing: int):
        width, height = self._stand_in_size(size, spacing)
        spacer.changeSize(width, height, QSizePolicy.Policy.Fixed,
                          QSizePolicy.Policy.Fixed)

    def _strip_window(self, y: float, viewport_h: int) -> Tuple[int, int]:
        """Pages on screen at scroll value *y*, widened by
        STRIP_BUILD_REACH each side and clamped to the chapter."""
        total = len(self._page_offsets)
        if not total:
            return 0, -1
        found = rl.visible_range(self._page_offsets, self._page_heights,
                                 int(y), viewport_h)
        if found is None:
            return 0, -1
        reach = max(0, int(self.STRIP_BUILD_REACH))
        return (max(0, found[0] - reach),
                min(total - 1, found[1] + reach))

    def _strip_build_window(self, hint: Optional[rl.Anchor]
                            ) -> Tuple[int, int]:
        """The pages a new strip layout makes widgets for: around *hint*
        (where the view will be) or else the scroll bar's value, for the
        recorded layout viewport."""
        if not self._page_offsets:
            return 0, -1
        if hint is not None:
            y = rl.resolve_anchor(self._page_offsets, self._page_heights,
                                  hint)
        else:
            y = 0
            try:
                if self._scroll is not None:
                    y = self._scroll.verticalScrollBar().value()
            except RuntimeError:
                y = 0
            bottom = self._page_offsets[-1] + self._page_heights[-1]
            y = max(0, min(y, bottom))
        return self._strip_window(y, self._layout_viewport[1])

    def _build_near(self) -> int:
        """Make the widgets of the stand-in pages around the reading
        position: the held position when one waits (so a restore or a
        jump builds its destination, not the place it is leaving), else
        the pages on screen."""
        if (not self._strip_unbuilt or self._scroll is None
                or not self._page_offsets):
            return 0
        try:
            viewport_h = self._viewport_height()
            if self._pending_anchor is not None:
                y = rl.resolve_anchor(self._page_offsets, self._page_heights,
                                      self._pending_anchor)
            else:
                y = self._scroll.verticalScrollBar().value()
        except RuntimeError:
            return 0
        first, last = self._strip_window(y, viewport_h)
        return self._build_pages(range(first, last + 1))

    def _build_pages(self, indices) -> int:
        """Replace the stand-ins of *indices* by their page widgets (in
        page order, each at its layout size; cached pixels and failure
        messages as for any new page widget). The strip keeps its
        geometry; a page that came out taller (a failure message) is
        restacked with the reading position held, a waiting resume
        position staying one. Returns how many pages were built."""
        if self._building or self._image_layout is None:
            return 0
        todo = sorted(i for i in set(indices) if i in self._strip_unbuilt)
        if not todo:
            return 0
        anchor = self._capture_anchor()
        restore = (self._pending_is_restore
                   and anchor is self._pending_anchor)
        layout = self._image_layout
        built, grew, retry, broken = 0, False, False, False
        self._building = True
        try:
            for index in todo:
                item = layout.itemAt(index)
                if item is None or item.spacerItem() is None:
                    broken = True
                    break
                widget = self._page_label(index, self._page_targets[index])
                layout.takeAt(index)
                layout.insertWidget(index, widget)
                self._show_now(widget)
                bisect.insort(self._page_labels, widget,
                              key=lambda w: w.index())
                self._strip_unbuilt.discard(index)
                built += 1
                if widget.height() != self._page_heights[index]:
                    grew = True
                if widget.has_retry_button():
                    retry = True
        finally:
            self._building = False
        if built:
            # The new widgets take their place now, before any paint
            # (one layout pass; the strip's size does not change).
            try:
                layout.activate()
            except RuntimeError:
                pass
        if broken:
            # The layout no longer matches the strip: lay it out again
            # through the full path, at the same place.
            logger.warning("Reader page strip out of step; laying it out "
                           "again")
            self._stop_fill()
            self._build_hint = anchor
            self._rebuild_page_widgets()
            self._hold_anchor(anchor, restore=restore)
            return built
        if grew:
            self._recompute_page_offsets()
            self._hold_anchor(anchor, restore=restore)
        if retry:
            self._order_bottom_tab()
        return built

    def _start_fill(self):
        self._fill_started = self._clock()
        self._fill_timer.start(max(0, int(self.FILL_INTERVAL_MS)))

    def _stop_fill(self):
        """No more fill for the current strip: its stand-ins are gone or
        about to be (a new layout, a chapter change, leaving, closing)."""
        self._fill_timer.stop()
        self._strip_unbuilt.clear()

    def _fill_tick(self):
        """Give a few more stand-in pages their widgets: those of the
        decode window first (and ask for their decodes), then failed pages
        (their Retry buttons join the Tab order), then the pages nearest
        the reading position. Waits while zoom or resize steps are still
        coming and (for a while) until the first page is shown. While the
        previous chapter's body is being deleted it builds only stand-in
        pages of the decode window, so decoding ahead does not wait for
        that deletion; the rest waits for it."""
        try:
            if (not self._strip_unbuilt or not self._images
                    or self._open_state != "open"
                    or self._view_mode != "continuous"
                    or self._image_layout is None or self._scroll is None):
                self._stop_fill()
                return
            if (self._zoom_settle_timer.isActive()
                    or self._relayout_timer.isActive()):
                return
            if (not self._shown_pages and not self._preview_pages
                    and self._clock() - self._fill_started
                    < self.FILL_FIRST_WAIT_MS / 1000):
                return
            batch = max(1, int(self.FILL_BATCH))
            window = self._unbuilt_decode_window()
            picked = window[:batch]
            if self._body_disposer.busy():
                if not picked:
                    return
            elif len(picked) < batch:
                picked += [i for i in self._fill_pick()
                           if i not in picked][:batch - len(picked)]
            self._build_pages(picked)
            if any(index not in self._strip_unbuilt for index in window):
                # Pages of the decode window got their widgets: ask for
                # them now, as a scroll there would (nothing is built).
                self._update_page_window(build=False)
            if not self._strip_unbuilt:
                self._fill_timer.stop()
        except RuntimeError:
            self._stop_fill()  # a widget or the layout is already gone

    def _unbuilt_decode_window(self) -> List[int]:
        """Stand-in pages of the current decode window, in request order
        (visible first, then ahead and behind)."""
        plan, _keep = self._window_plan()
        return [index for index, _size in plan
                if index in self._strip_unbuilt]

    def _fill_pick(self) -> List[int]:
        """Up to FILL_BATCH stand-in pages: failed ones first (lowest
        first), then nearest the position (the held position's page,
        else the page filling most of the window); on a tie the one in
        the direction of travel."""
        batch = max(1, int(self.FILL_BATCH))
        failed = sorted(i for i in self._strip_unbuilt
                        if i in self._failed_pages)
        picked = failed[:batch]
        if len(picked) < batch:
            centre = (self._pending_anchor.page
                      if self._pending_anchor is not None
                      else self._dominant_page())
            travel = 1 if self._travel >= 0 else -1
            rest = sorted(
                (i for i in self._strip_unbuilt if i not in picked),
                key=lambda i: (abs(i - centre),
                               0 if (i - centre) * travel >= 0 else 1))
            picked += rest[:batch - len(picked)]
        return picked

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
            if not too_large:
                # The Retry button (made by the first failure) is a Tab
                # stop in the page area: shown when it gets focus from Tab
                # (installing the filter again is harmless). A page
                # already in the body takes its place in the Tab order now;
                # one still being built gets it from the pass after the
                # build.
                widget.retry_button().installEventFilter(self._focus_reveal)
                # The toolbar's key rule: arrows read (a focused button
                # would move focus with them), Return and Enter retry
                # once, Space stays the button's own.
                keys = getattr(self, "_toolbar_keys", None)
                if keys is not None:
                    widget.retry_button().installEventFilter(keys)
                content = self._content
                if content is not None and content.isAncestorOf(widget):
                    self._order_bottom_tab()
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
        """Drop the open chapter's decode jobs, cache and pixmaps (and a
        pending position autosave: the reader is leaving the chapter), and
        an index job of a chapter still opening: it delivers nothing."""
        self._stop_autosave()
        self._indexer.cancel()
        self._open_job = None
        self._open_state = None
        self._opening_timer.stop()
        self._remove_opening_notice()
        self._stop_fill()
        self._page_loader.reset()
        self._page_cache.clear()
        # Emptying hides the Retry buttons and the body is hidden next:
        # focus on one of its controls goes to the page first, so Qt never
        # moves it as if by Tab and reveals a control of the old body.
        self._park_focus_from_page_area()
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
        in_reader = bool(self._images) or self._open_state == "opening"
        for item in list(self._removal_queue):
            title, chapter, path = item
            if not leaving and in_reader and path == self._artifact_path:
                # Open (or opening) again since: it goes when the reader
                # leaves it.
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

    def shutdown_page_loader(self, remove_finished: bool = True):
        """Stop the index and page decode workers and finish a deferred
        remove-after-read (app close).

        With *remove_finished* False (the app closes although its state
        could not be saved) the workers stop the same way, but no finished
        chapter is moved to the trash: its removal would be recorded only
        in the unsaved state. Pending and queued removals are dropped, so
        the files stay where the saved state says they are."""
        # The exit saves have run; no autosave may write after them.
        self._stop_autosave()
        self._autosave_closed = True
        # Nor is the chrome built ahead any more.
        self._chrome_prebuild_timer.stop()
        # A chapter still opening never opens now; its job is not waited
        # for (only a removal waits, and only for its own file).
        self._indexer.shutdown()
        self._open_job = None
        self._open_state = None
        self._opening_timer.stop()
        # Bodies still being deleted die with the window; no further turn.
        # Nor does the strip fill build anything more.
        self._stop_fill()
        self._body_disposer.stop()
        self._page_loader.shutdown()
        if not remove_finished:
            self._pending_removal = None
            self._removal_timer.stop()
            self._removal_queue.clear()
            return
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
        # The toolbar, credit line and bottom bar are built once; only
        # the body (scroll area and pages, or a message) is replaced.
        self._ensure_chrome()
        # Tear down the previous body. It is taken out of the body slot
        # and hidden now, so the new body is measured against the whole
        # slot rather than sharing it with a widget that only goes away
        # when the deferred deletion runs. The deletion itself stays
        # deferred (signals of the old widgets may still be queued), and a
        # long chapter's body goes a few pages per event-loop turn, so the
        # window keeps answering while the next chapter opens. Its scroll
        # bars are silenced first: nothing in it may reach the reader.
        if self._content:
            old = self._content
            old_scroll = self._scroll
            self._content = None
            self._body_layout.removeWidget(old)
            old.hide()
            if old_scroll is not None:
                try:
                    old_scroll.verticalScrollBar().blockSignals(True)
                    old_scroll.horizontalScrollBar().blockSignals(True)
                except RuntimeError:
                    pass
            self._body_disposer.take(old)
        # An "Opening chapter…" notice belonged to that body.
        self._opening_label = None
        # The scroll area goes with it: nothing may scroll or measure it.
        self._scroll = None
        self._image_layout = None

        # Issue #45: each chapter load starts with an unread gate, even
        # when navigating Prev/Next within the reader.
        self._read_marked = False
        # Issue #107: the previous chapter's panels die with its body
        # above — drop the handles so a stray refresh can't poke deleted
        # widgets. The toolbar's Next button stays.
        self._next_footer = None
        self._next_footer_btn = None
        self._end_panel = None
        self._start_panel = None
        self._no_next_label = None
        self._back_panel_btn = None
        self._prev_panel_btn = None
        # No panel, arming, wheel gesture or press carries over; nor a
        # seek in progress, an open page field or a pending autosave.
        self._reset_turn_state()
        self._reset_seek_state()
        self._prefetch_fallback_key = None
        self._prefetch_fallback_attempted_key = None
        # Issue #32: every chapter opens on its first page, in whatever
        # layout this manga last used (or the global/legacy fallback) —
        # unless a resume position was saved for it (issue #106), which
        # _restore_reader_position re-applies once the images are in.
        self._current_page = 0
        self._view_mode = self._resolve_view_mode()
        # Direction, fit, first page alone, strip width and page gap:
        # series → global → built-in (session values for a series not in
        # the library).
        self._resolve_options()
        self._page_sizes = []
        self._views = []
        self._restore_anchor = None
        self._restore_ratio = None
        self._last_scroll_value = 0
        self._range_clamped = False
        self._furthest = 0

        title = self._manga.get("title", "Unknown")
        self._update_chrome_for_chapter(title)

        # The body: a scroll area with the pages, or a message.
        self._content = QWidget()
        content_layout = QVBoxLayout(self._content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        self._body_layout.addWidget(self._content)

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
        credit = ""
        if is_mangadex:
            names = entry.get("group_names", [])
            credit = "MangaDex" + (" · " + ", ".join(names) if names else "")
        self._set_credit(credit)

        # ── Load images ──
        # The file is found here, at once (so _artifact_path is known);
        # its pages are indexed on a worker. A quick index finishes the
        # open in this call; a slow one leaves the window responsive and
        # finishes from _on_chapter_indexed.
        self._open_unavailable = unavailable
        self._images = []
        self._page_labels.clear()
        resolved = None if unavailable else self._resolve_chapter_artifact()
        if resolved is None:
            self._finish_open([])
            return
        path, is_folder = resolved
        try:
            job = self._indexer.request(path, is_folder)
        except RuntimeError as e:
            # The pool refused the job: index here, as before.
            logger.warning("Couldn't index chapter %s off the UI thread "
                           "(%s); indexing it in place", path, e)
            self._finish_open(index_chapter(path, is_folder))
            return
        if job is None:
            return  # the reader is closing: nothing opens
        self._open_job = job
        # The notice is due OPENING_NOTICE_MS after the open began, so
        # its timer runs through the grace wait.
        self._opening_timer.start(self.OPENING_NOTICE_MS)
        # Only an Event wait: the worker needs nothing from this thread
        # to finish, so this cannot deadlock. A chapter entered from
        # another page waits ENTER_GRACE_MS (none by default); a chapter
        # change inside the reader OPEN_GRACE_MS.
        grace = self.ENTER_GRACE_MS if self._entering else self.OPEN_GRACE_MS
        if (job.done.wait(max(0, grace) / 1000)
                and job.pages is not None):
            self._finish_open(job.pages)
            return
        # Still indexing: the chapter's title, Prev, Next and Back are
        # up and work; layout, View options, zoom, the slider and the
        # page field wait for the pages (as for a chapter that cannot be
        # opened).
        self._open_state = "opening"
        self._set_page_name(f"Chapter {self._chapter}, opening")
        self._set_view_controls_enabled(False)
        self._activate_layouts()
        self._order_bottom_tab()

    def _on_chapter_indexed(self, token: int):
        """The index job of the chapter being opened is done (queued from
        its worker). Any other job's result, or one arriving after the
        open finished or was left, changes nothing."""
        job = self._open_job
        if (job is None or job.token != token
                or token != self._indexer.token
                or self._open_state != "opening" or job.pages is None):
            return
        self._finish_open(job.pages)

    def _show_opening_notice(self):
        """Still opening after OPENING_NOTICE_MS: say so in the body, in
        the muted style of the "Could not load" text."""
        if (self._open_state != "opening" or self._content is None
                or self._opening_label is not None):
            return
        label = QLabel("Opening chapter…")
        label.setStyleSheet(
            f"color: {T.FG_MUTED}; font-size: {T.FONT_SIZE_SM}pt;")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        try:
            self._content.layout().addWidget(label, 1)
        except RuntimeError:
            label.deleteLater()
            return
        self._opening_label = label
        self._show_pending(self._content, 1)

    def _remove_opening_notice(self):
        label, self._opening_label = self._opening_label, None
        if label is None:
            return
        try:
            if self._content is not None:
                self._content.layout().removeWidget(label)
            label.hide()
            label.deleteLater()
        except RuntimeError:
            pass

    def _finish_open(self, pages: List[PageRef]):
        """Second half of a chapter open, once its pages are known: the
        "Could not load" text, or the page area, the panels, the restore
        and the first progress, in that order."""
        self._opening_timer.stop()
        self._open_job = None
        self._remove_opening_notice()
        self._stop_fill()
        self._images = pages
        self._page_labels.clear()
        self._fit_page_slot(len(self._images))
        content_layout = self._content.layout()
        title = self._manga.get("title", "Unknown")

        if not self._images:
            self._open_state = "failed"
            self._set_page_name(
                f"Chapter {self._chapter}, could not be opened")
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
            if self._open_unavailable:
                empty.setText("This chapter is unavailable at the scanlation group's request. Recheck the series for current chapters.")
            empty.setWordWrap(True)
            content_layout.addWidget(empty, 1)
            # Back, Prev and Next still work; layout, View options and
            # zoom have nothing to act on.
            self._set_view_controls_enabled(False)
            self._activate_layouts()
            self._order_bottom_tab()
            return

        self._open_state = "open"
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

        # ── Scrollable image area (reader_body) ──
        scroll = _PageArea(self)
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
        # A view placed at the right edge stays there when the range
        # grows under it (right to left, paged). The previous maximum is
        # this area's own.
        h_max = [0]

        def horizontal_range(_low, high):
            previous, h_max[0] = h_max[0], high
            self._on_horizontal_range(scroll, previous, high)
        scroll.horizontalScrollBar().rangeChanged.connect(horizontal_range)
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
        self._image_layout.setSpacing(self._strip_gap())
        self._image_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        # The style's margins frame the continuous strip; the paged
        # layouts use their own padding (reader_layout.PAGED_PADDING).
        self._strip_margins = self._image_layout.contentsMargins()
        scroll.setWidget(scroll_content)
        content_layout.addWidget(scroll, 1)
        # The end panel (with the Next row, issue #107: built even
        # without a successor, so a prefetch completion can reveal it
        # without a reload) and the start panel. They belong to the body,
        # not to the page widgets, so every relayout and layout switch
        # keeps them; _render_images places them.
        self._build_chapter_panels(scroll_content, title)

        # Lay the reader out now, so the first page layout is computed
        # for the real viewport rather than a new widget's default size;
        # a later size change re-fits through the resize debounce.
        self._activate_layouts()
        if self._view_mode == "continuous":
            # The strip is built first where the resume position will put
            # the view (the start otherwise).
            self._build_hint = self._restore_anchor
            if self._build_hint is None and self._restore_ratio is not None:
                heights = [h for _w, h in self._strip_page_sizes()]
                self._build_hint = rl.Anchor(
                    rl.page_at_fraction(heights, self._restore_ratio), 0.0)
        self._render_images()
        self._set_view_controls_enabled(True)
        self._order_bottom_tab()

        # Wire scroll to the progress bar so it updates as the user scrolls.
        sb = scroll.verticalScrollBar()
        sb.valueChanged.connect(self._on_scroll)
        self._settle_scroll()
        self._begin_restore()
        if self._view_mode in self.PAGED_MODES:
            # A chapter opens at its reading corner like any new page.
            self._place_reading_corner()
        # Where the autosave distance is measured from (continuous); a
        # restore applied later moves it there.
        self._autosave_base = self._strip_place()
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
        # A paged chapter says which way it reads when it opens.
        if self._view_mode in self.PAGED_MODES:
            self._show_hud(DIRECTION_NAMES[self._direction])

    def _activate_layouts(self):
        """Apply the pending layouts of the page stack, the reader page,
        its chrome, the body slot and the body now (Qt otherwise does it
        from a posted event), so the reader has its real size before it
        is first laid out.

        Only while the reader is on screen: a reader that was never shown
        has no real size yet, and laying it out would give the scroll
        area a provisional one that its viewport and its scroll range
        then pick up at different times."""
        if not self.isVisible():
            return
        self._show_new_content()
        for widget in (self.parentWidget(), self, self._chrome,
                       self._body_slot, self._content):
            layout = widget.layout() if widget is not None else None
            if layout is None:
                continue
            try:
                layout.activate()
            except RuntimeError:
                pass

    def _show_new_content(self):
        """Show the reader's freshly built widgets now, as Qt would one
        event-loop turn later: until then the layouts count them as empty
        and the first page layout would use a provisional size, then jump.
        Covers the chrome (new only on the first chapter) two levels down
        and the body one level down. Widgets hidden on purpose (Prev or
        Next without a chapter, the credit line, the HUD) stay hidden."""
        self._show_pending(self._chrome, 2)
        self._show_pending(self._content, 1)

    def _show_pending(self, widget, depth: int):
        if widget is None:
            return
        try:
            if (widget.isHidden() and not widget.testAttribute(
                    Qt.WidgetAttribute.WA_WState_ExplicitShowHide)):
                widget.show()
            layout = widget.layout()
        except RuntimeError:
            return
        if depth <= 0 or layout is None:
            return
        for i in range(layout.count()):
            item = layout.itemAt(i)
            child = item.widget() if item is not None else None
            if child is not None:
                self._show_pending(child, depth - 1)

    def _resolve_chapter_artifact(self) -> Optional[Tuple[Path, bool]]:
        """Find the current chapter's file or image folder, set
        _artifact_path to it and return it with whether it is a folder;
        None when there is none. Only looks: nothing is read."""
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
                            return filepath, False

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
                    return folder, True

        # Fallback: scan directories for anything chapter-shaped
        for manga_dir in manga_dirs:
            for f in manga_dir.iterdir():
                if f.is_file() and any(
                    f"chapter {label.lower()}" in f.stem.lower() for label in labels
                ):
                    self._artifact_path = f
                    return f, False
                if f.is_dir() and any(label in f.name for label in labels):
                    self._artifact_path = f
                    return f, True

        return None

    def _find_and_load_chapter(self) -> List[PageRef]:
        """Find the current chapter and index it here, on this thread:
        its pages in reading order, or [] when there is no chapter file
        or folder."""
        resolved = self._resolve_chapter_artifact()
        if resolved is None:
            return []
        return index_chapter(*resolved)
