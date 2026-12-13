"""The error details dialog (S26: NT03) at 1100 x 750, light, over the
real view-model with a fake clipboard: the notice, the message, the
masked text and the hint in the prototype's box, Copy / Copied, Tab out of
the text box, Esc and Enter."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from .test_download_range import _right
from .test_edit_series_dialog import wait_depth, wait_dialog
from .test_library_shelf import _accessible, _activate, _click, _key, _scene


class Clipboard:
    def __init__(self):
        self.texts = []

    def setText(self, text):
        self.texts.append(text)


@pytest.fixture
def detailing(quick_services):
    """The view-model with a fake clipboard, installed before the window
    is built."""
    from memanga.gui.quick.viewmodels.error_details import ErrorDetailsViewModel

    clipboard = Clipboard()
    quick_services.error_details.close()
    vm = ErrorDetailsViewModel(quick_services.dialogs, clipboard=clipboard)
    quick_services.error_details = vm
    yield SimpleNamespace(vm=vm, clipboard=clipboard)
    quick_services.dialogs.close_all()
    vm.close()


def _show(qtbot, quick_window, find, detailing, **kw):
    home = str(Path.home())
    detailing.vm.show(f"Traceback (most recent call last):\n  File \"{home}/x.py\"\n"
                      "TimeoutError: timed out after 30 s",
                      summary="Check failed: Blue Lock - timed out", **kw)
    return wait_dialog(qtbot, quick_window, find, "errorDetailsLoader", "errorDetailsDialog")


# 32
def test_the_dialog_shows_notice_summary_text_and_hint(qtbot, detailing, quick_window, find,
                                                       enum_value, assert_quiet):
    dialog = _show(qtbot, quick_window, find, detailing, complete=False, total_chars=250_000)
    panel = find(dialog, "dialogPanel")
    assert (_scene(panel).x(), panel.property("width")) == pytest.approx((270, 560), abs=1)
    assert find(dialog, "dialogTitle").property("text") == "Error details"
    notice = find(dialog, "errorNotice")
    assert notice.property("visible") is True
    assert "250,000 characters" in notice.property("text")
    assert find(dialog, "errorSummary").property("text") == (
        "Check failed: Blue Lock - timed out")
    box, text = find(dialog, "errorBox"), find(dialog, "errorText")
    assert (_scene(box).x(), box.property("width")) == pytest.approx((298, 504), abs=1)
    assert 140 <= box.property("height") <= 320
    assert str(Path.home()) not in text.property("text")
    assert "~/x.py" in text.property("text")
    assert text.property("readOnly") is True
    assert text.property("selectByKeyboard") is True
    assert enum_value(text, "textFormat") == 0  # TextEdit.PlainText
    assert find(dialog, "errorMaskHint").property("text").startswith(
        "Passwords, tokens, e-mail addresses and your home folder are masked")
    copy, close = find(dialog, "errorCopy"), find(dialog, "errorClose")
    assert _right(close) == pytest.approx(270 + 560 - 28, abs=1)
    assert _scene(close).x() - _right(copy) == pytest.approx(10, abs=1)
    assert close.property("variant") == "primary"
    assert _accessible(find(dialog, "dialogClose")).property("name") == "Close"
    detailing.vm.show("whole", summary="")
    qtbot.waitUntil(lambda: notice.property("visible") is False, timeout=2000)
    assert find(dialog, "errorSummary").property("visible") is False
    assert quick_window.services.dialogs.depth == 1
    assert_quiet(quick_window)


# 33
def test_copy_changes_its_label(qtbot, detailing, quick_window, find, assert_quiet):
    dialog = _show(qtbot, quick_window, find, detailing)
    copy = find(dialog, "errorCopy")
    assert copy.property("text") == "Copy details"
    _activate(qtbot, quick_window)
    _click(quick_window, copy)
    qtbot.waitUntil(lambda: copy.property("text") == "Copied", timeout=2000)
    assert len(detailing.clipboard.texts) == 1
    assert "TimeoutError" in detailing.clipboard.texts[0]
    assert str(Path.home()) not in detailing.clipboard.texts[0]
    assert_quiet(quick_window)


# 34
def test_tab_leaves_the_text_box(qtbot, detailing, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _show(qtbot, quick_window, find, detailing)
    text = find(dialog, "errorText")
    qtbot.waitUntil(lambda: text.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: quick_window.window.activeFocusItem().objectName() == "errorCopy",
                    timeout=2000)
    _key(quick_window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: text.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: quick_window.window.activeFocusItem().objectName() == "dialogClose",
                    timeout=2000)
    assert_quiet(quick_window)


def test_escape_closes(qtbot, detailing, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _show(qtbot, quick_window, find, detailing)
    _key(quick_window, Qt.Key.Key_Escape)
    wait_depth(qtbot, quick_window, 0)
    assert_quiet(quick_window)


def test_enter_closes_unless_text_is_selected(qtbot, detailing, quick_window, find,
                                              assert_quiet):
    from PySide6.QtCore import QMetaObject, Qt

    _activate(qtbot, quick_window)
    dialog = _show(qtbot, quick_window, find, detailing)
    text = find(dialog, "errorText")
    qtbot.waitUntil(lambda: text.property("activeFocus") is True, timeout=2000)
    QMetaObject.invokeMethod(text, "selectAll")
    assert text.property("selectedText") != ""
    _key(quick_window, Qt.Key.Key_Return)
    assert quick_window.services.dialogs.depth == 1
    QMetaObject.invokeMethod(text, "deselect")
    _key(quick_window, Qt.Key.Key_Return)
    wait_depth(qtbot, quick_window, 0)
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_dialog(qtbot, detailing, quick_window, find, dialog_walk,
                                          assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _show(qtbot, quick_window, find, detailing)
    text = find(dialog, "errorText")
    qtbot.waitUntil(lambda: text.property("activeFocus") is True, timeout=2000)
    names = dialog_walk(quick_window, dialog)
    assert names[:2] == ["errorText", "errorCopy"]
    assert names[-1] == "dialogClose"
    assert_quiet(quick_window)
