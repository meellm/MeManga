"""Connect, disconnect and status through the app's tracker service,
without a window.

The test thread plays the Qt thread: it calls the service and takes the
results by request number. Requests are faked at the requests boundary
and tokens live in an in-memory keyring (the fakes of
test_tracker_service.py, extended here for the identity requests and the
MyAnimeList token endpoint). A keyring call must come from the tracker
thread; a provider request from the tracker thread, or from the sign-in
thread for the token endpoint only. The MyAnimeList listener is the real
one, on a free loopback port. Ids, names, tokens and codes are invented.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import socket
import threading
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests

from memanga.config import Config
from memanga.gui import tracker_service as ts
from memanga.gui import tracker_texts as tt
from memanga.gui.events import EventBus
from memanga.gui.tracker_service import TrackerService
from memanga.persist import SaveError
from memanga.state import State
from memanga.trackers import auth
from memanga.trackers.http import RateLimiter, Transport
from memanga.trackers.model import RemoteEntry, snapshot_record
from memanga.trackers.tokens import Tokens, TokenStore

from .test_tracker_service import (  # noqa: F401  (_guards: autouse fixture)
    ACCOUNT_IDS,
    CIDS,
    CURRENT,
    FETCHED,
    Keyring,
    Remote,
    _guards,
    _off_thread,
    reply,
    series,
)

OLD_NAME = "sentinel-old-account"
NEW_NAME = "sentinel-new-account"
NEW_IDS = {"anilist": 717171, "mal": 727272}
ANILIST_CLIENT = "424242"
MAL_CLIENT = "0123456789abcdef0123456789abcdef"
MAL_GRANT = {"access_token": "sentinel-signin-access", "refresh_token": "sentinel-signin-refresh",
             "expires_in": 3600, "token_type": "Bearer"}
CODE = "sentinel-auth-code-0123456789"


def jwt(days=300, sub="717171"):
    def part(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()
    exp = int(time.time() + days * 86400)
    return f"{part({'alg': 'none'})}.{part({'sub': sub, 'exp': exp})}.{'s' * 24}"


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def port_free(port, within=1.0):
    """Whether a new listener can bind the port within ``within`` s, the
    way LoopbackListener binds it: connections it answered may still be
    in TIME_WAIT, which this allows; a socket still listening there is
    refused all the same."""
    deadline = time.monotonic() + within
    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                if os.name != "nt":
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", port))
                return True
        except OSError:
            if time.monotonic() > deadline:
                return False
            time.sleep(0.05)


def ask(port, line):
    """One request to the listener; its status code."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(line.encode() + b"\r\nHost: localhost\r\n\r\n")
        return s.recv(4096).split(b" ", 2)[1]


def wait_for(check, timeout=10):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


class Provider(Remote):
    """The list fakes, plus the identity requests and the token
    endpoint. ``who`` answers the identity request; gates hold the
    identity and token requests while clear."""

    def __init__(self, log):
        super().__init__(log)
        self.who = {p: (NEW_IDS[p], NEW_NAME) for p in NEW_IDS}
        self.identity_replies = {"anilist": [], "mal": []}
        self.identity_calls = []
        self.identity_gate = threading.Event()
        self.identity_gate.set()
        self.identity_started = threading.Event()
        self.token_calls = []
        self.token_threads = []
        self.token_gate = threading.Event()
        self.token_gate.set()
        self.token_started = threading.Event()
        # Scripted token answers: a Response, or an exception to raise.
        self.token_replies = []

    def request(self, method, url, **kwargs):
        parts = urlsplit(url)
        if parts.path == "/v1/oauth2/token":
            thread = threading.current_thread()
            self.token_threads.append(thread.name)
            if thread.name != ts.SIGNIN_THREAD_NAME:
                self.violations.append(thread.name)
            self.token_calls.append(dict(kwargs.get("data") or {}))
            self.log.append(("request", "mal", "token"))
            self.token_started.set()
            assert self.token_gate.wait(10)
            if self.token_replies:
                answer = self.token_replies.pop(0)
                if isinstance(answer, BaseException):
                    raise answer
                return answer
            return reply(MAL_GRANT)
        provider = None
        if parts.hostname == "graphql.anilist.co" and "Viewer" in kwargs["json"]["query"]:
            provider = "anilist"
        elif parts.path == "/v2/users/@me":
            provider = "mal"
        if provider is None:
            return super().request(method, url, **kwargs)
        _off_thread(self.violations)
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            self.identity_calls.append(provider)
            self.log.append(("request", provider, "identity"))
            self.identity_started.set()
            assert self.identity_gate.wait(10)
            if self.identity_replies[provider]:
                return self.identity_replies[provider].pop(0)
            account_id, name = self.who[provider]
            if provider == "anilist":
                return reply({"data": {"Viewer": {"id": account_id, "name": name}}})
            return reply({"id": account_id, "name": name})
        finally:
            with self._lock:
                self.active -= 1


class Vault(Keyring):
    """The in-memory keyring, logging writes; ``set_gate`` holds a save
    and ``get_gate`` a read."""

    def __init__(self, log):
        super().__init__()
        self.log = log
        self.set_gate = threading.Event()
        self.set_gate.set()
        self.set_started = threading.Event()
        self.get_gate = threading.Event()
        self.get_gate.set()
        self.get_started = threading.Event()
        self.keep_on_delete = False

    def get_password(self, service, key):
        self._check()
        if self.strict:
            self.get_started.set()
            assert self.get_gate.wait(10)
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self._check()
        self.log.append(("keyring", "set"))
        self.set_started.set()
        assert self.set_gate.wait(10)
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        self._check()
        self.log.append(("keyring", "delete"))
        if not self.keep_on_delete:
            self.values.pop((service, key), None)


