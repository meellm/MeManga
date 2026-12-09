"""Which pages the reader decodes (no Qt): the widget reader's
``_window_plan`` for the continuous strip and for the paged layouts. A
plan is the pages to decode, in order, each at its raster size, and the
range of pages kept."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ...pages.reader_layout import prefetch_window, raster_size, visible_range
from .paged import view_sizes

PAGE_PREFETCH_AHEAD = 3
PAGE_PREFETCH_BEHIND = 1


@dataclass(frozen=True)
class Plan:
    visible: tuple[int, int]  # pages (strip) or the view index twice (paged)
    order: list  # (page, (raster width, raster height)), first wanted first
    keep: tuple[int, int]  # the pages kept, inclusive


def strip_plan(offsets: Sequence[int], heights: Sequence[int], top: int, height: int,
               travel: int, rasters: dict) -> Plan | None:
    """The visible pages, then PAGE_PREFETCH_AHEAD ahead and
    PAGE_PREFETCH_BEHIND behind in the direction of travel; None for an
    empty strip."""
    visible = visible_range(offsets, heights, top, height)
    if visible is None:
        return None
    order, keep = prefetch_window(visible[0], visible[1], len(offsets), PAGE_PREFETCH_AHEAD,
                                  PAGE_PREFETCH_BEHIND, travel)
    return Plan(visible, [(page, rasters[page]) for page in order], keep)


def paged_plan(page_sizes: Sequence, views: Sequence, current: int,
               viewport: tuple[int, int], fit: str, ratio: float, travel: int,
               zoom: float = 1.0) -> Plan | None:
    """The current view, then PAGE_PREFETCH_AHEAD views ahead and
    PAGE_PREFETCH_BEHIND behind; each page at the size it has in its own
    view (at ``zoom``), so a turn shows what was decoded at once."""
    if not views:
        return None
    order, (low, high) = prefetch_window(current, current, len(views), PAGE_PREFETCH_AHEAD,
                                         PAGE_PREFETCH_BEHIND, travel)
    wanted = []
    for index in order:
        for page, size in view_sizes(page_sizes, views[index], viewport, fit, zoom).items():
            wanted.append((page, raster_size(size, page_sizes[page], ratio)))
    return Plan((current, current), wanted, (views[low][0], views[high][1]))
