"""The Trackers tab of the Settings page (S34: TR02, TR03, ST29, D13,
D14) at 1100 x 750 in the application window, in the dark theme, over the
real settings draft and accounts view-model with a fake tracker service
and account store: the sections, the account rows and their buttons,
Advanced behind its header with the client IDs and the redirect address,
and the prototype's geometry. Names and ids are invented."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .test_edit_series_dialog import wait_dialog
from .test_library_shelf import _activate, _click, _key, _scene
from .test_settings_general import _box, _focused, _open_tab, _right
from .test_settings_kindle import Events, KindleConfig, Worker

MAIL = {"login": lambda *a, **k: None, "send": lambda *a, **k: "",
        "override_of": lambda: None, "stored_of": lambda config: ""}
ANILIST_ID = "24680"
MAL_ID = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6"


class Service:
    """The tracker service's account requests, each a new number."""

    def __init__(self):
        self.calls = []
        self.mail = {}
        self.rid = 0
        self.account_active = False
        self.cancel_answer = True

    def _new(self, *call):
        self.rid += 1
        self.calls.append((*call, self.rid))
        return self.rid

    def request_status(self):
        return self._new("status")

    def connect_anilist(self, text):
        return self._new("connect_anilist", text)

    def begin_mal(self, listen=True):
        return self._new("begin_mal", listen)

    def stop_listening(self, rid):
        return True

    def paste_mal(self, rid, text):
        self.calls.append(("paste_mal", rid, text))
        return True

    def confirm(self, rid):
        self.calls.append(("confirm", rid))
        return True

    def disconnect(self, provider, forget_links=False):
        return self._new("disconnect", provider, forget_links)

    def cancel(self, rid):
        self.calls.append(("cancel", rid))
        return self.cancel_answer

    def request_drain(self, reason):
        return True

    def sync_preview(self):
        return self._new("sync_preview")

    def sync_apply(self, rid, pull, push, held=()):
        self.calls.append(("sync_apply", rid, pull, push, [list(key) for key in held]))
        return True

    def sync_stop(self, rid):
        self.calls.append(("sync_stop", rid))
        return True

    def take(self, rid):
        return self.mail.pop(rid, [])

    def post(self, rid, step, kind="connect", code=None, **data):
        from memanga.gui.tracker_service import Result

        self.mail.setdefault(rid, []).append(Result(rid, kind, step, code, None, data))

    def last(self, name):
        return next(call for call in reversed(self.calls) if call[0] == name)


class Accounts:
    def __init__(self):
        self.blocks = {}

    def get_account(self, provider):
        block = self.blocks.get(provider)
        return dict(block) if block is not None else None


class Clipboard:
    def __init__(self):
        self.texts = []

    def setText(self, text):
        self.texts.append(text)


def connected(name="Reader"):
    return {"account": {"id": 818181, "name": name}, "connection_id": "a" * 32}


@pytest.fixture
def trackers(quick_services, tmp_path):
    """The settings draft and the accounts view-model over a fake tracker
    service, installed before the window is built; the dark theme."""
    from memanga.gui.quick.core.tasks import Tasks
    from memanga.gui.quick.core.tracker_requests import TrackerRequests
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel
    from memanga.gui.quick.viewmodels.trackers import TrackersViewModel

    folder = tmp_path / "Manga"
    folder.mkdir()
    config = KindleConfig(folder)
    events, worker, service = Events(), Worker(), Service()
    accounts, clipboard = Accounts(), Clipboard()
    toasts, opened = [], []
    controller = SimpleNamespace(
        config=config, state=SimpleNamespace(trackers=accounts), events=events, worker=worker,
        tasks=Tasks(events, worker), trackers=service, tracker_requests=TrackerRequests(service),
        notifier=SimpleNamespace(error=lambda prefix, error, ntype="error": None),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)),
        on_reload=lambda method, order=0: None)
    quick_services.settings_page.close()
    page = SettingsViewModel(controller, quick_services.nav, quick_services.dialogs,
                             pickers=FakePickers(), mail=MAIL)
    quick_services.settings_page = page
    quick_services.tracker_accounts.close()
    vm = TrackersViewModel(controller, quick_services.dialogs, page, open_url=opened.append,
                           clipboard=clipboard)
    quick_services.tracker_accounts = vm
    quick_services.appearance.setTheme("dark")
    worker.run()
    events.deliver()

    def deliver():
        events.deliver()
        for rid in list(service.mail):
            controller.tracker_requests.on_request({"request": rid})

    # The flow from Python, not through a QObject-typed property read.
    yield SimpleNamespace(vm=vm, flow=vm._connect, page=page, config=config, service=service,
                          accounts=accounts, clipboard=clipboard, toasts=toasts, opened=opened,
                          deliver=deliver)
    quick_services.dialogs.close_all()
    vm.close()
    page.close()


