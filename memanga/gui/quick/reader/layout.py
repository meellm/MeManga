"""
Reader page geometry: page shapes, spread grouping, fit, the continuous
strip, the reading position anchor and the read rule.

Pure Python on integer sizes, with no Qt import, so every rule here can
be checked without a display. The reader widgets consume it: they ask
this module where pages go and how big they are, and only apply the
answer.

Sizes are ``(width, height)`` tuples in logical pixels. A view is the
``(first, last)`` page indices shown together: one page, or a two-page
spread in the double layout.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

Size = Tuple[int, int]
View = Tuple[int, int]

# Fit modes of the paged layouts: the whole page visible, the viewport
# width filled, the viewport height filled, or one image pixel per
# logical pixel.
FITS = ("page", "width", "height", "original")
DEFAULT_FIT = "page"

# Space kept free around a page in the paged layouts, per side.
PAGED_PADDING = 12
# A fit may enlarge a small page up to this factor of its natural size.
MAX_UPSCALE = 2.0
# Enlarging by fit never makes a page bigger than this many pixels (or
# its natural size, when that is larger already), so a narrow, very
# tall strip shown fit-to-width costs no more memory than its decode.
MAX_FIT_PIXELS = 40_000_000
# A viewport smaller than this on either side is not laid out yet (a
# hidden window): the paged layouts assume FALLBACK_VIEWPORT until the
# real size arrives.
MIN_VIEWPORT = 200
FALLBACK_VIEWPORT: Size = (824, 1224)

# Continuous strip column: the viewport width less a margin, capped,
# and the default width when the viewport is too narrow to use.
STRIP_MARGIN = 40
STRIP_MAX_WIDTH = 1200
STRIP_MIN_WIDTH = 300
STRIP_DEFAULT_WIDTH = 800
# Strip width presets (column cap in logical px; None = the window's
# width) and the gap between strip pages, by stored name.
STRIP_WIDTHS = {"narrow": 720, "medium": 900, "wide": 1200, "window": None}
STRIP_GAPS = {"none": 0, "small": 8}

# Height of the stand-in shape of a page whose size is unknown, per
# unit of width (a 2:3 portrait page).
PORTRAIT_RATIO = 1.5
# Continuous read rule: the last page's bottom edge may be this far
# below the viewport and the chapter still counts as read.
READ_TOLERANCE = 16

# Absorbs float noise before flooring, so 0.6 * 1500 is 900, not 899.
_EPS = 1e-6


def resolve_fit(value) -> str:
    """A stored fit value, or the default when it isn't a known one."""
    return value if value in FITS else DEFAULT_FIT


def valid_size(size) -> Optional[Size]:
    """*size* as a ``(width, height)`` of positive integers, else None."""
    try:
        width, height = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError):
        return None
    if width <= 0 or height <= 0:
        return None
    return (width, height)


def page_shape(size, target_width: int) -> Size:
    """The shape a page is laid out with: its own size when known, else
    a 2:3 portrait of *target_width* until its real size is known."""
    known = valid_size(size)
    if known is not None:
        return known
    width = max(1, int(target_width))
    return (width, max(1, round(width * PORTRAIT_RATIO)))


def is_wide(size) -> bool:
    """A page wider than tall (a double-page spread image). Unknown
    sizes count as portrait."""
    known = valid_size(size)
    return known is not None and known[0] > known[1]


# ── Views ────────────────────────────────────────────────────────────────


def build_views(sizes: Sequence, layout: str, cover_alone: bool = True,
                keep_start: Optional[int] = None) -> List[View]:
    """Pages grouped into views. The double layout pairs pages in order
    from the start of each run between lone pages; the first page (with
    *cover_alone*), every wide page and the last page of an odd run are
    alone. *keep_start* is a page that must begin a view, so the view on
    screen keeps its first page when the grouping is rebuilt. Every other
    layout shows one page per view."""
    total = len(sizes)
    if layout != "double":
        return [(i, i) for i in range(total)]
    views: List[View] = []
    i = 0
    while i < total:
        alone = (is_wide(sizes[i])
                 or (i == 0 and cover_alone)
                 or i + 1 >= total
                 or is_wide(sizes[i + 1])
                 or i + 1 == keep_start)
        if alone:
            views.append((i, i))
            i += 1
        else:
            views.append((i, i + 1))
            i += 2
    return views


def view_index(views: Sequence[View], page: int) -> int:
    """Index of the view holding *page*, clamped to the views."""
    if not views:
        return 0
    firsts = [first for first, _last in views]
    return max(0, min(len(views) - 1, bisect_right(firsts, page) - 1))


def step_view(views: Sequence[View], index: int, direction: int) -> int:
    """The view *direction* steps from view *index*, clamped."""
    if not views:
        return 0
    return max(0, min(len(views) - 1, index + direction))