class Home:
    """A config folder, a service on fakes, and the test thread as the
    Qt thread."""

    def __init__(self, root, connect=(), **service):
        self.root = root
        self.port = free_port()
        self.redirect = f"http://localhost:{self.port}/oauth/callback"
        self.config = Config(config_dir=root)
        self.config.set("trackers.anilist.client_id", ANILIST_CLIENT)
        self.config.set("trackers.mal.client_id", MAL_CLIENT)
        self.config.set("trackers.mal.redirect_uri", self.redirect)
        self.config.save()
        self.state = State(config_dir=root)
        self.log = []
        self.vault = Vault(self.log)
        self.store = TokenStore(root, keyring=self.vault)
        for provider in connect:
            self.state.trackers.connect_account(
                provider, ACCOUNT_IDS[provider], OLD_NAME,
                connection_id=CIDS[provider], auth_state="ok", token_store="keyring")
            tokens = (Tokens(jwt(sub=str(ACCOUNT_IDS["anilist"]))) if provider == "anilist"
                      else Tokens("sentinel-old-access", "sentinel-old-refresh"))
            self.store.save(provider, CIDS[provider], tokens)
        self.vault.strict = True
        self.log.clear()
        self.remote = Provider(self.log)
        self.listeners = []
        transports = {p: Transport(p, session=self.remote, limiter=RateLimiter())
                      for p in ("anilist", "mal")}
        signin = Transport("mal", session=self.remote, limiter=RateLimiter())
        self.bus = EventBus()
        self.events = []
        service.setdefault("listener", self._listener)
        self.svc = TrackerService(self.bus, lambda: self.config, lambda: self.state,
                                  token_store=self.store, transports=transports,
                                  signin_transport=signin, **service)

    def _listener(self, sign_in):
        listener = auth.LoopbackListener(sign_in)
        self.listeners.append(listener)
        return listener

    def pump(self):
        while not self.bus._queue.empty():
            self.events.append(self.bus._queue.get_nowait())
        return self.events

    def until(self, rid, *steps, timeout=10):
        """The results of ``rid`` up to one of ``steps`` (or a failure)."""
        found = []
        deadline = time.monotonic() + timeout
        while True:
            self.pump()
            found += self.svc.take(rid)
            if any(r.step in steps or r.step == ts.STEP_FAILED for r in found):
                return found
            assert time.monotonic() < deadline, f"no {steps} for request {rid}"
            time.sleep(0.02)

    def idle(self, timeout=10):
        wait_for(lambda: not self.svc.busy, timeout)
        signin = self.svc._signin_thread
        if signin is not None:
            signin.join(timeout)
        self.pump()

    def folder(self):
        files = {p.name: p.read_bytes() for p in sorted(self.root.iterdir()) if p.is_file()}
        return files, dict(self.vault.values)

    def linked(self, *titles, provider="anilist", due=True):
        manga = [series(t, {provider: 30001 + n}) for n, t in enumerate(titles)]
        self.config.set("manga", manga)
        self.config.save()
        for n, title in enumerate(titles):
            media_id = 30001 + n
            entry = RemoteEntry(provider, media_id, CURRENT[provider], 40, None)
            self.state.trackers.set_snapshot(title, provider, snapshot_record(entry, FETCHED))
            self.remote.add(provider, media_id, CURRENT[provider], 40)
            if due:
                self.state.library.raise_read_elsewhere_upto(title, 41)
                self.state.trackers.set_pending(title, provider, media_id, {
                    "since": FETCHED, "state": "pending", "attempts": 0})
        self.state.save()

    def block_drain(self):
        """A drain held on its first request."""
        self.remote.gate.clear()
        self.remote.started.clear()
        assert self.svc.request_drain("timer")
        assert self.remote.started.wait(5)

    def callback(self, url, *, state=None, code=CODE, path="/oauth/callback"):
        query = parse_qs(urlsplit(url).query)
        found = query["state"][0] if state is None else state
        return f"http://localhost:{self.port}{path}?" + urlencode(
            [("code", code), ("state", found)])

    def assert_threads(self):
        assert self.remote.violations == [] and self.vault.violations == []


@pytest.fixture
def home(tmp_path):
    made = []

    def make(*connect, **service):
        root = tmp_path / f"home{len(made)}"
        root.mkdir()
        h = Home(root, connect, **service)
        made.append(h)
        return h
    yield make
    for h in made:
        h.remote.gate.set()
        h.remote.identity_gate.set()
        h.remote.token_gate.set()
        h.vault.set_gate.set()
        h.vault.get_gate.set()
        h.svc.shutdown(2.0)


def steps(results):
    return [r.step for r in results]


def started_url(h, rid):
    [started] = [r for r in h.until(rid, ts.STEP_STARTED) if r.step == ts.STEP_STARTED]
    return started.data["url"]



def test_status_runs_on_the_tracker_thread_and_one_waits_at_most(home):
    h = home("anilist")
    h.linked("Reading")
    h.block_drain()
    first = h.svc.request_status()
    assert h.svc.request_status() == first
    assert sum(1 for job in h.svc._jobs if job[0] == ts.STATUS) == 1
    h.remote.gate.set()
    [result] = h.until(first, ts.STEP_STATUS)
    row = result.data["rows"]["anilist"]
    assert (row["token_store"], row["account"], row["auth_state"]) == (
        "keyring", OLD_NAME, "ok")
    assert result.data["rows"]["mal"]["connected"] is False
    assert result.data["token_file"].endswith("tracker_tokens.json")
    assert NEW_NAME not in repr(result) and OLD_NAME not in repr(result)
    updates = [d for t, d in h.events if t == ts.EVENT_REQUEST]
    assert updates == [{"request": first}]
    h.assert_threads()



def test_a_first_anilist_connect_saves_the_token_before_the_state(home, monkeypatch):
    h = home()
    real = State.save

    def save(self):
        h.log.append(("state", "save"))
        real(self)
    monkeypatch.setattr(State, "save", save)
    rid = h.svc.connect_anilist("  Bearer " + jwt() + "\n")
    results = h.until(rid, ts.STEP_CONNECTED)
    assert steps(results) == [ts.STEP_CHECKING, ts.STEP_SAVING, ts.STEP_CONNECTED]
    data = results[-1].data
    assert (data["plan"], data["name"], data["token_store"]) == ("new", NEW_NAME, "keyring")
    assert data["expires_at"] and data["notice"] is None
    assert h.remote.identity_calls == ["anilist"]
    order = [e for e in h.log if e[0] in ("keyring", "state")]
    assert order.index(("keyring", "set")) < order.index(("state", "save"))
    block = State(config_dir=h.root).trackers.get_account("anilist")
    assert block["account"]["name"] == NEW_NAME and block["auth_state"] == "ok"
    h.idle()
    assert (ts.EVENT_ACCOUNTS_CHANGED, {"provider": "anilist", "change": "connected"}) \
        in h.events
    h.assert_threads()



