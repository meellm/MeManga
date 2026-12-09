"""MEMANGA_UI chooses the interface: Qt Quick unless it is "widgets" (any
case, surrounding spaces ignored); any other value, a typo included, keeps
Qt Quick. The Qt Quick start runs no step of the widget interface; when it
cannot start, the log says so and the widget interface takes over with
those steps."""

from __future__ import annotations

import pytest

import memanga.gui as gui

# launch_gui() with its Qt entry points faked (no window, no event loop).
from ..test_launch_gui_state import _launch, cfg_dir, fake_qt  # noqa: F401


def test_qml_is_the_default(monkeypatch):
    monkeypatch.delenv("MEMANGA_UI", raising=False)
    assert gui._ui_choice() == "qml"


@pytest.mark.parametrize("value", ["widgets", " Widgets ", "WIDGETS"])
def test_widgets_are_chosen_by_the_variable(monkeypatch, value):
    monkeypatch.setenv("MEMANGA_UI", value)
    assert gui._ui_choice() == "widgets"


@pytest.mark.parametrize("value", ["", "qml", "1", "widget", "qt"])
def test_other_values_keep_qml(monkeypatch, value):
    monkeypatch.setenv("MEMANGA_UI", value)
    assert gui._ui_choice() == "qml"


# ── what each interface runs at start ───────────────────────────────

@pytest.fixture
def steps(fake_qt, monkeypatch):
    """The start-up steps the two interfaces do not share, in the order
    they run, and the answer the Qt Quick start gives (its exit code, or
    None when it could not start)."""
    import memanga.gui.app as app_mod
    import memanga.gui.quick.launch as quick_launch

    order: list[str] = []
    answer = {"code": 0}

    def run(qapp, config, state, explicit_config_dir):
        order.append("qt quick")
        return answer["code"]

    class Window:
        def __init__(self, config=None, app_state=None, explicit_config_dir=None):
            order.append("widget window")

        def show(self):
            pass

    monkeypatch.setattr(gui, "_ensure_browsers",
                        lambda config: order.append("browser install") or True)
    monkeypatch.setattr("memanga.gui.theme.apply",
                        lambda qapp: order.append("widget style sheet"))
    monkeypatch.setattr(quick_launch, "run", run)
    monkeypatch.setattr(app_mod, "MeMangaApp", Window)
    return order, answer


def test_qt_quick_runs_none_of_the_widget_steps(cfg_dir, steps, monkeypatch):
    order, _ = steps
    monkeypatch.delenv("MEMANGA_UI", raising=False)
    assert _launch() == 0
    assert order == ["qt quick"]


def test_qt_quick_that_cannot_start_hands_over_to_the_widgets(cfg_dir, steps,
                                                              monkeypatch):
    order, answer = steps
    answer["code"] = None
    monkeypatch.delenv("MEMANGA_UI", raising=False)
    assert _launch() == 0
    assert order == ["qt quick", "widget style sheet", "browser install", "widget window"]


def test_the_fallback_logs_the_hand_over(cfg_dir, steps, monkeypatch, caplog):
    import logging

    order, answer = steps
    answer["code"] = None
    monkeypatch.delenv("MEMANGA_UI", raising=False)
    with caplog.at_level(logging.WARNING, logger="memanga.gui"):
        assert _launch() == 0
    hand_over = [r for r in caplog.records if r.name == "memanga.gui"
                 and r.levelno == logging.WARNING]
    assert [r.getMessage() for r in hand_over] == [
        "The Qt Quick interface could not start; opening the previous interface."]
    assert order[-1] == "widget window"


def test_the_widget_interface_starts_as_before(cfg_dir, steps, monkeypatch):
    order, _ = steps
    monkeypatch.setenv("MEMANGA_UI", "widgets")
    assert _launch() == 0
    assert order == ["widget style sheet", "browser install", "widget window"]
