"""The page window's zoom (the widget reader's TestZoomInput,
TestRasterAndPreview zoom tests, TestAnchoredPosition and the strip's
height limit): a zoom lays out at once holding its pin, decodes nothing
while steps keep coming, and stays from chapter to chapter. The settle
timer's slot is called by the test; a fake clock times the gestures."""

from __future__ import annotations

import logging

import pytest

from memanga.gui.quick.reader.layout import Anchor, capture_anchor, resolve_anchor
from memanga.gui.quick.reader import paged
from memanga.gui.quick.reader.position import Saved
from memanga.gui.quick.reader.window import PREVIEW, SHARP

from .page_fakes import deliver, pages
from .test_window import HEIGHT, RASTER, STATE, TILES, WIDTH, Strip, key

SINGLE = {"mode": "single"}
DOUBLE = {"mode": "double"}
FITTED = (440, 660)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def zoomed(qapp):
    made = []

    def make(refs=None, **kw):
        made.append(Strip(refs if refs is not None else pages(40), clock=Clock(), **kw))
        return made[-1]

    yield make
    for each in made:
        each.window.shutdown()


def _settle(window):
    """The settle timer fires."""
    window._zoom_timer.stop()
    window._on_zoom_settled()


def _steps(window, count, cursor=None, gesture=False):
    for _ in range(count):
        assert window.step_zoom(+1, cursor, gesture=gesture) is True


def _strip_point(window, vx, vy):
    geometry = window.geometry
    anchor = capture_anchor(geometry.offsets, geometry.heights, window.y + vy)
    page = anchor.page
    across = (window.x + vx - geometry.x(page)) / geometry.sizes[page][0]
    return page, anchor.offset, across


def _paged_point(window, vx, vy):
    geometry = window.geometry
    cx, cy = window.x + vx, window.y + vy
    for page, (left, top) in geometry.places.items():
        width, height = geometry.sizes[page]
        if left <= cx < left + width and top <= cy < top + height:
            return page, (cx - left) / width, (cy - top) / height
    return None


# TestRasterAndPreview
def test_zooming_a_page_capped_at_natural_size_decodes_nothing(zoomed):
    s = zoomed(pages(40, 400, 600))
    for page, width, height in list(s.loader.requests):
        deliver(s.window, s.loader, (page, width, height))
    mark = len(s.loader.requests)
    _steps(s.window, 1)
    _settle(s.window)
    assert s.window.geometry.sizes[0] == (440, 660)
    assert s.new_requests(mark) == []
    assert s.row(0)[STATE] == SHARP


def test_zoom_burst_keeps_pixels_and_asks_once_after(zoomed):
    s = zoomed()
    for page in range(4):
        deliver(s.window, s.loader, key(page))
    mark = len(s.loader.requests)
    _steps(s.window, 5)
    assert s.window.zoom == pytest.approx(2.0)
    assert s.new_requests(mark) == []
    for row in s.window.rows():
        if row[1] in s.window.shown:
            assert row[STATE] == PREVIEW and row[TILES]
    _settle(s.window)
    asked = s.new_requests(mark)
    assert (0, 800, 1200) in asked  # page 0 at its natural size, the cap
    assert len(asked) == len(set(asked))


def test_no_request_while_zoom_settles_or_after_leaving(zoomed):
    s = zoomed()
    mark = len(s.loader.requests)
    _steps(s.window, 1)
    assert s.window._zoom_timer.isActive()
    s.window.close()
    assert not s.window._zoom_timer.isActive()
    s.window._on_zoom_settled()
    assert s.new_requests(mark) == []