def test_a_paste_that_is_no_token_or_a_rejected_token_changes_nothing(home):
    h = home("anilist")
    before, calls = h.folder(), h.vault.calls
    rid = h.svc.connect_anilist("this is not a token at all")
    [result] = h.until(rid)
    assert (result.step, result.code) == (ts.STEP_FAILED, ts.REFUSED)
    assert result.data["text"] == "Not a token or a redirect address."
    assert h.remote.calls == [] and h.remote.identity_calls == []
    assert h.vault.calls == calls and h.folder() == before

    h.remote.identity_replies["anilist"].append(
        reply({"errors": [{"message": "Invalid token", "status": 401}], "data": None}, 401))
    rid = h.svc.connect_anilist(jwt())
    result = h.until(rid)[-1]
    assert (result.step, result.code) == (ts.STEP_FAILED, ts.NOT_ACCEPTED)
    assert "rejected" in result.data["text"]
    assert h.state.trackers.get_account("anilist")["auth_state"] == "ok"
    assert h.folder() == before and h.vault.calls == calls
    h.assert_threads()



def test_another_account_is_asked_about_and_only_a_confirm_saves_it(home):
    h = home("anilist")
    h.linked("Reading")  # one snapshot, one queued update
    before = h.folder()
    rid = h.svc.connect_anilist(jwt())
    results = h.until(rid, ts.STEP_CONFIRM)
    assert steps(results) == [ts.STEP_CHECKING, ts.STEP_CONFIRM]
    assert results[-1].data == {"old_name": OLD_NAME, "new_name": NEW_NAME,
                                "snapshots": 1, "pending": 1}
    h.idle()
    assert h.folder() == before
    assert h.svc.cancel(rid) is True
    assert h.svc.confirm(rid) is False
    h.idle()
    assert h.folder() == before and h.svc.take(rid) == []

    rid = h.svc.connect_anilist(jwt())
    h.until(rid, ts.STEP_CONFIRM)
    assert h.svc.confirm(rid) is True
    results = h.until(rid, ts.STEP_CONNECTED)
    assert steps(results) == [ts.STEP_SAVING, ts.STEP_CONNECTED]
    assert results[-1].data["plan"] == "switch"
    block = State(config_dir=h.root).trackers.get_account("anilist")
    assert block["account"]["id"] == NEW_IDS["anilist"]
    assert block["connection_id"] != CIDS["anilist"]
    h.assert_threads()



def test_a_connection_changed_before_the_confirm_is_a_conflict(home):
    h = home("anilist")
    rid = h.svc.connect_anilist(jwt())
    h.until(rid, ts.STEP_CONFIRM)
    h.state.trackers.update_account("anilist", auth_state="reauth_required")
    h.state.save()
    before = h.folder()
    assert h.svc.confirm(rid) is True
    result = h.until(rid)[-1]
    assert (result.step, result.code) == (ts.STEP_FAILED, ts.CONFLICT)
    h.idle()
    assert h.folder() == before
    assert h.state.trackers.get_account("anilist")["account"]["name"] == OLD_NAME
    h.assert_threads()



def test_a_cancel_before_the_save_stores_nothing_and_after_it_lets_it_finish(home):
    h = home("anilist")
    h.linked("Reading")
    # Waiting behind a held drain: no identity request at all.
    h.block_drain()
    rid = h.svc.connect_anilist(jwt())
    assert h.svc.cancel(rid) is True
    h.remote.gate.set()
    h.idle()
    assert h.remote.identity_calls == [] and h.svc.take(rid) == []

    # During a held identity request.
    before = h.folder()
    h.remote.identity_gate.clear()
    rid = h.svc.connect_anilist(jwt())
    assert h.remote.identity_started.wait(5)
    assert h.svc.cancel(rid) is True
    h.remote.identity_gate.set()
    h.idle()
    assert h.svc.take(rid) == [] and h.folder() == before
    assert ("keyring", "set") not in h.log

    # After the save started: it runs to its end.
    h2 = home()
    h2.vault.set_gate.clear()
    rid = h2.svc.connect_anilist(jwt())
    assert h2.vault.set_started.wait(5)
    assert h2.svc.cancel(rid) is False
    h2.vault.set_gate.set()
    h2.idle()
    assert h2.svc.take(rid) == []
    assert (ts.EVENT_ACCOUNTS_CHANGED, {"provider": "anilist", "change": "connected"}) \
        in h2.events
    assert State(config_dir=h2.root).trackers.get_account("anilist") is not None
    h.assert_threads()
    h2.assert_threads()



def test_an_account_job_stops_a_drain_between_series_without_counting_tries(home):
    h = home("anilist")
    h.linked("First", "Second", "Third")
    h.block_drain()
    rid = h.svc.connect_anilist(jwt())
    h.remote.gate.set()
    h.until(rid, ts.STEP_CONFIRM)
    [stopped] = [d for t, d in h.pump() if t == ts.EVENT_FINISHED]
    outcomes = {p["title"]: p["outcome"] for p in stopped["pairs"]}
    assert outcomes["First"] == "sent"
    assert [outcomes[t] for t in ("Second", "Third")] == ["waiting", "waiting"]
    for title, media_id in (("Second", 30002), ("Third", 30003)):
        mark = State(config_dir=h.root).trackers.get_pending(title, "anilist", media_id)
        assert (mark["state"], mark["attempts"]) == ("pending", 0)
    assert h.remote.max_active == 1
    assert h.svc.cancel(rid) is True
    assert h.svc.request_drain("timer")
    h.idle()
    [_, after] = [d for t, d in h.events if t == ts.EVENT_FINISHED]
    assert {p["outcome"] for p in after["pairs"]} == {"sent"}
    assert after["skipped"] is None
    h.assert_threads()



