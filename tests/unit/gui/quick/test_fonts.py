"""The fonts of the design's pixel sizes (``make_font``, ``App.font`` in
QML): whole pixel sizes, with a fractional size kept as a percentage
letter spacing. No QML engine."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QFont

from memanga.gui.quick.facade import make_font

PERCENT = QFont.SpacingType.PercentageSpacing
ABSOLUTE = QFont.SpacingType.AbsoluteSpacing


# Qt draws whole pixel sizes; QFont keeps letter spacing in 1/64 steps.
@pytest.mark.parametrize("px, size", [(13.5, 13), (12.5, 12), (11.5, 11), (13.999999, 14)])
def test_a_fractional_size_stretches_the_whole_size_below(qapp, px, size):
    font = make_font("Geist", px, 500)
    assert font.pixelSize() == size
    if size == 14:
        assert font.letterSpacing() == 0
    else:
        assert font.letterSpacingType() == PERCENT
        assert size * font.letterSpacing() / 100 == pytest.approx(px, abs=0.01)


def test_a_whole_size_has_no_spacing_unless_given(qapp):
    font = make_font("Geist", 14)
    assert (font.pixelSize(), font.letterSpacing()) == (14, 0)
    assert font.pointSizeF() == -1
    serif = make_font("Instrument Serif", 30, 400, 0.0)
    assert (serif.letterSpacingType(), serif.letterSpacing()) == (ABSOLUTE, 0)


def test_family_weight_and_vertical_hinting(qapp):
    font = make_font("Geist Mono", 10, 500)
    assert font.family() == "Geist Mono"
    assert font.weight() == QFont.Weight.Medium
    assert font.hintingPreference() == QFont.HintingPreference.PreferVerticalHinting


def test_an_absolute_spacing_rounds_a_fractional_size(qapp):
    font = make_font("Instrument Serif", 28.6, 400, -0.3)
    assert font.pixelSize() == 29
    assert font.letterSpacingType() == ABSOLUTE
    assert abs(font.letterSpacing() - (-0.3)) <= 1 / 64
    assert make_font("Instrument Serif", 24.5, 400, -0.3).pixelSize() == 25


def test_tiny_sizes_stay_one_pixel(qapp):
    assert make_font("Geist", 0.4).pixelSize() == 1
    assert make_font("Geist", 0.4, 400, 1.0).pixelSize() == 1
