"""Settings → Trackers in the real window, offscreen.

Requests are faked at the requests boundary and tokens live in an
in-memory keyring (shared fakes); a keyring call or a provider request
from the Qt thread is recorded and fails the test. Opening a browser is
recorded, never done. Ids, names and tokens are invented.
"""

from __future__ import annotations

import copy
import json
import logging
import time
from types import SimpleNamespace

import pytest
import requests

from memanga.gui import tracker_service as ts
from memanga.gui import tracker_texts as tt
from memanga.trackers.model import RemoteEntry, snapshot_record
from memanga.trackers.tokens import Tokens

from ..test_tracker_accounts import (
    ANILIST_CLIENT,
    MAL_CLIENT,
    OLD_NAME,
    Provider,
    Vault,
    free_port,
    jwt,
)
from ..test_tracker_service import ACCOUNT_IDS, CIDS, CURRENT, FETCHED, series


@pytest.fixture
def tracker_home(isolated_home, monkeypatch):
    """Both client IDs saved, AniList connected (sign-in in the keyring,
    200 days left), MyAnimeList not connected, no series. Listed before
    ``app_window`` so the window reads it."""
    from PySide6.QtGui import QDesktopServices

    from memanga.config import Config
    from memanga.state import State
    from memanga.trackers import http, tokens
    from memanga.trackers.tokens import TokenStore

    # No start drain during a test: each one asks for its own jobs.
    monkeypatch.setattr(ts, "START_DELAY_MS", 10 ** 8)
    root = isolated_home / ".config" / "memanga"
    port = free_port()
    config = Config(config_dir=root)
    config.set("gui.network_check", False)
    config.set("gui.auto_check", False)
    config.set("gui.mangadex_cover_fallback", False)
    config.set("trackers.anilist.client_id", ANILIST_CLIENT)
    config.set("trackers.mal.client_id", MAL_CLIENT)
    config.set("trackers.mal.redirect_uri", f"http://localhost:{port}/oauth/callback")
    config.save()
    state = State(config_dir=root)
    state.trackers.connect_account(
        "anilist", ACCOUNT_IDS["anilist"], OLD_NAME, connection_id=CIDS["anilist"],
        auth_state="ok", token_store="keyring",
        expires_at=int(time.time() + 200 * 86400 + 600))
    state.save()
    log = []
    vault = Vault(log)
    monkeypatch.setattr(tokens, "_system_keyring", lambda: vault)
    TokenStore(root).save("anilist", CIDS["anilist"],
                          Tokens(jwt(sub=str(ACCOUNT_IDS["anilist"]))))
    vault.strict = True
    log.clear()
    remote = Provider(log)
    monkeypatch.setattr(requests, "Session",
                        lambda: SimpleNamespace(request=remote.request, close=lambda: None))
    monkeypatch.setattr(http, "_shared", {})
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl",
                        staticmethod(lambda url: opened.append(url.toString()) or True))
    home = SimpleNamespace(root=root, port=port, vault=vault, remote=remote,
                           opened=opened, log=log)
    yield home
    for gate in (remote.gate, remote.identity_gate, remote.token_gate,
                 vault.set_gate, vault.get_gate):
        gate.set()


def check_threads(home):
    assert home.remote.violations == [] and home.vault.violations == []


def link(window, *titles, due=True):
    """Series linked to AniList, at chapter 40 there; ``due``: a queued
    update each."""
    state = window.app_state
    window.config.set("manga", [series(t, {"anilist": 30001 + n})
                                for n, t in enumerate(titles)])
    window.config.save()
    for n, title in enumerate(titles):
        entry = RemoteEntry("anilist", 30001 + n, CURRENT["anilist"], 40, None)
        state.trackers.set_snapshot(title, "anilist", snapshot_record(entry, FETCHED))
        if due:
            state.library.raise_read_elsewhere_upto(title, 41)
            state.trackers.set_pending(title, "anilist", 30001 + n, {
                "since": FETCHED, "state": "pending", "attempts": 0})
    state.save()


def status_text(page, provider="anilist"):
    return page._tracker_ui[provider]["status"].text()


@pytest.fixture
def toasts(monkeypatch):
    from memanga.gui.pages import settings as settings_mod
    shown = []
    monkeypatch.setattr(settings_mod, "Toast",
                        lambda parent, message, **kw: shown.append((message, kw)))
    return shown



