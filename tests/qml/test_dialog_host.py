"""The dialog host: confirm dialogs opened from Python, answered once."""

from __future__ import annotations

import pytest

HEADER = "import QtQuick\nimport MeManga.Controls\nimport MeManga.Dialogs\n"
ANSWERS = {"confirm": 0, "cancel": 0}


@pytest.fixture
def answers():
    return dict(ANSWERS)


def _confirm(quick_window, answers, title="Remove series?", **kw):
    def bump(key):
        answers[key] += 1

    return quick_window.services.dialogs.confirm(
        title, "Downloaded chapters stay on disk.", "Remove",
        on_confirm=lambda: bump("confirm"), on_cancel=lambda: bump("cancel"), **kw)


def _flush():
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def _dialog(qtbot, quick_window, find):
    """The open confirm dialog of the request now on top.

    Looked up under the loader, whose wrapper the window's wrapper keeps:
    PySide ties a findChild result to the wrapper it was called on and marks
    it deleted when that wrapper goes (a temporary `loader.property("item")`
    would do that at once). Deferred deletes are flushed first, so a dialog
    the loader just dropped is not found instead.
    """
    from PySide6.QtCore import QObject

    loader = find(quick_window.window, "confirmLoader")
    serial = quick_window.services.dialogs.serial

    def ready():
        if loader.property("item") is None or loader.property("serial") != serial:
            return False
        popup = loader.findChild(QObject, "confirmDialog")
        return (popup is not None and popup.property("serial") == serial
                and popup.property("opened") is True)

    qtbot.waitUntil(ready, timeout=2000)
    _flush()
    popup = loader.findChild(QObject, "confirmDialog")
    assert popup is not None and popup.property("serial") == serial
    return popup


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _click(quick_window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _closed(qtbot, quick_window):
    qtbot.waitUntil(lambda: quick_window.services.dialogs.depth == 0, timeout=2000)
    _flush()


def _focused_name(quick_window):
    item = quick_window.window.activeFocusItem()
    return item.objectName() if item is not None else None


def test_confirm_opens_with_its_texts(qtbot, quick_window, find, answers, assert_quiet):
    _confirm(quick_window, answers, cancel_label="Keep")
    dialog = _dialog(qtbot, quick_window, find)
    assert find(dialog, "dialogPanel").property("visible") is True
    assert find(dialog, "dialogTitle").property("text") == "Remove series?"
    assert find(dialog, "confirmMessage").property("text") == "Downloaded chapters stay on disk."
    assert find(dialog, "confirmCancel").property("text") == "Keep"
    assert find(dialog, "confirmAccept").property("text") == "Remove"
    assert answers == ANSWERS
    assert_quiet(quick_window)


@pytest.mark.parametrize("default, focused", [("cancel", "confirmCancel"),
                                              ("confirm", "confirmAccept")])
def test_cancel_is_focused_by_default_and_confirm_when_asked(
        qtbot, quick_window, find, answers, assert_quiet, default, focused):
    _activate(qtbot, quick_window)
    _confirm(quick_window, answers, default=default)
    dialog = _dialog(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: find(dialog, focused).property("activeFocus") is True, timeout=2000)
    assert _focused_name(quick_window) == focused
    assert_quiet(quick_window)


def test_confirm_button_accepts_once(qtbot, quick_window, find, answers, assert_quiet):
    _confirm(quick_window, answers)
    dialog = _dialog(qtbot, quick_window, find)
    _click(quick_window, find(dialog, "confirmAccept"))
    _closed(qtbot, quick_window)
    assert answers == {"confirm": 1, "cancel": 0}
    assert find(quick_window.window, "confirmLoader").property("item") is None
    assert_quiet(quick_window)


def test_cancel_button_rejects_once(qtbot, quick_window, find, answers, assert_quiet):
    _confirm(quick_window, answers)
    dialog = _dialog(qtbot, quick_window, find)
    _click(quick_window, find(dialog, "confirmCancel"))
    _closed(qtbot, quick_window)
    assert answers == {"confirm": 0, "cancel": 1}
    assert_quiet(quick_window)


def test_escape_rejects(qtbot, quick_window, find, answers, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    _activate(qtbot, quick_window)
    _confirm(quick_window, answers)
    _dialog(qtbot, quick_window, find)
    QTest.keyClick(quick_window.window, Qt.Key.Key_Escape)
    _closed(qtbot, quick_window)
    assert answers == {"confirm": 0, "cancel": 1}
    assert_quiet(quick_window)


def test_close_button_rejects(qtbot, quick_window, find, answers, assert_quiet):
    _confirm(quick_window, answers)
    dialog = _dialog(qtbot, quick_window, find)
    _click(quick_window, find(dialog, "dialogClose"))
    _closed(qtbot, quick_window)
    assert answers == {"confirm": 0, "cancel": 1}
    assert_quiet(quick_window)


def test_click_outside_does_not_close_a_confirm(qtbot, quick_window, find, answers, assert_quiet):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    _confirm(quick_window, answers)
    dialog = _dialog(qtbot, quick_window, find)
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, QPoint(6, 6))
    _flush()
    assert dialog.property("opened") is True
    assert quick_window.services.dialogs.depth == 1
    assert answers == ANSWERS
    assert_quiet(quick_window)


def test_danger_confirm_uses_the_red_fill(qtbot, quick_window, find, answers, assert_quiet):
    from PySide6.QtGui import QColor

    _confirm(quick_window, answers, danger=True)
    dialog = _dialog(qtbot, quick_window, find)
    fill = find(dialog, "confirmAccept").property("fillColor")
    assert fill.name(QColor.NameFormat.HexRgb).lower() == "#e08377"
    assert_quiet(quick_window)


def test_tab_stays_inside_the_dialog(qtbot, quick_window, find, answers, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    _activate(qtbot, quick_window)
    _confirm(quick_window, answers)
    dialog = _dialog(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: find(dialog, "confirmCancel").property("activeFocus") is True,
                    timeout=2000)
    inside = {"confirmCancel", "confirmAccept", "dialogClose"}
    seen = set()
    for _ in range(4):
        QTest.keyClick(quick_window.window, Qt.Key.Key_Tab)
        name = _focused_name(quick_window)
        assert name in inside, name
        seen.add(name)
    assert len(seen) > 1  # Tab moved
    assert_quiet(quick_window)


def test_second_confirm_shows_after_the_first_is_answered(
        qtbot, quick_window, find, answers, assert_quiet):
    # The newer request is on top; the first one shows again once the
    # second is answered.
    first = _confirm(quick_window, answers, title="First?")
    dialog = _dialog(qtbot, quick_window, find)
    assert dialog.property("serial") == first
    second = _confirm(quick_window, answers, title="Second?")
    _flush()
    dialog = _dialog(qtbot, quick_window, find)
    assert dialog.property("serial") == second
    assert find(dialog, "dialogTitle").property("text") == "Second?"
    _click(quick_window, find(dialog, "confirmAccept"))
    _flush()
    dialog = _dialog(qtbot, quick_window, find)
    assert dialog.property("serial") == first
    assert find(dialog, "dialogTitle").property("text") == "First?"
    _click(quick_window, find(dialog, "confirmCancel"))
    _closed(qtbot, quick_window)
    assert answers == {"confirm": 1, "cancel": 1}
    assert_quiet(quick_window)


def test_dialog_is_narrower_than_a_small_window(qtbot, quick_window, make_item, assert_quiet):
    window = quick_window.window
    window.resize(900, 600)
    # The window reports the new width at once; its content item (and the
    # popup overlay with it) follows when the platform delivers the resize.
    qtbot.waitUntil(lambda: window.contentItem().width() == pytest.approx(900), timeout=2000)
    holder = make_item(HEADER + """Item {
        property real confirmWidth: confirm.width
        property real wideWidth: wide.width
        ConfirmDialog { id: confirm }
        Dialog { id: wide; panelWidth: 5000 }
    }""")
    assert holder.property("confirmWidth") == pytest.approx(520)
    assert holder.property("wideWidth") == pytest.approx(900 - 32)
    assert_quiet(quick_window)


# S43 (16): a notice has one button, focused; Esc closes it too.
@pytest.mark.parametrize("close", ["button", "escape"])
def test_a_notice_has_one_focused_button(qtbot, quick_window, find, assert_quiet, close):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    closed = []
    _activate(qtbot, quick_window)
    quick_window.services.dialogs.notice("MeManga", "Some settings are not valid.",
                                         on_close=lambda: closed.append(1))
    dialog = _dialog(qtbot, quick_window, find)
    assert find(dialog, "confirmCancel").property("visible") is False
    accept = find(dialog, "confirmAccept")
    assert accept.property("text") == "OK"
    qtbot.waitUntil(lambda: accept.property("activeFocus") is True, timeout=2000)
    if close == "button":
        _click(quick_window, accept)
    else:
        QTest.keyClick(quick_window.window, Qt.Key.Key_Escape)
    _closed(qtbot, quick_window)
    assert closed == [1]
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_confirm(qtbot, quick_window, find, answers, dialog_walk,
                                           assert_quiet):
    _activate(qtbot, quick_window)
    _confirm(quick_window, answers)
    dialog = _dialog(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: find(dialog, "confirmCancel").property("activeFocus") is True,
                    timeout=2000)
    names = dialog_walk(quick_window, dialog)
    assert names[0] == "confirmCancel"
    assert sorted(names) == ["confirmAccept", "confirmCancel", "dialogClose"]
    assert_quiet(quick_window)


@pytest.mark.parametrize("close", ["accept", "cancel", "escape"])
def test_the_keys_go_back_to_the_opener(qtbot, quick_window, find, answers, assert_quiet,
                                        close):
    # Without motion a dialog closes at once, and Qt has given the keys
    # back to the opener before the keeper runs, without a ring. They go
    # back to the control that had them, with its ring.
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    _activate(qtbot, quick_window)
    opener = find(quick_window.window, "addButton")
    opener.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _confirm(quick_window, answers)
    dialog = _dialog(qtbot, quick_window, find)
    if close == "escape":
        QTest.keyClick(quick_window.window, Qt.Key.Key_Escape)
    else:
        _click(quick_window, find(dialog, "confirmAccept" if close == "accept"
                                  else "confirmCancel"))
    _closed(qtbot, quick_window)
    qtbot.waitUntil(lambda: _focused_name(quick_window) == "addButton", timeout=2000)
    assert opener.property("visualFocus") is True
    assert_quiet(quick_window)


def test_a_pointer_opener_gets_the_keys_back_without_a_ring(qtbot, quick_window, find,
                                                           answers, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    opener = find(quick_window.window, "addButton")
    opener.forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    _confirm(quick_window, answers)
    dialog = _dialog(qtbot, quick_window, find)
    _click(quick_window, find(dialog, "confirmCancel"))
    _closed(qtbot, quick_window)
    qtbot.waitUntil(lambda: _focused_name(quick_window) == "addButton", timeout=2000)
    assert opener.property("visualFocus") is False
    assert_quiet(quick_window)


def test_an_opener_hidden_meanwhile_is_left_alone(qtbot, quick_window, find, answers,
                                                  assert_quiet):
    # The dialog's page was left while it was open: its control is not
    # given the keys on a page no longer shown.
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = find(quick_window.window, "page_library")
    opener = find(page, "firstLaunchButton")
    opener.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _confirm(quick_window, answers)
    dialog = _dialog(qtbot, quick_window, find)
    quick_window.services.nav.go("downloads")
    qtbot.waitUntil(lambda: opener.property("visible") is False, timeout=2000)
    _click(quick_window, find(dialog, "confirmCancel"))
    _closed(qtbot, quick_window)
    qtbot.wait(50)
    assert opener.property("activeFocus") is False
    assert_quiet(quick_window)
