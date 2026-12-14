"""Tracker request answers in the app as the launcher builds it: the real
tracker thread answers, the event pump's own timer hands the answer over
in the running Qt event loop, and the view-model shows it. Nothing here
polls the bus by hand. No request may leave the machine; tokens live in
the test's in-memory keyring. Titles and ids are invented."""

from __future__ import annotations

import pytest
import requests

from memanga.gui.quick import launch
from memanga.gui.quick.core.toasts import Toasts

TITLE = "Scratch Series"
WAIT_MS = 5000


@pytest.fixture
def library(config):
    config.set("manga", [{"title": TITLE, "status": "reading", "mode": "manual",
                          "sources": []}])
    config.save()
    return config


@pytest.fixture
def sent(monkeypatch):
    """Every request a client tried to send; each one is refused."""
    from memanga.gui.network_status import NetworkMonitor

    tried = []

    def refuse(self, method, url, *args, **kwargs):
        tried.append((method, url))
        raise requests.ConnectionError("no request may leave the test")
    monkeypatch.setattr(requests.Session, "request", refuse)

    def no_monitor(*_args, **_kwargs):
        raise AssertionError("the network monitor was started")
    monkeypatch.setattr(NetworkMonitor, "start", no_monitor)
    return tried


class Receiver:
    def __init__(self):
        self.steps = []

    def on_result(self, result):
        self.steps.append(result.step)


def _close(services):
    services.dialogs.close_all()
    services.tracker_accounts.close()
    services.shell.close()
    services.library.close()
    services.search.close()
    services.downloads.close()
    services.scraper_updates.close()
    services.sources.close()
    services.add_manga.close()
    services.edit_series.close()
    services.remove_series.close()
    services.detail.close()
    services.reader.close()
    services.controller.shutdown()


def _shown(services, monkeypatch):
    """The toasts the window shows, in order."""
    toasts = services.controller.toasts
    shown = []
    show = toasts.show

    def record(text, kind="info", *args, **kwargs):
        shown.append((text, kind))
        return show(text, kind, *args, **kwargs)
    monkeypatch.setattr(toasts, "show", record)
    return shown


def test_a_link_answer_reaches_its_follower_through_the_pump(qapp, qtbot, library, state,
                                                             sent):
    controller = launch.build_backend(library, state, Toasts())
    try:
        controller.pump.start()  # not controller.start(): no check, no drain
        rid = controller.trackers.link(TITLE, "anilist", "30001")
        receiver = Receiver()
        controller.tracker_requests.follow(rid, receiver.on_result)
        qtbot.waitUntil(lambda: receiver.steps == ["saving", "linked"], timeout=WAIT_MS)
        entry = next(m for m in library.get("manga") if m["title"] == TITLE)
        assert entry["trackers"] == {"anilist": {"id": 30001}}
    finally:
        controller.shutdown()
    assert sent == []


def test_the_link_dialog_shows_the_service_answer(qapp, qtbot, library, state, qsettings,
                                                  sent, monkeypatch):
    services = launch.build_services(library, state, qsettings, backend=True)
    try:
        shown = _shown(services, monkeypatch)
        services.controller.pump.start()
        flow = services.tracker_accounts.links_flow()
        flow.watch(TITLE)
        flow.open("anilist")  # not connected: the connect steps first
        flow.enterInstead()
        assert flow.step == "link_enter"
        flow.link("30001")
        assert flow.step == "link_working"
        qtbot.waitUntil(lambda: flow.step == "link_manage", timeout=WAIT_MS)
        assert ("Linked to AniList. Nothing was sent.", "success") in shown
        assert "id 30001" in flow.card["synced"]
        assert flow.holdsClose is False
    finally:
        _close(services)
    assert sent == []


def test_the_pick_step_shows_why_the_search_failed(qapp, qtbot, library, state, qsettings,
                                                   sent):
    # An account block without a token: the search ends before any request.
    state.trackers.connect_account("anilist", 515151, "Scratch Reader",
                                   connection_id="a" * 32, auth_state="ok")
    services = launch.build_services(library, state, qsettings, backend=True)
    try:
        services.controller.pump.start()
        flow = services.tracker_accounts.links_flow()
        flow.watch(TITLE)
        flow.open("anilist")
        assert flow.step == "link_pick" and flow.searching is True
        qtbot.waitUntil(lambda: flow.searching is False, timeout=WAIT_MS)
        assert flow.note == "AniList needs a new sign-in. Reconnect it in Settings → Trackers."
        assert flow.matches == []
        assert flow.step == "link_pick"
    finally:
        _close(services)
    assert sent == []
