"""The paged layouts' geometry (no Qt): the views of a chapter, where the
pages of one view go, its reading corner, and the centre a relayout
keeps. The widget reader's ``_build_views``, ``_view_sizes``, the paged
branch of ``_render_images``, ``_place_reading_corner`` and
``_capture_centre`` / ``_restore_centre``, with the prototype's padding.

A view is one page, or two in a spread. Its pages sit side by side,
touching, at one height, centred in a content area at least as large as
the viewport; under right to left the lower page is on the right.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ...pages.reader_layout import build_views, paged_viewport
from ...pages.reader_layout import view_sizes as fitted_sizes

# Space around a paged view, per side (the prototype's).
PAGED_PADDING = 18


def views_for(page_sizes: Sequence, mode: str, cover_alone: bool,
              keep_start: int | None = None) -> list[tuple[int, int]]:
    """The views of a chapter in ``mode`` ("single" or "double")."""
    return build_views(page_sizes, mode, cover_alone=cover_alone, keep_start=keep_start)


@dataclass(frozen=True)
class ViewGeometry:
    first: int
    last: int
    sizes: dict  # page -> (width, height) in logical px
    places: dict  # page -> (x, y) in the content
    content_width: int
    content_height: int


def view_sizes(page_sizes: Sequence, view: tuple[int, int], viewport: tuple[int, int],
               fit: str, zoom: float = 1.0) -> dict:
    """Each page of ``view`` at its fitted size: the viewport less the
    padding, no scroll bar taken off (the bars are overlays)."""
    inner, _pad = paged_viewport(viewport, PAGED_PADDING)
    first, last = view
    sizes = fitted_sizes([page_sizes[i] for i in range(first, last + 1)], inner, fit, zoom,
                         (0, 0))
    return dict(zip(range(first, last + 1), sizes))


def lay_out(page_sizes: Sequence, view: tuple[int, int], viewport: tuple[int, int],
            fit: str, direction: str, *, zoom: float = 1.0,
            minimums: dict | None = None) -> ViewGeometry:
    """Where the pages of ``view`` go. ``minimums`` (page → (width,
    height)) raises the slots of pages that failed."""
    sizes = view_sizes(page_sizes, view, viewport, fit, zoom)
    for page, (width, height) in (minimums or {}).items():
        if page in sizes:
            sizes[page] = (max(sizes[page][0], int(width)), max(sizes[page][1], int(height)))
    first, last = view
    order = list(range(first, last + 1))
    if direction == "rtl":
        order.reverse()  # the lower page on the right
    unit_width = sum(sizes[page][0] for page in order)
    unit_height = max(sizes[page][1] for page in order)
    _inner, pad = paged_viewport(viewport, PAGED_PADDING)
    content_width = max(int(viewport[0]), unit_width + 2 * pad)
    content_height = max(int(viewport[1]), unit_height + 2 * pad)
    left = (content_width - unit_width) // 2
    top = (content_height - unit_height) // 2
    places = {}
    for page in order:
        places[page] = (left, top + (unit_height - sizes[page][1]) // 2)
        left += sizes[page][0]
    return ViewGeometry(first, last, sizes, places, content_width, content_height)


def maximums(geometry: ViewGeometry, viewport: tuple[int, int]) -> tuple[int, int]:
    """The largest scroll position on each axis (at least 0)."""
    return (max(0, geometry.content_width - int(viewport[0])),
            max(0, geometry.content_height - int(viewport[1])))


def reading_corner(geometry: ViewGeometry, viewport: tuple[int, int], direction: str,
                   bottom: bool = False) -> tuple[int, int]:
    """Where a view starts: the top (the bottom with ``bottom``), at the
    left edge, or the right edge under right to left."""
    max_x, max_y = maximums(geometry, viewport)
    return (max_x if direction == "rtl" else 0, max_y if bottom else 0)


def _fraction(value: float, view: int, content: int, end_stays: bool):
    maximum = max(0, content - view)
    if value <= 0:
        return None
    if end_stays and value >= maximum:
        return "end"
    span = maximum + view
    if span <= 0:
        return None
    return (value + view / 2) / span


def capture_centre(x: float, y: float, viewport: tuple[int, int],
                   content: tuple[int, int]) -> tuple:
    """The point at the viewport's centre as fractions of the content, per
    axis: None for an axis at its start (it stays there), "end" for the
    horizontal axis at its end (where a right-to-left page starts)."""
    return (_fraction(x, int(viewport[0]), int(content[0]), True),
            _fraction(y, int(viewport[1]), int(content[1]), False))


def _place(fraction, view: int, content: int) -> int:
    maximum = max(0, content - view)
    if fraction is None:
        return 0
    if fraction == "end":
        return maximum
    value = int(round(fraction * (maximum + view) - view / 2))
    return max(0, min(maximum, value))


def restore_centre(centre: tuple, viewport: tuple[int, int],
                   content: tuple[int, int]) -> tuple[int, int]:
    """The scroll position that puts ``centre`` back at the viewport's
    centre, clamped."""
    return (_place(centre[0], int(viewport[0]), int(content[0])),
            _place(centre[1], int(viewport[1]), int(content[1])))
