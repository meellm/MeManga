"""The zoom's label, steps and pins (no Qt): a point pinned at one zoom
is under the same view point at another (the widget reader's
test_reader_layout pins)."""

from __future__ import annotations

import pytest

from memanga.gui.pages.reader_layout import capture_anchor
from memanga.gui.quick.reader import paged
from memanga.gui.quick.reader import zoom
from memanga.gui.quick.reader.strip import lay_out

SIZES = [(800, 1200)] * 10
VIEW = (1100, 696)


# 1
def test_label():
    assert (zoom.label(1.0), zoom.label(0.67), zoom.label(4.0)) == ("100%", "67%", "400%")
    assert zoom.label(1.1) == "110%"


# 2
def test_can_step():
    assert zoom.can_step(0.5, 4.0) == (False, True)
    assert zoom.can_step(4.0, 4.0) == (True, False)
    assert zoom.can_step(2.0, 2.0) == (True, False)
    assert zoom.can_step(1.0, 4.0) == (True, True)


def _strip_point(geometry, x, y, vx, vy):
    """(page, fraction down it, fraction across it) under (vx, vy)."""
    anchor = capture_anchor(geometry.offsets, geometry.heights, y + vy)
    page = anchor.page
    return page, anchor.offset, (x + vx - geometry.x(page)) / geometry.sizes[page][0]


# 3
def test_a_strip_pin_keeps_the_page_point_under_the_pointer():
    before = lay_out(SIZES, VIEW[0])
    x, y, vx, vy = 0.0, 3000.0, 500.0, 200.0
    pin = zoom.capture_strip(before, x, y, vx, vy, 1.0)
    page, down, across = _strip_point(before, x, y, vx, vy)
    after = lay_out(SIZES, VIEW[0], zoom=2.0)
    x2, y2 = zoom.place_strip(after, pin, 2.0, VIEW)
    page2, down2, across2 = _strip_point(after, x2, y2, vx, vy)
    width, height = after.sizes[page]
    assert page2 == page
    assert abs(down2 - down) * height <= 1
    assert abs(across2 - across) * width <= 1


def test_a_strip_without_pages_has_no_pin():
    assert zoom.capture_strip(lay_out([], VIEW[0]), 0, 0, 10, 10, 1.0) is None


def _paged_point(geometry, x, y, vx, vy):
    cx, cy = x + vx, y + vy
    for page, (left, top) in geometry.places.items():
        width, height = geometry.sizes[page]
        if left <= cx < left + width and top <= cy < top + height:
            return page, (cx - left) / width, (cy - top) / height
    return None


# 4
@pytest.mark.parametrize("view", [(0, 0), (1, 2)])
def test_a_paged_pin_keeps_the_page_point_under_the_pointer(view):
    before = paged.lay_out(SIZES, view, VIEW, "page", "rtl")
    vx, vy = 600.0, 400.0
    pin = zoom.capture_paged(before, 0, 0, vx, vy, 1.0)
    page, across, down = _paged_point(before, 0, 0, vx, vy)
    after = paged.lay_out(SIZES, view, VIEW, "page", "rtl", zoom=3.0)
    x, y = zoom.place_paged(after, pin, 3.0, VIEW)
    page2, across2, down2 = _paged_point(after, x, y, vx, vy)
    width, height = after.sizes[page]
    assert page2 == page
    assert abs(across2 - across) * width <= 1
    assert abs(down2 - down) * height <= 1


def test_a_page_narrower_than_the_view_stays_at_the_left_edge():
    before = paged.lay_out(SIZES, (0, 0), VIEW, "page", "rtl")
    pin = zoom.capture_paged(before, 0, 0, 600, 400, 1.0)
    after = paged.lay_out(SIZES, (0, 0), VIEW, "page", "rtl", zoom=1.1)
    x, y = zoom.place_paged(after, pin, 1.1, VIEW)
    assert x == 0
    assert 0 <= y <= after.content_height - VIEW[1]


# 5
def test_the_horizontal_centre_round_trips():
    fraction = zoom.h_centre(50, 1100, 1472)
    assert fraction == pytest.approx((50 + 550) / 1472)
    assert zoom.place_h_centre(fraction, 1100, 1472) == pytest.approx(50, abs=1)
    assert zoom.place_h_centre(0.5, 1100, 1472) == pytest.approx((1472 - 1100) / 2, abs=1)
    assert zoom.place_h_centre(0.5, 1100, 1100) == 0
    assert zoom.h_centre(0, 1100, 0) is None
