"""The continuous strip's geometry (no Qt): the column, each page's box
and the content size. Page sizes follow the widget reader's rules
(``layout``); the column widths, side padding, gaps and bottom
padding are the prototype's."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Collection, Sequence

from ....image_limits import exceeds_pixel_limit
from .layout import STRIP_MIN_WIDTH, strip_offsets, strip_page_size

STRIP_WIDTHS = {"narrow": 520, "medium": 720, "wide": 960, "window": None}
STRIP_SIDE = 16
STRIP_GAPS = {"none": 0, "small": 12}
STRIP_BOTTOM = 40
DEFAULT_PRESET = "medium"


def column_width(viewport_width: int, preset: str = DEFAULT_PRESET) -> int:
    """The strip's column: the viewport less the side padding, at most the
    preset's width. A viewport too small to be laid out yet gets the
    medium width."""
    available = int(viewport_width) - 2 * STRIP_SIDE
    if available < STRIP_MIN_WIDTH:
        return STRIP_WIDTHS[DEFAULT_PRESET]
    widest = STRIP_WIDTHS.get(preset, STRIP_WIDTHS[DEFAULT_PRESET])
    return available if widest is None else min(available, widest)


def shape_size(ref) -> tuple[int, int] | None:
    """A page's natural size as far as the layout may use it: None when
    the header gave none or declares more than the pixel limit (such a
    page is never shown, so its size must not stretch the layout)."""
    if ref.width > 0 and ref.height > 0 and not exceeds_pixel_limit(ref.width, ref.height):
        return (ref.width, ref.height)
    return None


def shape_sizes(pages: Sequence, pending: Collection[int] = ()
                ) -> list[tuple[int, int] | None]:
    """Each page's :func:`shape_size`. A page of ``pending`` (not there
    yet) stands in with the shape of the nearest page before it that has
    one."""
    sizes: list[tuple[int, int] | None] = []
    shape = None
    for index, ref in enumerate(pages):
        if index not in pending:
            size = shape_size(ref)
            shape = size or shape
            sizes.append(size)
        else:
            sizes.append(shape)
    return sizes


def set_shape(sizes: list, page: int, size: tuple[int, int] | None,
              pending: Collection[int]) -> None:
    """``page`` arrived with ``size``: it goes into ``sizes``, and the
    pages of ``pending`` right after it stand in with its shape."""
    sizes[page] = size
    page += 1
    while size is not None and page in pending and page < len(sizes):
        sizes[page] = size
        page += 1


@dataclass(frozen=True)
class StripGeometry:
    column: int
    sizes: tuple  # (width, height) in logical px per page
    offsets: tuple  # top of each page
    heights: tuple
    gap: int
    content_width: int
    content_height: int

    def x(self, page: int) -> int:
        """Left edge of ``page``: centred in the content width."""
        return (self.content_width - self.sizes[page][0]) // 2


def lay_out(sizes: Sequence, viewport_width: int, *, preset: str = DEFAULT_PRESET,
            gap: str = "none", zoom: float = 1.0) -> StripGeometry:
    """The strip for pages of ``sizes`` (natural sizes or None)."""
    column = column_width(viewport_width, preset)
    boxes = tuple(strip_page_size(size, column, zoom) for size in sizes)
    heights = tuple(height for _width, height in boxes)
    spacing = STRIP_GAPS.get(gap, 0)
    offsets = tuple(strip_offsets(heights, spacing, 0))
    widest = max((width for width, _height in boxes), default=0)
    content_width = max(int(viewport_width), widest + 2 * STRIP_SIDE)
    content_height = offsets[-1] + heights[-1] + STRIP_BOTTOM if boxes else 0
    return StripGeometry(column, boxes, offsets, heights, spacing, content_width,
                         content_height)


def with_minimums(geometry: StripGeometry, minimums: dict) -> StripGeometry:
    """``geometry`` with the pages of ``minimums`` (page → (width,
    height)) at least that large, the strip restacked below them (the
    widget reader's ``_recompute_page_offsets``)."""
    if not minimums:
        return geometry
    sizes = list(geometry.sizes)
    for page, (width, height) in minimums.items():
        if 0 <= page < len(sizes):
            sizes[page] = (max(sizes[page][0], int(width)), max(sizes[page][1], int(height)))
    sizes = tuple(sizes)
    if sizes == geometry.sizes:
        return geometry
    heights = tuple(height for _width, height in sizes)
    offsets = tuple(strip_offsets(heights, geometry.gap, 0))
    widest = max(width for width, _height in sizes)
    content_width = max(geometry.content_width, widest + 2 * STRIP_SIDE)
    content_height = offsets[-1] + heights[-1] + STRIP_BOTTOM
    return StripGeometry(geometry.column, sizes, offsets, heights, geometry.gap, content_width,
                         content_height)
