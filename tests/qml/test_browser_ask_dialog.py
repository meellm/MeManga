"""The first run's browser components question (S43: FR06) over the
first run's view-model with a stand-in installer: the three buttons and
their places, the focus, Esc that skips, a failed install with its
details, and Quit."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core import first_run as steps
from memanga.gui.quick.core.browser_install import SKIP_KEY
from memanga.gui.quick.core.download_location import CONFIRMED_KEY

from .first_run_fakes import first_run  # noqa: F401
from .test_edit_series_dialog import focused, wait_depth, wait_dialog
from .test_library_shelf import _activate, _click, _key, _scene

BUTTONS = ("browserAskQuit", "browserAskSkip", "browserAskPrimary")


def _open(qtbot, quick_window, find, made):
    made.config.set(CONFIRMED_KEY, True)
    made.start()
    return wait_dialog(qtbot, quick_window, find, "browserAskLoader", "browserAskDialog")


# 15, 17
def test_three_buttons_and_the_primary_focused(qtbot, first_run, quick_window,  # noqa: F811
                                               find, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)
    panel = find(dialog, "dialogPanel")
    left = _scene(panel).x()
    quit_, skip, primary = (find(dialog, name) for name in BUTTONS)

    assert find(dialog, "dialogTitle").property("text") == "Browser components"
    assert panel.property("width") == pytest.approx(540, abs=0.5)
    assert find(dialog, "browserAskText").property("text") == steps.BROWSER_PROMPT_TEXT
    assert [b.property("text") for b in (quit_, skip, primary)] == [
        "Quit", "Skip for now", "Download now"]
    assert _scene(quit_).x() == pytest.approx(left + 28, abs=2)
    right = left + 540 - 28
    assert _scene(primary).x() + primary.property("width") == pytest.approx(right, abs=2)
    assert _scene(skip).x() + skip.property("width") + 10 == pytest.approx(
        _scene(primary).x(), abs=2)
    assert primary.property("height") == pytest.approx(41, abs=3)
    qtbot.waitUntil(lambda: focused(quick_window) == "browserAskPrimary", timeout=2000)
    assert find(dialog, "browserAskDetailsToggle").property("visible") is False
    assert find(dialog, "browserAskDetails").property("visible") is False
    assert_quiet(quick_window)


# 15
def test_escape_skips(qtbot, first_run, quick_window, find, assert_quiet):  # noqa: F811
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _open(qtbot, quick_window, find, first_run)
    qtbot.waitUntil(lambda: focused(quick_window) == "browserAskPrimary", timeout=2000)

    _key(quick_window, Qt.Key.Key_Escape)

    wait_depth(qtbot, quick_window, 0)
    assert first_run.config.get(SKIP_KEY) is True
    assert first_run.toasts == [(steps.SKIPPED_TOAST, "info")]
    assert first_run.closed == []
    assert_quiet(quick_window)


# 15
def test_a_failed_install_comes_back_with_its_details(qtbot, first_run,  # noqa: F811
                                                      quick_window, find, assert_quiet):
    error = "\n".join(f"line {n}: the download stopped" for n in range(1, 31))
    first_run.stream.result = (False, error)
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)

    _click(quick_window, find(dialog, "browserAskPrimary"))
    wait_dialog(qtbot, quick_window, find, "browserInstallLoader", "browserInstallDialog")
    first_run.events.poll()
    first_run.installer.close_dialog()

    dialog = wait_dialog(qtbot, quick_window, find, "browserAskLoader", "browserAskDialog")
    assert find(dialog, "dialogTitle").property("text") == "Installation failed"
    assert find(dialog, "browserAskPrimary").property("text") == "Try again"
    assert find(dialog, "browserAskText").property("text") == steps.FAILED_TEXT
    toggle = find(dialog, "browserAskDetailsToggle")
    box = find(dialog, "browserAskDetails")
    assert toggle.property("visible") is True and box.property("visible") is False
    assert toggle.property("text") == "Show details"

    _click(quick_window, toggle)

    qtbot.waitUntil(lambda: box.property("visible") is True, timeout=2000)
    assert toggle.property("text") == "Hide details"
    text = find(dialog, "browserAskDetailsText")
    assert text.property("text") == error
    assert box.property("height") < text.property("implicitHeight")
    assert box.property("height") == pytest.approx(8 * 16 + 20, abs=24)
    assert find(dialog, "browserAskDetailsFlick").property("interactive") is True
    assert_quiet(quick_window)


# 10, 15
def test_quit_closes_the_window(qtbot, first_run, quick_window, find,  # noqa: F811
                                assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)

    _click(quick_window, find(dialog, "browserAskQuit"))

    wait_depth(qtbot, quick_window, 0)
    assert first_run.closed == [1]
    assert not first_run.config.get(SKIP_KEY)
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_dialog(qtbot, first_run, quick_window, find,  # noqa: F811
                                          dialog_walk, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)
    qtbot.waitUntil(lambda: focused(quick_window) == "browserAskPrimary", timeout=2000)
    names = dialog_walk(quick_window, dialog)
    assert names[0] == "browserAskPrimary"
    assert {"browserAskQuit", "browserAskSkip"} <= set(names)
    assert_quiet(quick_window)
