"""The tracker dialogs of Settings → Trackers, in the real window,
offscreen.

The same fakes as the Trackers tab tests: requests at the requests
boundary, an in-memory keyring, a recorded (never opened) browser, and
the real MyAnimeList listener on a free loopback port. Ids, names and
tokens are invented.
"""

from __future__ import annotations

import socket
from urllib.parse import parse_qs, urlencode, urlsplit

from memanga.gui import tracker_texts as tt

from ..pages.test_settings_trackers import (  # noqa: F401  (tracker_home: fixture)
    check_threads,
    link,
    tracker_home,
)
from ..test_tracker_accounts import (
    ANILIST_CLIENT,
    NEW_NAME,
    OLD_NAME,
    jwt,
    port_free,
)


def open_connect(window, provider):
    page = window._pages["settings"]
    page._open_tracker_connect(provider)
    dialog = page._tracker_dialog
    assert dialog is not None and dialog.isVisible()
    return page, dialog


def closed(page):
    return page._tracker_dialog is None


def signin_done(window):
    thread = window.trackers._signin_thread
    return thread is None or not thread.is_alive()


def labels_whole(dialog, qtbot):
    """Every visible button with a label shows all of it: never narrower
    than its size hint, wider than its text, inside the panel (a body
    button inside the body's margins), and clear of every other button."""
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtWidgets import QPushButton

    qtbot.wait(50)  # the layouts settle in the event loop
    panel, body = dialog.panel, dialog._body_w
    m = dialog.body_layout.contentsMargins()
    inner = body.rect().adjusted(m.left(), m.top(), -m.right(), -m.bottom())
    shown = [b for b in dialog.findChildren(QPushButton) if b.isVisible() and b.text()]
    assert shown
    placed = []
    for b in shown:
        text = b.text()
        assert b.width() >= b.sizeHint().width(), (text, b.width(), b.sizeHint().width())
        assert b.fontMetrics().horizontalAdvance(text) < b.width(), (text, b.width())
        assert panel.rect().contains(QRect(b.mapTo(panel, QPoint(0, 0)), b.size())), text
        if body.isAncestorOf(b):
            assert inner.contains(QRect(b.mapTo(body, QPoint(0, 0)), b.size())), text
        placed.append((text, QRect(b.mapTo(dialog, QPoint(0, 0)), b.size())))
    for n, (first, one) in enumerate(placed):
        for second, other in placed[n + 1:]:
            assert not one.intersects(other), (first, second)


def mal_rows(dialog):
    """The waiting step: open and copy share the first row, paste is
    below; the first row has headroom, and one row could not have held
    all three (the reason for two rows)."""
    gap = 8  # the action rows' spacing
    m = dialog.body_layout.contentsMargins()
    row = dialog._body_w.width() - m.left() - m.right()
    opener, copy, paste = dialog.open_btn, dialog.copy_btn, dialog.paste_btn
    assert opener.y() == copy.y()
    assert paste.y() >= opener.y() + opener.height()
    first = opener.sizeHint().width() + gap + copy.sizeHint().width()
    three = first + gap + paste.sizeHint().width()
    widths = {b.text(): (b.width(), b.sizeHint().width()) for b in (opener, copy, paste)}
    print(f"tracker dialog rows: row={row} first={first} ({first / row:.0%}) "
          f"three={three} buttons(width, hint)={widths}")
    assert first <= 0.85 * row, (first, row)
    assert three > row, (three, row)  # if not, the cause was another one



def test_anilist_masked_field_browser_and_connect(tracker_home, app_window, qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QLineEdit

    app_window.app_state.trackers.disconnect("anilist")
    page, dialog = open_connect(app_window, "anilist")
    labels_whole(dialog, qtbot)  # first step
    field = dialog.field
    assert field.echoMode() == QLineEdit.EchoMode.Password
    assert field.inputMethodHints() & Qt.InputMethodHint.ImhSensitiveData
    assert field.inputMethodHints() & Qt.InputMethodHint.ImhHiddenText
    assert field.completer() is None
    clipboard = QGuiApplication.clipboard()
    clipboard.setText("before")
    field.insert("secret-text")
    field.selectAll()
    field.copy()
    assert clipboard.text() == "before"  # a masked field cannot be copied from
    field.clear()

    dialog.open_btn.click()
    [url] = tracker_home.opened
    query = parse_qs(urlsplit(url).query)
    assert query == {"client_id": [ANILIST_CLIENT], "response_type": ["token"]}

    token = jwt()
    clipboard.setText(token[:30] + "\n" + token[30:])  # wrapped over two lines
    field.paste()
    assert field.text()
    assert dialog.connect_btn.isEnabled()
    dialog.connect_btn.click()
    assert field.text() == ""  # handed over and cleared in the same call
    qtbot.waitUntil(lambda: dialog.outcome.text().startswith(
        f"Connected to AniList as {NEW_NAME}."), timeout=5000)
    assert "public activity" in dialog.outcome.text()
    assert dialog.outcome.accessibleName() == dialog.outcome.text()
    dialog.close_done_btn.click()
    qtbot.waitUntil(lambda: closed(page), timeout=5000)
    check_threads(tracker_home)



def test_anilist_escape_before_and_during_the_identity_request(tracker_home, app_window,
                                                               qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app_window.app_state.trackers.disconnect("anilist")
    files = sorted(p.name for p in tracker_home.root.iterdir())
    values = dict(tracker_home.vault.values)
    page, dialog = open_connect(app_window, "anilist")
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: closed(page), timeout=5000)

    tracker_home.remote.identity_gate.clear()
    page, dialog = open_connect(app_window, "anilist")
    dialog.field.insert(jwt())
    dialog.connect_btn.click()
    assert tracker_home.remote.identity_started.wait(5)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: closed(page), timeout=5000)
    assert page._tracker_receivers == {}
    tracker_home.remote.identity_gate.set()
    qtbot.waitUntil(lambda: not app_window.trackers.busy, timeout=5000)
    qtbot.wait(300)  # a late result would be polled by now
    assert app_window.app_state.trackers.get_account("anilist") is None
    assert dict(tracker_home.vault.values) == values
    assert sorted(p.name for p in tracker_home.root.iterdir()) == files
    assert app_window.events._last_error == ""
    check_threads(tracker_home)