# ── Fit ──────────────────────────────────────────────────────────────────


def fit_scale(content: Size, viewport: Size, fit: str,
              max_upscale: float = MAX_UPSCALE) -> float:
    """Scale that fits *content* to *viewport* for *fit*, capped at
    *max_upscale*. ``original`` is always 1. Sizes that are zero or
    negative are taken as 1 px, so the result is always positive."""
    fit = resolve_fit(fit)
    if fit == "original":
        return 1.0
    content_w, content_h = max(1, content[0]), max(1, content[1])
    view_w, view_h = max(1, viewport[0]), max(1, viewport[1])
    if fit == "width":
        scale = view_w / content_w
    elif fit == "height":
        scale = view_h / content_h
    else:
        scale = min(view_w / content_w, view_h / content_h)
    return min(scale, max(max_upscale, 1e-9))


def _floor(value: float) -> int:
    return max(1, int(math.floor(value + _EPS)))


def _area_capped(scale: float, content: Size, max_pixels: int) -> float:
    if scale <= 1.0:
        return scale
    area = max(1, content[0]) * max(1, content[1])
    return min(scale, max(1.0, math.sqrt(max_pixels / area)))


def fitted_scale(content: Size, viewport: Size, fit: str,
                 scrollbar: Size = (0, 0),
                 max_upscale: float = MAX_UPSCALE,
                 max_pixels: int = MAX_FIT_PIXELS) -> float:
    """``fit_scale`` with the scroll bar decided up front: fit ``width``
    computes with the full width and, when the result overflows the
    height, once more without the vertical bar's width (*scrollbar*
    is ``(vertical bar width, horizontal bar height)``); fit ``height``
    likewise for the horizontal bar. Never a feedback loop."""
    fit = resolve_fit(fit)

    def scale_for(view: Size) -> float:
        return _area_capped(fit_scale(content, view, fit, max_upscale),
                            content, max_pixels)

    scale = scale_for(viewport)
    if fit == "width" and _floor(content[1] * scale) > viewport[1]:
        scale = scale_for((viewport[0] - max(0, scrollbar[0]), viewport[1]))
    elif fit == "height" and _floor(content[0] * scale) > viewport[0]:
        scale = scale_for((viewport[0], viewport[1] - max(0, scrollbar[1])))
    return scale


def paged_viewport(size: Size,
                   padding: int = PAGED_PADDING) -> Tuple[Size, int]:
    """The area a paged view is fitted into, and the padding used: the
    viewport less *padding* on each side (none when it would leave
    nothing). A viewport that isn't laid out yet gives FALLBACK_VIEWPORT."""
    width, height = int(size[0]), int(size[1])
    if width < MIN_VIEWPORT or height < MIN_VIEWPORT:
        width, height = FALLBACK_VIEWPORT
    if width <= 2 * padding or height <= 2 * padding:
        return (max(1, width), max(1, height)), 0
    return (width - 2 * padding, height - 2 * padding), padding


def view_sizes(sizes: Sequence[Size], viewport: Size, fit: str,
               zoom: float = 1.0, scrollbar: Size = (0, 0),
               max_upscale: float = MAX_UPSCALE,
               max_pixels: int = MAX_FIT_PIXELS) -> List[Size]:
    """Display size of each page of one view. A pair is brought to one
    common height (the lower page's, so no page is enlarged to match)
    and fitted as one unit; its pages touch. Zoom multiplies the fit."""
    shapes = [page_shape(size, viewport[0]) for size in sizes]
    if not shapes:
        return []
    height = min(h for _w, h in shapes)
    widths = [w * height / h for w, h in shapes]
    unit = (max(1, round(sum(widths))), height)
    scale = fitted_scale(unit, viewport, fit, scrollbar, max_upscale,
                         max_pixels) * max(zoom, 1e-9)
    out_h = _floor(height * scale)
    return [(_floor(width * scale), out_h) for width in widths]


# ── Continuous strip ─────────────────────────────────────────────────────


def strip_column_width(viewport_width: int,
                       cap: Optional[int] = STRIP_MAX_WIDTH) -> int:
    """Width of the continuous column: the viewport less STRIP_MARGIN, at
    most *cap* (a strip width preset; None for no cap); the default width
    when the viewport is too narrow to use."""
    width = int(viewport_width) - STRIP_MARGIN
    if cap is not None:
        width = min(width, int(cap))
    return STRIP_DEFAULT_WIDTH if width < STRIP_MIN_WIDTH else width


def strip_page_size(size, column: int, zoom: float = 1.0) -> Size:
    """A page in the continuous strip: shrunk to *column* when wider,
    else at its natural size, then multiplied by *zoom*. An unknown size
    stands in as a 2:3 portrait of the column."""
    width, height = page_shape(size, column)
    if width > column:
        height = height * column / width
        width = column
    zoom = max(zoom, 1e-9)
    return (_floor(width * zoom), _floor(height * zoom))


