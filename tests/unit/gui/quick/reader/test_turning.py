"""The reading moves of the keys and the pointer on a real page window
(the widget reader's ``TestSmartKeys``, ``TestPagedBoundary`` held keys
and ``TestContinuousBoundary`` page keys). ``move`` applies the place
as the strip would after a user's move."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.gui.quick.reader.turning import (KEY, POINTER, REPEAT, Turning, half_step,
                                              smart_step)

from .page_fakes import pages
from .test_window import HEIGHT, WIDTH, Strip

SINGLE = {"mode": "single"}
TALL = {"mode": "single", "fit": "width"}  # 1064 x 1596 in a 1100 x 696 view


@pytest.fixture
def reading(qapp):
    made = []

    def make(options=None):
        s = Strip(pages(40), options=options)
        window, turns = s.window, []

        def move(x, y):
            x, y = window.clamp(x, y)
            if abs(x - window.x) < 0.5 and abs(y - window.y) < 0.5:
                return False
            window.scrolled(x, y, by_user=True)
            return True

        made.append(window)
        return SimpleNamespace(window=window, turns=turns,
                               turning=Turning(window, move,
                                               lambda: turns.append(window.view_at())))

    yield make
    for window in made:
        window.shutdown()


def test_the_steps():
    assert smart_step(HEIGHT) == 591
    assert smart_step(10) == 40
    assert half_step(HEIGHT) == 348
    assert half_step(50) == 40


# S56-6 (TestSmartKeys::test_space_scrolls_the_page_then_turns)
def test_space_scrolls_the_page_then_turns(reading):
    r = reading(TALL)
    window, turning = r.window, r.turning
    assert window.maximum() == pytest.approx(936)
    assert turning.smart_page(+1, KEY) is True
    assert window.view_at() == 0 and window.y == pytest.approx(591)
    assert turning.smart_page(+1, KEY) is True  # Page Down to the bottom
    assert window.view_at() == 0 and window.y == pytest.approx(936)
    assert turning.inside(+1) is False
    assert turning.inside(+1) is False  # Down never turns
    assert window.view_at() == 0
    assert turning.smart_page(+1, KEY) is True
    assert window.view_at() == 1 and window.y == pytest.approx(0)
    assert turning.inside(-1) is False  # Up never turns
    assert window.view_at() == 1
    assert turning.smart_page(-1, KEY) is True  # back lands at the bottom
    assert window.view_at() == 0 and window.y == pytest.approx(936)
    assert turning.smart_page(-1, KEY) is True
    assert window.y == pytest.approx(936 - 591)
    assert r.turns == [1, 0]


# S56-7 (TestPagedBoundary::test_held_keys_stop_at_the_first_and_last_view)
def test_held_keys_stop_at_the_first_and_last_view(reading):
    r = reading(SINGLE)
    window, turning = r.window, r.turning
    assert turning.page_step(-1, REPEAT) is False
    assert turning.smart_page(-1, REPEAT) is False
    window.go_to_view(38)
    assert turning.page_step(+1, REPEAT) is True
    assert window.view_at() == 39
    assert turning.page_step(+1, REPEAT) is False
    assert turning.smart_page(+1, REPEAT) is False
    assert turning.page_step(+1, POINTER) is False
    assert window.view_at() == 39 and r.turns == [39]


# S56-8 (TestContinuousBoundary::test_page_keys_move_most_of_a_screen_and_arrows_stay)
def test_page_keys_move_most_of_a_screen_and_arrows_stay(reading):
    r = reading()
    window, turning = r.window, r.turning
    assert turning.screen(+1, KEY) is True
    assert turning.screen(+1, KEY) is True
    assert window.y == pytest.approx(2 * 591)
    assert turning.screen(-1, KEY) is True
    assert window.y == pytest.approx(591)
    assert window.max_x() == 0
    assert turning.pan(+1) is False and turning.pan(-1) is False  # the strip fits
    assert window.x == 0
    window.set_zoom(2.0)
    assert window.content_width == 1440 + 32 and window.max_x() == pytest.approx(1472 - WIDTH)
    start = window.x
    assert turning.pan(+1) is True
    assert window.x == pytest.approx(min(1472 - WIDTH, start + WIDTH // 2))
    assert turning.pan(-1) is True
    assert window.x == pytest.approx(max(0, window.max_x() - WIDTH // 2))
    assert r.turns == []  # the strip never turns
    assert turning.page_step(+1) is False and turning.smart_page(+1, KEY) is False


# S56-9
def test_edges_and_half_steps(reading):
    r = reading()
    window, turning = r.window, r.turning
    assert turning.edge(True) is True
    assert window.y == pytest.approx(window.maximum())
    assert turning.edge(True) is False
    assert turning.edge(False) is True
    assert window.y == 0
    assert turning.half(+1, KEY) is True
    assert window.y == pytest.approx(348)
    assert turning.half(-1, REPEAT) is True
    assert window.y == 0
    assert turning.half(-1, KEY) is False


# S56-10
def test_first_and_last_view(reading):
    r = reading(SINGLE)
    window, turning = r.window, r.turning
    window.go_to_view(20)
    assert turning.view(True) is True
    assert window.view_at() == 39
    assert turning.view(True) is False
    assert turning.view(False) is True
    assert window.view_at() == 0
    assert turning.view(False) is False
    assert r.turns == [39, 0]