def test_a_myanimelist_sign_in_on_a_real_loopback_listener(home):
    h = home()
    rid = h.svc.begin_mal()
    url = started_url(h, rid)
    query = parse_qs(urlsplit(url).query)
    assert sorted(query) == ["client_id", "code_challenge", "code_challenge_method",
                             "redirect_uri", "response_type", "state"]
    [listener] = h.listeners
    assert {host for host, _port in listener.addresses} <= {"127.0.0.1", "::1"}
    assert ask(h.port, "GET /elsewhere?state=x HTTP/1.1") == b"400"
    assert ask(h.port, f"POST {urlsplit(h.callback(url)).path}?"
                       f"{urlsplit(h.callback(url)).query} HTTP/1.1") == b"405"
    wrong = urlsplit(h.callback(url, state="not-the-state"))
    assert ask(h.port, f"GET {wrong.path}?{wrong.query} HTTP/1.1") == b"400"
    time.sleep(0.3)
    assert h.svc.take(rid) == [] and h.remote.token_calls == []
    right = urlsplit(h.callback(url))
    assert ask(h.port, f"GET {right.path}?{right.query} HTTP/1.1") == b"200"
    results = h.until(rid, ts.STEP_CONNECTED)
    assert steps(results)[-3:] == [ts.STEP_CHECKING, ts.STEP_SAVING, ts.STEP_CONNECTED]
    [form] = h.remote.token_calls
    assert sorted(form) == ["client_id", "code", "code_verifier", "grant_type",
                            "redirect_uri"]
    assert h.remote.token_threads == [ts.SIGNIN_THREAD_NAME]
    assert h.remote.identity_calls == ["mal"]
    assert results[-1].data["name"] == NEW_NAME
    assert port_free(h.port)
    h.assert_threads()



def test_every_end_of_a_myanimelist_sign_in_frees_the_port(home):
    h = home()
    # Cancel while listening.
    rid = h.svc.begin_mal()
    started_url(h, rid)
    assert h.svc.cancel(rid) is True
    assert port_free(h.port, within=1.0)

    # Cancel during a held exchange: nothing stored.
    before = h.folder()
    h.idle()
    h.remote.token_gate.clear()
    rid = h.svc.begin_mal()
    right = urlsplit(h.callback(started_url(h, rid)))
    assert ask(h.port, f"GET {right.path}?{right.query} HTTP/1.1") == b"200"
    assert h.remote.token_started.wait(5)
    assert h.svc.cancel(rid) is True
    h.remote.token_gate.set()
    h.idle()
    assert h.folder() == before and h.remote.identity_calls == []

    # The time limit.
    h2 = home(signin_timeout=0.3)
    rid = h2.svc.begin_mal()
    result = h2.until(rid)[-1]
    assert (result.step, result.code) == (ts.STEP_FAILED, ts.TIMED_OUT)
    assert port_free(h2.port)

    # A port another program holds.
    h3 = home()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", h3.port))
        held.listen(1)
        rid = h3.svc.begin_mal()
        [result] = h3.until(rid)
        assert (result.code, result.data["port"]) == (ts.PORT_IN_USE, h3.port)
        assert all(listener.addresses == () for listener in h3.listeners)
    assert port_free(h3.port)
    for one in (h, h2, h3):
        one.assert_threads()



def test_the_paste_form_closes_the_port_and_checks_the_state_first(home):
    h = home()
    rid = h.svc.begin_mal()
    url = started_url(h, rid)
    assert h.svc.stop_listening(rid) is True
    assert port_free(h.port, within=1.0)
    assert h.svc.paste_mal(rid, h.callback(url, state="not-the-state")) is True
    result = h.until(rid)[-1]
    assert (result.step, result.code) == (ts.STEP_FAILED, ts.REFUSED)
    assert h.remote.token_calls == [] and h.remote.identity_calls == []

    # The paste path with no listener at all.
    h.idle()
    listeners = len(h.listeners)
    rid = h.svc.begin_mal(listen=False)
    [started] = h.until(rid, ts.STEP_STARTED)
    assert started.data["listening"] is False and len(h.listeners) == listeners
    assert port_free(h.port, within=0)
    assert h.svc.paste_mal(rid, h.callback(started.data["url"])) is True
    assert h.until(rid, ts.STEP_CONNECTED)[-1].step == ts.STEP_CONNECTED
    assert len(h.remote.token_calls) == 1
    h.assert_threads()



def test_one_sign_in_at_a_time(home):
    h = home()
    rid = h.svc.begin_mal()
    url = started_url(h, rid)
    for second in (h.svc.begin_mal(), h.svc.connect_anilist(jwt())):
        [result] = h.until(second)
        assert result.code == ts.BUSY
    right = urlsplit(h.callback(url))
    assert ask(h.port, f"GET {right.path}?{right.query} HTTP/1.1") == b"200"
    assert h.until(rid, ts.STEP_CONNECTED)[-1].step == ts.STEP_CONNECTED
    h.assert_threads()



def test_disconnect_removes_tokens_then_state_and_keeps_links(home, monkeypatch):
    h = home("anilist")
    h.linked("Reading")
    real = State.save

    def save(self):
        h.log.append(("state", "save"))
        real(self)
    monkeypatch.setattr(State, "save", save)

    # A token store that cannot remove the sign-in changes nothing else.
    h.vault.keep_on_delete = True
    before = h.folder()
    rid = h.svc.disconnect("anilist")
    result = h.until(rid)[-1]
    assert (result.step, result.code) == (ts.STEP_FAILED, ts.STORE_FAILED)
    assert result.data["text"].startswith("Could not remove the saved AniList sign-in")
    files, _values = h.folder()
    assert files["state.json"] == before[0]["state.json"]
    assert files["config.yaml"] == before[0]["config.yaml"]

    h.vault.keep_on_delete = False
    h.log.clear()
    rid = h.svc.disconnect("anilist")
    results = h.until(rid, ts.STEP_DISCONNECTED)
    assert steps(results) == [ts.STEP_SAVING, ts.STEP_DISCONNECTED]
    assert results[-1].data == {"connected": True, "snapshots": 1, "links": 1,
                                "links_removed": False, "pending": 1}
    order = [e for e in h.log if e[0] in ("keyring", "state")]
    assert order.index(("keyring", "delete")) < order.index(("state", "save"))
    assert State(config_dir=h.root).trackers.get_account("anilist") is None
    assert Config(config_dir=h.root).get("manga")[0]["trackers"] == {"anilist": {"id": 30001}}
    h.idle()
    assert (ts.EVENT_ACCOUNTS_CHANGED, {"provider": "anilist", "change": "disconnected"}) \
        in h.events
    h.assert_threads()



