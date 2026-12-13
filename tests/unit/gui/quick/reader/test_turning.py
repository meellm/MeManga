"""The reading moves of the keys and the pointer on a real page window
(the widget reader's ``TestSmartKeys``, ``TestPagedBoundary`` held keys
and ``TestContinuousBoundary`` page keys). ``move`` applies the place
as the strip would after a user's move."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.gui.quick.reader.turning import (ARM_WINDOW_S, CROSS_DWELL_S, KEY, POINTER,
                                              REPEAT, Book, Turning, half_step, smart_step)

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


# ── S57: the chapter's edges ────────────────────────────────────────

class FakeBook(Book):
    """A chapter with neighbours, a clock the test moves and a record of
    what the turns asked."""

    def __init__(self, window, previous="11", following="13"):
        self.window = window
        self.previous, self.following = previous, following
        self.marked = False
        self.clock = 100.0
        self.calls = []

    def read(self):
        return self.marked

    def finish(self):
        view = self.window.views[self.window.view_at()]
        if max(view) >= len(self.window.pages) - 1 and not self.marked:
            self.marked = True
            self.calls.append("marked")

    def forward_at_end(self):
        if not self.marked and self.window.strip_read():
            self.marked = True
            self.calls.append("marked")

    def neighbour(self, direction):
        return self.following if direction > 0 else self.previous

    def cross(self, direction):
        chapter = self.neighbour(direction)
        if chapter is not None:
            self.calls.append(("cross", chapter))

    def arm(self, chapter):
        self.calls.append(("arm", chapter))

    def disarm(self):
        self.calls.append("disarm")

    def now(self):
        return self.clock


@pytest.fixture
def booked(reading):
    def make(options=None, **neighbours):
        r = reading(options)
        r.book = FakeBook(r.window, **neighbours)
        r.turning = Turning(r.window, r.turning._move, r.turning._turned, r.book)
        return r
    return make


def _crossings(book):
    return [call for call in book.calls if isinstance(call, tuple) and call[0] == "cross"]


# S57-6 (TestPagedBoundary::test_end_panel_then_a_calm_second_press_crosses)
def test_end_panel_then_a_calm_second_press_crosses(booked):
    r = booked(SINGLE)
    window, turning, book = r.window, r.turning, r.book
    window.go_to_view(38)
    assert turning.page_step(+1, KEY) is True  # arrives on the last view: marked
    assert book.calls == ["marked"] and window.boundary is None
    assert turning.page_step(+1, KEY) is True  # the end panel
    assert window.boundary == "end" and window.view_at() == 39
    assert window.rows() == [] and (window.content_width, window.content_height) == (WIDTH, HEIGHT)
    book.clock += 0.2
    assert turning.page_step(+1, KEY) is False
    assert _crossings(book) == []
    book.clock += 0.3
    turning.page_step(+1, KEY)
    assert _crossings(book) == [("cross", "13")]
    assert turning.page_step(-1, KEY) is True  # back to the last view
    assert window.boundary is None and window.view_at() == 39 and window.rows()


def test_the_end_panel_waits_for_the_chapter_to_be_read(booked):
    r = booked(SINGLE)
    window, turning, book = r.window, r.turning, r.book
    window.go_to_view(39)  # a restored last view, not read yet
    book.calls.clear()
    assert turning.page_step(+1, KEY) is True  # the first forward marks, then the panel
    assert book.calls == ["marked"] and window.boundary == "end"


# S57-6 (test_restored_unread_last_view_marks_on_the_first_forward)
def test_restored_unread_last_view_marks_on_the_first_forward(booked):
    r = booked(SINGLE)
    window, turning, book = r.window, r.turning, r.book
    window.go_to_view(39)
    assert book.marked is False  # a jump never marks
    turning.page_step(+1, REPEAT)  # a held key marks but shows no panel
    assert book.marked is True and window.boundary is None


# S57-6 (test_backward_at_the_start_opens_the_previous_at_its_place)
def test_backward_at_the_start_shows_the_start_panel_and_crosses(booked):
    r = booked(SINGLE)
    window, turning, book = r.window, r.turning, r.book
    assert turning.page_step(-1, KEY) is True
    assert window.boundary == "start"
    book.clock += 0.5
    assert turning.page_step(-1, KEY) is False
    assert _crossings(book) == [("cross", "11")]
    r2 = booked(SINGLE, previous=None)
    assert r2.turning.page_step(-1, KEY) is False  # no previous chapter: no panel
    assert r2.window.boundary is None


# S57-6 (test_start_panel_leaves_forward_to_the_first_view)
def test_start_panel_leaves_forward_to_the_first_view(booked):
    r = booked(TALL)
    window, turning = r.window, r.turning
    turning.page_step(-1, KEY)
    assert window.boundary == "start" and window.y == 0
    assert turning.page_step(+1, KEY) is True
    assert window.boundary is None and window.view_at() == 0 and window.y == 0


# S57-6 (test_held_keys_stop_at_the_first_and_last_view, now with neighbours)
def test_held_keys_show_no_panel(booked):
    r = booked(SINGLE)
    window, turning, book = r.window, r.turning, r.book
    assert turning.page_step(-1, REPEAT) is False and window.boundary is None
    window.go_to_view(39)
    book.marked = True
    assert turning.page_step(+1, REPEAT) is False and window.boundary is None


# S57-6 (test_home_and_end_leave_a_panel_and_never_show_one)
def test_home_and_end_leave_a_panel_and_never_show_one(booked):
    r = booked(SINGLE)
    window, turning, book = r.window, r.turning, r.book
    assert turning.view(True) is True
    assert book.marked is True and window.boundary is None
    assert turning.view(True) is False and window.boundary is None
    turning.page_step(+1, KEY)
    assert window.boundary == "end"
    assert turning.view(True) is True  # the current view, out of the panel
    assert window.boundary is None and window.view_at() == 39
    turning.page_step(+1, KEY)
    assert turning.view(False) is True
    assert window.boundary is None and window.view_at() == 0


# S57-7 (TestClicks::test_zone_clicks_show_the_panel_and_never_cross)
def test_pointer_turns_show_the_panel_and_never_cross(booked):
    r = booked(SINGLE)
    window, turning, book = r.window, r.turning, r.book
    window.go_to_view(39)
    book.marked = True
    assert turning.page_step(+1, POINTER) is True
    assert window.boundary == "end"
    book.clock += 5
    assert turning.page_step(+1, POINTER) is False
    assert _crossings(book) == []
    assert turning.page_step(-1, POINTER) is True
    assert window.boundary is None


# S57-8 (TestSmartKeys: Space on a panel turns)
def test_space_on_a_panel_turns(booked):
    r = booked(TALL)
    window, turning, book = r.window, r.turning, r.book
    window.go_to_view(39)
    book.marked = True
    turning.page_step(+1, KEY)
    assert window.boundary == "end" and window.maximum() == 0
    book.clock += 1
    turning.smart_page(+1, KEY)
    assert _crossings(book) == [("cross", "13")]
    assert turning.smart_page(-1, KEY) is True  # leaves to the bottom of the last view
    assert window.boundary is None and window.y == pytest.approx(window.maximum())


def _arms(book):
    return [call for call in book.calls if isinstance(call, tuple) and call[0] == "arm"]


# S57-9 (TestContinuousBoundary::test_press_again_at_the_bottom_crosses)
def test_press_again_at_the_bottom_crosses(booked):
    r = booked()
    window, turning, book = r.window, r.turning, r.book
    assert turning.edge(True) is True
    assert book.marked is True and _arms(book) == []  # End marks, never arms
    turning.screen(+1, KEY)
    assert _arms(book) == [("arm", "13")]
    book.clock += 0.2
    turning.screen(+1, KEY)
    assert _crossings(book) == [] and turning.armed_at is not None  # too soon
    book.clock += 0.3
    turning.screen(+1, KEY)
    assert _crossings(book) == [("cross", "13")] and turning.armed_at is None


# S57-9 (test_arming_is_dropped: late, back)
def test_arming_is_dropped_when_late_or_by_a_back_key(booked):
    r = booked()
    turning, book = r.turning, r.book
    turning.edge(True)
    turning.half(+1, KEY)
    assert _arms(book) == [("arm", "13")]
    book.clock += 3.1
    turning.half(+1, KEY)  # too late: arms again
    assert _arms(book) == [("arm", "13")] * 2 and _crossings(book) == []
    turning.screen(-1, KEY)
    assert turning.armed_at is None and "disarm" in book.calls


# S57-9 (test_held_keys_end_and_wheel_never_arm_or_cross)
def test_held_keys_and_end_never_arm(booked):
    r = booked()
    turning, book = r.turning, r.book
    turning.edge(True)
    turning.screen(+1, REPEAT)
    turning.half(+1, REPEAT)
    turning.edge(True)
    assert _arms(book) == [] and _crossings(book) == []


def test_no_arming_without_a_next_chapter_or_unread(booked):
    r = booked(following=None)
    r.turning.edge(True)
    r.turning.screen(+1, KEY)
    assert r.book.marked is True and _arms(r.book) == []
    r = booked()
    r.book.forward_at_end = lambda: None  # the chapter is never read
    r.turning.edge(True)
    r.turning.screen(+1, KEY)
    assert r.book.marked is False and _arms(r.book) == []


def test_the_dwell_and_window_constants():
    assert (CROSS_DWELL_S, ARM_WINDOW_S) == (0.4, 3.0)
