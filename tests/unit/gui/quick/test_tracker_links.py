"""A series' trackers on its page (``App.trackers.links``):
the card's rows for every pair state, the dialog's
link steps, link and unlink through the service with every refusal, the
replace question, closing while a job waits, Sync now, the series card
with "Last synced", the tracker pages, and the found entries: a pick
goes to the link job with the entry's id, and an empty search says why.
The config and the state are real; the tracker service, the dialog stack
and the search are fakes. Titles, names and ids are invented."""

from __future__ import annotations

import gc
import logging
import weakref
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from memanga.gui import tracker_texts as TT
from memanga.gui.quick.core import settings_trackers as st
from memanga.gui.quick.core.tracker_requests import TrackerRequests
from memanga.gui.quick.seams.tracker_matches import Match, ServiceTrackerMatches
from quick_fakes import FakeTrackerMatches
from memanga.gui.quick.viewmodels import tracker_links as links_mod
from memanga.gui.quick.viewmodels.trackers import TrackersViewModel
from memanga.gui.tracker_service import Result
from memanga.trackers.model import RemoteEntry, snapshot_record

from .test_settings_kindle_vm import Events, Notifier, Worker
from .test_settings_trackers import GOOD
from .test_trackers_vm import NOW, Clipboard, Dialogs, Service

TITLE = "Read Along"
IDS = {"anilist": 30001, "mal": 40001}
ACCOUNTS = {"anilist": 515151, "mal": 525252}
# Connection ids are 32 hex digits, as the account store makes them.
CONNECTIONS = {"anilist": "a" * 32, "mal": "b" * 32}
SECRET = "https://anilist.co/manga/30001/typed-sentinel"
# What the search finds for the series, by default.
FOUND = [Match(TITLE, "Manga · 42 chapters", ref="30001"),
         Match(f"{TITLE} (Light Novel)", "Light novel", ref="30002")]
REASON = "AniList needs a new sign-in. Reconnect it in Settings → Trackers."


class LinkService(Service):
    """The account fake with the link jobs."""

    busy = False

    def link(self, title, provider, text, replace_id=None):
        return self._new("link", title, provider, text, replace_id)

    def unlink(self, title, provider):
        return self._new("unlink", title, provider)

    def search(self, provider, text):
        return self._new("search", provider, text)


def iso(seconds_ago):
    return (datetime.fromtimestamp(NOW, timezone.utc)
            - timedelta(seconds=seconds_ago)).isoformat()


def entry(links=None, **extra):
    links = IDS if links is None else links
    return {"title": TITLE, "status": "reading", "mode": "manual", "sources": [],
            "trackers": {p: {"id": i} for p, i in links.items()}, **extra}


@pytest.fixture
def world(qapp, config, state):
    """``build(...)`` writes the series and the accounts, then makes the
    tracker view-model on them with the page watching the series."""
    made = []

    def build(links=None, connected=("anilist", "mal"), auth="ok", matches=None,
              title=TITLE, ids=False, setup=None):
        config.set("manga", [entry(links, title=title)])
        if ids:
            for provider, value in GOOD.items():
                config.set(st.CLIENT_IDS[provider], value)
        config.save()
        for provider in connected:
            if state.trackers.get_account(provider) is None:
                state.trackers.connect_account(provider, ACCOUNTS[provider], "Sentinel Name",
                                               connection_id=CONNECTIONS[provider],
                                               auth_state=auth)
        if setup is not None:
            setup(state)  # after the accounts: a stored record names the connection
        return make(qapp, config, state, matches, title)

    def make(qapp_, config_, state_, matches=None, title=TITLE):
        events, service, dialogs = Events(), LinkService(), Dialogs()
        toasts, opened, reloads = [], [], []
        controller = SimpleNamespace(
            config=config_, state=state_, events=events, worker=Worker(), notifier=Notifier(),
            trackers=service, tracker_requests=TrackerRequests(service),
            toast=lambda text, kind="info", duration=None: toasts.append((text, kind)),
            on_reload=lambda method, order=0: reloads.append((method, order)))
        if matches is None:
            matches = FakeTrackerMatches(FOUND)
        vm = TrackersViewModel(controller, dialogs, None, clock=lambda: NOW,
                               open_url=opened.append, clipboard=Clipboard(), matches=matches)
        flow = vm.links_flow()
        flow.watch(title)

        def deliver(rid=None):
            events.deliver()
            for each in ([rid] if rid is not None else list(service.mail)):
                controller.tracker_requests.on_request({"request": each})

        found = SimpleNamespace(vm=vm, flow=flow, connect=vm._connect, service=service,
                                dialogs=dialogs, events=events, toasts=toasts, opened=opened,
                                reloads=reloads, matches=matches, config=config_,
                                state=state_, controller=controller, deliver=deliver)
        made.append(found)
        return found

    build.make = make
    yield build
    for found in made:
        found.vm.close()