# TestZoomInput
def test_wheel_zoom_keeps_the_strip_point_under_the_cursor(zoomed):
    s = zoomed()
    s.window.scrolled(0, 5000)
    cursor = (500.0, 300.0)
    before = _strip_point(s.window, *cursor)
    _steps(s.window, 1, cursor, gesture=True)
    first = s.window._gesture_pin[2]
    s.window._clock.now += 0.1
    _steps(s.window, 6, cursor, gesture=True)
    assert s.window.zoom == pytest.approx(3.0)
    assert s.window._gesture_pin[2] is first  # one pin for the gesture
    page, down, across = _strip_point(s.window, *cursor)
    width, height = s.window.geometry.sizes[page]
    assert page == before[0]
    assert abs(down - before[1]) * height <= 2
    assert abs(across - before[2]) * width <= 2
    assert s.places[-1] == (s.window.x, s.window.y)


def test_a_pause_or_a_move_starts_a_new_pin(zoomed):
    s = zoomed()
    _steps(s.window, 1, (500.0, 300.0), gesture=True)
    first = s.window._gesture_pin[2]
    s.window._clock.now += 0.5
    _steps(s.window, 1, (500.0, 300.0), gesture=True)
    assert s.window._gesture_pin[2] is not first
    second = s.window._gesture_pin[2]
    _steps(s.window, 1, (520.0, 300.0), gesture=True)
    assert s.window._gesture_pin[2] is not second


@pytest.mark.parametrize("options, turn", [(SINGLE, 0), (DOUBLE, 1)])
def test_wheel_zoom_keeps_the_page_point_under_the_cursor(zoomed, options, turn):
    s = zoomed(options=options)
    if turn:
        s.window.step(turn)  # a pair
    cursor = (600.0, 400.0)
    before = _paged_point(s.window, *cursor)
    _steps(s.window, 7, cursor, gesture=True)
    assert s.window.zoom == pytest.approx(3.0)
    page, across, down = _paged_point(s.window, *cursor)
    width, height = s.window.geometry.sizes[page]
    assert page == before[0]
    assert abs(across - before[1]) * width <= 2
    assert abs(down - before[2]) * height <= 2


def test_wheel_zoom_on_a_page_narrower_than_the_window_clamps(zoomed):
    s = zoomed(options=SINGLE)
    _steps(s.window, 1, (600.0, 400.0), gesture=True)
    maximum = paged.maximums(s.window.geometry, (WIDTH, HEIGHT))
    assert s.window.geometry.sizes[0] == (484, 726)
    assert s.window.x == 0
    assert 0 <= s.window.y <= maximum[1]


def test_keyboard_zoom_centres_a_strip_that_becomes_wider(zoomed):
    s = zoomed()
    s.window.scrolled(0, 3 * 1080 + 540)
    _steps(s.window, 5)
    assert s.window.content_width == 1440 + 32
    assert s.window.x == pytest.approx((1472 - WIDTH) / 2, abs=1)
    anchor = s.window.anchor()
    assert anchor.page == 3
    assert anchor.offset == pytest.approx(0.5, abs=1 / 2160)


def test_keyboard_zoom_keeps_the_horizontal_centre_of_a_wide_strip(zoomed):
    s = zoomed()
    _steps(s.window, 5)
    s.window.scrolled(50, s.window.y)
    centre = (50 + WIDTH / 2) / s.window.content_width
    anchor = s.window.anchor()
    _steps(s.window, 1)
    assert s.window.zoom == pytest.approx(2.5)
    after = (s.window.x + WIDTH / 2) / s.window.content_width
    assert after == pytest.approx(centre, abs=0.01)
    assert s.window.anchor().page == anchor.page


# TestAnchoredPosition
def test_zoom_keeps_the_page_and_offset_at_the_top(zoomed):
    s = zoomed()
    s.window.scrolled(0, 5 * 1080 + 270)
    _steps(s.window, 1)
    geometry = s.window.geometry
    assert geometry.heights[5] == 1188
    anchor = s.window.anchor()
    assert anchor.page == 5
    assert anchor.offset == pytest.approx(0.25, abs=1 / 1188)
    assert s.places[-1][1] == pytest.approx(
        resolve_anchor(geometry.offsets, geometry.heights, Anchor(5, 0.25)), abs=1)