def test_a_pause_holds_new_jobs_and_ends_the_running_drain_between_series(home):
    h = home("anilist")
    h.linked("First", "Second", due=False)
    assert h.svc.pause() is True
    h.state.mark_chapter_read("First", "41")
    assert h.svc.chapter_finished("First", ["41"]) is True
    time.sleep(0.3)
    assert h.remote.calls == [] and h.svc._running is None
    assert h.state.trackers.get_pending("First", "anilist", 30001) is not None
    h.svc.resume()
    h.idle()
    assert [p for p, _sent in h.remote.writes()] == ["anilist"]

    for title, media_id in (("First", 30001), ("Second", 30002)):
        h.state.library.raise_read_elsewhere_upto(title, 50)
        h.state.trackers.set_pending(title, "anilist", media_id, {
            "since": FETCHED, "state": "pending", "attempts": 0})
    h.state.save()
    h.block_drain()
    assert h.svc.pause() is False
    h.remote.gate.set()
    wait_for(lambda: any(t == ts.EVENT_IDLE for t, _d in h.pump()))
    [_, stopped] = [d for t, d in h.events if t == ts.EVENT_FINISHED]
    assert [p["outcome"] for p in stopped["pairs"]] == ["sent", "waiting"]
    assert h.svc.request_drain("timer") is True
    time.sleep(0.3)
    assert h.svc._running is None and len(h.svc._jobs) == 1
    start = time.monotonic()
    assert h.svc.shutdown(3.0) is True
    assert time.monotonic() - start < 3.0
    h.assert_threads()



def test_shutdown_during_a_sign_in_returns_within_the_grace(home, caplog):
    h = home()
    rid = h.svc.begin_mal()
    started_url(h, rid)
    start = time.monotonic()
    assert h.svc.shutdown(3.0) is True
    assert time.monotonic() - start < ts.SHUTDOWN_GRACE
    assert port_free(h.port) and h.svc.take(rid) == []

    h2 = home()
    before = h2.folder()
    h2.remote.token_gate.clear()
    rid = h2.svc.begin_mal()
    right = urlsplit(h2.callback(started_url(h2, rid)))
    assert ask(h2.port, f"GET {right.path}?{right.query} HTTP/1.1") == b"200"
    assert h2.remote.token_started.wait(5)
    start = time.monotonic()
    with caplog.at_level(logging.WARNING):
        assert h2.svc.shutdown(0.5) is False  # the exchange is still out
        assert time.monotonic() - start < 1.5
        assert port_free(h2.port)
        h2.remote.token_gate.set()
        h2.svc._signin_thread.join(5)
    assert not h2.svc._signin_thread.is_alive()
    assert h2.folder() == before and h2.remote.identity_calls == []
    assert h2.svc.take(rid) == []
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []



def test_a_new_connection_gets_its_own_sign_in_notice_naming_settings():
    from memanga.gui.app import MeMangaApp

    asked = []
    app = SimpleNamespace(_tracker_seen=set(),
                          trackers=SimpleNamespace(request_drain=asked.append))
    waiting = {"anilist": {"connected": True, "auth_state": "reauth_required",
                           "pending": 1, "needs_attention": 0}}
    job = {"reason": "timer", "title": None, "skipped": None, "error": None,
           "pairs": [], "summary": waiting, "next_due": None}
    [(_kind, text)] = ts.notices(job, app._tracker_seen)[0]
    assert ts.notices(job, app._tracker_seen)[0] == []
    assert "Settings → Trackers" in text and "reconnect AniList" in text
    assert "memanga tracker connect" not in text
    MeMangaApp._on_tracker_accounts_changed(
        app, {"provider": "anilist", "change": "connected"})
    assert asked == ["connect"]
    assert len(ts.notices(job, app._tracker_seen)[0]) == 1
    MeMangaApp._on_tracker_accounts_changed(
        app, {"provider": "anilist", "change": "disconnected"})
    assert asked == ["connect"]



