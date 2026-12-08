"""The status and layout vocabulary of the Qt Quick interface."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core import strings

FIVE = ("reading", "plan", "on-hold", "completed", "dropped")


def test_status_order_and_labels_match_the_current_interface():
    # Parity with the widget interface; remove this comparison when
    # memanga.gui.theme.tokens is deleted with it.
    # Names from the submodule: memanga.gui.theme also has a function
    # called `tokens`, which shadows the submodule as a package attribute.
    from memanga.gui.theme.tokens import STATUS_ORDER, status_label

    assert strings.STATUS_ORDER == STATUS_ORDER
    for value in (*FIVE, "paused", None, "Some-Thing"):
        assert strings.status_label(value) == status_label(value), value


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