def open_tab(qtbot, quick_window, find):
    return _open_tab(qtbot, quick_window, find, "trackers", "trackersPanel")


# 20
def test_the_tab_loads_with_its_sections(qtbot, trackers, quick_window, find, named_items,
                                         assert_quiet):
    page = open_tab(qtbot, quick_window, find)
    for name in ("trackersAccounts", "trackersSyncing", "trackersImport", "trackersAdvanced",
                 "accountRow_anilist", "accountRow_mal", "trackersAutoSync"):
        assert find(page, name).property("visible") is True
    # Import always; Sync now only with a connected tracker.
    assert find(page, "trackerImport").property("text") == "Import…"
    assert find(page, "trackersSyncNowRow").property("visible") is False
    assert trackers.service.last("status")  # asked when the tab is shown
    toggle = find(find(page, "trackersAutoSync"), "settingToggle")
    assert toggle.property("checked") is True


# 21
def test_account_buttons_follow_their_labels(qtbot, trackers, quick_window, find, reveal):
    from shiboken6 import isValid

    trackers.accounts.blocks["mal"] = connected()
    trackers.vm.refresh()
    page = open_tab(qtbot, quick_window, find)
    connect_a = find(page, "accountConnect_anilist")
    connect_m = find(page, "accountConnect_mal")
    disconnect_a = find(page, "accountDisconnect_anilist")
    disconnect_m = find(page, "accountDisconnect_mal")
    assert (connect_a.property("visible"), connect_a.property("text")) == (True, "Connect")
    assert disconnect_a.property("visible") is False
    assert (connect_m.property("visible"), disconnect_m.property("visible")) == (False, True)
    assert find(page, "accountRow_mal").property("value") == "Connected"
    _activate(qtbot, quick_window)
    reveal(connect_a)
    _click(quick_window, connect_a)
    dialog = wait_dialog(qtbot, quick_window, find, "trackerLoader", "trackerDialog")
    assert trackers.vm.property("step") == "setup"
    assert trackers.vm.property("provider") == "anilist"
    quick_window.services.dialogs.close_all()
    qtbot.waitUntil(lambda: trackers.vm.property("step") == "", timeout=2000)
    # Closed with its request, the dialog goes on the next turn of the
    # event loop; until then it is on screen, modal, and takes a click.
    qtbot.waitUntil(lambda: not isValid(dialog), timeout=2000)
    reveal(disconnect_m)
    _click(quick_window, disconnect_m)
    qtbot.waitUntil(lambda: trackers.vm.property("step") == "disconnect", timeout=2000)
    assert trackers.vm.property("provider") == "mal"


def test_reveal_leaves_the_window_usable(qtbot, trackers, quick_window, find, reveal):
    # The item's wrapper is freed as soon as reveal returns; the window's
    # must stay valid (the fixture closes it after the test).
    import gc

    from shiboken6 import isValid

    page = open_tab(qtbot, quick_window, find)
    reveal(find(page, "trackerImport"))
    gc.collect()
    assert isValid(quick_window.window)