def test_every_sentence_of_the_tab_and_the_dialogs(monkeypatch):
    now = 1_800_000_000.0
    monkeypatch.setattr(tt, "local_date", lambda value: "DATE")
    monkeypatch.setattr(tt, "local_time", lambda value: "HH:MM")
    block = {"account": {"id": 717171, "name": "Someone"}, "auth_state": "ok"}

    def expiry(days):
        return tt.expiry_line("anilist", {**block, "expires_at": now + days * 86400 + 60},
                              now)
    assert expiry(200) == "Sign-in expires on DATE (200 days)."
    assert expiry(13) == "Expires in 13 days. Reconnect before then."
    assert expiry(0) == "Expires in 0 days. Reconnect before then."
    assert tt.expiry_line("anilist", {**block, "expires_at": now - 86400}, now) == \
        "Expired on DATE. Reconnect."
    assert tt.expiry_line("mal", block, now) == "Renews automatically."
    assert tt.connection_line(None, None) == "Not connected"
    assert tt.connection_line(block, None) == "Connected as Someone"
    assert tt.connection_line({**block, "auth_state": "reauth_required"}, None) == \
        "Needs a new sign-in. Reconnect."
    assert tt.connection_line(block, {"auth_state": "reauth_required",
                                      "reason": "sign-in not found"}) == \
        "Sign-in not found. Reconnect."
    assert tt.connection_line(block, {"auth_state": "unknown"}) == \
        "The keyring cannot be read right now."
    assert tt.store_line({"token_store": "keyring"}, "F") == \
        "Sign-in kept in the system keyring."
    assert tt.store_line({"token_store": "file"}, "F") == \
        "Sign-in kept in a private file (F), not in a keyring."
    assert tt.counts_line({"pending": 2, "needs_attention": 1, "failed": 1, "ahead": 3}) \
        == "2 queued · 2 need attention · 3 ahead here"
    assert tt.counts_line({"pending": 0, "ahead": 1}) == "1 ahead here"
    assert tt.counts_line({}) is None
    assert tt.backoff_line("mal", {"backoff_until": now + 60}, now) == \
        "MyAnimeList asked MeManga to wait until HH:MM."
    assert tt.backoff_line("mal", {"backoff_until": now - 1}, now) is None
    assert tt.sending_line(now) == "Sending… (since HH:MM)"
    assert tt.waiting_text(5) == "Waiting for the browser (up to 5 minutes)…"
    assert tt.checking_text("anilist") == "Checking with AniList…"
    assert tt.switch_question("anilist", {"old_name": "Old", "new_name": "New",
                                          "snapshots": 3, "pending": 2}) == (
        "AniList is connected as Old. Switch to New? Saved sync details for 3 "
        "series will be rebuilt. 2 queued updates will be dropped.")
    assert tt.connected_lines("anilist", {"plan": "same", "name": "Someone",
                                          "expires_at": now, "notice": "N",
                                          "warnings": ["W"]}) == [
        "Reconnected to AniList as Someone.",
        "Finished chapters will be sent to AniList and may appear in your public "
        "activity there.",
        "This sign-in expires on DATE; connect again before then.", "N", "W"]
    assert tt.connected_lines("mal", {"plan": "new", "name": "Someone"})[0] == \
        "Connected to MyAnimeList as Someone."
    assert tt.disconnect_question("mal", "Someone") == (
        "Disconnect MyAnimeList (Someone)? The sign-in is removed from this "
        "computer. The saved sync details are removed from MeManga's state file; "
        "its backup copy (state.json.bak) keeps them and the account name until "
        "the next save.")
    assert tt.forget_links_label(4) == "Also remove the links of 4 series"
    assert tt.disconnected_lines("mal", {"snapshots": 2, "links": 1,
                                         "links_removed": False, "pending": 3}) == [
        "Disconnected from MyAnimeList. Removed sync details for 2 series. 1 link kept.",
        "Dropped 3 queued updates.",
        "To revoke access, remove MeManga in your MyAnimeList account settings."]
    failures = [
        ((ts.TIMED_OUT, "anilist", {"text": "T"}), "T"),
        ((ts.PORT_IN_USE, "mal", {"port": 38917}),
            "Port 38917 is in use by another program. Paste the address instead."),
        ((ts.NO_LISTENER, "mal", {"port": 38917}),
            "MeManga could not listen on port 38917. Paste the address instead."),
        ((ts.UNREACHABLE, "mal", {"error": "Transient"}),
            "Could not reach MyAnimeList, or it had a problem (Transient). Nothing "
            "was changed. Try again later."),
        ((ts.TRY_LATER, "anilist", {"error": "RateLimited"}),
            "AniList is not accepting requests from MeManga right now (RateLimited). "
            "Nothing was changed. Try again later."),
        ((ts.SIGN_IN_REFUSED, "mal", {"error": "SignInProblem"}),
            "The MyAnimeList sign-in could not be completed (SignInProblem). Nothing "
            "was changed. Start again. If it happens again, check the client ID in "
            "Settings."),
        ((ts.REQUEST_FAILED, "mal", {"error": "Permanent"}),
            "The request to MyAnimeList did not succeed (Permanent). Nothing was "
            "changed."),
        ((ts.CONFLICT, "anilist", {}),
            "The connection changed meanwhile. Nothing was changed. Start again."),
        ((ts.STORE_FAILED, "anilist", {"error": "TokenStoreError"}),
            "The sign-in could not be saved (TokenStoreError). The previous sign-in "
            "is unchanged."),
        ((ts.BUSY, "anilist", {}), "Another sign-in is in progress."),
        ((ts.INTERNAL, "anilist", {"error": "KeyError"}),
            "Something went wrong (KeyError). Nothing was changed."),
    ]
    for (code, provider, data), text in failures:
        assert tt.failure_text(code, provider, data) == text
    assert tt.failure_text(ts.CANCELLED, "anilist", {}) is None
    assert tt.changed_toast("anilist", "connected") == "AniList connected."
    texts = json.dumps([tt.status_lines("anilist", {**block, "expires_at": now},
                                        {"token_store": "file"}, {"pending": 1},
                                        "F", now, now)])
    assert "717171" not in texts



def test_no_secret_or_account_detail_reaches_events_logs_or_reprs(home, caplog):
    h = home("mal")
    token, pasted = jwt(), "sentinel pasted text that is not a token"
    with caplog.at_level(logging.DEBUG):
        results = []
        rid = h.svc.connect_anilist(pasted)
        results += h.until(rid)
        rid = h.svc.connect_anilist(token)
        results += h.until(rid, ts.STEP_CONNECTED)
        rid = h.svc.begin_mal()
        url = started_url(h, rid)
        query = parse_qs(urlsplit(url).query)
        right = urlsplit(h.callback(url))
        assert ask(h.port, f"GET {right.path}?{right.query} HTTP/1.1") == b"200"
        results += h.until(rid, ts.STEP_CONFIRM)
        h.svc.cancel(rid)
        rid = h.svc.request_status()
        results += h.until(rid, ts.STEP_STATUS)
        h.idle()
    sentinels = [token, pasted, url, CODE, query["state"][0], query["code_challenge"][0],
                 NEW_NAME, OLD_NAME, ANILIST_CLIENT, MAL_CLIENT,
                 MAL_GRANT["access_token"], MAL_GRANT["refresh_token"],
                 *map(str, NEW_IDS.values()), *map(str, ACCOUNT_IDS.values())]
    events = json.dumps(h.events, default=str)
    notes = json.dumps([ts.notices(d, set()) for t, d in h.events
                        if t == ts.EVENT_FINISHED])
    reprs = " ".join(repr(x) for x in [*results, h.svc, *h.svc._requests.values()])
    for sentinel in sentinels:
        assert sentinel not in events, sentinel
        assert sentinel not in caplog.text, sentinel
        assert sentinel not in notes and sentinel not in reprs, sentinel
    h.assert_threads()


