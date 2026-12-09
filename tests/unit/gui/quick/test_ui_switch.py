"""MEMANGA_UI chooses the interface: the widget interface unless it is
"qml" (any case, surrounding spaces ignored). The Qt Quick start runs no
step of the widget interface; when it cannot start, the widget interface
takes over with those steps."""

from __future__ import annotations

import pytest

import memanga.gui as gui

# launch_gui() with its Qt entry points faked (no window, no event loop).
from ..test_launch_gui_state import _launch, cfg_dir, fake_qt  # noqa: F401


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
    monkeypatch.setenv("MEMANGA_UI", "qml")
    assert _launch() == 0
    assert order == ["qt quick"]


def test_qt_quick_that_cannot_start_hands_over_to_the_widgets(cfg_dir, steps,
                                                              monkeypatch):
    order, answer = steps
    answer["code"] = None
    monkeypatch.setenv("MEMANGA_UI", "qml")
    assert _launch() == 0
    assert order == ["qt quick", "widget style sheet", "browser install", "widget window"]


def test_the_widget_interface_starts_as_before(cfg_dir, steps, monkeypatch):
    order, _ = steps
    monkeypatch.delenv("MEMANGA_UI", raising=False)
    assert _launch() == 0
    assert order == ["widget style sheet", "browser install", "widget window"]