def rows(made):
    return {row["provider"]: row for row in made.flow.rows}


def snap(state, provider, status, progress, total=None, fetched=None, title=TITLE):
    remote = RemoteEntry(provider, IDS[provider], status, progress, total, False, None, None)
    state.trackers.set_snapshot(title, provider,
                                snapshot_record(remote, fetched or iso(240)))


def mark(world_state, provider, /, **fields):
    """A pending mark; ``fields`` are the mark's own (``state`` among
    them), so the store is positional only."""
    value = {"since": iso(600), "state": "pending", "attempts": 0}
    value.update(fields)
    world_state.trackers.set_pending(TITLE, provider, IDS[provider], value)


def link_rid(made):
    return made.service.last("link")[-1]


# ── the card's rows ─────────────────────────────────────────────────

def test_not_linked_rows(world):
    made = world(links={}, connected=())
    found = rows(made)
    assert list(found) == ["anilist", "mal"]
    anilist = found["anilist"]
    assert (anilist["name"], anilist["sub"], anilist["button"]) == \
        ("AniList", "Account not connected", "Link")
    assert anilist["buttonName"] == "Link to AniList" and anilist["linked"] is False
    assert anilist["description"] == "AniList: not linked"
    made.state.trackers.connect_account("mal", ACCOUNTS["mal"], "Sentinel Name",
                                        connection_id=CONNECTIONS["mal"], auth_state="ok")
    made.flow.watch(TITLE)
    made.flow.watch("")
    assert made.flow.rows == []
    made.flow.watch(TITLE)
    assert rows(made)["mal"]["sub"] == "Not linked"


def test_linked_but_not_connected(world):
    made = world(connected=())
    row = rows(made)["anilist"]
    assert (row["sub"], row["button"], row["buttonName"]) == \
        ("Linked · account not connected", "Manage", "Manage AniList")
    assert row["description"] == "AniList: linked (id 30001). AniList is not connected."


def test_needs_a_new_sign_in(world):
    made = world(auth="reauth_required")
    row = rows(made)["anilist"]
    assert row["sub"] == "Linked · needs a new sign-in"
    assert row["description"].endswith(
        "AniList needs a new sign-in. Reconnect it in Settings → Trackers.")


def _retry_at():
    return iso(-1800)


@pytest.mark.parametrize("setup, sub", [
    (lambda s: (snap(s, "anilist", "CURRENT", 20),
                s.library.raise_read_elsewhere_upto(TITLE, 20)), "Linked · chapter 20 synced"),
    (lambda s: snap(s, "anilist", "PLANNING", 0), "Linked · synced, no chapters read"),
    (lambda s: (snap(s, "anilist", "CURRENT", 20),
                s.library.raise_read_elsewhere_upto(TITLE, 25)),
     "Linked · chapter 25 not sent yet"),
    (lambda s: (snap(s, "anilist", "CURRENT", 20),
                s.library.raise_read_elsewhere_upto(TITLE, 5)), "Linked · chapter 20 there"),
    (lambda s: (snap(s, "anilist", "CURRENT", 5), mark(s, "anilist")),
     "Linked · queued to send"),
    (lambda s: (snap(s, "anilist", "CURRENT", 5),
                mark(s, "anilist", state="needs_attention", last_error="refused")),
     "Linked · needs attention"),
    (lambda s: (snap(s, "anilist", "CURRENT", 5), mark(s, "anilist", state="failed")),
     "Linked · needs attention"),
    (lambda s: None, "Linked · not read yet"),
])
def test_linked_rows(world, setup, sub):
    made = world(setup=setup)
    assert rows(made)["anilist"]["sub"] == sub
    assert rows(made)["anilist"]["button"] == "Manage"


