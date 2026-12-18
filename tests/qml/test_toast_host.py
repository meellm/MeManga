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


def test_action_link_runs_the_callback_and_hides(qtbot, quick_window, find, assert_quiet):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    calls = []
    _show(quick_window, "Series removed", action_label="Undo", action=lambda: calls.append(1))
    toast = _toast(quick_window, find, qtbot)
    link = find(toast, "toastAction")
    assert link.property("visible") is True
    assert link.property("text") == "Undo"
    # The row places the link on its next polish; a link that was hidden
    # takes no click before that.
    link.parentItem().ensurePolished()
    centre = link.mapToScene(QPointF(link.property("width") / 2, link.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())
    assert calls == [1]
    assert quick_window.services.toasts.visible is False
    qtbot.waitUntil(lambda: toast.property("visible") is False, timeout=2000)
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
