"""The paged layouts' geometry (the widget reader's ``TestPagedFit``, the
spread grouping and ``TestDirection``'s pair): views, fitted sizes, the
pages' places, the reading corner and the centre a relayout keeps."""

from __future__ import annotations

import pytest

from memanga.gui.quick.reader import paged

VIEWPORT = (1100, 696)  # the body of a 1100 x 750 window
PAGE = (800, 1200)
WIDE = (1600, 1200)


# 4
def test_views():
    assert paged.views_for([PAGE] * 3, "single", True) == [(0, 0), (1, 1), (2, 2)]
    assert paged.views_for([PAGE] * 5, "double", True) == [(0, 0), (1, 2), (3, 4)]
    assert paged.views_for([PAGE] * 5, "double", False) == [(0, 1), (2, 3), (4, 4)]
    # A wide page is alone, and so is the page before it.
    sizes = [PAGE, PAGE, WIDE, PAGE, PAGE]
    assert paged.views_for(sizes, "double", True) == [(0, 0), (1, 1), (2, 2), (3, 4)]
    # keep_start begins a view.
    assert paged.views_for([PAGE] * 6, "double", False, keep_start=1) == [
        (0, 0), (1, 2), (3, 4), (5, 5)]


# 5
def test_single_page_fits_the_window_without_scrolling():
    geometry = paged.lay_out([PAGE], (0, 0), VIEWPORT, "page", "rtl")
    assert geometry.sizes == {0: (440, 660)}
    assert geometry.places == {0: (330, 18)}
    assert (geometry.content_width, geometry.content_height) == VIEWPORT
    assert paged.PAGED_PADDING == 18


# 6
def test_the_fits():
    width = paged.lay_out([PAGE], (0, 0), VIEWPORT, "width", "ltr")
    assert width.sizes[0] == (1064, 1596)
    assert (width.content_width, width.content_height) == (1100, 1632)
    assert width.places[0] == (18, 18)
    assert paged.lay_out([PAGE], (0, 0), VIEWPORT, "height", "ltr").sizes[0][1] == 660
    assert paged.lay_out([PAGE], (0, 0), VIEWPORT, "original", "ltr").sizes[0] == PAGE
    # A small page is enlarged at most twice.
    assert paged.lay_out([(100, 150)], (0, 0), VIEWPORT, "page", "ltr").sizes[0] == (200, 300)


# 7
def test_rtl_pair_puts_the_lower_page_on_the_right():
    rtl = paged.lay_out([PAGE, PAGE], (0, 1), VIEWPORT, "page", "rtl")
    assert rtl.sizes == {0: (440, 660), 1: (440, 660)}
    assert rtl.places == {0: (550, 18), 1: (110, 18)}
    ltr = paged.lay_out([PAGE, PAGE], (0, 1), VIEWPORT, "page", "ltr")
    assert ltr.places == {0: (110, 18), 1: (550, 18)}
    # Pages of different heights share the lower one's height.
    mixed = paged.lay_out([PAGE, (800, 1000)], (0, 1), VIEWPORT, "page", "ltr")
    assert mixed.sizes[0][1] == mixed.sizes[1][1] == 660
    assert mixed.places[1][0] == mixed.places[0][0] + mixed.sizes[0][0]  # touching


# 8
def test_the_reading_corner():
    viewport = (600, 696)
    geometry = paged.lay_out([PAGE], (0, 0), viewport, "original", "ltr")
    assert (geometry.content_width, geometry.content_height) == (836, 1236)
    assert paged.reading_corner(geometry, viewport, "ltr") == (0, 0)
    assert paged.reading_corner(geometry, viewport, "rtl") == (236, 0)
    assert paged.reading_corner(geometry, viewport, "rtl", bottom=True) == (236, 540)


# 9
def test_the_centre_a_relayout_keeps():
    # An axis at its start stays there.
    centre = paged.capture_centre(0, 0, VIEWPORT, (1100, 1632))
    assert centre == (None, None)
    assert paged.restore_centre(centre, VIEWPORT, (1100, 3264)) == (0, 0)
    # The horizontal end stays the end.
    centre = paged.capture_centre(236, 100, (600, 696), (836, 1236))
    assert centre[0] == "end"
    assert paged.restore_centre(centre, (600, 696), (900, 1300))[0] == 300
    # A middle fraction comes back after the content doubles.
    centre = paged.capture_centre(0, 468, VIEWPORT, (1100, 1632))
    assert centre[1] == pytest.approx(0.5)
    y = paged.restore_centre(centre, VIEWPORT, (1100, 3264))[1]
    assert (y + 348) / 3264 == pytest.approx(0.5, abs=1 / 3264)
    # Clamped to the range.
    assert paged.restore_centre((0.99, 0.99), VIEWPORT, (1100, 1632)) == (0, 936)


# 10
def test_a_failed_pages_slot_widens_the_unit_and_stays_centred():
    geometry = paged.lay_out([(100, 150)], (0, 0), VIEWPORT, "page", "ltr",
                             minimums={0: (240, 96)})
    assert geometry.sizes[0] == (240, 300)
    assert geometry.places[0] == ((1100 - 240) // 2, (696 - 300) // 2)
