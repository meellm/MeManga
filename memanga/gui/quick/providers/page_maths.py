"""Ids, tiles and the stand-in pattern of the reader's page images (Qt
Core and Gui only, so the engine-free tests can use it).

A page raster wider or taller than ``TILE_MAX`` device pixels is shown as
a grid of tiles cut from its one decoded image: textures that large are
reduced by the graphics stack otherwise.
"""

from __future__ import annotations

import functools

from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF

TILE_MAX = 4096
# The stand-in's band tile: 135 degree bands, two colours, a 40 px period
# along each axis (14.14 px per band measured across the bands).
BAND_TILE = 40


def tile_rects(width: int, height: int,
               tile: int = TILE_MAX) -> list[tuple[int, int, int, int]]:
    """``(x, y, w, h)`` of each tile of a ``width`` x ``height`` raster, row
    by row, left to right; one rectangle when it fits."""
    width, height, tile = int(width), int(height), max(1, int(tile))
    if width <= 0 or height <= 0:
        return []
    return [(x, y, min(tile, width - x), min(tile, height - y))
            for y in range(0, height, tile) for x in range(0, width, tile)]


def page_id(serial: int, page: int, width: int, height: int, tile: int) -> str:
    return f"{int(serial)}/{int(page)}/{int(width)}/{int(height)}/{int(tile)}"


def parse_page_id(text: str) -> tuple[int, int, int, int, int] | None:
    """The five numbers of a page id; None when malformed."""
    parts = str(text).split("/")
    if len(parts) != 5 or not all(part.isdigit() for part in parts):
        return None
    serial, page, width, height, tile = (int(part) for part in parts)
    if width <= 0 or height <= 0:
        return None
    return serial, page, width, height, tile


@functools.lru_cache(maxsize=1)
def blank() -> QImage:
    """A 1x1 transparent image: what a page id that finds nothing gets."""
    image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    return image


def cut(image: QImage | None, width: int, height: int, tile_index: int) -> QImage:
    """Tile ``tile_index`` of ``image``, a raster of ``width`` x ``height``:
    the image itself when it is one tile; :func:`blank` when the image is
    missing, of another size or the index is out of range."""
    if image is None or image.isNull() or (image.width(), image.height()) != (width, height):
        return blank()
    rects = tile_rects(width, height)
    if not 0 <= tile_index < len(rects):
        return blank()
    if len(rects) == 1:
        return image
    x, y, w, h = rects[tile_index]
    return image.copy(QRect(x, y, w, h))


@functools.lru_cache(maxsize=8)
def band_tile(first: str, second: str) -> QImage:
    """The stand-in's 40 x 40 band tile in two colours (``"#rrggbb"`` or
    names); it tiles without a seam."""
    size = BAND_TILE
    half = size / 2
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(QColor(second))
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(first))
        # The first colour where (x + y) mod 40 < 20, drawn at offsets
        # around the tile so its edges meet the next tile's.
        for k in (-size, 0, size, 2 * size):
            painter.drawPolygon(QPolygonF([QPointF(k, 0), QPointF(k + half, 0),
                                           QPointF(k + half - size, size),
                                           QPointF(k - size, size)]))
    finally:
        painter.end()
    return image
