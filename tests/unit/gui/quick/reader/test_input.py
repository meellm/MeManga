"""The reader's input as values: wheel distances, the Ctrl+wheel
counter, the pinch and the pan (the widget reader's TestZoomInput
counting), the key map, the click zones and the paged wheel
(``TestPagedWheel``)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from memanga.gui.quick.reader.input import (HELD_GAP_S, NEVER_HELD, HeldKeys, PagedWheel, Pan,
                                            Pinch, ZoomWheel, key_action, wheel_pixels, zone)
from memanga.gui.quick.reader.turning import KEY, REPEAT


# 6
def test_wheel_pixels():
    assert wheel_pixels(120, 0, 3) == pytest.approx(60)
    assert wheel_pixels(-60, 0, 3) == pytest.approx(-30)
    assert wheel_pixels(120, 37, 3) == pytest.approx(37)
    assert wheel_pixels(120, 0, 0) == pytest.approx(20)  # at least one line


# 7
def test_ctrl_wheel_counts_whole_notches():
    wheel = ZoomWheel()
    assert wheel.steps(60, 0.0) == 0
    assert wheel.steps(60, 0.1) == 1
    wheel.reset()
    assert wheel.steps(60, 1.0) == 0
    assert wheel.steps(60, 1.5) == 0  # after a pause the count restarts
    assert wheel.steps(120, 3.0) == 1
    assert wheel.steps(-120, 3.1) == -1  # the other way restarts it too
    assert wheel.steps(240, 5.0) == 2


# 8
def test_pinch_takes_the_nearest_rung_of_its_start():
    pinch = Pinch()
    pinch.start(1.0)
    assert pinch.rung(1.3, 1.0, 4.0) == pytest.approx(1.25)
    assert pinch.rung(0.6, 1.0, 4.0) == pytest.approx(0.67)
    assert pinch.rung(1.02, 1.0, 4.0) is None  # the same rung
    assert pinch.rung(0, 1.0, 4.0) is None
    pinch.end()
    assert pinch.rung(2.0, 1.25, 4.0) == pytest.approx(2.5)  # starts at the level given


# 9
def test_pan_moves_the_other_way_from_its_start():
    pan = Pan()
    assert pan.to(10, 10) is None
    assert pan.active is False
    pan.start(100, 200)
    assert pan.active is True  # a drag holds the fullscreen cursor
    assert pan.to(-20, -30) == (120, 230)
    pan.shift(0, 40)  # the view was moved under it
    assert pan.to(-20, -30) == (120, 270)
    pan.end()
    pan.shift(0, 40)
    assert pan.to(1, 1) is None
    assert pan.active is False


# ── S56: the key map, the click zones, the paged wheel ──────────────

_K = Qt.Key
_M = Qt.KeyboardModifier
NO = 0
SHIFT, CTRL = _M.ShiftModifier.value, _M.ControlModifier.value
ALT, META, KEYPAD = _M.AltModifier.value, _M.MetaModifier.value, _M.KeypadModifier.value

# key, modifiers, paged left to right, paged right to left, the strip
KEY_MAP = [
    (_K.Key_Escape, NO, ("back",), ("back",), ("back",)),
    (_K.Key_Plus, NO, ("zoom", 1), ("zoom", 1), ("zoom", 1)),
    (_K.Key_Equal, NO, ("zoom", 1), ("zoom", 1), ("zoom", 1)),
    (_K.Key_Minus, NO, ("zoom", -1), ("zoom", -1), ("zoom", -1)),
    (_K.Key_0, CTRL, ("zoom_reset",), ("zoom_reset",), ("zoom_reset",)),
    (_K.Key_0, NO, None, None, None),
    (_K.Key_F11, NO, ("fullscreen",), ("fullscreen",), ("fullscreen",)),
    (_K.Key_F, NO, ("fullscreen",), ("fullscreen",), ("fullscreen",)),
    (_K.Key_B, NO, ("fit", "page"), ("fit", "page"), ("none",)),
    (_K.Key_W, NO, ("fit", "width"), ("fit", "width"), ("none",)),
    (_K.Key_H, NO, ("fit", "height"), ("fit", "height"), ("none",)),
    (_K.Key_O, NO, ("fit", "original"), ("fit", "original"), ("none",)),
    (_K.Key_W, SHIFT, ("fit", "width"), ("fit", "width"), ("none",)),
    (_K.Key_R, NO, ("retry",), ("retry",), ("retry",)),
    (_K.Key_N, NO, ("next_chapter",), ("next_chapter",), ("next_chapter",)),
    (_K.Key_P, NO, ("prev_chapter",), ("prev_chapter",), ("prev_chapter",)),
    (_K.Key_G, NO, ("go_to_page",), ("go_to_page",), ("go_to_page",)),
    (_K.Key_W, CTRL, None, None, None),
    (_K.Key_N, ALT, None, None, None),
    (_K.Key_R, META, None, None, None),
    (_K.Key_F, CTRL, None, None, None),
    (_K.Key_F, SHIFT, ("fullscreen",), ("fullscreen",), ("fullscreen",)),
    (_K.Key_F11, CTRL, None, None, None),
    (_K.Key_F11, ALT, None, None, None),
    (_K.Key_F11, META, None, None, None),
    (_K.Key_F11, SHIFT, ("fullscreen",), ("fullscreen",), ("fullscreen",)),
    (_K.Key_F11, KEYPAD, ("fullscreen",), ("fullscreen",), ("fullscreen",)),
    (_K.Key_PageDown, NO, ("smart", 1, KEY), ("smart", 1, KEY), ("screen", 1, KEY)),
    (_K.Key_Space, NO, ("smart", 1, KEY), ("smart", 1, KEY), ("screen", 1, KEY)),
    (_K.Key_PageUp, NO, ("smart", -1, KEY), ("smart", -1, KEY), ("screen", -1, KEY)),
    (_K.Key_Space, SHIFT, ("smart", -1, KEY), ("smart", -1, KEY), ("screen", -1, KEY)),
    (_K.Key_Right, NO, ("turn", 1, KEY), ("turn", -1, KEY), ("pan", 1)),
    (_K.Key_Left, NO, ("turn", -1, KEY), ("turn", 1, KEY), ("pan", -1)),
    (_K.Key_Right, KEYPAD, ("turn", 1, KEY), ("turn", -1, KEY), ("pan", 1)),
    (_K.Key_Right, CTRL, ("turn", 1, KEY), ("turn", -1, KEY), ("pan", 1)),
    (_K.Key_Home, NO, ("view", "first"), ("view", "first"), ("edge", "top")),
    (_K.Key_End, NO, ("view", "last"), ("view", "last"), ("edge", "bottom")),
    (_K.Key_Down, NO, ("inside", 1), ("inside", 1), ("half", 1, KEY)),
    (_K.Key_Up, KEYPAD, ("inside", -1), ("inside", -1), ("half", -1, KEY)),
    (_K.Key_X, NO, None, None, None),
]


# S56-1
@pytest.mark.parametrize("key, modifiers, ltr, rtl, strip", KEY_MAP)
def test_the_key_map(key, modifiers, ltr, rtl, strip):
    def action(paged, direction):
        return key_action(key.value, modifiers, False, paged=paged, direction=direction)

    assert action(True, "ltr") == ltr
    assert action(True, "rtl") == rtl
    assert action(False, "ltr") == strip
    assert action(False, "rtl") == strip


def test_held_keys_read_and_letters_wait():
    def held(key, modifiers=NO, paged=True):
        return key_action(key.value, modifiers, True, paged=paged, direction="ltr")

    assert held(_K.Key_PageDown) == ("smart", 1, REPEAT)
    assert held(_K.Key_Space, SHIFT, paged=False) == ("screen", -1, REPEAT)
    assert held(_K.Key_Right) == ("turn", 1, REPEAT)
    assert held(_K.Key_Down, paged=False) == ("half", 1, REPEAT)
    assert held(_K.Key_Plus) == ("zoom", 1)
    for key in (_K.Key_B, _K.Key_R, _K.Key_N, _K.Key_F, _K.Key_F11, _K.Key_Escape):
        assert held(key) is None


# S118: a key repeated within a moment is held, whatever its flag says
N, P = _K.Key_N.value, _K.Key_P.value


def test_a_key_again_within_the_gap_is_held():
    keys = HeldKeys()
    assert keys.seen(N, False, 0.0) is False
    assert keys.seen(N, False, HELD_GAP_S) is False  # the gap itself is a press
    assert keys.seen(N, False, 1.0) is False
    assert keys.seen(N, False, 1.04) is True
    assert keys.seen(N, False, 1.34) is False


def test_a_run_of_repeats_with_a_missed_flag_stays_held():
    # X11 can send a repeat as a release and a fresh press: every tenth
    # here; the run keeps the window open.
    keys = HeldKeys()
    seen = [keys.seen(N, i % 10 != 0, 20.0 + i * 0.04) for i in range(50)]
    assert seen == [False] + [True] * 49


def test_another_key_in_between_starts_over():
    keys = HeldKeys()
    keys.seen(N, False, 1.0)
    assert keys.seen(P, False, 1.04) is False
    assert keys.seen(N, False, 1.08) is False


def test_the_flag_is_always_held():
    keys = HeldKeys()
    assert keys.seen(N, True, 1.0) is True
    assert keys.seen(P, True, 5.0) is True


def test_the_never_held_keys_are_the_letters_f11_and_escape():
    assert NEVER_HELD == {_K.Key_R.value, N, P, _K.Key_G.value, _K.Key_F.value,
                          _K.Key_B.value, _K.Key_W.value, _K.Key_H.value, _K.Key_O.value,
                          _K.Key_F11.value, _K.Key_Escape.value}


# S56-2
def test_the_click_zones():
    assert zone(90, 900) == -1
    assert zone(450, 900) == 0
    assert zone(810, 900) == 1
    assert zone(299.9, 900) == -1
    assert zone(300, 900) == 0  # the exact thirds: centre, then right
    assert zone(600, 900) == 1
    assert zone(10, 0) == 0


def _feed(wheel, dy, now, dx=0, can_forward=False, can_back=False):
    return wheel.feed(dx, dy, now, can_forward=can_forward, can_back=can_back)


# S56-3 (TestPagedWheel::test_wheel_turns_once_per_notch_and_once_per_fine_gesture)
def test_wheel_turns_once_per_notch_and_once_per_fine_gesture():
    wheel = PagedWheel()
    assert _feed(wheel, -120, 0.0) == "forward"
    assert [_feed(wheel, -60, 1.0), _feed(wheel, -60, 1.05)] == ["swallow", "forward"]
    fine = [_feed(wheel, -30, 2.0 + i * 0.05) for i in range(10)]
    assert fine.count("forward") == 1 and fine[3] == "forward"
    after = [_feed(wheel, -30, 5.0 + i * 0.05) for i in range(4)]
    assert after == ["swallow", "swallow", "swallow", "forward"]
    assert [_feed(wheel, -120, 7.0), _feed(wheel, -120, 7.05)] == ["forward", "forward"]
    assert _feed(wheel, 120, 9.0) == "back"


# S56-4
def test_wheel_stops_at_the_page_edge_and_turns_after_a_pause():
    wheel = PagedWheel()
    assert _feed(wheel, -120, 0.0, can_forward=True) == "scroll"
    assert _feed(wheel, -120, 0.05, can_forward=True) == "scroll"
    assert _feed(wheel, -120, 0.1) == "swallow"  # the same gesture reached the edge
    assert _feed(wheel, -120, 0.15) == "swallow"
    assert _feed(wheel, -120, 0.5) == "forward"
    assert _feed(wheel, 120, 1.0, can_back=False) == "back"
    wheel.reset()
    assert _feed(wheel, 0, 2.0) == "scroll"  # pixels only: no angle to count


# S56-5
def test_horizontal_wheel_never_turns():
    wheel = PagedWheel()
    for i in range(3):
        assert _feed(wheel, -40, i * 0.05, dx=-120) == "scroll"