def strip_offsets(heights: Sequence[int], gap: int = 0,
                  top: int = 0) -> List[int]:
    """Top edge of each page, stacked with *gap* between pages."""
    offsets = []
    y = top
    for height in heights:
        offsets.append(y)
        y += height + gap
    return offsets


def strip_height(heights: Sequence[int], gap: int = 0) -> int:
    """Height of the stacked pages: their heights plus the gaps."""
    if not heights:
        return 0
    return sum(heights) + gap * (len(heights) - 1)


# ── Position anchor ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class Anchor:
    """A reading position: the page at the top edge of the viewport and
    the fraction (0-1) of its height scrolled past. Survives any change
    of page sizes: zoom, fit, resize, a page's real size arriving."""

    page: int
    offset: float = 0.0


def capture_anchor(offsets: Sequence[int], heights: Sequence[int],
                   y: float) -> Anchor:
    """The anchor at scroll position *y*. A position in the gap below a
    page anchors to the top of the next page; positions above the first
    page or below the last are clamped."""
    total = len(offsets)
    if not total or y <= offsets[0]:
        return Anchor(0, 0.0)
    index = min(total - 1, bisect_right(offsets, y) - 1)
    height = max(1, heights[index])
    if y >= offsets[index] + height:
        if index + 1 < total:
            return Anchor(index + 1, 0.0)
        return Anchor(total - 1, 1.0)
    return Anchor(index, (y - offsets[index]) / height)


def resolve_anchor(offsets: Sequence[int], heights: Sequence[int],
                   anchor: Anchor) -> int:
    """Scroll position that puts *anchor* at the viewport's top edge;
    page and offset are clamped to the layout."""
    total = len(offsets)
    if not total:
        return 0
    page = max(0, min(total - 1, int(anchor.page)))
    offset = min(1.0, max(0.0, float(anchor.offset)))
    return int(round(offsets[page] + offset * max(0, heights[page])))


def visible_range(offsets: Sequence[int], heights: Sequence[int],
                  top: int, viewport_height: int) -> Optional[View]:
    """First and last page with any part in the viewport, or None for an
    empty layout."""
    total = len(offsets)
    if not total:
        return None
    bottom = top + max(1, viewport_height)
    first = max(0, bisect_right(offsets, top) - 1)
    if first + 1 < total and offsets[first] + heights[first] <= top:
        first += 1  # top edge is in the gap below that page
    last = max(first, bisect_left(offsets, bottom) - 1)
    return first, min(total - 1, last)


def dominant_page(offsets: Sequence[int], heights: Sequence[int],
                  top: int, viewport_height: int) -> int:
    """The page with the largest visible height; ties go to the lower
    index."""
    found = visible_range(offsets, heights, top, viewport_height)
    if found is None:
        return 0
    bottom = top + max(1, viewport_height)
    best, best_visible = found[0], -1
    for index in range(found[0], found[1] + 1):
        visible = (min(bottom, offsets[index] + heights[index])
                   - max(top, offsets[index]))
        if visible > best_visible:
            best, best_visible = index, visible
    return best


def strip_read(offsets: Sequence[int], heights: Sequence[int], top: int,
               viewport_height: int,
               tolerance: int = READ_TOLERANCE) -> bool:
    """Continuous read rule: the last page's bottom edge is inside the
    viewport, within *tolerance*. True as well when the whole chapter
    fits the viewport."""
    if not offsets:
        return False
    last_bottom = offsets[-1] + heights[-1]
    return last_bottom <= top + max(0, viewport_height) + tolerance


def page_end(offsets: Sequence[int], heights: Sequence[int],
             viewport_height: int) -> int:
    """Scroll value at which the last page's bottom edge meets the bottom
    of the viewport (0 when the pages fit). Anything below it (the end
    panel, spacing) is not part of the chapter: scrolling there shows no
    more of it."""
    if not offsets:
        return 0
    last_bottom = offsets[-1] + heights[-1]
    return max(0, last_bottom - max(0, viewport_height))


def prefetch_window(first: int, last: int, count: int, ahead: int,
                    behind: int, direction: int = 1):
    """Decode order and kept range for units (views or pages) *first* to
    *last* on screen out of *count*: the visible units, then *ahead*
    units in the direction of travel, then *behind* the other way. The
    kept range adds one unit of slack on each side, so a unit at the
    edge of the window doesn't flip in and out. Returns
    ``(order, (low, high))``, all clamped to the chapter."""
    if count <= 0:
        return [], (0, -1)
    first = max(0, min(count - 1, first))
    last = max(first, min(count - 1, last))
    forward = direction >= 0
    n_after = ahead if forward else behind
    n_before = behind if forward else ahead
    after = list(range(last + 1, min(count, last + 1 + n_after)))
    before = list(range(first - 1, max(-1, first - 1 - n_before), -1))
    visible = list(range(first, last + 1))
    order = visible + (after + before if forward else before + after)
    low = max(0, first - n_before - 1)
    high = min(count - 1, last + n_after + 1)
    return order, (low, high)