def test_a_cancel_between_taking_and_starting_a_disconnect_removes_nothing(home):
    """The cancel lands after the queue handed the job over and before the
    job marks its save started: it returned True, so nothing may go."""
    h = home("anilist")
    before = h.folder()
    assert h.svc.pause() is True  # the job stays queued
    rid = h.svc.disconnect("anilist")
    req = h.svc._requests[rid]
    assert h.svc.cancel(rid) is True
    # Run the job body as the tracker thread would have just taken it.
    runner = threading.Thread(target=h.svc._disconnect_job, args=(req,),
                              name=ts.THREAD_NAME)
    runner.start()
    runner.join(5)
    h.svc.resume()
    h.idle()
    assert h.folder() == before
    assert ("keyring", "delete") not in h.log
    assert State(config_dir=h.root).trackers.get_account("anilist") is not None
    assert h.svc.take(rid) == []
    assert all(t != ts.EVENT_ACCOUNTS_CHANGED for t, _d in h.events)
    h.assert_threads()


def test_a_save_that_fails_after_its_cancel_is_told_without_details(home, monkeypatch):
    # Connect: the save starts, the dialog goes, then the state save fails.
    h = home()
    h.vault.set_gate.clear()
    rid = h.svc.connect_anilist(jwt())
    assert h.vault.set_started.wait(5)
    assert h.svc.cancel(rid) is False
    real = State.save

    def fail(self):
        raise SaveError(h.root / "state.json", OSError(28, "No space left"))
    monkeypatch.setattr(State, "save", fail)
    h.vault.set_gate.set()
    h.idle()
    monkeypatch.setattr(State, "save", real)
    told = [d for t, d in h.events if t == ts.EVENT_ACCOUNTS_CHANGED]
    assert told == [{"provider": "anilist", "change": "failed", "kind": "connect",
                     "code": ts.STORE_FAILED, "error": "SaveError"}]
    assert h.svc.take(rid) == []
    assert h.state.trackers.get_account("anilist") is None
    assert h.vault.values == {}  # the new sign-in was removed again

    # Disconnect: the save starts, the dialog goes, the keyring keeps it.
    h2 = home("anilist")
    h2.vault.keep_on_delete = True
    h2.vault.get_started.clear()
    h2.vault.get_gate.clear()
    rid = h2.svc.disconnect("anilist")
    assert h2.vault.get_started.wait(5)  # removing the tokens
    assert h2.svc.cancel(rid) is False
    h2.vault.get_gate.set()
    h2.idle()
    told = [d for t, d in h2.events if t == ts.EVENT_ACCOUNTS_CHANGED]
    assert told == [{"provider": "anilist", "change": "failed", "kind": "disconnect",
                     "code": ts.STORE_FAILED, "error": None}]
    assert h2.svc.take(rid) == []
    assert h2.state.trackers.get_account("anilist") is not None
    events = json.dumps(h.events + h2.events, default=str)
    for sentinel in (NEW_NAME, OLD_NAME, "No space left", "Could not remove"):
        assert sentinel not in events
    h.assert_threads()
    h2.assert_threads()


def test_the_page_and_the_app_tell_a_save_outcome_after_the_dialog_closed(monkeypatch):
    from memanga.gui.app import MeMangaApp
    from memanga.gui.pages import settings as settings_mod

    shown, asked = [], []
    monkeypatch.setattr(settings_mod, "Toast",
                        lambda parent, message, **kw: shown.append((message, kw)))
    page = SimpleNamespace(_tracker_toast_on_change={"anilist", "mal"},
                           _tracker_facts={"rows": {}}, _current_tab="general",
                           _refresh_trackers=lambda: None,
                           _request_tracker_status=lambda: asked.append("status"))
    handle = settings_mod.SettingsPage._on_tracker_accounts_changed
    failed = {"provider": "anilist", "change": "failed", "kind": "connect",
              "code": ts.STORE_FAILED, "error": "SaveError"}
    handle(page, failed)
    assert shown == [("AniList was not connected: the sign-in could not be saved "
                      "(SaveError). The previous sign-in is unchanged.", {"kind": "error"})]
    assert page._tracker_toast_on_change == {"mal"} and page._tracker_facts is None
    handle(page, {"provider": "mal", "change": "failed", "kind": "disconnect",
                  "code": ts.STORE_FAILED, "error": None})
    assert shown[-1] == ("MyAnimeList was not disconnected: the saved sign-in could not "
                         "be removed. Disconnect again to finish.", {"kind": "error"})
    handle(page, {**failed, "code": ts.CONFLICT, "error": None})  # nobody waits
    assert len(shown) == 2 and page._tracker_toast_on_change == set()
    page._tracker_toast_on_change.add("anilist")
    handle(page, {"provider": "anilist", "change": "connected"})
    assert shown[-1] == ("AniList connected.", {"kind": "success"})
    assert tt.failed_save_toast({**failed, "code": ts.CONFLICT}) == (
        "AniList was not connected: the connection changed meanwhile. Nothing was "
        "changed.")

    # A failed save changed no connection: the app keeps its notice state
    # and asks for no drain.
    app = SimpleNamespace(_tracker_seen={"signin:anilist"},
                          trackers=SimpleNamespace(request_drain=asked.append))
    MeMangaApp._on_tracker_accounts_changed(app, failed)
    assert app._tracker_seen == {"signin:anilist"} and asked == []


