"""The tracker accounts view-model (``App.trackers``):
the rows and their buttons, the status request asked
while the tab is shown (only the latest answer applied), sending lines,
one dialog at a time, the busy toast, a save that went on after its
dialog closed, the Advanced section opening by itself, and the lifetime.
The tracker service, the account store and the dialog stack are fakes;
names and ids are invented."""

from __future__ import annotations

import gc
from types import SimpleNamespace

import pytest

from memanga.gui import tracker_service as TS
from memanga.gui import tracker_texts as TT
from memanga.gui.quick.core import settings_trackers as st
from memanga.gui.quick.core.tasks import Tasks
from memanga.gui.quick.core.tracker_requests import TrackerRequests
from memanga.gui.quick.viewmodels import trackers as vm_trackers
from memanga.gui.tracker_service import Result

from .test_settings_kindle_vm import Events, MailConfig, Notifier, Worker
from .test_settings_trackers import GOOD, MAIL

NOW = 1_800_000_000.0


class Service:
    """The tracker service's account requests, each a new number; results
    are put in a mailbox with ``post`` and handed over by ``deliver``."""

    def __init__(self):
        self.calls = []
        self.mail = {}
        self.rid = 0
        self.account_active = False
        self.cancel_answer = True
        self.paste_answer = True
        self.apply_answer = True
        self.drains = []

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
        self.calls.append(("stop_listening", rid))
        return True

    def paste_mal(self, rid, text):
        self.calls.append(("paste_mal", rid, text))
        return self.paste_answer

    def confirm(self, rid):
        self.calls.append(("confirm", rid))
        return True

    def disconnect(self, provider, forget_links=False):
        return self._new("disconnect", provider, forget_links)

    def cancel(self, rid):
        self.calls.append(("cancel", rid))
        return self.cancel_answer

    def request_drain(self, reason):
        self.drains.append(reason)
        return True

    def sync_preview(self):
        return self._new("sync_preview")

    def sync_apply(self, rid, pull, push, held=()):
        self.calls.append(("sync_apply", rid, pull, push, [list(key) for key in held]))
        return self.apply_answer

    def sync_stop(self, rid):
        self.calls.append(("sync_stop", rid))
        return True

    def take(self, rid):
        return self.mail.pop(rid, [])

    def post(self, rid, step, kind="connect", code=None, provider=None, **data):
        self.mail.setdefault(rid, []).append(Result(rid, kind, step, code, provider, data))

    def last(self, name):
        return next(call for call in reversed(self.calls) if call[0] == name)


class Accounts:
    def __init__(self):
        self.blocks = {}

    def get_account(self, provider):
        block = self.blocks.get(provider)
        return dict(block) if block is not None else None


class Dialogs:
    """The dialog stack: ``open`` returns a serial; ``accept`` and
    ``reject`` end it and run its on-close hook."""

    def __init__(self):
        self.stack = []
        self.serial = 0
        self.opened = []

    def open(self, kind, on_close=None):
        self.serial += 1
        self.stack.append((self.serial, kind, on_close))
        self.opened.append(kind)
        return self.serial

    def holds(self, serial):
        return any(entry[0] == serial for entry in self.stack)

    def _end(self, serial):
        for index, (held, _kind, on_close) in enumerate(self.stack):
            if held == serial:
                del self.stack[index]
                if on_close is not None:
                    on_close()
                return

    def accept(self, serial):
        self._end(serial)

    def reject(self, serial):
        self._end(serial)

    def close_top(self):
        self._end(self.stack[-1][0])


class Clipboard:
    def __init__(self):
        self.texts = []

    def setText(self, text):
        self.texts.append(text)


def make(qapp, *, config=None, settings=False, blocks=None):
    from quick_fakes import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    events, worker, service = Events(), Worker(), Service()
    toasts, reloads, opened = [], [], []
    accounts = Accounts()
    accounts.blocks.update(blocks or {})
    controller = SimpleNamespace(
        config=config or MailConfig(), state=SimpleNamespace(trackers=accounts),
        events=events, worker=worker, tasks=Tasks(events, worker), notifier=Notifier(),
        trackers=service, tracker_requests=TrackerRequests(service),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)),
        on_reload=lambda method, order=0: reloads.append((method, order)))
    page = SettingsViewModel(controller, None, None, pickers=FakePickers(), mail=MAIL) \
        if settings else None
    dialogs, clipboard = Dialogs(), Clipboard()
    vm = vm_trackers.TrackersViewModel(controller, dialogs, page, clock=lambda: NOW,
                                       open_url=opened.append, clipboard=clipboard)

    def deliver(rid=None):
        events.deliver()
        for each in ([rid] if rid is not None else list(service.mail)):
            controller.tracker_requests.on_request({"request": each})

    return SimpleNamespace(vm=vm, flow=vm.connectFlow, controller=controller, events=events,
                           service=service, accounts=accounts, dialogs=dialogs,
                           clipboard=clipboard, toasts=toasts, reloads=reloads, opened=opened,
                           config=controller.config, settings=page, deliver=deliver)