def test_the_tab_shows_each_connection_state(tracker_home, app_window, qtbot):
    from PySide6.QtWidgets import QPushButton

    page = app_window._pages["settings"]
    page._switch_tab("trackers")
    assert not page._trackers_scroll.isHidden()
    # State facts at once; the keyring line only after the status job.
    text = status_text(page)
    assert text.startswith(f"Connected as {OLD_NAME}")
    assert "Sign-in expires on" in text and "(200 days)" in text
    assert "keyring" not in text
    assert status_text(page, "mal") == "Not connected"
    qtbot.waitUntil(lambda: "Sign-in kept in the system keyring." in status_text(page),
                    timeout=5000)

    app_window.app_state.trackers.update_account("anilist", auth_state="reauth_required")
    page._tracker_facts = None
    page._refresh_trackers()
    assert status_text(page).startswith("Needs a new sign-in. Reconnect.")
    assert page._tracker_ui["anilist"]["connect"].text() == "Reconnect…"
    assert page._tracker_ui["mal"]["connect"].text() == "Connect…"
    # Sync now: on while a tracker is connected, off with its hint when not.
    sync_btn = page._tracker_sync_btn
    assert isinstance(sync_btn, QPushButton) and sync_btn.text() == "Sync now…"
    assert sync_btn.isEnabled() and page._tracker_sync_hint.isHidden()
    # Import from trackers: after Sync now, by the same rule.
    import_btn = page._tracker_import_btn
    assert isinstance(import_btn, QPushButton) and import_btn.text() == "Import from trackers…"
    assert import_btn.isEnabled() and page._tracker_import_hint.isHidden()
    page._tracker_dialog = object()  # another tracker dialog is open
    page._refresh_trackers()
    assert not import_btn.isEnabled() and not sync_btn.isEnabled()
    assert page._tracker_import_hint.text() == tt.BUSY_TEXT
    assert import_btn.accessibleDescription() == tt.BUSY_TEXT
    page._tracker_dialog = None
    app_window.app_state.trackers.disconnect("anilist")
    page._refresh_trackers()
    assert not sync_btn.isEnabled()
    assert page._tracker_sync_hint.text() == "Connect a tracker first."
    assert sync_btn.accessibleDescription() == "Connect a tracker first."
    assert not import_btn.isEnabled()
    assert page._tracker_import_hint.text() == "Connect a tracker first."
    assert import_btn.accessibleDescription() == "Connect a tracker first."
    check_threads(tracker_home)



def test_names_buddies_and_tab_order(tracker_home, app_window):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel

    page = app_window._pages["settings"]
    ui = page._tracker_ui
    assert page._tab_buttons["trackers"].accessibleName() == "Trackers"
    assert page._tracker_auto_sync.accessibleName() == tt.AUTO_SYNC_LABEL
    assert ui["anilist"]["entry"].accessibleName() == "AniList client ID"
    assert ui["mal"]["entry"].accessibleName() == "MyAnimeList client ID"
    assert ui["mal"]["copy"].accessibleName() == "Copy MyAnimeList redirect address"
    assert ui["anilist"]["connect"].accessibleName() == "Reconnect AniList"
    assert ui["mal"]["connect"].accessibleName() == "Connect MyAnimeList"
    assert ui["anilist"]["disconnect"].accessibleName() == "Disconnect AniList"
    assert ui["mal"]["disconnect"].accessibleName() == "Disconnect MyAnimeList"
    assert page._tracker_sync_btn.accessibleName() == "Sync now"
    assert page._tracker_import_btn.accessibleName() == "Import from trackers"
    status = ui["anilist"]["status"]
    assert status.accessibleName() == status.text() and status.text()
    content = page._trackers_scroll.widget()
    buddies = {lbl.text(): lbl.buddy() for lbl in content.findChildren(QLabel)
               if lbl.buddy() is not None}
    assert buddies["AniList client ID"] is ui["anilist"]["entry"]
    assert buddies["MyAnimeList client ID"] is ui["mal"]["entry"]
    assert buddies["Redirect address"] is ui["mal"]["copy"]
    assert page._trackers_scroll.focusPolicy() == Qt.FocusPolicy.NoFocus

    def tab_stop(w):
        return (content.isAncestorOf(w)
                and w.focusPolicy().value & Qt.FocusPolicy.TabFocus.value)
    order, w = [], page._tracker_auto_sync
    for _ in range(500):
        if tab_stop(w) and w not in order:
            order.append(w)
        w = w.nextInFocusChain()
        if w is page._tracker_auto_sync:
            break
    assert order == [
        page._tracker_auto_sync, page._tracker_sync_btn, page._tracker_import_btn,
        ui["anilist"]["entry"], ui["anilist"]["connect"], ui["anilist"]["disconnect"],
        ui["mal"]["entry"], ui["mal"]["copy"], ui["mal"]["connect"],
        ui["mal"]["disconnect"],
    ]
    check_threads(tracker_home)