def test_wheel_zoom_waits_for_a_pending_restore(zoomed):
    s = zoomed(viewport=None, saved=Saved(anchor=Anchor(5, 0.25)))
    assert s.window.set_zoom(1.1, (500.0, 300.0), gesture=True) is True
    assert s.window.geometry is None
    s.window.set_viewport(WIDTH, HEIGHT, 1.0)
    geometry = s.window.geometry
    assert geometry.heights[5] == 1188
    assert s.places[-1][1] == pytest.approx(
        resolve_anchor(geometry.offsets, geometry.heights, Anchor(5, 0.25)), abs=1)


def test_paged_zoom_never_blanks_the_view(zoomed):
    s = zoomed(options=SINGLE)
    deliver(s.window, s.loader, (0, *FITTED))
    _steps(s.window, 1)
    row = s.row(0)
    assert row[2:6] == ((1100 - 484) // 2, 18, 484, 726)
    assert row[STATE] == PREVIEW and row[TILES]


# TestSmartKeys::test_a_turned_page_starts_at_its_reading_corner (last lines)
def test_a_view_at_its_right_end_stays_there_after_a_keyboard_zoom(zoomed):
    s = zoomed(options=SINGLE)  # right to left
    _steps(s.window, 7)
    s.window.step(1)
    maximum = paged.maximums(s.window.geometry, (WIDTH, HEIGHT))[0]
    assert maximum > 0 and s.window.x == maximum
    _steps(s.window, 1)
    assert s.window.zoom == pytest.approx(4.0)
    assert s.window.x == paged.maximums(s.window.geometry, (WIDTH, HEIGHT))[0]


# TestToolbarControls
def test_zoom_in_stops_at_the_strip_height_limit(zoomed):
    # 8000 pages of 1080 px: 15,120,000 px at 175 %, 17,280,000 at 200 %.
    s = zoomed(pages(8000))
    assert s.window.zoom_top() == pytest.approx(1.75)
    while s.window.step_zoom(+1):
        pass
    assert s.window.zoom == pytest.approx(1.75)
    assert s.window.can_zoom() == (True, False)
    assert s.window.set_zoom(4.0) is False


def test_without_a_chapter_nothing_can_zoom(zoomed):
    s = zoomed(viewport=None)
    assert s.window.can_zoom() == (False, False)
    s.window.close()
    assert s.window.can_zoom() == (False, False)
    assert s.window.clamp(50, 50) == (0.0, 0.0)


def test_clamp_keeps_a_place_in_the_range(zoomed):
    s = zoomed()
    assert s.window.clamp(-10, 1e9) == (0.0, float(s.window.maximum()))
    _steps(s.window, 5)
    assert s.window.clamp(1e9, -5) == (float(1472 - WIDTH), 0.0)


def test_a_zoom_stays_through_another_chapter(zoomed):
    s = zoomed()
    _steps(s.window, 1)
    s.window.open(pages(10))
    assert s.window.zoom == pytest.approx(1.1)
    assert s.window.geometry.sizes[0] == (792, 1188)
    assert not s.window._zoom_timer.isActive()
    assert s.loader.requests[-1][1:] == (792, 1188)


def test_the_settle_never_raises(zoomed, monkeypatch, caplog):
    s = zoomed()

    def broken():
        raise RuntimeError("no update")

    monkeypatch.setattr(s.window, "_update", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        s.window._on_zoom_settled()
    assert any("after a zoom" in r.getMessage() for r in caplog.records)


def test_the_raster_follows_the_zoom_up_to_the_natural_size(zoomed):
    s = zoomed()
    assert s.window.rasters[0] == RASTER
    _steps(s.window, 1)
    assert s.window.rasters[0] == (792, 1188)
    _steps(s.window, 1)
    assert s.window.rasters[0] == (800, 1200)
