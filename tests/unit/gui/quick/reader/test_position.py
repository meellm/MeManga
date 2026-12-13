"""The reading position's record (the widget reader's continuous save and
restore, field for field)."""

from __future__ import annotations

import pytest

from memanga.gui.quick.reader.layout import Anchor
from memanga.gui.quick.reader.position import (START_OFFSET, Saved, read_saved, record_for,
                                               record_for_view)


# 1
def test_position_saves_and_restores_as_an_anchor():
    record = record_for(Anchor(12, 0.4), 13392.0, 40000.0, 40)
    assert record == {"mode": "continuous", "page_index": 12,
                      "scroll_ratio": pytest.approx(13392 / 40000), "page_offset": 0.4,
                      "page_count": 40}
    assert read_saved(record, 40) == Saved(anchor=Anchor(12, 0.4))


# 2
def test_the_start_clears():
    assert START_OFFSET == 0.02
    assert record_for(Anchor(0, 0.0), 0.0, 1000.0, 10) is None
    assert record_for(Anchor(0, 0.019), 20.0, 1000.0, 10) is None
    assert record_for(Anchor(0, 0.02), 21.6, 1000.0, 10) is not None
    assert record_for(Anchor(1, 0.0), 1080.0, 1000.0, 10) is not None


# 3
def test_legacy_and_stale_records():
    assert read_saved({"page_index": 40, "page_count": 40}, 40) is None  # past the end
    changed = read_saved({"page_index": 5, "page_offset": 0.5, "page_count": 30}, 40)
    assert changed == Saved(anchor=Anchor(5, 0.0))
    same = read_saved({"page_index": 5, "page_offset": 1.7}, 40)
    assert same == Saved(anchor=Anchor(5, 1.0))  # clamped
    assert read_saved({"page_index": -3}, 40) == Saved(anchor=Anchor(0, 0.0))
    assert read_saved({"page_index": "7", "page_offset": "x"}, 40) == Saved(anchor=Anchor(7, 0.0))
    assert read_saved({"scroll_ratio": 0.25}, 40) == Saved(ratio=0.25)
    assert read_saved({"scroll_ratio": 3.0}, 40) == Saved(ratio=1.0)
    for ratio in (0, 0.0, "text", None, float("nan"), -0.5):
        assert read_saved({"scroll_ratio": ratio}, 40) is None, ratio
    for record in (None, [], "12", 3):
        assert read_saved(record, 40) is None
    assert read_saved({"page_index": float("nan"), "scroll_ratio": 0.5}, 40) == Saved(ratio=0.5)


# 4
def test_the_ratio_written_is_y_over_the_range():
    assert record_for(Anchor(3, 0.5), 500.0, 1000.0, 10)["scroll_ratio"] == pytest.approx(0.5)
    assert record_for(Anchor(3, 0.5), 1500.0, 1000.0, 10)["scroll_ratio"] == 1.0
    assert record_for(Anchor(3, 0.5), 500.0, 0.0, 10)["scroll_ratio"] is None


# S53
def test_a_paged_place_saves_the_first_page_of_its_view():
    views = [(0, 0), (1, 2), (3, 4), (5, 5)]
    assert record_for_view("double", views, 4, 6) == {"mode": "double", "page_index": 3,
                                                     "page_count": 6}
    assert record_for_view("double", views, 0, 6) is None  # the first view clears
    assert record_for_view("single", [], 0, 0) is None
    assert read_saved(record_for_view("double", views, 3, 6), 6) == Saved(anchor=Anchor(3, 0.0))