def _damage(state, provider):
    with state._locked() as data:
        data["manga"][TITLE]["tracker_sync"][provider]["remote_progress"] = "lots"


def test_retrying_and_damaged_rows(world):
    def setup(state):
        snap(state, "anilist", "CURRENT", 5)
        mark(state, "anilist", state="retrying", attempts=2, next_attempt_at=_retry_at())
        snap(state, "mal", "reading", 5)
        _damage(state, "mal")
    made = world(setup=setup)
    when = datetime.fromisoformat(_retry_at()).timestamp()
    assert rows(made)["anilist"]["sub"] == f"Linked · trying again at {TT.local_time(when)}"
    assert rows(made)["mal"]["sub"] == "Linked · not read yet"


def test_a_missing_series_gives_no_rows(world):
    made = world()
    made.flow.watch("Not In The Library")
    assert made.flow.rows == []


def test_rows_follow_the_events_and_the_reload(world, state):
    made = world()
    method = next(m for m, order in made.reloads if order == 26)
    for event in links_mod.EVENTS:
        before = rows(made)["anilist"]["sub"]
        state.library.raise_read_elsewhere_upto(TITLE, (state.library.get_progress(TITLE)
                                                        or 0) + 1)
        made.events.publish(event, {"title": TITLE, "provider": "anilist"})
        made.deliver()
        assert rows(made)["anilist"]["sub"] != before, event
    before = rows(made)["anilist"]["sub"]
    state.library.raise_read_elsewhere_upto(TITLE, 99)
    method()
    assert rows(made)["anilist"]["sub"] != before


# ── opening the dialog ──────────────────────────────────────────────

def test_open_chooses_the_step_by_the_pair(world):
    made = world(links={"mal": IDS["mal"]}, connected=("anilist",))
    made.flow.open("anilist")
    assert made.vm.step == "link_pick" and made.dialogs.opened == ["tracker"]
    assert made.matches.finds == [("anilist", TITLE, None)]
    assert made.vm.title == "Link to AniList" and made.vm.provider == "anilist"
    assert [m["title"] for m in made.flow.matches] == [TITLE, f"{TITLE} (Light Novel)"]
    assert made.flow.matches[0]["meta"] == "Manga · 42 chapters"
    made.flow.open("mal")  # one tracker dialog at a time
    assert made.dialogs.opened == ["tracker"]
    made.dialogs.close_top()
    made.flow.open("mal")
    assert made.vm.step == "link_manage" and made.vm.title == "MyAnimeList"


def test_not_connected_and_not_linked_connects_first(world):
    made = world(links={}, connected=())
    made.flow.open("anilist")
    assert made.vm.step == "setup" and made.dialogs.opened == ["tracker"]
    assert made.connect.linkInsteadShown is True
    made.flow.enterInstead()
    assert made.vm.step == "link_enter" and made.vm.title == "Link to AniList"
    assert made.flow.text == TT.link_intro("anilist")
    assert made.flow.fieldName == "AniList id or page address"


def _connect_anilist(made):
    made.connect.start()
    made.connect.submit("pasted-token")
    rid = made.service.last("connect_anilist")[-1]
    made.state.trackers.connect_account("anilist", ACCOUNTS["anilist"], "Sentinel Name",
                                        connection_id=CONNECTIONS["anilist"], auth_state="ok")
    made.service.post(rid, "connected", provider="anilist")
    made.deliver(rid)
    assert made.vm.step == "connected"