def test_myanimelist_listener_cancel_escape_paste_form_and_a_held_port(
        tracker_home, app_window, qtbot, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtTest import QTest

    port = tracker_home.port
    bound_at_open = []

    def open_url(url):
        bound_at_open.append(not port_free(port, within=0))
        tracker_home.opened.append(url.toString())
        return True
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(open_url))

    def started(dialog):
        dialog.open_btn.click()
        qtbot.waitUntil(lambda: bool(tracker_home.opened), timeout=5000)

    # Cancel.
    page, dialog = open_connect(app_window, "mal")
    assert dialog.field.isHidden()
    labels_whole(dialog, qtbot)  # first step
    started(dialog)
    assert bound_at_open == [True]  # the listener was bound before the browser
    assert dialog.waiting.text() == "Waiting for the browser (up to 5 minutes)…"
    labels_whole(dialog, qtbot)  # waiting, with a listener
    mal_rows(dialog)
    dialog.cancel_btn.click()
    assert port_free(port, within=1.0)
    qtbot.waitUntil(lambda: signin_done(app_window), timeout=5000)

    # Esc.
    tracker_home.opened.clear()
    page, dialog = open_connect(app_window, "mal")
    started(dialog)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert port_free(port, within=1.0)
    qtbot.waitUntil(lambda: signin_done(app_window) and closed(page), timeout=5000)

    # The paste form closes the port and keeps the sign-in.
    tracker_home.opened.clear()
    page, dialog = open_connect(app_window, "mal")
    started(dialog)
    dialog.paste_btn.click()
    assert not dialog.field.isHidden() and dialog.waiting.isHidden()
    assert port_free(port, within=1.0)
    labels_whole(dialog, qtbot)  # paste form
    state = parse_qs(urlsplit(tracker_home.opened[0]).query)["state"][0]
    dialog.field.insert(f"http://localhost:{port}/oauth/callback?" + urlencode(
        [("code", "x" * 20), ("state", "not-" + state)]))
    dialog.connect_btn.click()
    qtbot.waitUntil(lambda: dialog.status.text().startswith(
        "That address is not from the MyAnimeList sign-in"), timeout=5000)
    assert tracker_home.remote.token_calls == []
    # That sign-in ended: a paste has nowhere to go until a new one starts,
    # and the dialog says how.
    assert dialog.waiting.text() == tt.MAL_START_AGAIN
    labels_whole(dialog, qtbot)  # after a failed result
    dialog.field.insert(f"http://localhost:{port}/oauth/callback?code=x&state=y")
    assert not dialog.connect_btn.isEnabled()
    assert dialog.open_btn.isDefault()
    qtbot.waitUntil(lambda: signin_done(app_window), timeout=5000)
    dialog.open_btn.click()  # a new attempt, without a listener
    qtbot.waitUntil(lambda: len(tracker_home.opened) == 2, timeout=5000)
    assert dialog.connect_btn.isEnabled() and dialog.waiting.isHidden()
    assert dialog.connect_btn.isDefault()
    dialog.cancel_btn.click()
    qtbot.waitUntil(lambda: signin_done(app_window) and closed(page), timeout=5000)

    # A port another program holds: its sentence and the paste form.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", port))
        held.listen(1)
        page, dialog = open_connect(app_window, "mal")
        dialog.open_btn.click()
        qtbot.waitUntil(lambda: dialog.status.text() == (
            f"Port {port} is in use by another program. Paste the address instead."),
            timeout=5000)
        assert not dialog.field.isHidden()
        assert dialog.waiting.text() == tt.MAL_START_AGAIN
        labels_whole(dialog, qtbot)  # the held-port form
        dialog.field.insert("x")
        assert not dialog.connect_btn.isEnabled()
        dialog.cancel_btn.click()
    check_threads(tracker_home)



