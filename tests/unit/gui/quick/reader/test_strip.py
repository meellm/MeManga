"""The continuous strip's geometry: columns, page boxes, offsets."""

from __future__ import annotations

from dataclasses import replace

import pytest

from memanga.gui.quick.reader.strip import (STRIP_BOTTOM, column_width, lay_out,
                                            set_shape, shape_sizes)

from .page_fakes import pages


# 9
@pytest.mark.parametrize(("preset", "at_1100", "at_600"), [
    ("narrow", 520, 520), ("medium", 720, 568), ("wide", 960, 568), ("window", 1068, 568)])
def test_column_per_preset(preset, at_1100, at_600):
    assert column_width(1100, preset) == at_1100
    assert column_width(600, preset) == at_600


def test_a_viewport_too_small_gets_the_medium_column():
    assert column_width(100) == 720
    assert column_width(331) == 720  # 299 available
    assert column_width(332) == 300


# 10
def test_page_boxes():
    geometry = lay_out([(1600, 2400), (500, 700), None], 1100)
    assert geometry.sizes == ((720, 1080), (500, 700), (720, 1080))


def test_sizes_over_the_limit_or_missing_are_unknown():
    refs = pages(3)
    refs[1] = replace(refs[1], width=70000, height=70000)
    refs[2] = replace(refs[2], width=0, height=0)
    assert shape_sizes(refs) == [(800, 1200), None, None]


def test_a_page_to_come_stands_in_with_the_shape_before_it():
    refs = pages(5)
    refs[1] = replace(refs[1], width=800, height=3000)
    sizes = shape_sizes(refs, {0, 2, 4})
    assert sizes == [None, (800, 3000), (800, 3000), (800, 1200), (800, 1200)]
    # An arrival reshapes the pages to come after it, up to the next one.
    set_shape(sizes, 0, (900, 900), {2, 4})
    assert sizes == [(900, 900), (800, 3000), (800, 3000), (800, 1200), (800, 1200)]
    sizes = shape_sizes(refs, {1, 2, 3, 4})
    set_shape(sizes, 2, (900, 900), {1, 3, 4})
    assert sizes == [(800, 1200), (800, 1200), (900, 900), (900, 900), (900, 900)]
    set_shape(sizes, 3, None, {1, 4})  # arrived without a size
    assert sizes[2:] == [(900, 900), None, (900, 900)]


# 11
@pytest.mark.parametrize(("gap", "spacing"), [("none", 0), ("small", 12)])
def test_offsets_and_content_size(gap, spacing):
    geometry = lay_out([(800, 1200), (500, 700), (800, 1200)], 1100, gap=gap)
    assert geometry.offsets == (0, 1080 + spacing, 1080 + 700 + 2 * spacing)
    assert geometry.heights == (1080, 700, 1080)
    assert geometry.content_height == 1080 + 700 + 1080 + 2 * spacing + STRIP_BOTTOM
    assert geometry.content_width == 1100
    assert geometry.x(0) == 190 and geometry.x(1) == 300


def test_content_is_wider_than_a_narrow_viewport_only_when_a_page_is():
    assert lay_out([(800, 1200)], 600).content_width == 600
    geometry = lay_out([(800, 1200)], 200)  # the medium column, wider than the view
    assert geometry.content_width == 720 + 32
    assert geometry.x(0) == 16
    empty = lay_out([], 1100)
    assert (empty.content_width, empty.content_height) == (1100, 0)
