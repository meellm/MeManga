"""The reader's pointer input as numbers (no Qt): wheel distances, the
Ctrl+wheel counter, the pinch and the pan (the widget reader's
TestZoomInput counting)."""

from __future__ import annotations

import pytest

from memanga.gui.quick.reader.input import Pan, Pinch, ZoomWheel, wheel_pixels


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
    pan.start(100, 200)
    assert pan.to(-20, -30) == (120, 230)
    pan.end()
    assert pan.to(1, 1) is None