def test_save_writes_the_ids_and_never_an_invalid_one(tracker_home, app_window, toasts,
                                                     caplog):
    from PySide6.QtTest import QTest

    page = app_window._pages["settings"]
    cfg = app_window.config
    ui = page._tracker_ui
    ui["anilist"]["entry"].clear()
    QTest.keyClicks(ui["anilist"]["entry"], "98ab76")
    assert ui["anilist"]["entry"].text() == "9876"  # letters cannot be typed
    ui["mal"]["entry"].setText("abc_DEF-123")
    page._tracker_auto_sync.setChecked(False)
    page._save()
    assert (cfg.get("trackers.anilist.client_id"), cfg.get("trackers.mal.client_id"),
            cfg.get("trackers.auto_sync")) == ("9876", "abc_DEF-123", False)
    saved = (tracker_home.root / "config.yaml").read_text()
    assert "9876" in saved and "abc_DEF-123" in saved

    # A saved value that fails the check is not shown, and stays as it is.
    cfg.set("trackers.anilist.client_id", "not-digits")
    page._load_config_into_widgets()
    assert ui["anilist"]["entry"].text() == ""
    assert ui["anilist"]["id_note"].text() == tt.INVALID_SAVED_ID
    page._save()
    assert cfg.get("trackers.anilist.client_id") == "not-digits"

    # A forced invalid value: nothing at all is saved.
    cfg.set("trackers.anilist.client_id", "9876")
    cfg.save()
    page._load_config_into_widgets()
    before = (tracker_home.root / "config.yaml").read_bytes()
    ui["anilist"]["entry"].setText("12x34")  # setText skips the validator
    page._format_combo.setCurrentText("epub")
    toasts.clear()
    with caplog.at_level(logging.DEBUG):
        page._save()
    assert (tracker_home.root / "config.yaml").read_bytes() == before
    assert cfg.get("trackers.anilist.client_id") == "9876"
    assert toasts == [(tt.SAVE_REFUSED, {"kind": "error"})]
    assert page._current_tab == "trackers"
    assert ui["anilist"]["id_note"].text().startswith("This is not an AniList client ID")
    assert "12x34" not in json.dumps(toasts) and "12x34" not in caplog.text
    assert all("12x34" not in n["message"] for n in app_window.app_state.get_notifications())
    check_threads(tracker_home)



def test_connect_needs_a_saved_id_and_no_account_job(tracker_home, app_window, toasts,
                                                     qtbot):
    from PySide6.QtTest import QTest

    page = app_window._pages["settings"]
    cfg = app_window.config
    ui = page._tracker_ui["mal"]
    cfg.set("trackers.mal.client_id", "")
    page._load_config_into_widgets()
    assert not ui["connect"].isEnabled()
    assert ui["connect_hint"].text() == tt.NEEDS_ID
    assert ui["connect"].accessibleDescription() == tt.NEEDS_ID
    QTest.keyClicks(ui["entry"], MAL_CLIENT)
    assert not ui["connect"].isEnabled()
    assert ui["connect_hint"].text() == tt.NEEDS_SAVE
    page._save()
    assert ui["connect"].isEnabled() and ui["connect_hint"].isHidden()
    assert not ui["disconnect"].isEnabled()  # not connected
    assert page._tracker_ui["anilist"]["disconnect"].isEnabled()

    # An account job under way: Connect and Disconnect are off.
    tracker_home.remote.identity_gate.clear()
    rid = app_window.trackers.connect_anilist(jwt())
    assert tracker_home.remote.identity_started.wait(5)
    page._refresh_trackers()
    assert not ui["connect"].isEnabled()
    assert ui["connect_hint"].text() == tt.BUSY_TEXT
    assert not page._tracker_ui["anilist"]["disconnect"].isEnabled()
    app_window.trackers.cancel(rid)
    tracker_home.remote.identity_gate.set()
    qtbot.waitUntil(lambda: not app_window.trackers.account_active, timeout=5000)
    page._refresh_trackers()
    assert ui["connect"].isEnabled()
    check_threads(tracker_home)