def test_an_account_switch_defaults_to_cancel(tracker_home, app_window, qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    block = dict(app_window.app_state.trackers.get_account("anilist"))
    page, dialog = open_connect(app_window, "anilist")
    dialog.field.insert(jwt())
    dialog.connect_btn.click()
    qtbot.waitUntil(lambda: not dialog.switch_btn.isHidden(), timeout=5000)
    labels_whole(dialog, qtbot)  # the switch question
    question = dialog.question.text()
    assert OLD_NAME in question and NEW_NAME in question
    assert dialog.cancel_btn.isDefault() and not dialog.switch_btn.isDefault()
    assert dialog.focusWidget() is dialog.cancel_btn
    QTest.keyClick(dialog.cancel_btn, Qt.Key.Key_Return)  # Enter: the safe answer
    qtbot.waitUntil(lambda: closed(page), timeout=5000)
    qtbot.wait(200)
    assert app_window.app_state.trackers.get_account("anilist") == block

    page, dialog = open_connect(app_window, "anilist")
    dialog.field.insert(jwt())
    dialog.connect_btn.click()
    qtbot.waitUntil(lambda: not dialog.switch_btn.isHidden(), timeout=5000)
    dialog.switch_btn.click()
    qtbot.waitUntil(lambda: dialog.outcome.text().startswith(
        f"Connected to AniList as {NEW_NAME}."), timeout=5000)
    assert app_window.app_state.trackers.get_account("anilist")["account"]["name"] \
        == NEW_NAME
    check_threads(tracker_home)



def test_disconnect_defaults_to_cancel_and_says_how_to_revoke(tracker_home, app_window,
                                                              qtbot):
    link(app_window, "One", "Two", due=False)
    page = app_window._pages["settings"]
    page._open_tracker_disconnect("anilist")
    dialog = page._tracker_dialog
    assert dialog.question.text() == tt.disconnect_question("anilist", OLD_NAME)
    assert "state.json.bak" in dialog.question.text()
    labels_whole(dialog, qtbot)  # the question
    assert dialog.cancel_btn.isDefault() and not dialog.disconnect_btn.isDefault()
    assert not dialog.forget_check.isChecked()
    assert dialog.forget_check.text() == "Also remove the links of 2 series"

    tracker_home.vault.keep_on_delete = True
    dialog.disconnect_btn.click()
    qtbot.waitUntil(lambda: dialog.status.text().startswith(
        "Could not remove the saved AniList sign-in."), timeout=5000)
    assert app_window.app_state.trackers.get_account("anilist") is not None
    assert dialog.disconnect_btn.isEnabled()

    tracker_home.vault.keep_on_delete = False
    dialog.disconnect_btn.click()
    qtbot.waitUntil(lambda: "To revoke access, remove MeManga in your AniList "
                    "account settings." in dialog.outcome.text(), timeout=5000)
    assert "2 links kept." in dialog.outcome.text()
    assert app_window.app_state.trackers.get_account("anilist") is None
    assert all(m["trackers"] for m in app_window.config.get("manga"))
    check_threads(tracker_home)



def test_a_keyboard_only_anilist_connect(tracker_home, app_window, qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from PySide6.QtWidgets import QApplication

    app_window.app_state.trackers.disconnect("anilist")
    app_window.show()
    app_window.activateWindow()
    qtbot.waitUntil(lambda: QApplication.activeWindow() is app_window, timeout=5000)
    app_window.show_page("settings")
    page = app_window._pages["settings"]
    page._switch_tab("trackers")
    page._refresh_trackers()
    ui = page._tracker_ui["anilist"]
    page._tracker_auto_sync.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(page._tracker_auto_sync.hasFocus, timeout=2000)
    for expected in (ui["entry"], ui["connect"]):
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
        qtbot.waitUntil(expected.hasFocus, timeout=2000)
    QTest.keyClick(ui["connect"], Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: page._tracker_dialog is not None, timeout=5000)
    dialog = page._tracker_dialog
    assert dialog.focusWidget() is dialog.open_btn  # focus on the first action
    QTest.keyClick(dialog.open_btn, Qt.Key.Key_Space)
    assert len(tracker_home.opened) == 1
    QTest.keyClick(dialog.open_btn, Qt.Key.Key_Tab)
    QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
    assert dialog.focusWidget() is dialog.field
    QTest.keyClicks(dialog.field, jwt())
    QTest.keyClick(dialog.field, Qt.Key.Key_Return)  # Connect is the default
    qtbot.waitUntil(lambda: bool(dialog.outcome.text()), timeout=5000)
    assert dialog.outcome.accessibleName() == dialog.outcome.text()
    assert dialog.outcome.text().startswith(f"Connected to AniList as {NEW_NAME}.")
    assert dialog.close_done_btn.isDefault()
    assert dialog.focusWidget() is dialog.close_done_btn
    QTest.keyClick(dialog.close_done_btn, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: closed(page), timeout=5000)
    check_threads(tracker_home)
