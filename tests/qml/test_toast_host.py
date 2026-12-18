"""The toast host: the queue's current toast at the bottom centre."""

from __future__ import annotations

import pytest


def _show(quick_window, text, kind="info", **kw):
    toasts = quick_window.services.toasts
    toasts.show(text, kind, **kw)
    toasts.timer.stop()  # the test decides when it leaves


def _toast(quick_window, find, qtbot):
    toast = find(quick_window.window, "toast")
    qtbot.waitUntil(lambda: toast.property("visible") is True, timeout=2000)
    return toast


# A control that had the keys before the toast, and a popup that takes them
# while it is open and gives them back when it closes, as the chapter menu
# does.
PROBE = """
import QtQuick
import QtQuick.Templates as T

Item {
    width: 40; height: 40

    function openPopup() { popup.open() }
    function closePopup() { popup.close() }

    Item {
        objectName: "earlier"
        width: 20; height: 20
        activeFocusOnTab: true
    }

    T.Popup {
        id: popup

        objectName: "probePopup"
        focus: true
        width: 20; height: 20
        contentItem: Item {}
    }
}
"""


def _earlier(make_item, find, qtbot):
    from PySide6.QtCore import Qt

    probe = make_item(PROBE)
    earlier = find(probe, "earlier")
    earlier.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: earlier.property("activeFocus") is True, timeout=2000)
    return probe, earlier


def _click(quick_window, link):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    # The row places the link on its next polish; a link that was hidden
    # takes no click before that.
    link.parentItem().ensurePolished()
    centre = link.mapToScene(QPointF(link.property("width") / 2, link.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _pointer_away(quick_window):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    QTest.mouseMove(quick_window.window, QPoint(4, 4))


def _scene_rect(item):
    from PySide6.QtCore import QPointF

    top_left = item.mapToScene(QPointF(0, 0))
    return top_left.x(), top_left.y(), item.property("width"), item.property("height")


def test_no_toast_initially(quick_window, find, assert_quiet):
    toast = find(quick_window.window, "toast")
    assert toast.property("visible") is False
    assert quick_window.services.toasts.visible is False
    assert_quiet(quick_window)


def test_toast_shows_text_bottom_centre(qtbot, quick_window, find, assert_quiet):
    _show(quick_window, "Library updated")
    toast = _toast(quick_window, find, qtbot)
    assert find(toast, "toastText").property("text") == "Library updated"
    x, y, w, h = _scene_rect(find(toast, "toastPanel"))
    window = quick_window.window
    assert x + w / 2 == pytest.approx(window.width() / 2, abs=1)
    assert window.height() - (y + h) == pytest.approx(28, abs=1)
    assert_quiet(quick_window)


@pytest.mark.parametrize("kind", ["warning", "error"])
def test_warning_and_error_show_their_dot(qtbot, quick_window, find, assert_quiet, kind):
    _show(quick_window, "Source is slow", kind)
    toast = _toast(quick_window, find, qtbot)
    assert find(toast, "toastDot").property("visible") is True
    assert_quiet(quick_window)


def test_info_has_no_dot(qtbot, quick_window, find, assert_quiet):
    _show(quick_window, "Saved")
    toast = _toast(quick_window, find, qtbot)
    assert find(toast, "toastDot").property("visible") is False
    assert find(toast, "toastAction").property("visible") is False
    assert_quiet(quick_window)


def test_action_link_runs_the_callback_and_hides(qtbot, quick_window, find, make_item,
                                                 assert_quiet):
    _, earlier = _earlier(make_item, find, qtbot)
    calls = []
    _show(quick_window, "Series removed", action_label="Undo", action=lambda: calls.append(1))
    toast = _toast(quick_window, find, qtbot)
    link = find(toast, "toastAction")
    assert link.property("visible") is True
    assert link.property("text") == "Undo"
    _click(quick_window, link)
    assert calls == [1]
    assert quick_window.services.toasts.visible is False
    # A click runs the action and leaves the keys where they were.
    assert link.property("activeFocus") is False
    assert earlier.property("activeFocus") is True
    qtbot.waitUntil(lambda: toast.property("visible") is False, timeout=2000)
    assert toast.property("holding") is False
    assert_quiet(quick_window)


def test_a_clicked_action_does_not_hold_its_follow_up(qtbot, quick_window, find, assert_quiet):
    # As Undo does: the action shows a toast of its own, without an action.
    toasts = quick_window.services.toasts
    _show(quick_window, "Chapter 4 marked read", action_label="Undo",
          action=lambda: toasts.show("Chapter 4 marked unread"))
    toast = _toast(quick_window, find, qtbot)
    link = find(toast, "toastAction")
    _click(quick_window, link)
    _pointer_away(quick_window)
    assert toasts.visible is True
    assert find(toast, "toastText").property("text") == "Chapter 4 marked unread"
    qtbot.waitUntil(lambda: toast.property("holding") is False, timeout=2000)
    assert toasts.timer.isActive()
    assert_quiet(quick_window)


def test_a_popup_after_a_clicked_action_does_not_hold_the_next_toast(
        qtbot, quick_window, find, make_item, assert_quiet):
    from PySide6.QtCore import QMetaObject

    toasts = quick_window.services.toasts
    probe, _ = _earlier(make_item, find, qtbot)
    _show(quick_window, "Chapter 3 marked read", action_label="Undo", action=lambda: None)
    toast = _toast(quick_window, find, qtbot)
    _click(quick_window, find(toast, "toastAction"))
    _pointer_away(quick_window)
    qtbot.waitUntil(lambda: toast.property("visible") is False, timeout=2000)
    # The chapter menu: it takes the keys and gives them back on closing.
    popup = find(probe, "probePopup")
    QMetaObject.invokeMethod(probe, "openPopup")
    qtbot.waitUntil(lambda: popup.property("opened") is True, timeout=2000)
    closed = []
    toasts.show("Chapter 4 marked read", "success", "Undo", lambda: None,
                on_close=lambda: closed.append(1))
    QMetaObject.invokeMethod(probe, "closePopup")
    qtbot.waitUntil(lambda: popup.property("visible") is False, timeout=2000)
    toast = _toast(quick_window, find, qtbot)
    assert find(toast, "toastAction").property("activeFocus") is False
    qtbot.waitUntil(lambda: toast.property("holding") is False, timeout=2000)
    assert toasts.timer.isActive()
    toasts.expire()
    assert closed == [1]
    assert_quiet(quick_window)


def test_enter_on_the_action_gives_the_keys_back(qtbot, quick_window, find, make_item,
                                                 assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    _, earlier = _earlier(make_item, find, qtbot)
    calls = []
    _show(quick_window, "Series removed", action_label="Undo", action=lambda: calls.append(1))
    toast = _toast(quick_window, find, qtbot)
    link = find(toast, "toastAction")
    link.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: link.property("activeFocus") is True, timeout=2000)
    assert toast.property("holding") is True  # focus on the shown action holds
    QTest.keyClick(quick_window.window, Qt.Key.Key_Return)
    assert calls == [1]
    qtbot.waitUntil(lambda: toast.property("visible") is False, timeout=2000)
    assert earlier.property("activeFocus") is True
    assert link.property("activeFocus") is False
    assert toast.property("holding") is False
    assert_quiet(quick_window)


@pytest.mark.parametrize("use", ["click", "enter"])
def test_a_used_action_does_not_leave_the_keys_on_the_next_toasts_action(
        qtbot, quick_window, find, make_item, assert_quiet, use):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    toasts = quick_window.services.toasts
    _, earlier = _earlier(make_item, find, qtbot)
    _show(quick_window, "Chapter 3 marked read", action_label="Undo", action=lambda: None)
    toast = _toast(quick_window, find, qtbot)
    link = find(toast, "toastAction")
    link.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: toast.property("holding") is True, timeout=2000)
    toasts.show("Chapter 4 marked read", "success", "Undo", lambda: None)  # waits its turn
    if use == "click":
        _click(quick_window, link)
        _pointer_away(quick_window)
    else:
        QTest.keyClick(quick_window.window, Qt.Key.Key_Return)
    assert find(toast, "toastText").property("text") == "Chapter 4 marked read"
    assert link.property("visible") is True
    assert link.property("activeFocus") is False
    assert earlier.property("activeFocus") is True
    qtbot.waitUntil(lambda: toast.property("holding") is False, timeout=2000)
    assert toasts.timer.isActive()
    assert_quiet(quick_window)


def test_a_next_toast_without_an_action_is_not_held_by_the_focus(qtbot, quick_window, find,
                                                                 assert_quiet):
    from PySide6.QtCore import Qt

    toasts = quick_window.services.toasts
    _show(quick_window, "Series removed", action_label="Undo", action=lambda: None)
    toast = _toast(quick_window, find, qtbot)
    link = find(toast, "toastAction")
    link.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: toast.property("holding") is True, timeout=2000)
    toasts.show("Library updated")
    toasts.expire()
    assert find(toast, "toastText").property("text") == "Library updated"
    assert link.property("visible") is False
    assert link.property("activeFocus") is False
    assert toast.property("holding") is False
    assert toasts.timer.isActive()
    assert_quiet(quick_window)


