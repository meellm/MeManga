"""Sync now in the real window, offscreen.

The providers are the engine tests' fake at the requests boundary, guarded
so that every request comes from the tracker thread; tokens live in an
in-memory keyring with the same guard. Ids, titles and tokens are
invented.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import requests

from memanga.gui import tracker_service as ts
from memanga.gui import tracker_texts as tt
from memanga.trackers.model import ANILIST, MAL, PROVIDERS, RemoteEntry, snapshot_record
from memanga.trackers.tokens import Tokens

from test_trackers_sync import (
    ACCOUNT_IDS,
    ACCOUNT_NAME,
    ANILIST_TOKEN,
    CIDS,
    FETCHED,
    MAL_CLIENT,
    MAL_TOKENS,
    body,
    series,
)

from ..test_tracker_sync_requests import GuardedKeyring, GuardedTrackers
from .test_tracker_dialogs import labels_whole

LONG = "A very long series title " * 12


def _library(kind):
    """``(manga, local progress, fake entries, snapshots)``."""
    if kind == "many":
        manga = [series(f"Held {n:02}", {ANILIST: 31000 + n}) for n in range(40)]
        manga.append(series(LONG.strip(), {ANILIST: 32000}))
        local = {f"Held {n:02}": 17 for n in range(40)}
        local[LONG.strip()] = 9
        entries = [(ANILIST, 31000 + n, "CURRENT", 16, 17) for n in range(40)]
        entries.append((ANILIST, 32000, "CURRENT", 5, None))
        return manga, local, entries, []
    manga = [
        series("Pulled", {ANILIST: 30001, MAL: 40001}),
        series("Ahead", {ANILIST: 30004}),
        series("Last", {ANILIST: 30002}),
        series("Removed", {MAL: 40005}),
    ]
    local = {"Pulled": 12, "Ahead": 9, "Last": 17, "Removed": 6}
    entries = [(ANILIST, 30001, "CURRENT", 50, None), (MAL, 40001, "dropped", 40, None),
               (ANILIST, 30004, "CURRENT", 5, None), (ANILIST, 30002, "CURRENT", 16, 17)]
    return manga, local, entries, [("Removed", MAL, 40005)]


@pytest.fixture
def sync_home(request, isolated_home, monkeypatch):
    """Both trackers connected; a library whose read has a raise, sends
    and held rows ("base"), or 40 held rows and a very long title
    ("many"). Listed before ``app_window`` so the window reads it."""
    from memanga.config import Config
    from memanga.state import State
    from memanga.trackers import http, tokens
    from memanga.trackers.tokens import TokenStore

    monkeypatch.setattr(ts, "START_DELAY_MS", 10 ** 8)  # no start drain
    kind = getattr(request, "param", "base")
    manga, local, entries, snapshots = _library(kind)
    root = isolated_home / ".config" / "memanga"
    config = Config(config_dir=root)
    for key in ("gui.network_check", "gui.auto_check", "gui.mangadex_cover_fallback"):
        config.set(key, False)
    config.set("trackers.mal.client_id", MAL_CLIENT)
    config.set("manga", manga)
    config.save()
    state = State(config_dir=root)
    for provider in PROVIDERS:
        state.trackers.connect_account(provider, ACCOUNT_IDS[provider], ACCOUNT_NAME,
                                       connection_id=CIDS[provider], auth_state="ok")
    for title, value in local.items():
        state.library.raise_read_elsewhere_upto(title, value)
    for title, provider, media_id in snapshots:
        entry = RemoteEntry(provider, media_id, "reading", 5, None, False, None, None)
        state.trackers.set_snapshot(title, provider, snapshot_record(entry, FETCHED))
    state.save()
    keyring = GuardedKeyring()
    monkeypatch.setattr(tokens, "_system_keyring", lambda: keyring)
    store = TokenStore(root)
    store.save(ANILIST, CIDS[ANILIST], Tokens(ANILIST_TOKEN))
    store.save(MAL, CIDS[MAL], MAL_TOKENS)
    keyring.strict = True
    fake = GuardedTrackers()
    for provider, media_id, status, progress, total in entries:
        fake.add(provider, media_id, status, progress, total=total)
    monkeypatch.setattr(requests, "Session",
                        lambda: SimpleNamespace(request=fake.request, close=lambda: None))
    monkeypatch.setattr(http, "_shared", {})
    yield SimpleNamespace(root=root, fake=fake, keyring=keyring)
    fake.gate.set()
    keyring.gate.set()


def files(home):
    return {n: (home.root / n).read_bytes() for n in ("config.yaml", "state.json")}


def check_threads(home):
    assert home.fake.violations == [] and home.keyring.violations == []


def open_sync(window, qtbot):
    page = window._pages["settings"]
    page._switch_tab("trackers")
    page._refresh_trackers()
    page._open_tracker_sync()
    dialog = page._tracker_dialog
    assert dialog is not None
    qtbot.waitUntil(lambda: dialog._data is not None, timeout=10000)
    return page, dialog


def held_boxes(dialog):
    return {row["title"]: box for row, box, _s, _n in dialog._held}


def test_from_the_tab_by_keyboard_to_a_review_where_enter_applies_nothing(
        sync_home, app_window, qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    app_window.show()
    app_window.activateWindow()
    qtbot.waitUntil(lambda: QApplication.activeWindow() is app_window, timeout=5000)
    app_window.show_page("settings")
    page = app_window._pages["settings"]
    page._switch_tab("trackers")
    page._refresh_trackers()
    page._tracker_auto_sync.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(page._tracker_auto_sync.hasFocus, timeout=2000)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
    qtbot.waitUntil(page._tracker_sync_btn.hasFocus, timeout=2000)
    QTest.keyClick(page._tracker_sync_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: page._tracker_dialog is not None, timeout=5000)
    dialog = page._tracker_dialog
    assert dialog.status.text() == "Reading AniList and MyAnimeList…"
    assert dialog.cancel_btn.isDefault() and dialog.focusWidget() is dialog.cancel_btn
    before = files(sync_home)
    qtbot.waitUntil(lambda: dialog._data is not None, timeout=10000)
    assert dialog.raise_box.isChecked() and dialog.send_box.isChecked()
    assert dialog._held and all(not box.isChecked() for box in held_boxes(dialog).values())
    assert dialog.summary.text() == "Raise 1 here · send 2 · 0 of 3 held updates."
    assert not dialog.apply_btn.isDefault() and not dialog.apply_btn.autoDefault()
    assert dialog.apply_btn.accessibleDescription() == dialog.summary.text()
    # The read arrived with held rows: the dialog is the active window and
    # keyboard focus is on the first section box, in the application.
    qtbot.waitUntil(lambda: QApplication.activeWindow() is dialog, timeout=5000)
    assert QApplication.focusWidget() is dialog.raise_box
    QTest.keyClick(dialog.raise_box, Qt.Key.Key_Return)  # Enter presses Cancel
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)
    qtbot.wait(300)
    assert sync_home.fake.writes() == [] and files(sync_home) == before
    check_threads(sync_home)


def test_unticking_a_section_takes_its_dependent_rows_out(sync_home, app_window, qtbot):
    page, dialog = open_sync(app_window, qtbot)
    resume = held_boxes(dialog)["Pulled"]
    resume.setChecked(True)  # a consent that needs both sections
    assert dialog.summary.text() == "Raise 1 here · send 2 · 1 of 3 held updates."
    dialog.raise_box.setChecked(False)
    send_lines = [dialog.send_list.item(i).text() for i in range(dialog.send_list.count())]
    assert any(line.startswith("Pulled: MyAnimeList")
               and line.endswith("(not applied: needs the raise above)")
               for line in send_lines)
    assert dialog.summary.text() == "Raise 0 here · send 1 · 0 of 3 held updates."
    assert not resume.isEnabled() and not resume.isChecked()
    need = next(n for row, box, _s, n in dialog._held if box is resume)
    assert need.text() == tt.NEEDS_RAISE and not need.isHidden()
    dialog.send_box.setChecked(False)
    assert dialog.summary.text() == tt.NOTHING_SELECTED
    assert not dialog.apply_btn.isEnabled()
    dialog.raise_box.setChecked(True)
    assert not resume.isEnabled() and not resume.isChecked()  # still needs the send
    assert need.text() == tt.NEEDS_SEND
    dialog.send_box.setChecked(True)
    assert resume.isEnabled() and not resume.isChecked()  # never ticked by a section
    dialog.reject()
    check_threads(sync_home)


def test_a_held_last_chapter_is_whole_and_only_a_ticked_one_is_sent(
        sync_home, app_window, qtbot):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    app_window.show()
    app_window.activateWindow()
    qtbot.waitUntil(lambda: QApplication.activeWindow() is app_window, timeout=5000)
    page, dialog = open_sync(app_window, qtbot)
    # Its normal show activates the dialog; the read with held rows that
    # arrives meanwhile must not take that away.
    qtbot.waitUntil(lambda: QApplication.activeWindow() is dialog, timeout=5000)
    row, box, statement, _need = next(h for h in dialog._held if h[0]["title"] == "Last")
    text = statement.text()
    assert "Completed" in text and "volumes read" in text  # before any tick
    assert statement.height() >= statement.heightForWidth(statement.width())
    assert box.accessibleName() == "Send chapter 17 of Last to AniList"
    assert box.accessibleDescription() == text
    # Neither section box nor Read again ever ticks a held box.
    for section in (dialog.raise_box, dialog.send_box):
        section.setChecked(False)
        section.setChecked(True)
    assert not any(b.isChecked() for b in held_boxes(dialog).values())
    held_boxes(dialog)["Last"].setChecked(True)  # a consent, then Read again
    assert held_boxes(dialog)["Last"].isChecked()
    dialog.read_again_btn.click()
    qtbot.waitUntil(lambda: dialog._data is not None and bool(dialog._held),
                    timeout=10000)
    assert not any(b.isChecked() for b in held_boxes(dialog).values())

    # A second read with held rows has arrived. Nothing activates the
    # dialog or sets focus here: let pending events run (a stray window
    # would take the activation within them), then check, then go on by
    # keyboard only: Tab, Shift+Tab, Tab to the box (the scroll area
    # follows), Space, Tab to Apply, Space.
    qtbot.wait(200)
    assert QApplication.activeWindow() is dialog
    assert QApplication.focusWidget() is dialog.raise_box
    QTest.keyClick(dialog.raise_box, Qt.Key.Key_Tab)
    assert QApplication.focusWidget() is dialog.raise_list
    QTest.keyClick(dialog.raise_list, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert QApplication.focusWidget() is dialog.raise_box
    box = held_boxes(dialog)["Last"]
    for _ in range(12):
        if box.hasFocus():
            break
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
        qtbot.wait(20)
    assert box.hasFocus()
    viewport = dialog._scroll.viewport()
    top = box.mapTo(viewport, QPoint(0, 0)).y()
    assert 0 <= top and top + box.height() <= viewport.height()
    QTest.keyClick(box, Qt.Key.Key_Space)
    assert box.isChecked()
    for _ in range(12):
        if dialog.apply_btn.hasFocus():
            break
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
        qtbot.wait(20)
    assert dialog.apply_btn.hasFocus()
    QTest.keyClick(dialog.apply_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: not dialog.outcome.isHidden(), timeout=10000)
    al = {body(w)["mediaId"]: body(w) for w in sync_home.fake.writes(ANILIST)}
    assert al[30002] == {"mediaId": 30002, "progress": 17}
    assert (MAL, 40005) not in sync_home.fake.entries  # the other held row
    assert "were not ticked" in dialog.outcome.text() or \
        "was not ticked" in dialog.outcome.text()
    check_threads(sync_home)


def test_stop_during_the_apply_says_what_stays(sync_home, app_window, qtbot):
    page, dialog = open_sync(app_window, qtbot)
    sync_home.fake.gate.clear()
    sync_home.fake.started.clear()
    dialog.apply_btn.click()
    assert sync_home.fake.started.wait(5)
    assert not dialog.stop_btn.isHidden() and dialog.cancel_btn.isHidden()
    assert dialog.status.text() == tt.APPLYING_TEXT
    dialog.stop_btn.click()
    assert dialog.status.text() == tt.STOPPING_TEXT and not dialog.stop_btn.isEnabled()
    sync_home.fake.gate.set()
    qtbot.waitUntil(lambda: not dialog.outcome.isHidden(), timeout=10000)
    assert dialog.result_text.text() == tt.STOPPED_TEXT
    assert dialog.outcome.text().startswith("1 raised here, 1 sent, 0 not sent, 1 still "
                                            "queued.")
    assert dialog.outcome.accessibleName() == dialog.outcome.text()
    shown = " ".join([dialog.result_text.text(), dialog.outcome.text()]
                     + [dialog.results_list.item(i).text()
                        for i in range(dialog.results_list.count())])
    assert "cancel" not in shown.lower() and "undone" not in shown
    assert dialog.close_done_btn.isDefault()
    assert dialog.focusWidget() is dialog.close_done_btn
    check_threads(sync_home)


def test_an_outdated_read_changes_nothing_and_a_closed_apply_is_told(
        sync_home, app_window, qtbot, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from memanga.gui.pages import settings as settings_mod

    toasts = []
    monkeypatch.setattr(settings_mod, "Toast",
                        lambda parent, message, **kw: toasts.append(message))
    page, dialog = open_sync(app_window, qtbot)
    manga = app_window.config.get("manga")
    app_window.config.set("manga", [m for m in manga if m["title"] != "Removed"])
    before = files(sync_home)
    calls = len(sync_home.fake.calls)
    dialog.apply_btn.click()
    qtbot.waitUntil(lambda: dialog.status.text() == tt.outdated_text("library"),
                    timeout=10000)
    assert dialog.focusWidget() is dialog.read_again_btn
    assert dialog.cancel_btn.isDefault()
    assert files(sync_home) == before and len(sync_home.fake.calls) == calls
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)

    app_window.config.set("manga", manga)
    page, dialog = open_sync(app_window, qtbot)
    sync_home.fake.gate.clear()
    sync_home.fake.started.clear()
    dialog.apply_btn.click()
    assert sync_home.fake.started.wait(5)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)  # closing during the apply: a stop
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)
    sync_home.fake.gate.set()
    qtbot.waitUntil(lambda: bool(toasts), timeout=10000)
    assert toasts == ["Tracker sync stopped (details in Notifications)"]
    told = [n["message"] for n in app_window.app_state.get_notifications()
            if n["message"].startswith("Tracker sync")]
    assert len(told) == 1 and told[0].startswith("Tracker sync stopped: ")
    qtbot.waitUntil(lambda: page._tracker_facts is not None, timeout=10000)
    check_threads(sync_home)


@pytest.mark.parametrize("sync_home", ["many"], indirect=True)
def test_a_long_read_fits_the_smallest_window(sync_home, app_window, qtbot):
    from PySide6.QtCore import QPoint, QRect, Qt

    app_window.resize(900, 600)
    app_window.show()
    qtbot.wait(50)
    page, dialog = open_sync(app_window, qtbot)
    qtbot.wait(100)
    assert len(dialog._held) == 40
    # The dialog is a window of its own: compare in screen coordinates.
    panel = QRect(dialog.panel.mapToGlobal(QPoint(0, 0)), dialog.panel.size())
    window = QRect(app_window.mapToGlobal(QPoint(0, 0)), app_window.size())
    assert window.contains(panel), (panel, window)
    labels_whole(dialog, qtbot)
    assert dialog._scroll.focusPolicy() == Qt.FocusPolicy.NoFocus

    def tab_stop(w):
        return (dialog.isAncestorOf(w) and w.isVisible()
                and w.focusPolicy().value & Qt.FocusPolicy.TabFocus.value)
    order, w = [], dialog.send_box
    for _ in range(400):
        if tab_stop(w) and w not in order:
            order.append(w)
        w = w.nextInFocusChain()
        if w is dialog.send_box:
            break
    boxes = [box for _row, box, _s, _n in dialog._held]
    positions = [order.index(b) for b in boxes]
    assert positions == sorted(positions)
    assert order.index(dialog.send_list) < positions[0]
    assert positions[-1] < order.index(dialog.apply_btn) < order.index(dialog.cancel_btn)
    item = dialog.send_list.item(0)
    assert LONG.strip() in item.text() and item.toolTip() == item.text()
    assert dialog.send_list.textElideMode() == Qt.TextElideMode.ElideNone
    assert not (item.flags() & Qt.ItemFlag.ItemIsUserCheckable)
    dialog.reject()
    check_threads(sync_home)