def close(made):
    made.vm.close()
    if made.settings is not None:
        made.settings.close()


@pytest.fixture
def made(qapp):
    found = make(qapp)
    yield found
    close(found)


def connected(name="Reader", **extra):
    return {"account": {"id": 818181, "name": name}, "connection_id": "a" * 32, **extra}


def rows(made):
    return {row["provider"]: row for row in made.vm.accounts}


def with_ids(**ids):
    config = MailConfig()
    for provider, value in ids.items():
        config.set(st.CLIENT_IDS[provider], value)
    return config


# ── rows ────────────────────────────────────────────────────────────

def test_rows_when_nothing_is_connected(made):
    found = rows(made)
    assert list(found) == ["anilist", "mal"]
    for provider, row in found.items():
        assert row["name"] == TT.label(provider)
        assert (row["state"], row["value"]) == ("off", "Not connected")
        assert row["lines"] == []
        assert (row["connectLabel"], row["disconnectShown"]) == ("Connect", False)
    assert made.vm.anyConnected is False
    assert made.vm.redirectUri == "http://localhost:38917/oauth/callback"
    assert made.vm.redirectProblem == ""
    assert made.vm.idNotes == {"anilist": "", "mal": ""}
    assert made.vm.idPatterns == dict(TT.ID_PATTERNS)
    assert made.vm.idHints == dict(TT.ID_HINTS)
    assert made.vm.autoSyncLabel == TT.AUTO_SYNC_LABEL
    assert (made.vm.step, made.vm.title, made.vm.provider) == ("", "", "")


def test_a_connected_row(qapp):
    made = make(qapp, blocks={"anilist": connected(), "mal": connected(name="")})
    found = rows(made)
    anilist, mal = found["anilist"], found["mal"]
    assert (anilist["state"], anilist["value"]) == ("connected", "Connected")
    assert anilist["lines"][0] == f"Connected as Reader. {vm_trackers.SYNCS}"
    assert (anilist["connectLabel"], anilist["disconnectShown"]) == ("", True)
    assert mal["lines"] == [f"Connected. {vm_trackers.SYNCS}", "Renews automatically."]
    assert anilist["description"] == " ".join(anilist["lines"])
    assert made.vm.anyConnected is True
    assert made.vm.idNotes == {"anilist": TT.CONNECTED_ID_NOTE, "mal": TT.CONNECTED_ID_NOTE}
    close(made)


def test_the_first_line_follows_automatic_sending(qapp):
    config = MailConfig()
    config.set(st.AUTO_SYNC, False)
    made = make(qapp, config=config, blocks={"anilist": connected()})
    assert rows(made)["anilist"]["lines"][0] == f"Connected as Reader. {vm_trackers.WAITS}"
    close(made)


def test_a_row_that_needs_a_new_sign_in(qapp):
    made = make(qapp, blocks={"anilist": connected(auth_state="reauth_required"),
                              "mal": connected()})
    row = rows(made)["anilist"]
    assert (row["state"], row["value"]) == ("attention", "Reconnect needed")
    assert row["lines"][0] == "Needs a new sign-in. Reconnect."
    assert (row["connectLabel"], row["disconnectShown"]) == ("Reconnect", True)
    close(made)


def test_an_expiring_sign_in_asks_for_attention(qapp):
    made = make(qapp, blocks={"anilist": connected(expires_at=NOW + 3 * 86400)})
    row = rows(made)["anilist"]
    assert row["state"] == "attention"
    assert any(line.endswith("Reconnect before then.") for line in row["lines"])
    close(made)


# ── status and sync events ──────────────────────────────────────────

def test_the_status_is_asked_while_the_tab_is_shown(qapp):
    made = make(qapp, blocks={"anilist": connected()})
    made.vm.tabShown()
    rid = made.service.last("status")[-1]
    assert made.controller.tracker_requests.follows(rid)
    made.service.post(rid, TS.STEP_STATUS, kind="status",
                      rows={"anilist": {"reason": "sign-in not found"}})
    made.deliver(rid)
    row = rows(made)["anilist"]
    assert (row["state"], row["lines"][0]) == ("attention", "Sign-in not found. Reconnect.")
    assert made.controller.tracker_requests.follows(rid) is False
    close(made)


