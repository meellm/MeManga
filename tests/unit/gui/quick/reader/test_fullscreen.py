"""The fullscreen bars and cursor as values (the widget reader's
``_fs_tick``): the edge band, the pause before the bars hide, a pointer
over a shown bar, the pins, and the cursor's rest. A clock the test
moves; no Qt."""

from __future__ import annotations

from memanga.gui.quick.reader import fullscreen
from memanga.gui.quick.reader.fullscreen import Bars

HEIGHT = 750.0
MIDDLE = 300.0


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _bars(pinned=False):
    clock = Clock()
    bars = Bars(clock)
    bars.enter(pinned)
    return bars, clock


def _at(bars, y, inside=True, x=500.0):
    bars.pointer(x, y, inside, HEIGHT)
    bars.tick(False, held=False)


def test_the_widget_values():
    assert (fullscreen.POLL_MS, fullscreen.EDGE_PX) == (100, 48)
    assert (fullscreen.BARS_HIDE_S, fullscreen.CURSOR_HIDE_S) == (1.5, 2.5)
    assert (fullscreen.TOP_BAR_PX, fullscreen.BOTTOM_BAR_PX) == (54, 46)
    assert fullscreen.NOTICE == "Fullscreen. Esc to leave."


# S60-1
def test_bars_start_hidden_and_pinned_bars_start_shown():
    bars, _clock = _bars()
    assert bars.shown is False and bars.cursor_hidden is False
    bars, _clock = _bars(pinned=True)
    assert bars.shown is True


# S60-2
def test_edges_show_and_a_pause_hides():
    for y, shown in ((47, True), (HEIGHT - 48, True), (48, False), (HEIGHT - 49, False)):
        bars, _clock = _bars()
        _at(bars, y)
        assert bars.shown is shown, y
    bars, clock = _bars()
    _at(bars, 10)  # at 100 s
    assert bars.shown is True
    clock.now = 100.5
    _at(bars, MIDDLE)  # out of the band: the wait counts from the last want
    clock.now = 101.4
    bars.tick(False, held=False)
    assert bars.shown is True
    clock.now = 101.5
    bars.tick(False, held=False)
    assert bars.shown is False


# S60-3
def test_a_pointer_over_a_shown_bar_keeps_it():
    bars, clock = _bars()
    _at(bars, 10)
    _at(bars, 50)  # in the top bar, out of the band
    clock.now = 103
    bars.tick(False, held=False)
    assert bars.shown is True
    bars, clock = _bars()
    _at(bars, 50)  # hidden bars: the bar's place shows nothing
    assert bars.shown is False


# S60-4
def test_pinned_bars_never_hide():
    bars, clock = _bars()
    _at(bars, MIDDLE)
    for second in range(1, 6):
        clock.now = 100 + second
        bars.tick(True, held=False)
        assert bars.shown is True


def test_unpinning_starts_the_wait():
    bars, clock = _bars()
    _at(bars, MIDDLE)
    clock.now = 110
    bars.tick(True, held=False)
    clock.now = 111.4
    bars.tick(False, held=False)
    assert bars.shown is True
    clock.now = 111.5
    bars.tick(False, held=False)
    assert bars.shown is False


# S60-5
def test_a_pointer_outside_the_window_wants_nothing():
    bars, clock = _bars()
    _at(bars, 10, inside=False)
    assert bars.shown is False
    clock.now = 105
    bars.tick(False, held=False)
    assert bars.cursor_hidden is False  # no cursor to hide outside


# S60-6
def test_hides_after_a_rest_and_returns_on_a_move():
    bars, clock = _bars()
    _at(bars, MIDDLE)
    clock.now = 102.4
    bars.tick(False, held=False)
    assert bars.cursor_hidden is False
    clock.now = 102.5
    bars.tick(False, held=False)
    assert bars.cursor_hidden is True
    bars.pointer(500, MIDDLE, True, HEIGHT)  # the same place: still resting
    bars.tick(False, held=False)
    assert bars.cursor_hidden is True
    bars.pointer(501, MIDDLE, True, HEIGHT)
    assert bars.cursor_hidden is False  # at once, before a tick
    clock.now = 104.9
    bars.tick(False, held=False)
    assert bars.cursor_hidden is False  # the rest started again


# S60-7
def test_never_over_a_bar_pinned_or_held():
    bars, clock = _bars()
    _at(bars, 10)
    _at(bars, 50)  # over the shown top bar
    clock.now = 103
    bars.tick(False, held=False)
    assert bars.cursor_hidden is False
    for pinned, held in ((True, False), (False, True)):
        bars, clock = _bars()
        _at(bars, MIDDLE)
        clock.now = 103
        bars.tick(pinned, held=held)
        assert bars.cursor_hidden is False, (pinned, held)
        bars.tick(False, held=False)
        assert bars.cursor_hidden is True


# S60-8
def test_a_press_counts_as_activity():
    bars, clock = _bars()
    _at(bars, MIDDLE)
    clock.now = 103
    bars.tick(False, held=False)
    assert bars.cursor_hidden is True
    bars.activity()
    assert bars.cursor_hidden is False
    clock.now = 105.4
    bars.tick(False, held=False)
    assert bars.cursor_hidden is False


# S60-9
def test_leave_shows_the_cursor_and_drops_the_bars():
    bars, clock = _bars()
    _at(bars, 10)
    clock.now = 103
    _at(bars, MIDDLE)
    clock.now = 106
    bars.tick(True, held=False)
    bars.tick(False, held=False)
    assert bars.shown is True and bars.cursor_hidden is True
    bars.leave()
    assert bars.shown is False and bars.cursor_hidden is False
