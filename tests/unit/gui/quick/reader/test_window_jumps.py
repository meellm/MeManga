"""The page window's jumps (the slider and go to page): a paged view at
its reading corner, out of a panel; the strip with a page's top at the
top of the view, its pages asked for once (the widget reader's
``_jump_to_unit`` and ``TestJumpsNeverRead``)."""

from __future__ import annotations

import pytest

from memanga.gui.quick.reader.layout import Anchor
from memanga.gui.quick.reader.position import Saved

from .page_fakes import pages
from .test_window import Strip, key

SINGLE = {"mode": "single"}
PAGE = 1080  # an 800 x 1200 page in the strip's column


@pytest.fixture
def window_of(qapp):
    made = []

    def make(options=None, saved=None):
        made.append(Strip(pages(40), options=options, saved=saved))
        return made[-1]

    yield make
    for each in made:
        each.window.shutdown()


# S58-4
def test_jump_to_view(window_of):
    s = window_of(SINGLE)
    window = s.window
    assert window.jump_to_view(5) is True
    assert window.view_at() == 5 and s.places[-1] == (0.0, 0.0)
    assert window.jump_to_view(5) is False  # the current view
    assert window.jump_to_view(99) is True and window.view_at() == 39


# S58-4 (TestJumpsNeverRead::test_a_jump_leaves_the_end_panel)
def test_a_jump_leaves_the_end_panel(window_of):
    s = window_of(SINGLE)
    window = s.window
    window.go_to_view(39)
    window.set_boundary("end")
    assert window.jump_to_view(10) is True
    assert window.boundary is None and window.view_at() == 10
    assert [row[1] for row in window.rows()] == [10]


def test_the_strip_has_no_view_jump(window_of):
    window = window_of().window
    assert window.jump_to_view(3) is False and window.y == 0


# S58-5 (test_continuous_jump_puts_the_page_top_at_the_top)
def test_continuous_jump_puts_the_page_top_at_the_top(window_of):
    s = window_of()
    window = s.window
    since = len(s.loader.requests)
    assert window.jump_to_page(10) is True
    assert window.y == pytest.approx(10 * PAGE)
    assert s.places[-1] == (0.0, pytest.approx(10 * PAGE))
    assert window.dominant_page() == 10
    assert key(10) in s.new_requests(since)
    # The view's report of the move asks for nothing more.
    count = len(s.loader.requests)
    window.scrolled(0.0, window.y)
    assert len(s.loader.requests) == count
    assert window.jump_to_page(10) is False
    assert window.jump_to_page(99) is True  # clamped to the last page
    assert window.y == pytest.approx(39 * PAGE) and window.dominant_page() == 39
    assert window.y < window.maximum()  # its top fits: no clamp to the end
    assert window.jump_to_view(0) is False


def test_a_jump_in_a_paged_layout_is_no_page_jump(window_of):
    window = window_of(SINGLE).window
    assert window.jump_to_page(3) is False and window.view_at() == 0


# S58-5: a saved place still waiting is dropped
def test_a_jump_drops_a_saved_place_still_waiting(window_of):
    window = window_of().window
    window._start = Saved(anchor=Anchor(12, 0.4))  # still waiting for its page
    window.restoring = True
    assert window.dominant_page() == 12
    assert window.jump_to_page(3) is True
    assert window.restoring is False and window._start is None
    assert window.anchor().page == 3 and window.dominant_page() == 3