def test_only_the_latest_status_answer_is_applied(qapp):
    made = make(qapp, blocks={"anilist": connected()})
    made.vm.tabShown()
    old = made.service.last("status")[-1]
    made.vm.tabShown()
    new = made.service.last("status")[-1]
    assert made.controller.tracker_requests.follows(old) is False
    made.service.post(old, TS.STEP_STATUS, kind="status",
                      rows={"anilist": {"auth_state": "reauth_required"}})
    made.deliver(old)
    assert rows(made)["anilist"]["state"] == "connected"
    made.service.post(new, TS.STEP_STATUS, kind="status", rows={"anilist": {}})
    made.deliver(new)
    assert rows(made)["anilist"]["state"] == "connected"
    close(made)


def test_account_changes_ask_again_only_while_shown(qapp):
    made = make(qapp, blocks={"anilist": connected()})
    made.events.publish(TS.EVENT_ACCOUNTS_CHANGED, {"provider": "anilist"})
    made.deliver()
    assert [c for c in made.service.calls if c[0] == "status"] == []
    made.vm.tabShown()
    made.events.publish(TS.EVENT_ACCOUNTS_CHANGED, {"provider": "anilist"})
    made.deliver()
    assert len([c for c in made.service.calls if c[0] == "status"]) == 2
    made.vm.tabHidden()
    made.events.publish(TS.EVENT_FINISHED, {"summary": {}})
    made.deliver()
    assert len([c for c in made.service.calls if c[0] == "status"]) == 2
    close(made)


def test_sending_shows_a_line_until_it_finishes(qapp):
    made = make(qapp, blocks={"anilist": connected()})
    made.events.publish(TS.EVENT_STARTED, {})
    made.deliver()
    assert rows(made)["anilist"]["lines"][-1] == TT.sending_line(NOW)
    made.events.publish(TS.EVENT_FINISHED, {"summary": {"anilist": {"sent": 3}}})
    made.deliver()
    assert TT.sending_line(NOW) not in rows(made)["anilist"]["lines"]
    close(made)


# ── the dialog ──────────────────────────────────────────────────────

def test_connect_opens_one_tracker_dialog(qapp):
    made = make(qapp, config=with_ids(anilist=GOOD["anilist"]), settings=True)
    made.vm.connectAccount("anilist")
    assert made.dialogs.opened == ["tracker"]
    assert (made.vm.step, made.vm.provider, made.vm.title) == ("intro", "anilist", "AniList")
    made.vm.connectAccount("mal")
    made.vm.setupAccount("mal")
    assert made.dialogs.opened == ["tracker"]
    made.vm.connectAccount("nope")
    made.dialogs.close_top()
    assert (made.vm.step, made.vm.title) == ("", "")
    made.vm.setupAccount("mal")
    assert (made.vm.step, made.vm.title) == ("setup", "MyAnimeList")
    close(made)


def test_another_sign_in_in_progress_is_a_toast(qapp):
    made = make(qapp, blocks={"anilist": connected()})
    made.service.account_active = True
    made.vm.connectAccount("anilist")
    made.vm.disconnectAccount("anilist")
    assert made.dialogs.opened == []
    assert made.toasts == [(TT.BUSY_TEXT, "info")] * 2
    close(made)


def test_disconnect_asks_first(qapp):
    made = make(qapp, blocks={"anilist": connected()})
    made.vm.disconnectAccount("mal")  # not connected
    assert made.dialogs.opened == []
    made.vm.disconnectAccount("anilist")
    assert (made.vm.step, made.vm.title) == ("disconnect", "Disconnect AniList?")
    close(made)


@pytest.mark.parametrize("left, toast", [
    (False, ("AniList disconnected.", "success")),
    (True, ("AniList disconnected, but its old sign-in may still be in the system keyring. "
            "To revoke access, remove MeManga in your AniList account settings.", "warning")),
])
def test_a_save_that_outlives_its_dialog_ends_in_a_toast(qapp, left, toast):
    made = make(qapp, blocks={"anilist": connected()})
    made.vm.disconnectAccount("anilist")
    made.flow.disconnect()
    rid = made.service.last("disconnect")[-1]
    made.service.post(rid, "saving", kind="disconnect")
    made.deliver(rid)
    assert (made.vm.step, made.vm.title) == ("removing", "Disconnect AniList?")
    made.service.cancel_answer = False
    made.dialogs.close_top()
    row = rows(made)["anilist"]
    assert (row["state"], row["value"]) == ("saving", "Saving…")
    assert (row["connectLabel"], row["disconnectShown"]) == ("", False)
    made.accounts.blocks.pop("anilist")
    made.events.publish(TS.EVENT_ACCOUNTS_CHANGED,
                        {"provider": "anilist", "change": "disconnected",
                         "sign_in_left": left})
    made.deliver()
    assert made.toasts[-1] == toast
    assert rows(made)["anilist"]["state"] == "off"
    close(made)


