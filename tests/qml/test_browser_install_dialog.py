"""The browser components dialog at 1100 x 750 over the real view-model
with a stand-in installer: the step, the bar, Cancel, the details, and
Esc, which never closes a running install."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .test_edit_series_dialog import wait_depth, wait_dialog
from .test_library_shelf import _activate, _click, _key, _scene


class Worker:
    """Keeps each job until the test runs it."""

    def __init__(self):
        self.jobs = []

    def submit_task(self, fn):
        self.jobs.append(fn)
        return object()


class Stream:
    def __init__(self):
        self.result = (True, "")

    def __call__(self, *, on_line, cancelled):
        if cancelled():
            return False, "cancelled by user"
        return self.result


@pytest.fixture
def installing(quick_services):
    """The view-model over a small controller whose jobs wait for the
    test, installed before the window is built."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core.tasks import Tasks
    from memanga.gui.quick.viewmodels.browser_install import BrowserInstallViewModel

    events, worker, toasts = EventBus(), Worker(), []

    class Config:
        def get(self, key, default=None):
            return default

    controller = SimpleNamespace(
        events=events, tasks=Tasks(events, worker), network=SimpleNamespace(is_online=True),
        config=Config(), notifier=None,
        toast=lambda text, kind="info": toasts.append((text, kind)))
    stream = Stream()
    quick_services.browser_install.close()
    vm = BrowserInstallViewModel(controller, quick_services.dialogs, stream=stream,
                                 probe=lambda: {})
    quick_services.browser_install = vm
    yield SimpleNamespace(vm=vm, events=events, worker=worker, stream=stream, toasts=toasts)
    vm.close()
    quick_services.dialogs.close_all()


def _open(qtbot, quick_window, find, installing):
    installing.vm.open()
    return wait_dialog(qtbot, quick_window, find, "browserInstallLoader",
                       "browserInstallDialog")


def _line(installing, text):
    from memanga.gui.quick.core.browser_install import LINE_EVENT

    installing.events.publish(LINE_EVENT, {"run": installing.vm._run, "line": text})
    installing.events.poll()


def _finish(installing):
    installing.worker.jobs.pop()()
    installing.events.poll()


# 12
def test_the_dialog_shows_step_progress_and_cancel(qtbot, installing, quick_window, find,
                                                   assert_quiet, qtlog):
    dialog = _open(qtbot, quick_window, find, installing)
    panel = find(dialog, "dialogPanel")
    assert panel.property("width") == pytest.approx(520)
    assert _scene(panel).x() == pytest.approx(290)
    assert find(dialog, "dialogTitle").property("text") == "Browser components"
    step, bar = find(dialog, "browserStep"), find(dialog, "browserProgress")
    assert step.property("text") == "Starting…"
    assert bar.property("width") == pytest.approx(464)
    assert bar.property("height") == pytest.approx(6)
    # No percentage yet: the moving form (still: motion is off here).
    assert bar.property("indeterminate") is True
    moving = find(bar, "barMoving")
    assert moving.property("visible") is True
    assert moving.property("x") == pytest.approx((464 - moving.property("width")) / 2)
    assert find(dialog, "browserError").property("visible") is False
    assert find(dialog, "browserLogBox").property("visible") is False

    _line(installing, "Downloading Firefox 131.0")
    _line(installing, "|■■■■      | 40% of 80 MiB")
    qtbot.waitUntil(lambda: step.property("text") == "Downloading Firefox…", timeout=2000)
    assert bar.property("indeterminate") is False
    fill = find(bar, "barFill")
    assert fill.property("width") == pytest.approx(464 * 0.4)
    # The new step is announced from a handler that names its parameter.
    assert [r.message for r in qtlog.records if "is not declared" in r.message] == []

    close = find(dialog, "browserClose")
    assert close.property("text") == "Cancel"
    assert close.property("fill") == "sunk2"
    _activate(qtbot, quick_window)
    _click(quick_window, close)
    qtbot.waitUntil(lambda: close.property("text") == "Cancelling…", timeout=2000)
    assert installing.vm.property("phase") == "cancelling"
    _click(quick_window, close)
    assert quick_window.services.dialogs.depth == 1
    _finish(installing)
    qtbot.waitUntil(lambda: close.property("text") == "Close", timeout=2000)
    assert step.property("text") == "Cancelled. Nothing more is downloaded."
    assert close.property("variant") == "primary"
    _click(quick_window, close)
    wait_depth(qtbot, quick_window, 0)
    assert_quiet(quick_window)


# 13
def test_details_show_the_log(qtbot, installing, quick_window, find, assert_quiet):
    dialog = _open(qtbot, quick_window, find, installing)
    for n in range(1, 41):
        _line(installing, f"line {n}")
    toggle = find(dialog, "browserLogToggle")
    assert toggle.property("text") == "Show details"
    _activate(qtbot, quick_window)
    _click(quick_window, toggle)
    box = find(dialog, "browserLogBox")
    qtbot.waitUntil(lambda: box.property("visible") is True, timeout=2000)
    assert toggle.property("text") == "Hide details"
    assert box.property("height") == pytest.approx(160)
    log, flick = find(dialog, "browserLog"), find(dialog, "browserLogFlick")
    assert log.property("text").splitlines()[-1] == "line 40"
    # Kept at its end while lines arrive.
    qtbot.waitUntil(lambda: flick.property("contentY") == pytest.approx(
        max(0, flick.property("contentHeight") - flick.property("height"))), timeout=2000)
    _line(installing, "line 41")
    qtbot.waitUntil(lambda: flick.property("contentY") == pytest.approx(
        max(0, flick.property("contentHeight") - flick.property("height"))), timeout=2000)
    _click(quick_window, toggle)
    qtbot.waitUntil(lambda: box.property("visible") is False, timeout=2000)
    assert_quiet(quick_window)


# 14
def test_escape_does_not_close_a_running_install(qtbot, installing, quick_window, find):
    from PySide6.QtCore import Qt

    dialog = _open(qtbot, quick_window, find, installing)
    _activate(qtbot, quick_window)

    _key(quick_window, Qt.Key.Key_Escape)

    qtbot.waitUntil(lambda: installing.vm.property("phase") == "cancelling", timeout=2000)
    assert quick_window.services.dialogs.depth == 1
    assert dialog.property("opened") is True
    _key(quick_window, Qt.Key.Key_Escape)
    assert quick_window.services.dialogs.depth == 1
    _click(quick_window, find(dialog, "dialogClose"))
    assert quick_window.services.dialogs.depth == 1


def test_close_after_the_end(qtbot, installing, quick_window, find):
    from PySide6.QtCore import Qt

    _open(qtbot, quick_window, find, installing)
    _finish(installing)
    assert installing.vm.property("phase") == "done"
    assert installing.toasts == [("Browser components installed", "success")]
    _activate(qtbot, quick_window)

    _key(quick_window, Qt.Key.Key_Escape)

    wait_depth(qtbot, quick_window, 0)


def test_the_tab_walk_stays_in_the_dialog(qtbot, installing, quick_window, find, dialog_walk,
                                          assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, installing)
    assert dialog_walk(quick_window, dialog)
    assert_quiet(quick_window)