def test_continue_after_connecting_goes_to_picking(world):
    made = world(links={}, connected=(), ids=True)
    made.flow.open("anilist")
    assert made.vm.step == "intro"
    _connect_anilist(made)
    assert made.connect.continueLabel == "Continue"
    made.connect.done()
    assert made.vm.step == "link_pick" and made.dialogs.stack
    assert made.matches.finds == [("anilist", TITLE, None)]


def test_linked_without_a_connection_connects_then_returns(world):
    made = world(links={"anilist": IDS["anilist"]}, connected=(), ids=True)
    made.flow.open("anilist")
    card = made.flow.card
    assert made.vm.step == "link_manage" and card["connected"] is False
    assert card["state"] == "AniList is not connected."
    assert card["connectLabel"] == "Connect AniList"
    made.flow.connectFirst()
    assert made.vm.step == "intro" and made.connect.linkInsteadShown is False
    _connect_anilist(made)
    made.connect.done()
    assert made.vm.step == "link_manage" and made.flow.card["connected"] is True


@pytest.mark.parametrize("links, step", [({"anilist": IDS["anilist"]}, "link_manage"),
                                         ({}, "link_pick")])
def test_continue_leaves_no_continue_label_behind(world, links, step):
    # The Done button reads the label; on the link steps it says "Done".
    made = world(links=links, connected=(), ids=True)
    made.flow.open("anilist")
    if links:
        made.flow.connectFirst()
    _connect_anilist(made)
    assert made.connect.continueLabel == "Continue"
    changes = []
    made.connect.changed.connect(lambda: changes.append(1))
    made.connect.done()
    assert made.vm.step == step
    assert made.connect.continueLabel == ""
    assert changes


def test_a_plain_connect_still_closes_with_done(world):
    made = world(links={}, connected=(), ids=True)
    made.vm.connectAccount("anilist")
    _connect_anilist(made)
    assert made.connect.continueLabel == ""
    made.connect.done()
    assert made.dialogs.stack == []


# ── the found entries ───────────────────────────────────────────────

def _files(*folders):
    return {path: path.read_bytes() for folder in folders
            for path in sorted(folder.rglob("*")) if path.is_file()}


def test_a_pick_sends_the_ref_to_the_link_job(world, config, state):
    made = world(links={})
    before = _files(config.config_dir, state.config_dir)
    made.flow.open("anilist")
    assert made.flow.matches[1]["meta"] == "Light novel"
    made.flow.pick(1)
    assert made.service.last("link")[1:5] == (TITLE, "anilist", "30002", None)
    assert made.vm.step == "link_working" and made.toasts == []
    assert _files(config.config_dir, state.config_dir) == before
    rid = link_rid(made)
    made.config.set("manga", [entry({"anilist": 30002})])
    made.service.post(rid, "linked", kind="link", changed=True)
    made.deliver(rid)
    assert made.toasts[-1] == ("Linked to AniList. Nothing was sent.", "success")
    assert made.vm.step == "link_manage"
    assert made.flow.card["synced"] == "id 30002"
    assert rows(made)["anilist"]["button"] == "Manage"


def test_unlink_after_a_pick_goes_through_the_service(world):
    made = world(links={}, matches=FakeTrackerMatches([Match(TITLE, "Manga", ref="40001")]))
    made.flow.open("mal")
    made.flow.pick(0)
    assert made.service.last("link")[1:5] == (TITLE, "mal", "40001", None)
    rid = link_rid(made)
    made.config.set("manga", [entry({"mal": 40001})])
    made.service.post(rid, "linked", kind="link", changed=True)
    made.deliver(rid)
    assert made.vm.step == "link_manage"
    made.flow.openSite()
    assert made.opened == ["https://myanimelist.net/manga/40001"]
    made.flow.askUnlink()
    made.flow.unlink()
    assert made.service.last("unlink")[1:3] == (TITLE, "mal")
    assert made.vm.step == "link_working"


def test_a_match_without_a_ref_cannot_be_picked(world, config, state):
    made = world(links={}, matches=FakeTrackerMatches([Match(TITLE, "Manga")]))
    before = _files(config.config_dir, state.config_dir)
    made.flow.open("anilist")
    made.flow.pick(0)
    assert made.service.calls == [] and made.toasts == []
    assert made.vm.step == "link_pick"
    assert _files(config.config_dir, state.config_dir) == before
    assert rows(made)["anilist"]["button"] == "Link"