def test_a_failed_save_after_closing_is_an_error_toast(qapp):
    made = make(qapp, blocks={"anilist": connected()})
    made.vm.disconnectAccount("anilist")
    made.flow.disconnect()
    made.service.cancel_answer = False
    made.dialogs.close_top()
    data = {"provider": "anilist", "change": "failed"}
    made.events.publish(TS.EVENT_ACCOUNTS_CHANGED, data)
    made.deliver()
    assert made.toasts[-1] == (TT.failed_save_toast(data), "error")
    close(made)


def test_a_closed_dialog_before_its_save_leaves_no_toast(qapp):
    made = make(qapp, blocks={"anilist": connected()})
    made.vm.disconnectAccount("anilist")
    made.flow.disconnect()
    made.dialogs.close_top()
    assert ("cancel", made.service.last("disconnect")[-1]) in made.service.calls
    assert rows(made)["anilist"]["state"] == "connected"
    made.events.publish(TS.EVENT_ACCOUNTS_CHANGED, {"provider": "anilist", "change": "x"})
    made.deliver()
    assert made.toasts == []
    close(made)


def test_a_sign_in_in_progress_shows_on_its_row(qapp):
    made = make(qapp, config=with_ids(mal=GOOD["mal"]), settings=True)
    made.vm.connectAccount("mal")
    made.flow.start()
    row = rows(made)["mal"]
    assert (row["state"], row["value"]) == ("waiting", "Waiting for sign-in…")
    assert row["lines"] == [vm_trackers.WAITING_HINT]
    assert (row["connectLabel"], row["disconnectShown"]) == ("", False)
    made.dialogs.close_top()
    assert rows(made)["mal"]["state"] == "off"
    close(made)


def test_copy_redirect(made):
    made.vm.copyRedirect()
    assert made.clipboard.texts == [made.vm.redirectUri]
    assert made.toasts == [("Copied", "info")]


# ── Advanced ────────────────────────────────────────────────────────

def test_advanced_is_closed_and_toggles(made):
    assert made.vm.advancedShown is False
    made.vm.toggleAdvanced()
    assert made.vm.advancedShown is True
    made.vm.toggleAdvanced()
    assert made.vm.advancedShown is False


def test_an_unusable_saved_id_opens_advanced(qapp):
    made = make(qapp, config=with_ids(anilist="not-digits"))
    assert made.vm.advancedShown is True
    assert made.vm.idNotes["anilist"] == TT.INVALID_SAVED_ID
    made.vm.toggleAdvanced()
    made.vm.refresh()
    assert made.vm.advancedShown is False  # opens on the change only
    made.config.set(st.CLIENT_IDS["anilist"], GOOD["anilist"])
    made.vm.refresh()
    made.config.set(st.CLIENT_IDS["anilist"], "again-bad")
    made.vm.refresh()
    assert made.vm.advancedShown is True
    close(made)


def test_a_bad_redirect_address_opens_advanced(qapp):
    config = MailConfig()
    config.set("trackers.mal.redirect_uri", "https://example.com/callback")
    made = make(qapp, config=config)
    assert made.vm.redirectProblem == TT.BAD_REDIRECT
    assert made.vm.advancedShown is True
    close(made)


def test_a_client_id_error_opens_advanced(qapp):
    made = make(qapp, settings=True)
    made.settings.set(st.CLIENT_IDS["mal"], "has spaces")
    made.settings.save()
    assert st.CLIENT_IDS["mal"] in made.settings.errors
    assert made.vm.advancedShown is True
    close(made)


# ── lifetime ────────────────────────────────────────────────────────

def test_it_refreshes_on_reload(made):
    # The series page's link flow (26) is made first, then the rows (25).
    assert [order for _method, order in made.reloads] == [26, 25]
    assert made.reloads[1][0] == made.vm.refresh


def test_close_stops_following(qapp):
    made = make(qapp, settings=True, blocks={"anilist": connected()})
    made.vm.tabShown()
    rid = made.service.last("status")[-1]
    made.vm.close()
    made.vm.close()
    assert made.controller.tracker_requests.follows(rid) is False
    for event in (TS.EVENT_ACCOUNTS_CHANGED, TS.EVENT_STARTED, TS.EVENT_FINISHED):
        assert made.events.handlers.get(event) == []
    before = made.vm.accounts
    made.accounts.blocks.clear()
    made.settings.set("data_saver", True)
    assert made.vm.accounts == before
    made.settings.close()


def test_a_deleted_view_model_ignores_events(qapp):
    made = make(qapp)
    events = made.events
    del made
    gc.collect()
    events.publish(TS.EVENT_ACCOUNTS_CHANGED, {"provider": "anilist"})
    events.publish(TS.EVENT_STARTED, {})
    events.deliver()