def test_a_disconnect_whose_state_save_fails_after_the_tokens_went_claims_nothing(
        home, monkeypatch):
    from memanga.gui.pages import settings as settings_mod

    h = home("anilist")

    def fail(self):
        raise SaveError(h.root / "state.json", OSError(28, "No space left"))
    monkeypatch.setattr(State, "save", fail)
    rid = h.svc.disconnect("anilist")
    result = h.until(rid)[-1]
    h.idle()
    # The tokens were removed before the state save failed: a partial end.
    assert h.vault.values == {}
    assert (result.step, result.code) == (ts.STEP_FAILED, ts.UNFINISHED)
    neutral = ("The disconnect could not be finished (SaveError). Check the "
               "sign-in status before trying again.")
    assert tt.failure_text(result.code, "anilist", result.data) == neutral
    told = [d for t, d in h.events if t == ts.EVENT_ACCOUNTS_CHANGED]
    assert told == [{"provider": "anilist", "change": "failed", "kind": "disconnect",
                     "code": ts.UNFINISHED, "error": "SaveError"}]
    shown = []
    monkeypatch.setattr(settings_mod, "Toast",
                        lambda parent, message, **kw: shown.append((message, kw)))
    page = SimpleNamespace(_tracker_toast_on_change={"anilist"}, _tracker_facts=None,
                           _current_tab="general", _refresh_trackers=lambda: None,
                           _request_tracker_status=lambda: None)
    settings_mod.SettingsPage._on_tracker_accounts_changed(page, told[0])
    assert shown == [(f"AniList: {neutral}", {"kind": "error"})]
    for text in (neutral, shown[0][0]):
        for claim in ("Nothing was changed", "unchanged", "could not be removed",
                      "was not disconnected", "No space left"):
            assert claim not in text
    h.assert_threads()


SIGN_IN_REFUSED_TEXT = (
    "The MyAnimeList sign-in could not be completed (SignInProblem). Nothing was "
    "changed. Start again. If it happens again, check the client ID in Settings.")
NOT_ACCEPTED_TEXT = "MyAnimeList did not accept the sign-in. Start again."


def unreachable_text(cls):
    return (f"Could not reach MyAnimeList, or it had a problem ({cls}). Nothing was "
            "changed. Try again later.")


def try_later_text(cls):
    return (f"MyAnimeList is not accepting requests from MeManga right now ({cls}). "
            "Nothing was changed. Try again later.")


def mal_failure(h, rid):
    """Paste the right address into a sign-in without a listener and
    return its failure result."""
    [started] = h.until(rid, ts.STEP_STARTED)
    assert h.svc.paste_mal(rid, h.callback(started.data["url"])) is True
    result = h.until(rid)[-1]
    assert result.step == ts.STEP_FAILED
    h.idle()
    return result


@pytest.mark.parametrize("answer, code, text, below_500", [
    (lambda: reply({"error": "invalid_request", "message": "sentinel-provider-words"},
                   400), ts.SIGN_IN_REFUSED, SIGN_IN_REFUSED_TEXT, True),
    (lambda: reply({"error": "invalid_client"}, 400), ts.SIGN_IN_REFUSED,
     SIGN_IN_REFUSED_TEXT, True),
    (lambda: reply({"token_type": "Bearer"}), ts.SIGN_IN_REFUSED,
     SIGN_IN_REFUSED_TEXT, True),  # 200 without usable tokens
    (lambda: reply({"error": "invalid_grant"}, 400), ts.NOT_ACCEPTED,
     NOT_ACCEPTED_TEXT, True),
    (lambda: reply({"error": "invalid_client"}, 401), ts.NOT_ACCEPTED,
     NOT_ACCEPTED_TEXT, True),
    (lambda: reply({}, 429), ts.TRY_LATER, try_later_text("RateLimited"), True),
    (lambda: reply({"error": "forbidden"}, 403), ts.TRY_LATER,
     try_later_text("ProviderBlocked"), True),
    (lambda: reply({}, 500), ts.UNREACHABLE, unreachable_text("Transient"), False),
    (lambda: requests.ConnectionError("sentinel-socket-words"), ts.UNREACHABLE,
     unreachable_text("Transient"), False),
], ids=["400-invalid_request", "400-invalid_client", "200-no-tokens",
        "400-invalid_grant", "401", "429", "403", "500", "no-connection"])
def test_each_token_endpoint_answer_gets_its_own_true_sentence(home, answer, code, text,
                                                              below_500):
    h = home("mal")  # an existing connection, which must stay as it is
    before, calls = h.folder(), h.vault.calls
    block = h.state.trackers.get_account("mal")
    h.remote.token_replies.append(answer())
    result = mal_failure(h, h.svc.begin_mal(listen=False))
    assert result.code == code
    sentence = tt.failure_text(result.code, "mal", result.data)
    assert sentence == text
    for word in ("invalid_", "HTTP", "sentinel-provider-words", "sentinel-socket-words",
                 "could not complete"):
        assert word not in sentence
    if below_500:
        assert "Could not reach" not in sentence
    assert len(h.remote.token_calls) == 1 and h.remote.identity_calls == []
    assert h.vault.calls == calls and h.folder() == before
    assert h.state.trackers.get_account("mal") == block
    assert block["auth_state"] == "ok"
    h.assert_threads()


@pytest.mark.parametrize("answer, code, text", [
    (lambda: reply({"error": "not_found"}, 404), ts.REQUEST_FAILED,
     "The request to MyAnimeList did not succeed (Permanent). Nothing was changed."),
    (lambda: reply({}, 429), ts.TRY_LATER, try_later_text("RateLimited")),
], ids=["404", "429"])
def test_an_identity_answer_that_is_not_a_rejection_is_named_for_what_it_is(
        home, answer, code, text):
    h = home()
    before = h.folder()
    h.remote.identity_replies["mal"].append(answer())
    result = mal_failure(h, h.svc.begin_mal(listen=False))
    assert (result.code, tt.failure_text(result.code, "mal", result.data)) == (code, text)
    assert "Could not reach" not in text
    assert h.remote.identity_calls == ["mal"] and len(h.remote.token_calls) == 1
    assert h.folder() == before and h.vault.values == {}
    h.assert_threads()