def test_a_failed_search_shows_its_reason(world):
    fake = FakeTrackerMatches([])
    fake.reason = REASON
    made = world(links={}, matches=fake)
    made.flow.open("anilist")
    assert made.flow.note == REASON
    assert made.flow.matches == [] and made.flow.searching is False
    assert made.flow.text == "Pick the AniList entry that matches this series."
    made.flow.enterInstead()
    assert made.vm.step == "link_enter"


def test_a_reason_is_not_shown_beside_matches_and_is_cleared_by_a_new_search(world):
    fake = FakeTrackerMatches(FOUND)
    fake.reason = REASON
    made = world(links={}, matches=fake)
    made.flow.open("anilist")
    assert made.flow.note == "" and len(made.flow.matches) == 2
    made.dialogs.close_top()
    fake.matches = []
    made.flow.open("anilist")
    assert made.flow.note == REASON
    made.dialogs.close_top()
    fake.reason = ""
    fake.hold = True
    made.flow.open("anilist")
    assert made.flow.note == "Looking on AniList…"
    fake.release()
    assert made.flow.note == "No matching entry was found on AniList."


def test_a_late_answer_after_enter_instead_is_ignored(world):
    made = world(links={})
    made.matches.hold = True
    made.flow.open("anilist")
    made.flow.enterInstead()
    assert made.matches.cancelled == [1]
    made.matches.cancelled.clear()  # a seam that answers anyway
    made.matches.release()
    assert made.vm.step == "link_enter"
    assert made.flow.matches == [] and made.flow._found == []


def test_the_default_search_is_the_service_one(world):
    made = world(links={})
    vm = TrackersViewModel(made.controller, Dialogs(), None, clock=lambda: NOW,
                           open_url=made.opened.append, clipboard=Clipboard())
    try:
        flow = vm.links_flow()
        seam = flow._matches_seam
        assert isinstance(seam, ServiceTrackerMatches) and seam._controller is made.controller
        flow.watch(TITLE)
        flow.open("anilist")
        assert made.service.last("search")[1:3] == ("anilist", TITLE)
        assert flow.searching is True
        rid = made.service.last("search")[-1]
        row = {"id": 30001, "titles": [TITLE], "format": "MANGA", "total": 42,
               "cover_url": None}
        made.service.mail.setdefault(rid, []).append(Result(
            rid, "search", "found", None, "anilist", {"provider": "anilist", "matches": [row]}))
        made.deliver(rid)
        assert [(m["title"], m["meta"]) for m in flow.matches] == [
            (TITLE, "Manga · 42 chapters")]
        flow.pick(0)
        assert made.service.last("link")[1:5] == (TITLE, "anilist", "30001", None)
    finally:
        vm.close()


def test_a_match_with_a_ref_is_a_real_link(world):
    made = world(links={}, matches=FakeTrackerMatches([Match("Read Along", "Manga",
                                                             ref="30001")]))
    made.flow.open("anilist")
    made.flow.pick(0)
    assert made.service.last("link")[1:5] == (TITLE, "anilist", "30001", None)
    assert made.vm.step == "link_working"


# ── link by id or address ───────────────────────────────────────────

def _enter(made, provider="anilist"):
    made.flow.open(provider)
    made.flow.enterInstead()
    assert made.vm.step == "link_enter"


def test_link_sends_the_text_and_shows_the_card(world):
    made = world(links={})
    _enter(made)
    made.flow.link("   ")
    assert not any(call[0] == "link" for call in made.service.calls)
    made.flow.link(" 30001 ")
    assert made.service.last("link")[1:5] == (TITLE, "anilist", "30001", None)
    assert made.vm.step == "link_working" and made.flow.text == TT.LINKING
    assert made.flow.cancelShown is True and made.vm.holdsClose is True
    rid = link_rid(made)
    made.service.post(rid, "saving", kind="link")
    made.deliver(rid)
    assert made.flow.cancelShown is False and made.vm.holdsClose is True
    config = made.config
    config.set("manga", [entry({"anilist": 30001})])
    made.service.post(rid, "linked", kind="link", changed=True)
    made.deliver(rid)
    assert made.toasts[-1] == ("Linked to AniList. Nothing was sent.", "success")
    assert made.vm.step == "link_manage" and made.vm.holdsClose is False
    assert made.flow.card["synced"] == "id 30001"