# 22
def test_advanced_opens_on_a_press_and_on_space(qtbot, trackers, quick_window, find, reveal):
    page = open_tab(qtbot, quick_window, find)
    header, card = find(page, "trackersAdvanced"), find(page, "trackersAdvancedCard")
    assert card.property("visible") is False
    _activate(qtbot, quick_window)
    reveal(header)
    _click(quick_window, header)
    qtbot.waitUntil(lambda: card.property("visible") is True, timeout=2000)
    header.forceActiveFocus()
    from PySide6.QtCore import Qt

    _key(quick_window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: card.property("visible") is False, timeout=2000)
    _key(quick_window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: card.property("visible") is True, timeout=2000)
    assert _focused(quick_window) == "trackersAdvanced"
    copy = find(page, "trackerRedirectCopy")
    redirect = find(page, "trackersRedirect")
    assert redirect.property("value") == "http://localhost:38917/oauth/callback"
    reveal(copy)
    _click(quick_window, copy)
    assert trackers.clipboard.texts == ["http://localhost:38917/oauth/callback"]
    assert trackers.toasts[-1] == ("Copied", "info")
    how_to = find(page, "trackerHowTo_mal")
    reveal(how_to)
    _click(quick_window, how_to)
    qtbot.waitUntil(lambda: trackers.vm.property("step") == "setup", timeout=2000)
    assert trackers.vm.property("provider") == "mal"


def test_an_unusable_saved_id_opens_advanced_with_its_note(qtbot, trackers, quick_window,
                                                          find):
    trackers.config.set("trackers.anilist.client_id", "not-digits")
    trackers.vm.refresh()
    page = open_tab(qtbot, quick_window, find)
    card = find(page, "trackersAdvancedCard")
    qtbot.waitUntil(lambda: card.property("visible") is True, timeout=2000)
    note = find(page, "trackerIdNote_anilist")
    from memanga.gui import tracker_texts as TT

    assert (note.property("visible"), note.property("text")) == (True, TT.INVALID_SAVED_ID)
    assert find(page, "trackerIdNote_mal").property("visible") is False
    field = find(find(page, "trackersAniListId"), "settingField")
    assert field.property("text") == ""


# 23
def test_the_tab_follows_the_prototype(qtbot, trackers, quick_window, find):
    trackers.accounts.blocks["anilist"] = connected()
    trackers.vm.refresh()
    page = open_tab(qtbot, quick_window, find)
    trackers.vm.toggleAdvanced()
    content = find(page, "settingsContent")
    cx, _cy, cw, _ch = _box(content)
    assert (cx, cw) == (pytest.approx(231, abs=2), pytest.approx(836, abs=2))
    rows = [find(page, name) for name in ("accountRow_anilist", "accountRow_mal",
                                          "trackersAutoSync", "trackersAniListId",
                                          "trackersMalId", "trackersRedirect")]
    lasts = [find(page, name) for name in ("accountDisconnect_anilist", "accountConnect_mal",
                                           "trackerRedirectCopy")]

    def placed():
        return all(abs(_scene(row).x() - (cx + 20)) <= 2 for row in rows) \
            and all(abs(_right(last) - (cx + cw - 20)) <= 2 for last in lasts)

    qtbot.waitUntil(placed, timeout=2000)
    for row in rows:
        assert _scene(row).x() == pytest.approx(251, abs=2)
        assert row.property("width") == pytest.approx(796, abs=2)
    for last in lasts:
        assert _right(last) == pytest.approx(1047, abs=2)
    toggle = find(find(page, "trackersAutoSync"), "settingToggle")
    assert _right(toggle) == pytest.approx(1047, abs=2)
    off = find(page, "accountRow_mal")
    assert off.property("height") == pytest.approx(57, abs=4)


def test_the_tab_walk_closes_on_the_trackers_tab(qtbot, trackers, quick_window, find,
                                                 rail_tab, tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    page = open_tab(qtbot, quick_window, find)
    names = tab_walk(quick_window, rail_tab(page, "trackers"))
    assert "accountConnect_anilist" in names and "trackerImport" in names
    assert_quiet(quick_window)