def test_expire_hides_the_toast(qtbot, quick_window, find, assert_quiet):
    _show(quick_window, "Bye")
    toast = _toast(quick_window, find, qtbot)
    quick_window.services.toasts.expire()
    qtbot.waitUntil(lambda: toast.property("visible") is False, timeout=2000)
    assert_quiet(quick_window)


def test_long_text_wraps_inside_the_window(qtbot, quick_window, find, assert_quiet):
    words = " ".join(["chapter"] * 26)  # 207 characters, cut to 200
    _show(quick_window, words, "error")
    toast = _toast(quick_window, find, qtbot)
    _, _, width, _ = _scene_rect(find(toast, "toastPanel"))
    assert width <= quick_window.window.width() - 32
    assert width <= 520 + 0.5
    assert find(toast, "toastText").property("lineCount") > 1
    assert_quiet(quick_window)


def test_a_long_word_wraps_inside_the_toast(qtbot, quick_window, find, assert_quiet):
    word = "x" * 200  # a path or an error code: no space to break at
    _show(quick_window, word, "error")
    toast = _toast(quick_window, find, qtbot)
    label = find(toast, "toastText")
    qtbot.waitUntil(lambda: label.property("lineCount") > 1, timeout=2000)
    assert label.property("contentWidth") <= label.property("width") + 0.5
    assert_quiet(quick_window)


def test_each_toast_is_announced_once(qtbot, quick_window, find, assert_quiet):
    toasts = quick_window.services.toasts
    _show(quick_window, "Library updated")
    toast = _toast(quick_window, find, qtbot)
    host = toast.parentItem()
    first = toasts.serial
    qtbot.waitUntil(lambda: host.property("announcedSerial") == first, timeout=2000)
    # The toast's text is its accessible name and what is announced.
    assert toast.property("text") == "Library updated"
    _show(quick_window, "Source is slow", "warning")
    assert host.property("announcedSerial") == first  # it waits its turn
    toasts.expire()
    qtbot.waitUntil(lambda: host.property("announcedSerial") == first + 1, timeout=2000)
    assert toast.property("text") == "Source is slow"
    assert_quiet(quick_window)