def test_link_while_the_service_is_busy_says_it_waits(world):
    made = world(links={})
    _enter(made)
    made.service.busy = True
    made.flow.link("30001")
    assert made.flow.text == TT.LINK_WAITING


def test_another_id_asks_before_replacing(world):
    made = world(links={})
    _enter(made)
    made.flow.link("30002")
    rid = link_rid(made)
    made.service.post(rid, "failed", kind="link", code="other_id", existing_id=30001,
                      id=30002)
    made.deliver(rid)
    assert made.vm.step == "link_replace"
    assert made.flow.text == TT.replace_question(TITLE, "anilist", 30001, 30002)
    made.flow.back()
    assert made.vm.step == "link_enter" and made.flow.message == ""
    assert sum(1 for call in made.service.calls if call[0] == "link") == 1
    made.flow.link("30002")
    rid = link_rid(made)
    made.service.post(rid, "failed", kind="link", code="other_id", existing_id=30001,
                      id=30002)
    made.deliver(rid)
    made.flow.replace()
    assert made.service.last("link")[1:5] == (TITLE, "anilist", "30002", 30001)


@pytest.mark.parametrize("code, data", [
    ("ref", {"text": "Expected the AniList id or the address of its page."}),
    ("owner", {"owner": "Another Series"}), ("changed", {}), ("gone", {}),
    ("load_error", {}), ("files", {}), ("rollback_state", {}), ("rollback_config", {}),
    ("busy", {}),
])
def test_each_refusal_returns_to_the_field(world, code, data):
    made = world(links={})
    _enter(made)
    made.flow.link(SECRET)
    rid = link_rid(made)
    made.service.post(rid, "failed", kind="link", code=code, **data)
    made.deliver(rid)
    assert made.vm.step == "link_enter"
    assert made.flow.message == TT.link_failure_text(code, "anilist", data)
    assert made.flow.message
    assert SECRET not in repr((made.flow.message, made.flow.text, made.flow.rows,
                               made.toasts))


# ── unlink ──────────────────────────────────────────────────────────

def test_unlink_asks_with_the_waiting_update(world):
    made = world(setup=lambda s: (snap(s, "anilist", "CURRENT", 5), mark(s, "anilist")))
    made.flow.open("anilist")
    made.flow.askUnlink()
    assert made.vm.step == "link_unlink" and made.vm.title == "Unlink from AniList"
    assert made.flow.text == TT.unlink_question(TITLE, "anilist", True)
    made.flow.unlink()
    assert made.service.last("unlink")[1:3] == (TITLE, "anilist")
    assert made.flow.text == TT.UNLINKING
    rid = made.service.last("unlink")[-1]
    made.config.set("manga", [entry({"mal": IDS["mal"]})])
    made.service.post(rid, "unlinked", kind="link", removed=True)
    made.deliver(rid)
    assert made.toasts[-1] == ("Unlinked from AniList. Nothing was sent.", "success")
    assert made.vm.step == "link_pick"  # connected: pick again


def test_unlink_without_a_connection_closes(world):
    made = world(connected=())
    made.flow.open("mal")
    made.flow.askUnlink()
    assert made.flow.text == TT.unlink_question(TITLE, "mal", False)
    made.flow.unlink()
    rid = made.service.last("unlink")[-1]
    made.service.post(rid, "unlinked", kind="link", removed=False)
    made.deliver(rid)
    assert made.toasts[-1] == ("Nothing to unlink.", "success")
    assert made.dialogs.stack == [] and made.vm.step == ""