def test_import_waits_for_tracker_work_and_reset_leaves_trackers(
        tracker_home, app_window, qtbot, toasts, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QFileDialog

    page = app_window._pages["settings"]
    svc = app_window.trackers
    link(app_window, "First", "Second")
    tracker_home.remote.add("anilist", 30001, CURRENT["anilist"], 40)
    tracker_home.remote.add("anilist", 30002, CURRENT["anilist"], 40)
    backup = tmp_path / "backup.json"
    backup.write_text(json.dumps({"version": 1, "manga": [
        {"title": "FromBackup", "url": "u", "source": "mangadex.org",
         "status": "reading"}], "state": {}}))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(backup), "")))

    def titles():
        return [m.get("title") for m in app_window.config.get("manga", [])]

    ticks = []
    beat = QTimer()
    beat.timeout.connect(lambda: ticks.append(time.monotonic()))
    beat.start(20)
    tracker_home.remote.gate.clear()
    assert svc.request_drain("timer")
    assert tracker_home.remote.started.wait(5)
    page._import()  # returns at once; the Qt thread keeps running
    assert page._import_wait is not None and "FromBackup" not in titles()
    qtbot.wait(300)
    assert len(ticks) >= 5 and "FromBackup" not in titles()
    tracker_home.remote.gate.set()
    qtbot.waitUntil(lambda: "FromBackup" in titles(), timeout=5000)
    assert titles().count("FromBackup") == 1
    assert page._import_wait is None and svc._paused is False
    assert toasts[-1] == ("Imported 1 manga", {"kind": "success"})

    # Cancel: nothing written, the service runs again.
    tracker_home.remote.identity_gate.clear()
    rid = svc.connect_anilist(jwt())
    assert tracker_home.remote.identity_started.wait(5)
    app_window.config.set("manga", [m for m in app_window.config.get("manga")
                                    if m["title"] != "FromBackup"])
    page._import()
    dialog, _write = page._import_wait
    dialog.reject()
    assert "FromBackup" not in titles()
    assert toasts[-1] == (tt.IMPORT_CANCELLED, {"kind": "info"})
    assert page._import_wait is None and svc._paused is False
    svc.cancel(rid)
    tracker_home.remote.identity_gate.set()
    beat.stop()

    # Reset leaves the tracker settings and the connections alone.
    trackers = copy.deepcopy(app_window.config.get("trackers"))
    block = copy.deepcopy(app_window.app_state.trackers.get_account("anilist"))
    page._reset_to_defaults()
    assert app_window.config.get("trackers") == trackers
    assert app_window.app_state.trackers.get_account("anilist") == block
    check_threads(tracker_home)



def test_sending_counts_and_only_the_latest_status_answer(tracker_home, app_window,
                                                          qtbot, monkeypatch):
    page = app_window._pages["settings"]
    page._switch_tab("trackers")
    qtbot.waitUntil(lambda: "system keyring" in status_text(page), timeout=5000)
    app_window.events.publish(ts.EVENT_STARTED, {"reason": "timer", "title": None})
    qtbot.waitUntil(lambda: "Sending… (since " in status_text(page), timeout=5000)
    counts = {"anilist": {"connected": True, "auth_state": "ok", "pending": 2,
                          "needs_attention": 1, "failed": 0, "ahead": 3,
                          "backoff_until": None}}
    app_window.events.publish(ts.EVENT_FINISHED, {
        "reason": "timer", "title": None, "skipped": None, "error": None,
        "pairs": [], "summary": counts, "next_due": None})
    qtbot.waitUntil(lambda: "2 queued · 1 need attention · 3 ahead here"
                    in status_text(page), timeout=5000)
    assert "Sending" not in status_text(page)

    # An older status answer that arrives after a newer request is not
    # applied; its results are taken and dropped.
    applied = []
    real = page._on_tracker_status
    monkeypatch.setattr(page, "_on_tracker_status",
                        lambda result: (applied.append(result.request), real(result)))
    tracker_home.vault.get_started.clear()
    tracker_home.vault.get_gate.clear()
    page._request_tracker_status()
    older = page._tracker_status_rid
    assert tracker_home.vault.get_started.wait(5)  # that job is running
    page._request_tracker_status()
    newer = page._tracker_status_rid
    assert newer != older
    tracker_home.vault.get_gate.set()
    qtbot.waitUntil(lambda: newer in applied, timeout=5000)
    qtbot.wait(200)
    assert applied == [newer]
    assert app_window.trackers.take(older) == []
    check_threads(tracker_home)
