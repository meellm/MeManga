"""Page ids, tiles and the stand-in's band tile of the reader's page
images."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from memanga.gui.quick.providers import page_maths as pm

LIGHT, DARK = "#DDD6C4", "#D6CEBB"


def _covers(rects, width, height):
    area = sum(w * h for _x, _y, w, h in rects)
    cells = {(x, y) for x, y, _w, _h in rects}
    return area == width * height and len(cells) == len(rects)


# 5
@pytest.mark.parametrize(("width", "height", "count"), [
    (720, 1080, 1), (800, 9000, 3), (9000, 9000, 9), (4096, 4096, 1), (4097, 100, 2),
    (100, 4097, 2)])
def test_tile_rects(width, height, count):
    rects = pm.tile_rects(width, height)
    assert len(rects) == count
    assert _covers(rects, width, height)
    for x, y, w, h in rects:
        assert 0 < w <= pm.TILE_MAX and 0 < h <= pm.TILE_MAX
        assert x + w <= width and y + h <= height


def test_a_tall_raster_ends_in_a_short_tile():
    assert pm.tile_rects(800, 9000) == [(0, 0, 800, 4096), (0, 4096, 800, 4096),
                                        (0, 8192, 800, 808)]
    assert pm.tile_rects(0, 100) == []


# 6
def test_ids_round_trip():
    text = pm.page_id(3, 12, 720, 1080, 0)
    assert text == "3/12/720/1080/0"
    assert pm.parse_page_id(text) == (3, 12, 720, 1080, 0)


@pytest.mark.parametrize("text", ["", "3/12/720/1080", "3/12/720/1080/0/1", "a/1/1/1/0",
                                  "3/-1/720/1080/0", "3/1/0/1080/0", "3/1/720/0/0",
                                  "3/1/7.5/1080/0"])
def test_malformed_ids_are_none(text):
    assert pm.parse_page_id(text) is None


# 7
def test_cut(qapp_session):
    whole = QImage(720, 1080, QImage.Format.Format_RGB32)
    whole.fill(QColor("#102030"))
    assert pm.cut(whole, 720, 1080, 0) is whole
    tall = QImage(800, 9000, QImage.Format.Format_RGB32)
    tall.fill(QColor("#405060"))
    sizes = [(pm.cut(tall, 800, 9000, i).width(), pm.cut(tall, 800, 9000, i).height())
             for i in range(3)]
    assert sizes == [(800, 4096), (800, 4096), (800, 808)]
    assert pm.cut(tall, 800, 9000, 2).pixelColor(10, 10) == QColor("#405060")
    for wrong in (pm.cut(tall, 800, 9001, 0), pm.cut(tall, 800, 9000, 3),
                  pm.cut(tall, 800, 9000, -1), pm.cut(None, 800, 9000, 0),
                  pm.cut(QImage(), 800, 9000, 0)):
        assert (wrong.width(), wrong.height()) == (1, 1)


# 8
def _expected(x, y):
    """The first colour where (x + y) mod 40 < 20; None for the pixels
    beside a band edge (antialiased)."""
    phase = (x + y) % pm.BAND_TILE
    if phase in (0, 18, 19, 20, 38, 39):
        return None
    return QColor(LIGHT).rgb() if phase < 20 else QColor(DARK).rgb()


def test_band_tile_draws_135_degree_bands(qapp_session):
    tile = pm.band_tile(LIGHT, DARK)
    assert (tile.width(), tile.height()) == (pm.BAND_TILE, pm.BAND_TILE)
    assert not tile.hasAlphaChannel()
    first, second = QColor(LIGHT).rgb(), QColor(DARK).rgb()
    # Two points inside each band.
    for x, y in ((5, 4), (30, 15), (2, 1), (39, 2), (0, 5), (20, 25)):
        assert tile.pixel(x, y) == first, (x, y)
    for x, y in ((14, 14), (28, 3), (3, 28), (10, 20)):
        assert tile.pixel(x, y) == second, (x, y)


def test_band_tile_tiles_without_a_seam(qapp_session):
    tile = pm.band_tile(LIGHT, DARK)
    wide = QImage(2 * pm.BAND_TILE, pm.BAND_TILE, QImage.Format.Format_RGB32)
    painter = QPainter(wide)
    painter.drawImage(0, 0, tile)
    painter.drawImage(pm.BAND_TILE, 0, tile)
    painter.end()
    # Two tiles side by side are one run of bands: every pixel off a band
    # edge has the colour its diagonal says, across the seam too.
    for y in range(pm.BAND_TILE):
        for x in range(2 * pm.BAND_TILE):
            expected = _expected(x, y)
            if expected is not None:
                assert wide.pixel(x, y) == expected, (x, y)


def test_band_tiles_are_memoised_and_blank_is_transparent():
    assert pm.band_tile(LIGHT, DARK) is pm.band_tile(LIGHT, DARK)
    blank = pm.blank()
    assert (blank.width(), blank.height()) == (1, 1)
    assert blank.pixelColor(0, 0).alpha() == 0