def test_cancel_on_the_unlink_question_returns_to_the_card(world):
    made = world(setup=lambda s: (snap(s, "anilist", "CURRENT", 5), mark(s, "anilist")))
    made.flow.open("anilist")
    made.flow.askUnlink()
    assert made.flow.text == TT.unlink_question(TITLE, "anilist", True)
    made.flow.back()
    assert made.vm.step == "link_manage" and made.vm.title == "AniList"
    assert made.dialogs.stack
    assert not any(call[0] == "unlink" for call in made.service.calls)
    assert made.config.get("manga")[0]["trackers"]["anilist"] == {"id": IDS["anilist"]}
    # Asked again, the question is as before.
    made.flow.askUnlink()
    assert made.flow.text == TT.unlink_question(TITLE, "anilist", True)


def test_cancel_on_the_unlink_question_of_a_removed_series_closes(world):
    made = world()
    made.flow.open("mal")
    made.flow.askUnlink()
    made.config.set("manga", [])
    made.flow.back()
    assert made.dialogs.stack == [] and made.vm.step == ""
    assert not any(call[0] == "unlink" for call in made.service.calls)


def test_a_failed_unlink_is_shown(world):
    made = world()
    made.flow.open("mal")
    made.flow.askUnlink()
    made.flow.unlink()
    rid = made.service.last("unlink")[-1]
    made.service.post(rid, "failed", kind="link", code="files")
    made.deliver(rid)
    assert made.vm.step == "link_failed" and made.vm.title == "Unlink from MyAnimeList"
    assert made.flow.text == TT.link_failure_text("files", "mal", {})


# ── closing while a job waits ───────────────────────────────────────

def test_close_while_the_request_waits_cancels_it(world, config, state):
    made = world(links={})
    _enter(made)
    made.flow.link("30001")
    rid = link_rid(made)
    made.vm.closeAsked()
    assert ("cancel", rid) in made.service.calls
    assert made.dialogs.stack == [] and made.vm.step == ""
    made.service.post(rid, "linked", kind="link", changed=True)
    made.deliver(rid)
    assert made.toasts == []


def test_close_after_the_job_started_waits_for_the_result(world):
    made = world(links={})
    _enter(made)
    made.flow.link("30001")
    rid = link_rid(made)
    made.service.cancel_answer = False
    made.vm.closeAsked()
    assert made.dialogs.stack and made.flow.cancelShown is False
    made.vm.closeAsked()
    assert sum(1 for call in made.service.calls if call[0] == "cancel") == 1
    made.service.post(rid, "linked", kind="link", changed=True)
    made.deliver(rid)
    assert made.toasts[-1][0] == "Linked to AniList. Nothing was sent."
    made.vm.closeAsked()
    assert made.dialogs.stack == []


def test_closing_forgets_the_search_and_the_text(world):
    made = world(links={}, matches=FakeTrackerMatches(FOUND))
    made.matches.hold = True
    made.flow.open("anilist")
    assert made.flow.searching is True and made.flow.note == "Looking on AniList…"
    made.dialogs.close_top()
    assert made.matches.cancelled == [1]
    made.matches.release()
    assert made.flow.matches == [] and made.flow.series == ""


def test_no_match_found(world):
    made = world(links={}, matches=FakeTrackerMatches([]))
    made.flow.open("anilist")
    assert made.flow.note == "No matching entry was found on AniList."
    assert made.flow.text == "Pick the AniList entry that matches this series."


# ── sync now, the card and the pages ────────────────────────────────

def test_sync_now_hands_over_to_the_sync(world):
    made = world()
    made.flow.open("anilist")
    made.service.account_active = True
    made.flow.syncNow()
    assert made.toasts[-1] == (TT.SYNC_BUSY, "info") and made.vm.step == "link_manage"
    made.service.account_active = False
    made.flow.syncNow()
    assert made.vm.step.startswith("sync_") and made.vm.title == TT.SYNC_TITLE
    assert made.service.last("sync_preview")
    made.dialogs.close_top()
    assert made.vm.step == ""