def page_at_fraction(heights: Sequence[int], fraction: float) -> int:
    """The page at *fraction* (0-1) of the strip's height: how a position
    saved as a scroll ratio by older versions maps onto a page."""
    if not heights:
        return 0
    fraction = min(1.0, max(0.0, float(fraction)))
    offsets = strip_offsets(heights)
    return capture_anchor(offsets, heights,
                          fraction * strip_height(heights)).page


# ── Raster (decoded pixels) ──────────────────────────────────────────────

# Most pixels a page is decoded and kept at. The layout may show a page
# larger (fit enlarges up to MAX_UPSCALE, zoom further); the raster is
# then stretched when painted, never decoded larger.
RASTER_MAX_PIXELS = 40_000_000


def raster_size(layout: Size, natural=None, ratio: float = 1.0,
                max_pixels: int = RASTER_MAX_PIXELS) -> Size:
    """Pixel size to decode a page at for a layout size (logical px) on a
    screen with device pixel ratio *ratio*: one raster pixel per device
    pixel, but never more pixels than the page has (*natural*, when
    known) and never over *max_pixels*. One factor for both axes, so the
    aspect ratio is kept."""
    ratio = ratio if ratio and ratio > 0 else 1.0
    ideal_w = max(1, round(max(1, int(layout[0])) * ratio))
    ideal_h = max(1, round(max(1, int(layout[1])) * ratio))
    scale = 1.0
    known = valid_size(natural)
    if known is not None:
        scale = min(scale, known[0] / ideal_w, known[1] / ideal_h)
    scale = min(scale, math.sqrt(max_pixels / (ideal_w * ideal_h)))
    return (_floor(ideal_w * scale), _floor(ideal_h * scale))


# ── Zoom ladder ──────────────────────────────────────────────────────────

ZOOM_LADDER = (0.50, 0.67, 0.75, 0.90, 1.00, 1.10, 1.25, 1.50, 1.75,
               2.00, 2.50, 3.00, 4.00)
# Tallest the continuous strip may get (logical px); Qt's widget size
# limit is 16,777,215 (QWIDGETSIZE_MAX).
STRIP_MAX_HEIGHT = 16_000_000


def zoom_step(current: float, direction: int,
              top: float = ZOOM_LADDER[-1]) -> float:
    """The next rung strictly above (*direction* > 0) or below the current
    zoom, at most *top*; the current zoom (capped at *top*) when there is
    none."""
    rungs = [z for z in ZOOM_LADDER if z <= top + 1e-9] or [ZOOM_LADDER[0]]
    if direction > 0:
        above = [z for z in rungs if z > current + 1e-9]
        return above[0] if above else min(current, rungs[-1])
    below = [z for z in rungs if z < current - 1e-9]
    return below[-1] if below else rungs[0]


def nearest_zoom(value: float, top: float = ZOOM_LADDER[-1]) -> float:
    """The rung closest to *value* by ratio, at most *top*."""
    rungs = [z for z in ZOOM_LADDER if z <= top + 1e-9] or [ZOOM_LADDER[0]]
    value = max(value, 1e-9)
    return min(rungs, key=lambda z: abs(math.log(z / value)))


def max_strip_zoom(sizes: Sequence, column: int, gap: int = 0,
                   limit: int = STRIP_MAX_HEIGHT) -> float:
    """Highest rung at which the continuous strip stays within *limit*
    logical px in height (the lowest rung when none does)."""
    best = ZOOM_LADDER[0]
    for zoom in ZOOM_LADDER:
        heights = [strip_page_size(size, column, zoom)[1] for size in sizes]
        if strip_height(heights, gap) > limit:
            break
        best = zoom
    return best


# ── Zoom pins ────────────────────────────────────────────────────────────


def strip_pin_scroll(offsets: Sequence[int], heights: Sequence[int],
                     point: Anchor, viewport_y: float) -> int:
    """Scroll value that puts the strip point *point* (a page and the
    fraction of its height) at *viewport_y* in the viewport; at least 0
    (the caller's range clamps the top)."""
    return max(0, resolve_anchor(offsets, heights, point)
               - int(round(viewport_y)))


def centred_pin(extent: float, offset: float, viewport_pos: float) -> int:
    """Scroll value for content laid out centred in its scroll *extent*
    (content plus margins): the point *offset* px from the content's
    centre lands at *viewport_pos* in the viewport; at least 0."""
    return max(0, int(round(extent / 2 + offset - viewport_pos)))
