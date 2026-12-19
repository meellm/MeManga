"""The status and layout vocabulary of the Qt Quick interface."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core import strings

FIVE = ("reading", "plan", "on-hold", "completed", "dropped")


def test_status_order_and_labels_match_the_current_interface():
    # The order and labels the earlier interface showed, kept as values.
    assert strings.STATUS_ORDER == FIVE
    labels = {"reading": "Reading", "plan": "Plan to read", "on-hold": "On hold",
              "completed": "Completed", "dropped": "Dropped", "paused": "On hold",
              None: "Reading", "Some-Thing": "Some thing"}
    for value, label in labels.items():
        assert strings.status_label(value) == label, value


def test_paused_is_read_as_on_hold():
    assert strings.status_key("paused") == "on-hold"
    assert strings.status_key("PAUSED") == "on-hold"
    assert strings.status_label("paused") == "On hold"
    assert strings.status_tone("paused") == "amber"


def test_empty_status_is_reading():
    assert strings.status_key(None) == "reading"
    assert strings.status_key("") == "reading"


@pytest.mark.parametrize("key, tone", [
    ("reading", "accent"), ("plan", "lilac"), ("on-hold", "amber"),
    ("completed", "teal"), ("dropped", "red"), ("something", "ink3"),
])
def test_status_tones(key, tone):
    assert strings.status_tone(key) == tone


def test_layout_vocabulary():
    assert strings.LAYOUTS == ("continuous", "single", "double")
