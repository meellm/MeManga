"""MEMANGA_UI chooses the interface: the widget interface unless it is
"qml" (any case, surrounding spaces ignored)."""

from __future__ import annotations

import pytest

import memanga.gui as gui


def test_widgets_are_the_default(monkeypatch):
    monkeypatch.delenv("MEMANGA_UI", raising=False)
    assert gui._ui_choice() == "widgets"


@pytest.mark.parametrize("value", ["qml", " QML "])
def test_qml_is_chosen_by_the_variable(monkeypatch, value):
    monkeypatch.setenv("MEMANGA_UI", value)
    assert gui._ui_choice() == "qml"


@pytest.mark.parametrize("value", ["1", "quick", ""])
def test_other_values_keep_the_widgets(monkeypatch, value):
    monkeypatch.setenv("MEMANGA_UI", value)
    assert gui._ui_choice() == "widgets"
