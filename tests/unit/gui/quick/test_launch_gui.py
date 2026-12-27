"""The start of the app (``memanga.gui.launch_gui``): its steps in order,
the Qt Quick window's exit code as the process's, and a message when the
window could not open."""

from __future__ import annotations

import pytest

import memanga.gui as gui

# launch_gui() with its Qt entry points faked (no window, no event loop).
from ..test_launch_gui_state import _launch, cfg_dir, fake_qt  # noqa: F401


@pytest.fixture
def steps(fake_qt, monkeypatch):
    """The start-up steps in the order they run, and the answer the Qt
    Quick start gives (its exit code, or None when it could not start)."""
    import PySide6.QtWidgets

    import memanga.gui.quick.launch as quick_launch
    from memanga import process_lock

    order: list = []
    answer = {"code": 0}
    qt = PySide6.QtWidgets.QApplication  # the fixture's fake

    def step(name, result=None):
        return lambda *args, **kwargs: order.append(name) or result

    real_problem = gui._startup_problem
    real_acquire = process_lock.ConfigDirLock.acquire

    def acquire(self, *args, **kwargs):
        order.append("lock")
        return real_acquire(self, *args, **kwargs)

    def run(qapp, config, state, explicit_config_dir):
        order.append("qt quick")
        return answer["code"]

    monkeypatch.setattr(gui, "_ensure_logging", step("logging"))
    monkeypatch.setattr(gui, "_require_desktop_build", step("desktop build"))
    monkeypatch.setattr(gui, "_require_gui_dependencies", step("gui dependencies"))
    monkeypatch.setattr(gui, "_set_windows_app_user_model_id", step("app id"))
    monkeypatch.setattr(qt, "setDesktopFileName", staticmethod(step("desktop file name")))
    monkeypatch.setattr(qt, "__init__", lambda self, argv: order.append("application"))
    monkeypatch.setattr(qt, "setStyle", lambda self, style: order.append(f"style {style}"))
    monkeypatch.setattr(gui, "_load_app_icon", step("icon"))
    monkeypatch.setattr(process_lock.ConfigDirLock, "acquire", acquire)
    monkeypatch.setattr(gui, "_follow_runtime_log", step("log follows"))
    monkeypatch.setattr(gui, "_ensure_runtime_log", step("runtime log"))
    monkeypatch.setattr(gui, "_startup_problem",
                        lambda config, state: order.append("files") or real_problem(config, state))
    monkeypatch.setattr(quick_launch, "run", run)
    return order, answer


def test_the_steps_run_in_order(cfg_dir, steps):
    order, _ = steps
    assert _launch() == 0
    assert order == ["logging", "desktop build", "gui dependencies", "app id",
                     "desktop file name", "application", "style Fusion", "icon", "lock",
                     "log follows", "runtime log", "files", "qt quick"]


@pytest.mark.parametrize("code", [0, 3])
def test_the_window_exit_code_is_the_process_exit_code(cfg_dir, steps, fake_qt, code):
    _, answer = steps
    answer["code"] = code
    assert _launch() == code
    assert fake_qt["critical"] == []
    assert fake_qt["exit_limit"] == [code]


def test_a_window_that_cannot_open_is_said_once_and_exits_1(cfg_dir, steps, fake_qt):
    order, answer = steps
    answer["code"] = None
    assert _launch() == 1
    assert fake_qt["critical"] == [gui._window_problem(cfg_dir)]
    assert fake_qt["exit_limit"] == [1]
    assert order[-1] == "qt quick"


def test_the_message_names_the_folder_with_the_log(tmp_path):
    assert gui._window_problem(tmp_path) == (
        "MeManga could not open its window.\n\n"
        f"The log has the details:\n{tmp_path}")