@pytest.mark.parametrize("seconds, words", [(240, "4 min ago"), (3 * 3600, "3 h ago"),
                                            (2 * 86400, "2 days ago")])
def test_the_card_says_when_it_was_synced(world, seconds, words):
    made = world(setup=lambda s: snap(s, "anilist", "CURRENT", 5, 12, fetched=iso(seconds)))
    made.flow.open("anilist")
    card = made.flow.card
    assert card["title"] == TITLE and card["openLabel"] == "Open on AniList"
    assert card["line"] == "Chapter 5 of 12 · Reading"
    assert card["synced"] == f"Last synced {words} · id 30001"


@pytest.mark.parametrize("total", [None, 42])
def test_nothing_read_is_said_in_words(world, total):
    made = world(setup=lambda s: snap(s, "anilist", "PLANNING", 0, total))
    assert "AniList: Planning · no chapters read · read from" in \
        rows(made)["anilist"]["description"]
    made.flow.open("anilist")
    assert made.flow.card["line"] == "No chapters read · Planning"


def test_a_read_prologue_is_not_called_nothing_read(world):
    made = world(setup=lambda s: (snap(s, "anilist", "CURRENT", 0),
                                  s.mark_chapter_read(TITLE, "0.5")))
    row = rows(made)["anilist"]
    assert row["sub"] == "Linked · chapter 0 synced"
    assert "AniList: Reading · chapter 0 · read from" in row["description"]
    made.flow.open("anilist")
    assert made.flow.card["line"] == "Chapter 0 · Reading"


def test_the_card_without_a_record_and_damaged(world):
    made = world(setup=lambda s: (snap(s, "mal", "reading", 5), _damage(s, "mal")))
    made.flow.open("anilist")
    assert made.flow.card["line"] == "Not read from AniList yet."
    assert made.flow.card["synced"] == "id 30001"
    made.dialogs.close_top()
    made.flow.open("mal")
    assert made.flow.card["line"] == "The stored details cannot be read."


def test_the_card_of_a_series_not_on_the_list(world):
    ids = {30001}
    made = world(setup=lambda s: s.trackers.set_not_on_list("anilist", ids, ids, iso(120)))
    assert rows(made)["anilist"]["sub"] == "Linked · not on your list there"
    made.flow.open("anilist")
    assert made.flow.card["line"] == "Not on your AniList list."
    assert made.flow.card["synced"].startswith("Last synced ")
    assert made.flow.card["state"] == ""


def test_open_site_opens_the_stored_page(world):
    made = world()
    made.flow.open("anilist")
    made.flow.openSite()
    assert made.opened == ["https://anilist.co/manga/30001"]


# ── secrets and lifetime ────────────────────────────────────────────

def test_typed_text_is_never_logged(world, caplog):
    made = world(links={})
    caplog.set_level(logging.DEBUG)
    _enter(made)
    made.flow.link(SECRET)
    rid = link_rid(made)
    made.service.post(rid, "failed", kind="link", code="ref",
                      text="Expected the AniList id or the address of its page.")
    made.deliver(rid)
    assert "typed-sentinel" not in caplog.text
    assert made.flow._typed == ""


def test_close_leaves_the_bus(world):
    made = world()
    made.vm.close()
    for event in links_mod.EVENTS:
        assert made.events.handlers.get(event) == [], event
    before = made.flow.rows
    made.events.publish("library_updated", {"title": TITLE})
    made.config.set("manga", [])
    made.deliver()
    assert made.flow.rows == before


def test_a_deleted_flow_ignores_events(qapp, config, state):
    from memanga.gui.quick.viewmodels.tracker_links import TrackerLinksFlow

    events = Events()
    controller = SimpleNamespace(config=config, state=state, events=events,
                                 on_reload=lambda method, order=0: None)
    flow = TrackerLinksFlow(Owner(), controller, FakeTrackerMatches())
    ref = weakref.ref(flow)
    del flow
    gc.collect()
    assert ref() is None
    events.publish("library_updated", {"title": TITLE})
    events.deliver()


class Owner:
    """A view-model stand-in the flow holds weakly."""
