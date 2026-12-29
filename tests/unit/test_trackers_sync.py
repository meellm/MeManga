"""Tracker sync engine: marks, drains, retries and back-off, and the
`tracker sync` preview and apply.

Requests are faked at the requests boundary by a small stand-in for the
two providers' list endpoints (any other request fails the test), tokens
live in an in-memory keyring, clocks and sleeps are fakes, and every
account value is a sentinel.
"""

from __future__ import annotations

import io
import json
import threading
from collections import namedtuple
from datetime import datetime, timezone
from urllib.parse import urlsplit

import keyring
import pytest
import requests
from keyring.errors import KeyringLocked
from requests.structures import CaseInsensitiveDict

from memanga.config import Config
from memanga.state import State
from memanga.trackers import sync, tokens
from memanga.trackers.http import RateLimiter, Transport
from memanga.trackers.importer import Fetched
from memanga.trackers.model import (ANILIST, MAL, PROVIDERS, MangaList,
                                    RemoteEntry, snapshot_record)
from memanga.trackers.tokens import KeyringUnread, Tokens, TokenStore, TokenStoreError

ACCOUNT_IDS = {ANILIST: 424242, MAL: 434343}
ACCOUNT_NAME = "sentinel-reader-name"
CIDS = {ANILIST: "a" * 32, MAL: "b" * 32}
ANILIST_TOKEN = "sentinel.anilist.token"
MAL_TOKENS = Tokens("sentinel-mal-access", "sentinel-mal-refresh")
MAL_CLIENT = "0123456789abcdef0123456789abcdef"
SENTINELS = (ACCOUNT_NAME, ANILIST_TOKEN, MAL_TOKENS.access, MAL_TOKENS.refresh,
             str(ACCOUNT_IDS[ANILIST]), str(ACCOUNT_IDS[MAL]))
NOW = datetime(2026, 11, 29, 3, 10, tzinfo=timezone.utc).timestamp()
FETCHED = "2026-11-28T10:00:00+00:00"
UPDATED = "2026-11-01T10:00:00+00:00"
CURRENT = {ANILIST: "CURRENT", MAL: "reading"}
COMPLETED = {ANILIST: "COMPLETED", MAL: "completed"}
MID = {ANILIST: 30001, MAL: 40001}


class _SystemKeyringUsed(BaseException):
    pass


_real_system_keyring = tokens._system_keyring


@pytest.fixture(autouse=True)
def _guards(monkeypatch):
    def refuse_keyring():
        raise _SystemKeyringUsed("the system keyring was used")

    def refuse_request(self, *args, **kwargs):
        raise AssertionError("a request was sent")
    monkeypatch.setattr(tokens, "_system_keyring", refuse_keyring)
    monkeypatch.setattr(requests.Session, "request", refuse_request)


def reply(payload, status=200, headers=None):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict(headers or {"Content-Type": "application/json"})
    resp.raw = io.BytesIO(json.dumps(payload).encode())
    return resp


Call = namedtuple("Call", "provider kind method url kwargs")


class FakeTrackers:
    """The list entries of both providers, answering the requests MeManga
    makes the way the providers document them. ``script`` puts answers
    (a response, or an exception to raise) ahead of the normal one.

    ``series`` holds AniList chapter counts for series not on the list
    (the totals read); ids in ``unknown`` are not returned by it. A save to
    an entry in ``completes`` comes back completed, as a provider that
    completes a series by itself would answer. No save may carry a
    completed status: MeManga never sends one."""

    def __init__(self):
        self.entries = {}
        self.calls = []
        self.scripted = {}
        self.users = dict(ACCOUNT_IDS)
        self.hook = None
        self.series = {}
        self.unknown = set()
        self.completes = set()
        # Raw provider rows a title search answers with.
        self.found = {ANILIST: [], MAL: []}

    def add(self, provider, media_id, status, progress=0, total=None, rereading=False):
        self.entries[(provider, media_id)] = {"status": status, "progress": progress,
                                              "total": total, "rereading": rereading}

    def script(self, provider, kind, *answers):
        self.scripted.setdefault((provider, kind), []).extend(answers)

    def request(self, method, url, **kwargs):
        parts = urlsplit(url)
        if parts.hostname == "graphql.anilist.co":
            provider = ANILIST
            query = kwargs["json"]["query"]
            kind = ("save" if "SaveMediaListEntry" in query else
                    "viewer" if "Viewer" in query else
                    "search" if "search:" in query else
                    "totals" if "Page(" in query else
                    "list" if "MediaListCollection" in query else "entry")
        else:
            provider = MAL
            if parts.hostname == "myanimelist.net":
                kind = "token"
            elif parts.path == "/v2/users/@me":
                kind = "user"
            elif parts.path.endswith("/mangalist"):
                kind = "list"
            elif parts.path == "/v2/manga":
                kind = "search"
            else:
                kind = "save" if method == "PATCH" else "entry"
        self.calls.append(Call(provider, kind, method, url, kwargs))
        if kind == "save":
            sent = (kwargs["json"]["variables"] if provider == ANILIST
                    else kwargs["data"]).get("status")
            assert sent not in ("COMPLETED", "completed"), "a completed status was sent"
        if self.hook is not None:
            self.hook(provider, kind)
        queue = self.scripted.get((provider, kind))
        if queue:
            answer = queue.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer
        return getattr(self, f"_{provider}_{kind}")(parts, kwargs)

    # AniList
    def _al(self, media_id):
        e = self.entries[(ANILIST, media_id)]
        return {"id": media_id + 9000, "userId": self.users[ANILIST], "mediaId": media_id,
                "status": e["status"], "progress": e["progress"], "updatedAt": 1_700_000_100,
                "media": {"id": media_id, "type": "MANGA", "chapters": e["total"],
                          "format": "MANGA", "idMal": None, "isAdult": False,
                          "synonyms": [], "title": {"userPreferred": f"Series {media_id}"},
                          "coverImage": {"large": None}}}

    def _anilist_viewer(self, parts, kwargs):
        return reply({"data": {"Viewer": {"id": self.users[ANILIST], "name": ACCOUNT_NAME}}})

    def _anilist_list(self, parts, kwargs):
        entries = [self._al(m) for (p, m) in sorted(self.entries) if p == ANILIST]
        return reply({"data": {"MediaListCollection": {
            "hasNextChunk": False, "user": {"id": self.users[ANILIST]},
            "lists": [{"entries": entries}]}}})

    def _anilist_entry(self, parts, kwargs):
        media_id = kwargs["json"]["variables"]["mediaId"]
        if (ANILIST, media_id) not in self.entries:
            return reply({"errors": [{"message": "Not Found.", "status": 404}],
                          "data": {"MediaList": None}}, 404)
        return reply({"data": {"MediaList": self._al(media_id)}})

    def _anilist_totals(self, parts, kwargs):
        v = kwargs["json"]["variables"]
        assert len(v["ids"]) <= 50 and v["perPage"] == 50
        media = []
        for media_id in v["ids"]:
            if media_id in self.unknown:
                continue
            known = self.entries.get((ANILIST, media_id), {}).get("total")
            media.append({"id": media_id, "type": "MANGA",
                          "chapters": self.series.get(media_id, known)})
        return reply({"data": {"Page": {"media": media}}})

    def _anilist_search(self, parts, kwargs):
        return reply({"data": {"Page": {"media": self.found[ANILIST]}}})

    def _anilist_save(self, parts, kwargs):
        v = kwargs["json"]["variables"]
        key = (ANILIST, v["mediaId"])
        if key not in self.entries:
            self.add(ANILIST, v["mediaId"], v.get("status", "CURRENT"),
                     total=self.series.get(v["mediaId"]))
        self.entries[key]["progress"] = v["progress"]
        if "status" in v:
            self.entries[key]["status"] = v["status"]
        if key in self.completes:
            self.entries[key]["status"] = "COMPLETED"
        return reply({"data": {"SaveMediaListEntry": self._al(v["mediaId"])}})

    # MyAnimeList
    def _ls(self, media_id):
        e = self.entries[(MAL, media_id)]
        return {"status": e["status"], "num_chapters_read": e["progress"],
                "is_rereading": e["rereading"], "updated_at": UPDATED}

    def _mal_user(self, parts, kwargs):
        return reply({"id": self.users[MAL], "name": ACCOUNT_NAME})

    def _mal_list(self, parts, kwargs):
        rows = [{"node": {"id": m, "title": f"Series {m}",
                          "num_chapters": self.entries[(p, m)]["total"] or 0},
                 "list_status": self._ls(m)}
                for (p, m) in sorted(self.entries) if p == MAL]
        return reply({"data": rows, "paging": {}})

    def _mal_entry(self, parts, kwargs):
        media_id = int(parts.path.split("/")[3])
        if (MAL, media_id) not in self.entries:
            return reply({"id": media_id, "num_chapters": 0})
        total = self.entries[(MAL, media_id)]["total"] or 0
        return reply({"id": media_id, "num_chapters": total,
                      "my_list_status": self._ls(media_id)})

    def _mal_search(self, parts, kwargs):
        return reply({"data": self.found[MAL], "paging": {}})

    def _mal_save(self, parts, kwargs):
        media_id = int(parts.path.split("/")[3])
        form = kwargs["data"]
        key = (MAL, media_id)
        if key not in self.entries:
            self.add(MAL, media_id, form.get("status", "plan_to_read"))
        self.entries[key]["progress"] = int(form["num_chapters_read"])
        if "status" in form:
            self.entries[key]["status"] = form["status"]
        if key in self.completes:
            self.entries[key]["status"] = "completed"
        return reply(self._ls(media_id))

    # Inspection
    def of(self, provider, kind=None):
        return [c for c in self.calls if c.provider == provider and kind in (None, c.kind)]

    def writes(self, provider=None):
        return [c for c in self.calls if c.kind == "save"
                and provider in (None, c.provider)]


def body(call):
    if call.provider == ANILIST:
        return call.kwargs["json"]["variables"]
    return call.kwargs["data"]


def media_of(call):
    if call.provider == ANILIST:
        return call.kwargs["json"]["variables"]["mediaId"]
    return int(urlsplit(call.url).path.split("/")[3])


def assert_fetch_before_write(fake):
    """Each write follows a fetch of the same entry (a totals read of the
    series may come between)."""
    for n, call in enumerate(fake.calls):
        if call.kind != "save":
            continue
        before = [c for c in fake.calls[:n]
                  if c.provider == call.provider and c.kind != "totals"]
        assert before and before[-1].kind == "entry"
        assert media_of(before[-1]) == media_of(call)


def update_body(provider, media_id, progress, status=None):
    if provider == ANILIST:
        found = {"mediaId": media_id, "progress": progress}
    else:
        found = {"num_chapters_read": str(progress)}
    if status is not None:
        found["status"] = status
    return found


class Clock:
    def __init__(self, now=NOW):
        self.now = now
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class MemoryKeyring:
    def __init__(self):
        self.values = {}

    def get_password(self, service, key):
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        del self.values[(service, key)]


def series(title, links, status="reading"):
    return {"title": title, "status": status, "mode": "manual", "sources": [],
            "trackers": {p: {"id": i} for p, i in links.items()}}


class Library:
    """A config folder with both trackers connected (sentinel accounts)."""

    def __init__(self, root, manga=(), connect=PROVIDERS):
        self.root = root
        self.config = Config(config_dir=root)
        self.config.set("manga", [dict(m) for m in manga])
        self.config.save()
        self.state = State(config_dir=root)
        self.keyring = MemoryKeyring()
        self.store = TokenStore(root, keyring=self.keyring)
        for provider in connect:
            self.state.trackers.connect_account(
                provider, ACCOUNT_IDS[provider], ACCOUNT_NAME,
                connection_id=CIDS[provider], auth_state="ok")
        if ANILIST in connect:
            self.store.save(ANILIST, CIDS[ANILIST], Tokens(ANILIST_TOKEN))
        if MAL in connect:
            self.store.save(MAL, CIDS[MAL], MAL_TOKENS)
        self.fake = FakeTrackers()
        self.clock = Clock()
        self.transports = {
            p: Transport(p, session=self.fake,
                         limiter=RateLimiter(clock=self.clock, wall=self.clock),
                         clock=self.clock, sleep=self.clock.sleep)
            for p in PROVIDERS}

    def _common(self):
        return {"token_store": self.store, "transports": self.transports,
                "clock": self.clock, "monotonic": self.clock, "sleep": self.clock.sleep}

    def drain(self, mode="auto", rand=lambda: 0.5, **kwargs):
        return sync.drain(self.config, self.state, mode, rand=rand,
                          **self._common(), **kwargs)

    def preview(self, **kwargs):
        return sync.preview(self.config, self.state, **self._common(), **kwargs)

    def apply(self, plan, rand=lambda: 0.5, **kwargs):
        return sync.apply(self.config, self.state, plan, rand=rand,
                          **self._common(), **kwargs)

    def files(self):
        return {name: (self.root / name).read_bytes()
                for name in ("config.yaml", "state.json")}

    def media(self, title, provider):
        entry = next(m for m in self.config.get("manga") if m["title"] == title)
        return entry["trackers"][provider]["id"]

    def snap(self, title, provider, status, progress, total=None, repeating=False):
        entry = RemoteEntry(provider, self.media(title, provider), status, progress,
                            total, repeating, None, None)
        self.state.trackers.set_snapshot(title, provider, snapshot_record(entry, FETCHED))
        self.state.save()

    def mark(self, title, provider, **fields):
        mark = {"since": FETCHED, "state": "pending", "attempts": 0, **fields}
        self.state.trackers.set_pending(title, provider, self.media(title, provider), mark)
        self.state.save()

    def pending(self, title, provider):
        return self.state.trackers.get_pending(title, provider, self.media(title, provider))

    def upto(self, title, value):
        self.state.library.raise_read_elsewhere_upto(title, value)
        self.state.save()

    def read(self, title, *labels):
        for label in labels:
            self.state.mark_chapter_read(title, label)
        self.state.save()


@pytest.fixture
def make_lib(tmp_path):
    def make(*manga, connect=PROVIDERS):
        return Library(tmp_path, manga, connect)
    return make


def one(provider, status="reading"):
    return series("A", {provider: MID[provider]}, status)


def outcomes(result):
    return [(p.title, p.provider, p.outcome) for p in result.pairs]


# ── Flush of one pair ──────────────────────────

@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_listed_entry_gets_one_update_of_progress_only(make_lib, provider):
    lib = make_lib(one(provider))
    lib.read("A", "6")
    lib.snap("A", provider, CURRENT[provider], 5)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], CURRENT[provider], 5)
    config_before = lib.files()["config.yaml"]
    result = lib.drain()
    assert outcomes(result) == [("A", provider, sync.SENT)]
    [write] = lib.fake.writes()
    assert body(write) == update_body(provider, MID[provider], 6)
    assert lib.pending("A", provider) is None
    assert lib.state.trackers.get_snapshot("A", provider)["remote_progress"] == 6
    assert_fetch_before_write(lib.fake)
    assert lib.files()["config.yaml"] == config_before


@pytest.mark.parametrize("provider", PROVIDERS)
def test_an_unlisted_series_never_seen_is_added_as_reading(make_lib, provider):
    lib = make_lib(one(provider, status="plan"))
    lib.upto("A", 3)
    lib.mark("A", provider)  # a mark with no snapshot yet
    result = lib.drain()
    assert outcomes(result) == [("A", provider, sync.ADDED)]
    [write] = lib.fake.writes()
    assert body(write) == update_body(provider, MID[provider], 3, CURRENT[provider])
    assert lib.fake.entries[(provider, MID[provider])]["status"] == CURRENT[provider]
    assert lib.pending("A", provider) is None
    assert_fetch_before_write(lib.fake)


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("record", ["snapshot", "damaged"])
def test_a_series_removed_at_the_provider_is_not_recreated(make_lib, provider, record):
    lib = make_lib(one(provider))
    lib.read("A", "9")
    lib.snap("A", provider, CURRENT[provider], 5)
    if record == "damaged":
        with lib.state._lock:
            lib.state._data["manga"]["A"]["tracker_sync"][provider]["remote_status"] = 7
        lib.state.save()
    lib.mark("A", provider)
    assert lib.state.trackers.record_state("A", provider, MID[provider]) == record
    raw_before = json.loads(lib.files()["state.json"])["manga"]["A"]["tracker_sync"][provider]
    result = lib.drain()
    assert outcomes(result) == [("A", provider, sync.ABSENT)]
    assert lib.fake.writes() == []
    mark = lib.pending("A", provider)
    assert mark["state"] == "needs_attention" and mark["last_error"] == "not_on_list"
    raw_after = json.loads(lib.files()["state.json"])["manga"]["A"]["tracker_sync"][provider]
    assert {k: v for k, v in raw_after.items() if k != "pending"} == \
        {k: v for k, v in raw_before.items() if k != "pending"}
    # Automatic drains leave it alone from now on.
    assert lib.drain().pairs[0].outcome == sync.WAITING
    assert len(lib.fake.calls) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
def test_remote_at_or_above_clears_the_mark_without_a_write(make_lib, provider):
    lib = make_lib(one(provider))
    lib.read("A", "6")
    lib.snap("A", provider, CURRENT[provider], 5)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], CURRENT[provider], 8)
    result = lib.drain()
    assert outcomes(result) == [("A", provider, sync.UP_TO_DATE)]
    assert lib.fake.writes() == [] and len(lib.fake.calls) == 1
    assert lib.pending("A", provider) is None
    assert lib.state.get_read_chapters("A") == ["6"]
    assert lib.state.trackers.get_snapshot("A", provider)["remote_progress"] == 8


def test_three_finished_chapters_make_one_write_of_the_highest(make_lib):
    lib = make_lib(series("A", {ANILIST: MID[ANILIST], MAL: MID[MAL]}))
    for p in PROVIDERS:
        lib.snap("A", p, CURRENT[p], 40)
        lib.fake.add(p, MID[p], CURRENT[p], 40)
    for label in ("41", "42", "43"):
        lib.state.mark_chapter_read("A", label)
        assert sync.mark_finished(lib.config, lib.state, "A", [label], now=NOW) == list(PROVIDERS)
    lib.state.save()
    mark = lib.pending("A", ANILIST)
    assert set(mark) == {"since", "state", "attempts"}  # no progress value
    lib.drain()
    assert [body(w) for w in lib.fake.writes()] == [
        update_body(ANILIST, MID[ANILIST], 43), update_body(MAL, MID[MAL], 43)]


def test_every_write_follows_a_fetch_of_the_same_series(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}),
                   series("C", {MAL: 40003}))
    for title, provider, media_id in (("A", ANILIST, 30001), ("B", ANILIST, 30002),
                                      ("C", MAL, 40003)):
        lib.upto(title, 5)
        lib.fake.add(provider, media_id, CURRENT[provider], 1)
        lib.snap(title, provider, CURRENT[provider], 1)
        lib.mark(title, provider)
    lib.drain()
    assert len(lib.fake.writes()) == 3
    assert_fetch_before_write(lib.fake)


# ── Marks (mark_finished) ───────────────────────────────────────────────

def test_mark_finished_follows_the_remote_progress(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001, MAL: 40001}),
                   series("B", {ANILIST: 30002}), connect=(ANILIST,))
    lib.snap("A", ANILIST, "CURRENT", 10, total=12)
    assert sync.mark_finished(lib.config, lib.state, "A", ["10"], now=NOW) == []
    assert sync.mark_finished(lib.config, lib.state, "A", ["Extra"], now=NOW) == []
    # Clamped to the known total, 15 is 12: ahead of 10.
    assert sync.mark_finished(lib.config, lib.state, "A", ["15"], now=NOW) == [ANILIST]
    # MyAnimeList is not connected: no mark.
    assert lib.state.trackers.get_pending("A", MAL, 40001) is None
    # No snapshot counts as 0.
    assert sync.mark_finished(lib.config, lib.state, "B", ["0"], now=NOW) == []
    assert sync.mark_finished(lib.config, lib.state, "B", ["1"], now=NOW) == [ANILIST]


@pytest.mark.parametrize("stored, total, finished, marked", [
    (50, None, "13", True),
    (50, None, "11", False),
    (13, None, "13", True),
    (12, 12, "13", True),
], ids=["furthest here", "read before", "equal", "all read there"])
def test_the_furthest_chapter_always_asks_the_tracker(
        make_lib, stored, total, finished, marked):
    lib = make_lib(series("A", {ANILIST: 30001}))
    lib.snap("A", ANILIST, "CURRENT", stored, total=total)
    for number in ("12", "13"):
        lib.state.mark_chapter_read("A", number)
    found = sync.mark_finished(lib.config, lib.state, "A", [finished], now=NOW)
    assert found == ([ANILIST] if marked else [])


def test_a_new_completion_re_arms_only_marks_that_could_not_reach(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}),
                   series("C", {ANILIST: 30003}))
    lib.mark("A", ANILIST, state="needs_attention", attempts=10, last_error="unreachable")
    lib.mark("B", ANILIST, state="failed", last_error="refused")
    lib.mark("C", ANILIST, state="needs_attention", last_error="not_on_list")
    for title in "ABC":
        sync.mark_finished(lib.config, lib.state, title, ["3"], now=NOW)
    assert lib.pending("A", ANILIST) == {"since": "2026-11-29T03:10:00+00:00",
                                         "state": "pending", "attempts": 0}
    assert lib.pending("B", ANILIST)["state"] == "failed"
    assert lib.pending("C", ANILIST)["last_error"] == "not_on_list"


def test_a_drain_sends_only_marked_series(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 9)
    lib.snap("A", ANILIST, "CURRENT", 5)  # ahead, but not marked
    assert lib.drain().pairs == ()
    assert lib.fake.calls == []


def test_a_mark_of_an_unlinked_series_is_dropped_without_a_request(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 9)
    lib.mark("A", ANILIST)
    lib.config.set("manga", [series("A", {MAL: 40001})])
    result = lib.drain()
    assert outcomes(result) == [("A", ANILIST, sync.DROPPED_MARK)]
    assert lib.fake.calls == []
    assert lib.state.trackers.get_pending("A", ANILIST, MID[ANILIST]) is None


# ── Status rules ─────────────────────────────────────────

H4 = [
    # remote, local, total, remote progress, target, resume, auto, explicit
    ("PLANNING", "reading", None, 1, 3, False, "CURRENT", "CURRENT"),
    ("PAUSED", "reading", None, 1, 3, False, "CURRENT", "CURRENT"),
    ("PLANNING", "plan", None, 1, 3, False, None, None),
    ("DROPPED", "reading", None, 1, 3, False, None, None),
    ("DROPPED", "reading", None, 1, 3, True, None, "CURRENT"),
    ("DROPPED", "plan", None, 1, 3, True, None, None),
    ("CURRENT", "reading", 20, 8, 12, False, None, None),
    ("CURRENT", "reading", None, 8, 12, False, None, None),
    ("COMPLETED", "reading", None, 8, 12, False, None, None),
]
MAL_STATUS = {"PLANNING": "plan_to_read", "PAUSED": "on_hold", "DROPPED": "dropped",
              "CURRENT": "reading", "COMPLETED": "completed"}


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("mode", ["auto", "explicit"])
@pytest.mark.parametrize("remote, local, total, have, target, resume, auto, explicit", H4)
def test_status_rules(make_lib, provider, mode, remote, local, total, have, target,
                      resume, auto, explicit):
    def raw(value):
        return value if provider == ANILIST or value is None else MAL_STATUS[value]
    lib = make_lib(one(provider, status=local))
    lib.upto("A", target)
    lib.snap("A", provider, raw(remote), have, total=total)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], raw(remote), have, total=total)
    pairs = [("A", provider)] if resume else ()
    lib.drain(mode, resume=pairs if mode == "explicit" else ())
    expected = raw(auto if mode == "auto" else explicit)
    [write] = lib.fake.writes()
    sent = min(target, total) if total else target
    assert body(write) == update_body(provider, MID[provider], sent, expected)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_completed_entry_clamped_at_its_total_gets_no_write(make_lib, provider):
    lib = make_lib(one(provider))
    lib.upto("A", 12)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], COMPLETED[provider], 10, total=10)
    lib.drain()
    assert lib.fake.writes() == [] and lib.pending("A", provider) is None


def test_an_automatic_flush_never_un_drops(make_lib):
    lib = make_lib(one(ANILIST, status="reading"))
    lib.upto("A", 4)
    lib.mark("A", ANILIST)
    lib.fake.add(ANILIST, MID[ANILIST], "DROPPED", 2)
    lib.drain()
    [write] = lib.fake.writes()
    assert "status" not in body(write) and "$status" not in write.kwargs["json"]["query"]
    assert lib.fake.entries[(ANILIST, MID[ANILIST])]["status"] == "DROPPED"


# ── Re-reading ───────────────────────────────────────────

def _rereading(lib, provider):
    if provider == ANILIST:
        lib.fake.add(ANILIST, MID[ANILIST], "REPEATING", 5)
    else:
        lib.fake.add(MAL, MID[MAL], "completed", 5, rereading=True)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_re_read_entry_is_not_written_automatically(make_lib, provider):
    lib = make_lib(one(provider))
    lib.upto("A", 101)
    lib.mark("A", provider)
    _rereading(lib, provider)
    result = lib.drain()
    assert outcomes(result) == [("A", provider, sync.REREADING)]
    assert [c.kind for c in lib.fake.calls] == ["entry"]
    assert lib.pending("A", provider) is None


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_confirmed_re_read_row_sends_progress_only(make_lib, provider):
    lib = make_lib(one(provider))
    lib.upto("A", 101)
    lib.mark("A", provider)
    _rereading(lib, provider)
    lib.drain("explicit", reread=[("A", provider)])
    [write] = lib.fake.writes()
    assert body(write) == update_body(provider, MID[provider], 101)
    entry = lib.fake.entries[(provider, MID[provider])]
    assert entry["status"] in ("REPEATING", "completed") and entry["progress"] == 101


# ── Clamp and range ─────────────────────────────────────

def test_progress_is_clamped_to_the_known_total(make_lib):
    lib = make_lib(one(MAL))
    lib.upto("A", 150)
    lib.mark("A", MAL)
    lib.fake.add(MAL, MID[MAL], "reading", 140, total=147)
    result = lib.drain()
    [write] = lib.fake.writes()
    assert body(write) == {"num_chapters_read": "147"}
    [pair] = result.pairs
    assert (pair.outcome, pair.progress, pair.at_total) == (sync.SENT, 147, True)
    assert lib.fake.entries[(MAL, MID[MAL])]["status"] == "reading"
    # At the total already: one fetch, nothing more to send.
    lib.mark("A", MAL)
    calls = len(lib.fake.calls)
    lib.drain()
    assert len(lib.fake.calls) == calls + 1
    assert len(lib.fake.writes()) == 1 and lib.pending("A", MAL) is None


@pytest.mark.parametrize("provider", PROVIDERS)
def test_remote_progress_out_of_range_is_failed_and_never_written(make_lib, provider):
    lib = make_lib(one(provider))
    lib.upto("A", 150)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], CURRENT[provider], 150_000)
    result = lib.drain()
    assert outcomes(result) == [("A", provider, sync.OUT_OF_RANGE_RESULT)]
    assert lib.fake.writes() == []
    mark = lib.pending("A", provider)
    assert mark["state"] == "failed" and mark["last_error"] == "out_of_range"


# ── Failures ─────────────────────────────────────────

def test_ten_failures_follow_the_schedule_then_need_attention(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 9)
    lib.mark("A", ANILIST)
    delays = [60, 300, 1800, 7200] + [21600] * 5
    for attempt in range(1, 11):
        lib.fake.script(ANILIST, "entry", requests.ConnectionError("offline"))
        result = lib.drain(rand=lambda: 0.0 if attempt % 2 else 1.0)
        mark = lib.pending("A", ANILIST)
        assert mark["attempts"] == attempt and mark["last_error"] == "unreachable"
        if attempt < 10:
            assert result.pairs[0].outcome == sync.QUEUED
            assert mark["state"] == "retrying"
            wait = datetime.fromisoformat(mark["next_attempt_at"]).timestamp() - lib.clock.now
            factor = 0.8 if attempt % 2 else 1.2
            assert wait == pytest.approx(delays[attempt - 1] * factor, abs=1)
            # Not due yet: an automatic drain sends nothing.
            calls = len(lib.fake.calls)
            assert lib.drain().pairs[0].outcome == sync.WAITING
            assert len(lib.fake.calls) == calls
            lib.clock.now += wait + 1
        else:
            assert result.pairs[0].outcome == sync.NEEDS_ATTENTION
            assert mark["state"] == "needs_attention" and "next_attempt_at" not in mark
    calls = len(lib.fake.calls)
    lib.clock.now += 10 * 86400
    assert lib.drain().pairs[0].outcome == sync.WAITING
    assert len(lib.fake.calls) == calls == 10


def test_429_backs_the_provider_off_and_spares_the_next_series(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}),
                   series("C", {MAL: 40003}))
    for title, provider, media_id in (("A", ANILIST, 30001), ("B", ANILIST, 30002),
                                      ("C", MAL, 40003)):
        lib.upto(title, 3)
        lib.mark(title, provider)
        lib.fake.add(provider, media_id, CURRENT[provider], 1)
    lib.fake.script(ANILIST, "entry", reply({}, 429, {"Retry-After": "86400"}))
    result = lib.drain()
    block = lib.state.trackers.get_account(ANILIST)
    assert block["backoff_kind"] == "rate"
    assert NOW < block["backoff_until"] <= NOW + 600
    assert len(lib.fake.of(ANILIST)) == 1  # B was not requested
    for title in "AB":
        assert lib.pending(title, ANILIST) == {"since": FETCHED, "state": "pending",
                                               "attempts": 0}
    assert ("C", MAL, sync.SENT) in outcomes(result)  # the other provider goes on
    # While backed off, an automatic drain asks nothing.
    calls = len(lib.fake.calls)
    lib.drain()
    assert len(lib.fake.calls) == calls


def test_403_doubles_the_back_off_and_a_success_clears_it(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 3)
    lib.mark("A", ANILIST)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 1)
    forbidden = reply({"errors": [{"message": "Forbidden", "status": 403}], "data": None}, 403)
    lib.fake.script(ANILIST, "entry", forbidden)
    lib.drain()
    block = lib.state.trackers.get_account(ANILIST)
    assert block["backoff_until"] == NOW + 900 and block["backoff_kind"] == "blocked"
    lib.clock.now = NOW + 901
    lib.fake.script(ANILIST, "entry", reply({"errors": [{"message": "x", "status": 403}],
                                             "data": None}, 403))
    lib.drain()
    assert lib.state.trackers.get_account(ANILIST)["backoff_until"] == NOW + 901 + 1800
    assert lib.pending("A", ANILIST)["attempts"] == 0
    lib.clock.now = NOW + 901 + 1801
    lib.drain()
    block = lib.state.trackers.get_account(ANILIST)
    assert not {"backoff_until", "backoff_kind", "backoff_step"} & set(block)
    assert len(lib.fake.writes()) == 1


def test_a_rejected_sign_in_waits_with_the_marks_kept(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}))
    for title in "AB":
        lib.upto(title, 3)
        lib.mark(title, ANILIST)
    lib.fake.script(ANILIST, "entry", reply({"errors": [{"message": "Invalid token",
                                                         "status": 400}], "data": None}, 400))
    result = lib.drain()
    assert lib.state.trackers.get_account(ANILIST)["auth_state"] == "reauth_required"
    assert len(result.notes) == 1 and len(lib.fake.calls) == 1
    for title in "AB":
        assert lib.pending(title, ANILIST)["attempts"] == 0
    lib.drain()
    assert len(lib.fake.calls) == 1


def test_a_sign_in_problem_fails_no_series_and_keeps_the_tokens(make_lib):
    lib = make_lib(series("A", {MAL: 40001}), series("B", {MAL: 40002}))
    lib.config.set("trackers.mal.client_id", MAL_CLIENT)
    lib.state.trackers.update_account(MAL, expires_at=1)  # a refresh is due
    lib.state.save()
    for title in "AB":
        lib.upto(title, 3)
        lib.mark(title, MAL)
    tokens_before = dict(lib.keyring.values)
    lib.fake.script(MAL, "token", reply({"error": "invalid_client"}, 400))
    result = lib.drain()
    assert [c.kind for c in lib.fake.calls] == ["token"]
    assert all(p.outcome == sync.WAITING for p in result.pairs)
    for title in "AB":
        assert lib.pending(title, MAL)["state"] == "pending"
    assert lib.state.trackers.get_account(MAL)["auth_state"] == "ok"
    assert lib.keyring.values == tokens_before


def test_a_refresh_without_a_client_id_names_the_setting(make_lib):
    lib = make_lib(one(MAL))
    lib.state.trackers.update_account(MAL, expires_at=1)
    lib.state.save()
    lib.upto("A", 3)
    lib.mark("A", MAL)
    result = lib.drain()
    assert lib.fake.calls == []
    assert "trackers.mal.client_id" in result.notes[0].text
    assert lib.pending("A", MAL)["state"] == "pending"


def test_a_refused_write_fails_the_series_only(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}))
    for title, media_id in (("A", 30001), ("B", 30002)):
        lib.upto(title, 3)
        lib.mark(title, ANILIST)
        lib.fake.add(ANILIST, media_id, "CURRENT", 1)
    lib.fake.script(ANILIST, "save", reply({"errors": [{
        "message": "validation", "status": 400,
        "validation": {"progress": ["too high"]}}], "data": None}, 400))
    result = lib.drain()
    assert outcomes(result) == [("A", ANILIST, sync.FAILED), ("B", ANILIST, sync.SENT)]
    mark = lib.pending("A", ANILIST)
    assert mark["state"] == "failed" and mark["last_error"] == "refused"
    assert lib.state.trackers.get_account(ANILIST)["auth_state"] == "ok"
    assert "too high" not in json.dumps(lib.state.get("manga"))


@pytest.mark.parametrize("provider", PROVIDERS)
def test_an_answer_with_other_progress_fails_and_keeps_the_fetched_snapshot(
        make_lib, provider):
    lib = make_lib(one(provider))
    lib.upto("A", 6)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], CURRENT[provider], 5)
    if provider == ANILIST:
        wrong = {"data": {"SaveMediaListEntry": lib.fake._al(MID[ANILIST])}}
    else:
        wrong = lib.fake._ls(MID[MAL])  # still 5
    lib.fake.script(provider, "save", reply(wrong))
    lib.drain()
    mark = lib.pending("A", provider)
    assert mark["state"] == "failed"
    assert lib.state.trackers.get_snapshot("A", provider)["remote_progress"] == 5


# ── Crash windows, threads, saves ────────────────────

def test_a_mark_left_after_a_write_is_cleared_by_one_fetch(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 6)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 6)  # the write had landed
    lib.snap("A", ANILIST, "CURRENT", 5)
    lib.mark("A", ANILIST)
    lib.drain()
    assert [c.kind for c in lib.fake.calls] == ["entry"]
    assert lib.pending("A", ANILIST) is None


def test_a_mark_left_after_an_add_leads_to_an_update(make_lib):
    lib = make_lib(one(MAL))
    lib.upto("A", 6)
    lib.mark("A", MAL)  # mark only, no snapshot
    lib.fake.add(MAL, MID[MAL], "reading", 4)  # the add had landed
    lib.drain()
    [write] = lib.fake.writes()
    assert body(write) == update_body(MAL, MID[MAL], 6)


def test_two_threads_draining_one_provider_send_once(make_lib, monkeypatch):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 6)
    lib.mark("A", ANILIST)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 5)
    second_listed = threading.Event()
    first_fetching = threading.Event()
    real = type(lib.state.trackers).pending_pairs

    def pending_pairs(self, provider):
        if threading.current_thread().name == "second":
            second_listed.set()
        return real(self, provider)
    monkeypatch.setattr(type(lib.state.trackers), "pending_pairs", pending_pairs)

    def hold(provider, kind):
        if kind == "entry" and threading.current_thread().name == "first":
            first_fetching.set()
            # Without the drain lock the second thread would list the
            # pair while this fetch is under way.
            assert not second_listed.wait(0.5)
    lib.fake.hook = hold
    first = threading.Thread(target=lib.drain, name="first")
    second = threading.Thread(target=lib.drain, name="second")
    first.start()
    assert first_fetching.wait(5)
    second.start()
    first.join(10)
    second.join(10)
    assert [c.kind for c in lib.fake.calls] == ["entry", "save"]


def test_one_save_per_drain_also_when_interrupted(make_lib, monkeypatch):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}))
    for title, media_id in (("A", 30001), ("B", 30002)):
        lib.upto(title, 3)
        lib.mark(title, ANILIST)
        lib.fake.add(ANILIST, media_id, "CURRENT", 1)
    saves = []
    real = State.save

    def counting(self):
        saves.append(1)
        return real(self)
    monkeypatch.setattr(State, "save", counting)
    config_before = lib.files()["config.yaml"]
    lib.drain()
    assert len(saves) == 1
    lib.mark("A", ANILIST)  # one more save of the set-up
    saves.clear()
    lib.upto("A", 5)
    saves.clear()
    lib.fake.script(ANILIST, "save", KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        lib.drain()
    assert len(saves) == 1
    # The fetched snapshot was saved and the mark kept for the next drain.
    assert lib.pending("A", ANILIST) is not None
    assert lib.files()["config.yaml"] == config_before


def test_nothing_marked_means_no_request_and_no_save(make_lib, monkeypatch):
    lib = make_lib(one(ANILIST))
    before = lib.files()
    assert lib.drain() == sync.DrainResult()
    assert lib.fake.calls == [] and lib.files() == before


# ── Overview ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("step", ["drain", "preview"])
def test_a_refused_window_is_the_only_one_of_a_sync_of_two_trackers(make_lib, monkeypatch, step):
    lib = make_lib(series("A", MID))
    lib.read("A", "3")
    for provider in PROVIDERS:
        lib.mark("A", provider)
    windows = []

    def refused(service, key):
        windows.append(key)
        raise KeyringLocked("Failed to unlock the collection!")
    monkeypatch.setattr(tokens, "_system_keyring", _real_system_keyring)
    monkeypatch.setattr(tokens.keyring_access, "_store_of", lambda backend: "locked")
    monkeypatch.setattr(keyring, "get_password", refused)
    run = {"drain": lambda: sync.drain(lib.config, lib.state, "auto"),
           "preview": lambda: sync.preview(lib.config, lib.state)}[step]
    run()
    assert len(windows) == 1
    run()
    assert len(windows) == (1 if step == "drain" else 2)


def test_after_a_refusal_an_automatic_sync_reads_once_the_store_is_open(make_lib, monkeypatch):
    lib = make_lib(series("A", MID))
    lib.read("A", "3")
    lib.mark("A", ANILIST)
    state = {"store": "locked"}

    def answer(service, key):
        if state["store"] == "locked":
            raise KeyringLocked("Failed to unlock the collection!")
        return ANILIST_TOKEN if key.endswith("access") else None
    monkeypatch.setattr(tokens, "_system_keyring", _real_system_keyring)
    monkeypatch.setattr(tokens.keyring_access, "_store_of", lambda backend: state["store"])
    monkeypatch.setattr(keyring, "get_password", answer)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 1)

    def drain():
        return outcomes(sync.drain(lib.config, lib.state, "auto", transports=lib.transports,
                                   clock=lib.clock, monotonic=lib.clock, sleep=lib.clock.sleep))
    assert drain() == [("A", ANILIST, sync.WAITING)]
    state["store"] = "ready"
    assert drain() == [("A", ANILIST, sync.SENT)]


def test_overview_counts(make_lib):
    lib = make_lib(series("P", {ANILIST: 1}), series("R", {ANILIST: 2}),
                   series("N", {ANILIST: 3}), series("F", {ANILIST: 4}),
                   series("H", {ANILIST: 5}), series("S", {ANILIST: 6}),
                   series("U", {ANILIST: 7}))
    lib.mark("P", ANILIST)
    lib.mark("R", ANILIST, state="retrying", attempts=2)
    lib.mark("N", ANILIST, state="needs_attention", last_error="unreachable")
    lib.mark("F", ANILIST, state="failed", last_error="refused")
    lib.upto("H", 9)
    lib.snap("H", ANILIST, "CURRENT", 5)          # ahead
    lib.upto("S", 5)
    lib.snap("S", ANILIST, "CURRENT", 5)          # equal: not ahead
    lib.upto("U", 9)                              # never seen there: ahead
    lib.state.trackers.update_account(ANILIST, backoff_until=int(NOW) + 60,
                                      backoff_kind="rate")
    before = lib.files()
    found = sync.overview(lib.config, lib.state, now=NOW)
    assert found[ANILIST] == sync.Overview(ANILIST, pending=2, needs_attention=1,
                                           failed=1, ahead=2,
                                           backoff_until=int(NOW) + 60,
                                           backoff_kind="rate")
    assert found[MAL] == sync.Overview(MAL)
    assert lib.files() == before


# ── tracker sync: preview ────────────────────────

EVERY = (
    series("Pulled", {ANILIST: 30001, MAL: 40001}),
    series("Ahead", {ANILIST: 30002}),
    series("Queued", {MAL: 40003}),
    series("Fresh", {ANILIST: 30004}),
    series("Removed", {MAL: 40005}),
    series("Dropped", {ANILIST: 30006}),
    series("Again", {MAL: 40007}),
    series("Huge", {ANILIST: 30008}),
)


@pytest.fixture
def every(make_lib):
    lib = make_lib(*EVERY)
    for title, value in (("Pulled", 12), ("Ahead", 9), ("Queued", 7), ("Fresh", 3),
                         ("Removed", 6), ("Dropped", 4), ("Again", 10), ("Huge", 1)):
        lib.upto(title, value)
    lib.mark("Queued", MAL)
    lib.snap("Removed", MAL, "reading", 5)
    fake = lib.fake
    fake.add(ANILIST, 30001, "CURRENT", 50)
    fake.add(ANILIST, 30002, "CURRENT", 5)
    fake.add(ANILIST, 30006, "DROPPED", 2)
    fake.add(ANILIST, 30008, "CURRENT", 150_000)
    fake.add(MAL, 40001, "reading", 40)
    fake.add(MAL, 40003, "reading", 3)
    fake.add(MAL, 40007, "completed", 2, rereading=True)
    return lib


def kinds(rows):
    return [(r.kind, r.title, r.provider, r.local, r.remote, r.send, r.status_to, r.tag)
            for r in rows]


def test_the_preview_has_every_kind_of_row_and_changes_nothing(every):
    before = every.files()
    plan = every.preview()
    assert kinds(plan.pull) == [("pull", "Pulled", ANILIST, 12, 50, 50, None, None)]
    assert kinds(plan.push) == [
        ("push", "Pulled", MAL, 12, 40, 50, None, "after_pull"),
        ("push", "Ahead", ANILIST, 9, 5, 9, None, "ahead"),
        ("push", "Queued", MAL, 7, 3, 7, None, "queued"),
        ("push", "Fresh", ANILIST, 3, None, 3, "CURRENT", "new"),
        ("push", "Dropped", ANILIST, 4, 2, 4, None, "ahead"),
    ]
    assert kinds(plan.held) == [
        ("add_again", "Removed", MAL, 6, None, 6, "reading", None),
        ("resume", "Dropped", ANILIST, 4, 2, 4, "CURRENT", None),
        ("reread", "Again", MAL, 10, 2, 10, None, None),
    ]
    assert [n.title for n in plan.notes] == ["Huge"]
    assert plan.read == (ANILIST, MAL) and plan.failed == ()
    assert every.fake.writes() == []
    # "Fresh" is not on the AniList list: one totals read for it.
    assert [c.kind for c in every.fake.calls] == ["viewer", "list", "totals", "user",
                                                  "list"]
    assert every.files() == before
    text = json.dumps([kinds(plan.pull), kinds(plan.push), kinds(plan.held),
                       [n.text for n in plan.notes]])
    for sentinel in SENTINELS:
        assert sentinel not in text


def test_one_series_is_read_entry_by_entry(every):
    plan = every.preview(target="Pulled")
    assert [(c.provider, c.kind) for c in every.fake.calls] == [
        (ANILIST, "viewer"), (ANILIST, "entry"), (MAL, "user"), (MAL, "entry")]
    assert len(plan.pull) == 1 and len(plan.push) == 1


def test_a_possibly_truncated_list_offers_no_add(make_lib, monkeypatch):
    lib = make_lib(series("Fresh", {ANILIST: 30004}))
    lib.upto("Fresh", 3)

    def truncated(config, state, providers, **kwargs):
        return Fetched({ANILIST: MangaList((), possibly_truncated=True)},
                       {ANILIST: CIDS[ANILIST]})
    monkeypatch.setattr(sync, "fetch_lists", truncated)
    plan = lib.preview()
    assert plan.push == () and plan.held == ()
    assert "not confirmed" in plan.notes[0].text


def test_another_account_stops_that_provider_only(every):
    every.fake.users[ANILIST] = 1
    plan = every.preview()
    assert plan.failed == (ANILIST,) and plan.read == (MAL,)
    assert "another account" in plan.notes[0].text
    assert {r.provider for r in plan.push + plan.held} == {MAL}


def test_a_short_stored_back_off_is_waited_for(every):
    every.state.trackers.update_account(ANILIST, backoff_until=int(NOW) + 30,
                                        backoff_kind="rate")
    every.preview()
    assert every.clock.slept == [30]
    assert [c.kind for c in every.fake.of(ANILIST)] == ["viewer", "list", "totals"]


def test_a_long_stored_back_off_skips_the_provider(every):
    every.state.trackers.update_account(ANILIST, backoff_until=int(NOW) + 300,
                                        backoff_kind="rate")
    plan = every.preview()
    assert every.fake.of(ANILIST) == [] and every.clock.slept == []
    assert plan.failed == (ANILIST,)
    assert "asked MeManga to wait until" in plan.notes[0].text


# ── tracker sync: apply ──────────────────────────

@pytest.fixture
def pulled(make_lib):
    lib = make_lib(series("Pulled", {ANILIST: 30001, MAL: 40001}))
    lib.upto("Pulled", 12)
    lib.fake.add(ANILIST, 30001, "CURRENT", 50)
    lib.fake.add(MAL, 40001, "reading", 40)
    return lib


@pytest.mark.parametrize("pull, push, upto, mal_written", [
    (True, True, 50, 50),
    (True, False, 50, None),
    (False, True, 12, None),
])
def test_a_pull_and_the_push_it_leads_to(pulled, pull, push, upto, mal_written):
    plan = pulled.preview()
    assert [r.tag for r in plan.push] == ["after_pull"]
    config_before = pulled.files()["config.yaml"]
    pulled.apply(plan, pull=pull, push=push)
    assert pulled.state.library.get_read_elsewhere_upto("Pulled") == upto
    writes = pulled.fake.writes()
    assert pulled.fake.writes(ANILIST) == []
    if mal_written is None:
        assert writes == []
        assert pulled.pending("Pulled", MAL) is None
    else:
        assert [body(w) for w in writes] == [update_body(MAL, 40001, 50)]
    assert pulled.files()["config.yaml"] == config_before
    assert_fetch_before_write(pulled.fake)


def test_a_pull_changes_nothing_but_the_progress(pulled):
    pulled.state.set_available_chapters("Pulled", [{"number": "49"}, {"number": "51"}])
    pulled.state.save()
    before = json.loads(pulled.files()["state.json"])["manga"]["Pulled"]
    pulled.apply(pulled.preview(), pull=True, push=False)
    after = json.loads(pulled.files()["state.json"])["manga"]["Pulled"]
    assert after["external_chapters"] == ["49"]
    assert after.get("last_chapter") == before.get("last_chapter")
    assert after.get("downloaded", []) == before.get("downloaded", [])
    assert pulled.config.get("manga")[0]["status"] == "reading"


def test_an_ahead_series_is_sent_only_when_confirmed(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 9)
    lib.snap("A", ANILIST, "CURRENT", 5)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 5)
    plan = lib.preview()
    assert [r.tag for r in plan.push] == ["ahead"]
    assert lib.drain().pairs == ()  # automatic drains never send it
    lib.apply(plan, pull=False, push=True)
    assert [body(w) for w in lib.fake.writes()] == [update_body(ANILIST, MID[ANILIST], 9)]


def test_yes_skips_every_held_row_and_include_held_applies_them(every):
    plan = every.preview()
    every.apply(plan, pull=True, push=True)
    written = {(c.provider, media_of(c)) for c in every.fake.writes()}
    assert written == {(MAL, 40001), (ANILIST, 30002), (MAL, 40003), (ANILIST, 30004),
                       (ANILIST, 30006)}
    assert every.fake.entries[(ANILIST, 30006)]["status"] == "DROPPED"
    assert (MAL, 40005) not in every.fake.entries
    assert every.fake.entries[(MAL, 40007)]["progress"] == 2

    every.upto("Dropped", 5)  # ahead again, so its resume row is offered
    plan = every.preview()
    assert {r.kind for r in plan.held} == {"add_again", "resume", "reread"}
    every.apply(plan, pull=True, push=True, held=plan.held)
    assert every.fake.entries[(ANILIST, 30006)]["status"] == "CURRENT"
    assert every.fake.entries[(MAL, 40005)] == {"status": "reading", "progress": 6,
                                               "total": None, "rereading": False}
    again = every.fake.entries[(MAL, 40007)]
    assert again["progress"] == 10 and again["status"] == "completed" and again["rereading"]
    assert_fetch_before_write(every.fake)


def test_a_confirmed_add_again_survives_a_failed_attempt(make_lib):
    lib = make_lib(series("Removed", {MAL: 40005}))
    lib.upto("Removed", 6)
    lib.snap("Removed", MAL, "reading", 5)
    plan = lib.preview()
    [row] = plan.held
    lib.fake.script(MAL, "entry", requests.ConnectionError("offline"))
    result = lib.apply(plan, pull=False, push=False, held=[row])
    assert result.drained.pairs[0].outcome == sync.QUEUED
    assert lib.state.trackers.record_state("Removed", MAL, 40005) == "none"
    lib.clock.now += 3600
    lib.drain()
    assert lib.fake.entries[(MAL, 40005)]["progress"] == 6


def test_offline_at_apply_keeps_the_mark_and_a_second_sync_sends_once(make_lib):
    lib = make_lib(one(MAL))
    lib.upto("A", 7)
    lib.fake.add(MAL, MID[MAL], "reading", 3)
    plan = lib.preview()
    lib.fake.script(MAL, "entry", requests.ConnectionError("offline"))
    lib.apply(plan, pull=False, push=True)
    assert lib.pending("A", MAL)["state"] == "retrying"
    plan = lib.preview()
    assert [r.tag for r in plan.push] == ["queued"]
    lib.apply(plan, pull=False, push=True)
    assert len(lib.fake.writes()) == 1 and lib.pending("A", MAL) is None


def test_a_mark_no_longer_ahead_is_cleared_when_there_is_nothing_to_do(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 5)
    lib.mark("A", ANILIST)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 5)
    plan = lib.preview()
    assert plan.empty
    lib.apply(plan, pull=False, push=False)
    assert lib.pending("A", ANILIST) is None
    assert lib.fake.writes() == []


# ── tracker sync: failures while reading ────────────────────────────────
# A read phase, a dry run included, may only record the connection's own
# upkeep in that provider's account block, saved at once: never series
# state, the config, or the other provider's block.

def _on_disk(lib):
    data = json.loads(lib.files()["state.json"])
    return data["manga"], data["trackers"]


def _assert_upkeep_only(lib, before, provider, expected):
    manga_before, accounts_before = before
    manga_after, accounts_after = _on_disk(lib)
    assert manga_after == manga_before
    other = MAL if provider == ANILIST else ANILIST
    assert accounts_after[other] == accounts_before[other]
    changed = {k: v for k, v in accounts_after[provider].items()
               if accounts_before[provider].get(k) != v}
    assert changed == expected


@pytest.mark.parametrize("target", [None, "Pulled"], ids=["library", "one-series"])
def test_a_429_while_reading_is_stored_as_back_off(pulled, target):
    before, config = _on_disk(pulled), pulled.files()["config.yaml"]
    kind = "entry" if target else "list"
    pulled.fake.script(ANILIST, kind, reply({}, 429, {"Retry-After": "30"}))
    plan = pulled.preview(target=target)
    assert plan.failed == (ANILIST,) and plan.read == (MAL,)
    assert "asked MeManga to wait until" in plan.notes[0].text
    _assert_upkeep_only(pulled, before, ANILIST,
                        {"backoff_until": int(NOW) + 30, "backoff_kind": "rate"})
    assert pulled.files()["config.yaml"] == config
    assert pulled.pending("Pulled", MAL) is None


def test_a_403_while_reading_is_stored_as_back_off(pulled):
    before, config = _on_disk(pulled), pulled.files()["config.yaml"]
    pulled.fake.script(ANILIST, "list", reply(
        {"errors": [{"message": "Forbidden", "status": 403}], "data": None}, 403))
    plan = pulled.preview()
    assert plan.failed == (ANILIST,)
    _assert_upkeep_only(pulled, before, ANILIST,
                        {"backoff_until": int(NOW) + 900, "backoff_kind": "blocked",
                         "backoff_step": 1})
    assert pulled.files()["config.yaml"] == config


@pytest.mark.parametrize("target", [None, "Pulled"], ids=["library", "one-series"])
def test_a_rejected_sign_in_while_reading_needs_a_new_sign_in(pulled, target):
    before, config = _on_disk(pulled), pulled.files()["config.yaml"]
    pulled.fake.script(ANILIST, "viewer", reply(
        {"errors": [{"message": "Invalid token", "status": 400}], "data": None}, 400))
    plan = pulled.preview(target=target)
    assert plan.failed == (ANILIST,) and plan.read == (MAL,)
    assert "tracker connect anilist" in plan.notes[0].text
    _assert_upkeep_only(pulled, before, ANILIST, {"auth_state": "reauth_required"})
    assert pulled.files()["config.yaml"] == config
    # The next read asks nothing of that provider.
    calls = len(pulled.fake.of(ANILIST))
    pulled.preview(target=target)
    assert len(pulled.fake.of(ANILIST)) == calls


def test_every_provider_unreachable_reads_nothing_and_writes_nothing(pulled):
    before = pulled.files()
    pulled.fake.script(ANILIST, "viewer", requests.ConnectionError("offline"))
    pulled.fake.script(MAL, "user", requests.ConnectionError("offline"))
    plan = pulled.preview()
    assert plan.read == () and plan.failed == (ANILIST, MAL) and plan.empty
    assert pulled.files() == before


# ── The last chapter ────────────────────────────────────────────────────
# No completing status is ever sent (the fake refuses one). MyAnimeList
# gets the chapter number alone at the total; AniList's last chapter is
# held unless the user confirmed that chapter for that series.

AT_TOTAL = (("CURRENT", "reading"), ("PAUSED", "on_hold"))


@pytest.mark.parametrize("mode", ["auto", "explicit"])
@pytest.mark.parametrize("remote", AT_TOTAL, ids=["current", "paused"])
def test_myanimelist_at_the_total_gets_the_chapter_number_only(make_lib, mode, remote):
    lib = make_lib(one(MAL, status="reading"))
    lib.upto("A", 12)
    lib.mark("A", MAL)
    lib.fake.add(MAL, MID[MAL], remote[1], 8, total=10)
    [pair] = lib.drain(mode).pairs
    [write] = lib.fake.writes()
    assert body(write) == {"num_chapters_read": "10"}
    assert (pair.outcome, pair.at_total, pair.status) == (sync.SENT, True, None)
    assert lib.fake.entries[(MAL, MID[MAL])]["status"] == remote[1]


@pytest.mark.parametrize("remote", AT_TOTAL, ids=["current", "paused"])
@pytest.mark.parametrize("mode, complete, sent", [
    ("auto", None, False),
    ("explicit", None, False),
    ("explicit", 10, True),
])
def test_anilist_at_the_total_is_sent_only_with_its_consent(make_lib, remote, mode,
                                                            complete, sent):
    lib = make_lib(one(ANILIST, status="reading"))
    lib.upto("A", 12)
    lib.mark("A", ANILIST)
    lib.fake.add(ANILIST, MID[ANILIST], remote[0], 8, total=10)
    consent = {("A", ANILIST): complete} if complete else None
    [pair] = lib.drain(mode, complete=consent).pairs
    if sent:
        [write] = lib.fake.writes()
        assert body(write) == {"mediaId": MID[ANILIST], "progress": 10}
        assert (pair.outcome, pair.confirmed_last, pair.at_total) == (sync.SENT, True, True)
    else:
        assert lib.fake.writes() == []
        assert [c.kind for c in lib.fake.calls] == ["entry"]
        assert (pair.outcome, pair.progress) == (sync.HELD_LAST, 10)
        assert pair.reason == sync.LAST_CHAPTER_HELD
    assert lib.pending("A", ANILIST) is None


def test_a_held_last_chapter_counts_as_ahead(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 17)
    lib.mark("A", ANILIST)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 16, total=17)
    lib.drain()
    assert lib.fake.writes() == []
    counts = sync.overview(lib.config, lib.state)[ANILIST]
    assert (counts.ahead, counts.pending) == (1, 0)


def test_a_consent_for_another_chapter_or_a_moved_total(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}))
    for title, media_id in (("A", 30001), ("B", 30002)):
        lib.upto(title, 12)
        lib.mark(title, ANILIST)
    lib.fake.add(ANILIST, 30001, "CURRENT", 8, total=11)   # total changed: 11, not 10
    lib.fake.add(ANILIST, 30002, "CURRENT", 8, total=20)   # no longer at the total
    result = lib.drain("explicit", complete={("A", ANILIST): 10, ("B", ANILIST): 10})
    found = {p.title: p for p in result.pairs}
    assert (found["A"].outcome, found["A"].reason) == (sync.HELD_LAST,
                                                       sync.LAST_CHAPTER_CHANGED)
    assert found["B"].outcome == sync.SENT and not found["B"].confirmed_last
    assert [body(w) for w in lib.fake.writes()] == [{"mediaId": 30002, "progress": 12}]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_provider_that_completes_by_itself_is_reported(make_lib, provider, caplog):
    lib = make_lib(one(provider))
    lib.upto("A", 9)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], CURRENT[provider], 5)  # total unknown
    lib.fake.completes.add((provider, MID[provider]))
    with caplog.at_level("WARNING"):
        [pair] = lib.drain().pairs
    assert pair.outcome == sync.SENT and pair.completed_there and not pair.confirmed_last
    snap = lib.state.trackers.get_snapshot("A", provider)
    assert snap["remote_status"] == COMPLETED[provider]
    assert "Completed by itself" in caplog.text


def test_an_anilist_add_reads_the_total_first_and_is_clamped(make_lib):
    lib = make_lib(one(ANILIST, status="plan"))
    lib.upto("A", 30)
    lib.mark("A", ANILIST)
    lib.fake.series[MID[ANILIST]] = 40
    lib.drain()
    assert [c.kind for c in lib.fake.calls] == ["entry", "totals", "save"]
    assert body(lib.fake.writes()[0]) == {"mediaId": MID[ANILIST], "progress": 30,
                                          "status": "CURRENT"}
    totals_call = lib.fake.calls[1]
    assert totals_call.kwargs["json"]["variables"]["ids"] == [MID[ANILIST]]
    assert "id type chapters" in totals_call.kwargs["json"]["query"]


@pytest.mark.parametrize("consent, written", [(None, False), (17, True)])
def test_an_anilist_add_at_the_total_needs_its_consent(make_lib, consent, written):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 20)
    lib.mark("A", ANILIST)
    lib.fake.series[MID[ANILIST]] = 17
    mode = "explicit" if consent else "auto"
    [pair] = lib.drain(mode, complete={("A", ANILIST): consent} if consent else None).pairs
    if written:
        assert body(lib.fake.writes()[0]) == {"mediaId": MID[ANILIST], "progress": 17,
                                              "status": "CURRENT"}
        assert (pair.outcome, pair.confirmed_last) == (sync.ADDED, True)
    else:
        assert lib.fake.writes() == []
        assert pair.outcome == sync.HELD_LAST
        assert lib.pending("A", ANILIST) is None


def test_an_anilist_series_that_is_not_returned_is_never_added(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 3)
    lib.mark("A", ANILIST)
    lib.fake.unknown.add(MID[ANILIST])
    [pair] = lib.drain().pairs
    assert pair.outcome == sync.FAILED and lib.fake.writes() == []
    mark = lib.pending("A", ANILIST)
    assert (mark["state"], mark["last_error"]) == ("failed", "refused")


def test_a_myanimelist_add_reads_no_total(make_lib):
    lib = make_lib(one(MAL))
    lib.upto("A", 30)
    lib.mark("A", MAL)
    lib.drain()
    assert [c.kind for c in lib.fake.calls] == ["entry", "save"]
    assert body(lib.fake.writes()[0]) == {"num_chapters_read": "30", "status": "reading"}


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("mode", ["auto", "explicit"])
def test_a_re_read_entry_at_the_total_is_never_written(make_lib, provider, mode):
    lib = make_lib(one(provider))
    lib.upto("A", 20)
    lib.mark("A", provider)
    if provider == ANILIST:
        lib.fake.add(ANILIST, MID[ANILIST], "REPEATING", 2, total=10)
    else:
        lib.fake.add(MAL, MID[MAL], "completed", 2, total=10, rereading=True)
    pair_key = [("A", provider)]
    [pair] = lib.drain(mode, reread=pair_key, complete={("A", provider): 10}).pairs
    assert lib.fake.writes() == []
    assert (pair.outcome, pair.at_total) == (sync.REREADING, True)
    assert lib.pending("A", provider) is None


@pytest.fixture
def at_totals(make_lib):
    """AniList and MyAnimeList series at their last chapter, in every shape
    the preview knows."""
    lib = make_lib(
        series("Last", {ANILIST: 30001, MAL: 40001}),
        series("Dropped", {ANILIST: 30002, MAL: 40002}),
        series("Fresh", {ANILIST: 30003}),
        series("Short", {ANILIST: 30004}),
        series("Removed", {ANILIST: 30005}),
        series("Again", {ANILIST: 30006, MAL: 40006}),
    )
    for title in ("Last", "Dropped", "Fresh", "Short", "Removed", "Again"):
        lib.upto(title, 17)
    lib.snap("Removed", ANILIST, "CURRENT", 5)
    fake = lib.fake
    fake.add(ANILIST, 30001, "CURRENT", 16, total=17)
    fake.add(MAL, 40001, "reading", 16, total=17)
    fake.add(ANILIST, 30002, "DROPPED", 3, total=17)
    fake.add(MAL, 40002, "dropped", 3, total=17)
    fake.series.update({30003: 40, 30004: 17, 30005: 17})
    fake.add(ANILIST, 30006, "REPEATING", 2, total=17)
    fake.add(MAL, 40006, "completed", 2, total=17, rereading=True)
    return lib


def test_the_preview_holds_every_last_chapter_and_changes_nothing(at_totals):
    before = at_totals.files()
    plan = at_totals.preview()
    assert [(r.title, r.provider, r.send, r.at_total, r.status_to) for r in plan.push] == [
        ("Last", MAL, 17, True, None),
        ("Dropped", MAL, 17, True, None),
        ("Fresh", ANILIST, 17, False, "CURRENT"),
    ]
    assert [(r.kind, r.title, r.provider, r.send, r.tag, sync.needs_last_chapter_consent(r))
            for r in plan.held] == [
        ("last_chapter", "Last", ANILIST, 17, "ahead", True),
        ("last_chapter", "Dropped", ANILIST, 17, "ahead", True),
        ("last_chapter", "Short", ANILIST, 17, "new", True),
        ("add_again", "Removed", ANILIST, 17, None, True),
    ]
    assert all(r.kind != "resume" for r in plan.held)
    assert [n.title for n in plan.notes] == ["Again", "Again"]
    assert "Finish the re-read" in plan.notes[0].text
    totals = [c for c in at_totals.fake.calls if c.kind == "totals"]
    assert len(totals) == 1
    assert totals[0].kwargs["json"]["variables"]["ids"] == [30003, 30004, 30005]
    assert at_totals.fake.writes() == [] and at_totals.files() == before


def test_one_totals_request_per_fifty_unlisted_series(make_lib):
    lib = make_lib(*[series(f"S{n}", {ANILIST: 31000 + n}) for n in range(51)])
    for n in range(51):
        lib.upto(f"S{n}", 1)
    lib.preview()
    totals = [c for c in lib.fake.calls if c.kind == "totals"]
    assert [len(c.kwargs["json"]["variables"]["ids"]) for c in totals] == [50, 1]


def test_apply_passes_the_last_chapter_consent_of_held_rows_only(at_totals):
    plan = at_totals.preview()
    at_totals.apply(plan, pull=False, push=True)  # held rows left out
    written = {(c.provider, media_of(c)) for c in at_totals.fake.writes()}
    assert written == {(MAL, 40001), (MAL, 40002), (ANILIST, 30003)}
    for title in ("Last", "Dropped", "Short", "Removed"):
        assert at_totals.state.trackers.get_pending(
            title, ANILIST, at_totals.media(title, ANILIST)) is None
    assert at_totals.state.trackers.record_state("Removed", ANILIST, 30005) == "snapshot"

    plan = at_totals.preview()
    at_totals.apply(plan, pull=False, push=False, held=plan.held)
    bodies = {media_of(c): body(c) for c in at_totals.fake.writes(ANILIST)}
    assert bodies[30001] == {"mediaId": 30001, "progress": 17}
    assert bodies[30002] == {"mediaId": 30002, "progress": 17}
    assert bodies[30004] == {"mediaId": 30004, "progress": 17, "status": "CURRENT"}
    assert bodies[30005] == {"mediaId": 30005, "progress": 17, "status": "CURRENT"}
    assert_fetch_before_write(at_totals.fake)


def test_a_failed_confirmed_last_chapter_is_not_remembered(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 17)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 16, total=17)
    plan = lib.preview()
    [row] = plan.held
    lib.fake.script(ANILIST, "entry", requests.ConnectionError("offline"))
    result = lib.apply(plan, pull=False, push=False, held=[row])
    assert result.drained.pairs[0].outcome == sync.QUEUED
    assert lib.pending("A", ANILIST)["state"] == "retrying"
    assert set(lib.pending("A", ANILIST)) <= {"since", "state", "attempts",
                                              "next_attempt_at", "last_error"}
    lib.clock.now += 3600
    calls = len(lib.fake.calls)
    [pair] = lib.drain().pairs
    assert pair.outcome == sync.HELD_LAST and len(lib.fake.calls) == calls + 1
    assert lib.fake.writes() == [] and lib.pending("A", ANILIST) is None
    plan = lib.preview()
    lib.apply(plan, pull=False, push=False, held=plan.held)
    assert [body(w) for w in lib.fake.writes()] == [{"mediaId": MID[ANILIST],
                                                    "progress": 17}]


def test_a_held_anilist_pair_does_not_stop_a_pull(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001, MAL: 40001}))
    lib.upto("A", 5)
    lib.fake.add(ANILIST, 30001, "CURRENT", 16, total=17)
    lib.fake.add(MAL, 40001, "reading", 20, total=0)
    plan = lib.preview()
    assert [(r.kind, r.provider, r.send) for r in plan.pull] == [("pull", MAL, 20)]
    assert [(r.kind, r.provider, r.send, r.after_pull) for r in plan.held] == [
        ("last_chapter", ANILIST, 17, True)]
    lib.apply(plan, pull=True, push=True)
    assert lib.state.library.get_read_elsewhere_upto("A") == 20
    assert lib.fake.writes() == []


def test_a_held_anilist_pair_does_not_stop_the_myanimelist_push(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001, MAL: 40001}))
    lib.upto("A", 17)
    lib.fake.add(ANILIST, 30001, "CURRENT", 16, total=17)
    lib.fake.add(MAL, 40001, "reading", 3, total=0)
    plan = lib.preview()
    assert [(r.kind, r.provider) for r in plan.held] == [("last_chapter", ANILIST)]
    assert [(r.provider, r.send) for r in plan.push] == [(MAL, 17)]
    lib.apply(plan, pull=False, push=True)
    assert [(c.provider, body(c)) for c in lib.fake.writes()] == [
        (MAL, {"num_chapters_read": "17"})]
    assert sync.overview(lib.config, lib.state)[ANILIST].ahead == 1


def test_a_held_last_chapter_of_an_unlisted_series_counts_as_ahead(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 17)
    lib.mark("A", ANILIST)
    lib.fake.series[MID[ANILIST]] = 17
    [pair] = lib.drain().pairs
    assert pair.outcome == sync.HELD_LAST and lib.fake.writes() == []
    assert lib.state.trackers.record_state("A", ANILIST, MID[ANILIST]) == "none"
    before, calls = lib.files(), len(lib.fake.calls)
    counts = sync.overview(lib.config, lib.state)[ANILIST]
    assert (counts.ahead, counts.pending, counts.needs_attention) == (1, 0, 0)
    assert len(lib.fake.calls) == calls and lib.files() == before
    assert lib.state._dirty is False


# ── Time budgets of the automatic drains ────────────────────────────────
# The fake behaves like a socket that never answers: it moves the shared
# clock forward by the timeout the transport passed, then times out. The
# time spent is what the product asked for, not what the test chose.

class SilentSession:
    def __init__(self, clock, *, connect=False):
        self.clock = clock
        self.connect = connect
        self.timeouts = []

    def request(self, method, url, **kwargs):
        provider = ANILIST if urlsplit(url).hostname == "graphql.anilist.co" else MAL
        connect, read = kwargs["timeout"]
        self.timeouts.append((provider, connect, read))
        if self.connect:
            self.clock.now += connect
            raise requests.ConnectTimeout("silent")
        self.clock.now += read
        raise requests.ReadTimeout("silent")


def _silent(lib, *, connect=False, limiters=None):
    session = SilentSession(lib.clock, connect=connect)
    lib.transports = {
        p: Transport(p, session=session,
                     limiter=(limiters or {}).get(p) or RateLimiter(clock=lib.clock,
                                                                    wall=lib.clock),
                     clock=lib.clock, sleep=lib.clock.sleep)
        for p in PROVIDERS}
    return session


@pytest.mark.parametrize("connect", [False, True], ids=["silent", "connect-timeout"])
def test_read_budget_with_a_tracker_that_never_answers(make_lib, connect):
    lib = make_lib(series("A", {ANILIST: 30001, MAL: 40001}))
    lib.upto("A", 9)
    lib.mark("A", ANILIST)
    lib.mark("A", MAL)
    session = _silent(lib, connect=connect)
    lib.drain(limits=sync.READ_LIMITS)
    assert [p for p, _c, _r in session.timeouts] == [ANILIST, MAL]
    (_, al_connect, al_read), (_, mal_connect, mal_read) = session.timeouts
    assert max(al_connect, al_read) <= 10 and max(mal_connect, mal_read) <= 5
    assert lib.clock.now - NOW <= 15
    for provider in PROVIDERS:
        mark = lib.pending("A", provider)
        assert (mark["state"], mark["attempts"]) == ("retrying", 1)


def test_check_budget_leaves_the_other_tracker_its_turn(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}),
                   series("C", {ANILIST: 30003}), series("D", {MAL: 40004}))
    for title, provider in (("A", ANILIST), ("B", ANILIST), ("C", ANILIST), ("D", MAL)):
        lib.upto(title, 9)
        lib.mark(title, provider)
    session = _silent(lib)
    lib.drain(limits=sync.CHECK_LIMITS)
    al = [(c, r) for p, c, r in session.timeouts if p == ANILIST]
    assert sum(r for _c, r in al) <= 40 and len(al) == 2
    assert [p for p, _c, _r in session.timeouts].count(MAL) == 1
    assert lib.clock.now - NOW <= 60
    assert lib.pending("C", ANILIST) == {"since": FETCHED, "state": "pending",
                                         "attempts": 0}
    assert lib.pending("D", MAL)["state"] == "retrying"


def test_a_pacing_pause_over_the_read_limit_becomes_a_back_off(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 9)
    lib.mark("A", ANILIST)
    limiter = RateLimiter(clock=lib.clock, wall=lib.clock, min_interval=3.5)
    assert limiter.reserve(10.0) == (True, 0.0)  # a request just went out
    session = _silent(lib, limiters={ANILIST: limiter})
    lib.drain(limits=sync.READ_LIMITS)
    assert session.timeouts == [] and lib.clock.slept == []
    block = lib.state.trackers.get_account(ANILIST)
    assert (block["backoff_kind"], block["backoff_until"]) == ("rate", int(NOW) + 4)
    assert lib.pending("A", ANILIST)["attempts"] == 0


def test_check_limits():
    assert sync.CHECK_LIMITS == sync.Limits(40.0, 60.0, 5.0, 5.0)
    assert sync.READ_LIMITS == sync.Limits(10.0, 15.0, 3.0, 3.0)


# ── Drains beside a live interface: stop, and still linked ─────────────

def test_a_stop_from_the_start_sends_nothing_and_counts_no_attempt(make_lib, monkeypatch):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {MAL: 40002}))
    for title, provider, media_id in (("A", ANILIST, 30001), ("B", MAL, 40002)):
        lib.upto(title, 9)
        lib.fake.add(provider, media_id, CURRENT[provider], 1)
        # Marked in memory only, as a completion leaves it.
        lib.state.trackers.set_pending(title, provider, media_id,
                                       {"since": FETCHED, "state": "pending", "attempts": 0})
    saves = []
    real = State.save
    monkeypatch.setattr(State, "save", lambda self: (saves.append(1), real(self)))
    result = lib.drain(stop=lambda: True)
    assert lib.fake.calls == []
    assert {p.outcome for p in result.pairs} == {sync.WAITING}
    for title, provider in (("A", ANILIST), ("B", MAL)):
        assert lib.pending(title, provider) == {"since": FETCHED, "state": "pending",
                                                "attempts": 0}
    assert len(saves) == 1


def test_a_stop_after_the_first_series_leaves_the_rest(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}),
                   series("C", {MAL: 40003}))
    for title, provider, media_id in (("A", ANILIST, 30001), ("B", ANILIST, 30002),
                                      ("C", MAL, 40003)):
        lib.upto(title, 9)
        lib.mark(title, provider)
        lib.fake.add(provider, media_id, CURRENT[provider], 1)
    stopped = []
    # The stop comes while the first write is on the wire: that write is
    # still recorded, nothing after it starts.
    lib.fake.hook = lambda provider, kind: stopped.append(True) if kind == "save" else None
    result = lib.drain(stop=lambda: bool(stopped))
    assert outcomes(result) == [("A", ANILIST, sync.SENT), ("B", ANILIST, sync.WAITING),
                                ("C", MAL, sync.WAITING)]
    assert [media_of(c) for c in lib.fake.writes()] == [30001]
    assert lib.pending("A", ANILIST) is None
    for title, provider in (("B", ANILIST), ("C", MAL)):
        assert lib.pending(title, provider) == {"since": FETCHED, "state": "pending",
                                                "attempts": 0}


@pytest.mark.parametrize("change", ["renamed", "removed", "relinked"])
@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_series_changed_during_its_fetch_is_neither_written_nor_left_behind(
        make_lib, provider, change):
    lib = make_lib(one(provider))
    lib.upto("A", 9)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], CURRENT[provider], 1)

    def during_fetch(kind_provider, kind):
        if kind != "entry":
            return
        if change == "renamed":
            lib.config.set("manga", [series("B", {provider: MID[provider]})])
            lib.state.rename_manga("A", "B")
        elif change == "removed":
            lib.config.set("manga", [])
            lib.state.remove_manga("A")
        else:
            lib.config.set("manga", [series("A", {provider: MID[provider] + 1})])
    lib.fake.hook = during_fetch
    [pair] = lib.drain().pairs
    assert (pair.outcome, pair.reason) == (sync.DROPPED_MARK, "no longer linked")
    assert lib.fake.writes() == []
    manga = json.loads(lib.files()["state.json"])["manga"]
    if change == "relinked":
        assert "pending" not in json.dumps(manga["A"])
        assert lib.state.trackers.get_snapshot("A", provider) is None
    else:
        assert "A" not in manga


def test_a_series_removed_during_a_failed_fetch_is_not_left_behind(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 9)
    lib.mark("A", ANILIST)

    def remove_then_fail(provider, kind):
        lib.config.set("manga", [])
        lib.state.remove_manga("A")
        raise requests.ConnectionError("offline")
    lib.fake.hook = remove_then_fail
    [pair] = lib.drain().pairs
    assert pair.outcome == sync.DROPPED_MARK
    assert "A" not in json.loads(lib.files()["state.json"])["manga"]


def _change_during(lib, provider, change, new_id):
    """What the user (or another part of the app) does while a request of
    series A is on the wire."""
    if change == "renamed":
        lib.config.set("manga", [series("B", {provider: MID[provider]})])
        lib.state.rename_manga("A", "B")
    elif change == "removed":
        lib.config.set("manga", [])
        lib.state.remove_manga("A")
    elif change == "relinked":
        lib.config.set("manga", [series("A", {provider: new_id})])
        # The new link already has data of its own; it must stay as it is.
        lib.state.trackers.set_pending("A", provider, new_id,
                                       {"since": FETCHED, "state": "pending",
                                        "attempts": 0})
    else:  # reconnected to another account
        lib.state.trackers.connect_account(provider, 999, "other-account")


def _assert_nothing_stored_for_a(lib, provider, change, new_id):
    manga = json.loads(lib.files()["state.json"])["manga"]
    if change in ("renamed", "removed"):
        assert "A" not in manga
    if change == "renamed":
        # The renamed series keeps its own mark for the next drain.
        assert lib.state.trackers.get_pending("B", provider, MID[provider])["state"] \
            == "pending"
    if change == "relinked":
        assert lib.state.trackers.get_pending("A", provider, new_id)["state"] == "pending"
        assert lib.state.trackers.record_state("A", provider, new_id) == "none"
    if change == "reconnected":
        assert lib.state.trackers.record_state("A", provider, MID[provider]) == "none"


@pytest.mark.parametrize("returned", [True, False], ids=["count-read", "not-returned"])
@pytest.mark.parametrize("change", ["renamed", "removed", "relinked", "reconnected"])
def test_a_series_changed_during_the_chapter_count_read_gets_nothing_stored(
        make_lib, change, returned):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 9)
    lib.mark("A", ANILIST)  # never listed: the count is read before an add
    if returned:
        lib.fake.series[MID[ANILIST]] = 40
    else:
        lib.fake.unknown.add(MID[ANILIST])
    new_id = MID[ANILIST] + 1

    def during(provider, kind):
        if kind == "totals":
            _change_during(lib, ANILIST, change, new_id)
    lib.fake.hook = during
    [pair] = lib.drain().pairs
    assert (pair.outcome, pair.reason) == (sync.DROPPED_MARK, "no longer linked")
    assert [c.kind for c in lib.fake.calls] == ["entry", "totals"]
    _assert_nothing_stored_for_a(lib, ANILIST, change, new_id)


@pytest.mark.parametrize("change", ["renamed", "removed", "relinked", "reconnected"])
@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_series_changed_while_its_write_is_on_the_wire_gets_nothing_stored(
        make_lib, provider, change):
    lib = make_lib(one(provider))
    lib.upto("A", 9)
    lib.snap("A", provider, CURRENT[provider], 1)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], CURRENT[provider], 1)
    new_id = MID[provider] + 1

    def during(kind_provider, kind):
        if kind == "save":
            _change_during(lib, provider, change, new_id)
    lib.fake.hook = during
    [pair] = lib.drain().pairs
    # The write reached the provider and is not undone or repeated...
    assert len(lib.fake.writes()) == 1
    assert lib.fake.entries[(provider, MID[provider])]["progress"] == 9
    # ...but its result is not recorded anywhere.
    assert (pair.outcome, pair.reason) == (sync.DROPPED_MARK, "no longer linked")
    _assert_nothing_stored_for_a(lib, provider, change, new_id)
    if change == "renamed":
        assert lib.state.trackers.get_snapshot("B", provider)["remote_progress"] == 1


# ── An answer from an older connection never changes the current one ────

def _limited(kind):
    if kind == "429":
        return reply({}, 429, {"Retry-After": "120"})
    return reply({"errors": [{"message": "Forbidden", "status": 403}], "data": None}, 403)


def _switch_or_drop(lib, change, seen):
    if change == "switched":
        lib.state.trackers.connect_account(ANILIST, 999, "other-account")
        seen.append(lib.state.trackers.get_account(ANILIST))
    else:
        lib.state.trackers.disconnect(ANILIST)
        seen.append(None)


@pytest.mark.parametrize("answer", ["429", "403"])
@pytest.mark.parametrize("change", ["switched", "disconnected"])
def test_a_back_off_answer_after_a_connection_change_is_discarded(make_lib, answer,
                                                                  change):
    lib = make_lib(one(ANILIST), series("B", {ANILIST: 30002}))
    for title, media_id in (("A", MID[ANILIST]), ("B", 30002)):
        lib.upto(title, 9)
        lib.snap(title, ANILIST, "CURRENT", 1)
        lib.mark(title, ANILIST)
    seen = []

    def during(provider, kind):
        if kind == "entry" and not seen:
            _switch_or_drop(lib, change, seen)
    lib.fake.hook = during
    lib.fake.script(ANILIST, "entry", _limited(answer))
    result = lib.drain()
    # The new connection (or none) is exactly as the change left it: no
    # back-off from the old request.
    assert lib.state.trackers.get_account(ANILIST) == seen[0]
    assert sync.CONNECTION_CHANGED_NOTE in [n.text for n in result.notes]
    assert {p.outcome for p in result.pairs} == {sync.WAITING}
    assert len(lib.fake.calls) == 1 and lib.fake.writes() == []
    # The old connection's marks went with it (a switch or a disconnect
    # drops them); nothing recreated them.
    assert lib.state.trackers.pending_pairs(ANILIST) == []
    saved = json.loads(lib.files()["state.json"])
    for title in ("A", "B"):
        assert "tracker_sync" not in saved["manga"][title]


@pytest.mark.parametrize("answer", ["429", "403"])
def test_a_back_off_answer_to_a_sync_read_after_a_switch_is_discarded(make_lib, answer):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 9)
    seen = []

    def during(provider, kind):
        if kind == "list" and not seen:
            _switch_or_drop(lib, "switched", seen)
    lib.fake.hook = during
    lib.fake.script(ANILIST, "list", _limited(answer))
    before = lib.files()
    plan = lib.preview()
    assert plan.failed == (ANILIST,)
    assert "connection changed" in plan.notes[0].text
    assert lib.state.trackers.get_account(ANILIST) == seen[0]
    assert "backoff_until" not in seen[0]
    # The switch saved the state itself; the old read saved nothing more.
    assert json.loads(lib.files()["state.json"])["trackers"]["anilist"] == seen[0]
    assert before != lib.files()


def test_a_landed_write_after_a_switch_keeps_the_new_connection_back_off(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 9)
    lib.snap("A", ANILIST, "CURRENT", 1)
    lib.mark("A", ANILIST)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 1)

    def during(provider, kind):
        if kind == "save":
            lib.state.trackers.connect_account(ANILIST, 999, "other-account")
            lib.state.trackers.update_account(ANILIST, backoff_until=int(NOW) + 300,
                                              backoff_kind="rate")
    lib.fake.hook = during
    [pair] = lib.drain().pairs
    assert pair.outcome == sync.DROPPED_MARK
    block = lib.state.trackers.get_account(ANILIST)
    assert (block["backoff_until"], block["backoff_kind"]) == (int(NOW) + 300, "rate")


# ── Sync now in the app: note codes, plan check, what is offered, stop ─

def _note_codes(plan):
    return [(n.provider, n.title, n.code) for n in plan.notes]


def _notes_not_connected(make_lib):
    lib = make_lib(series("A", {MAL: 40001}), connect=(ANILIST,))
    lib.upto("A", 3)
    return lib.preview(), [(MAL, None, sync.NOTE_NOT_CONNECTED)]


def _notes_sign_in_stored(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 3)
    lib.state.trackers.update_account(ANILIST, auth_state="reauth_required")
    return lib.preview(), [(ANILIST, None, sync.NOTE_SIGN_IN)]


def _notes_sign_in_answered(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 3)
    lib.fake.script(ANILIST, "viewer", reply(
        {"errors": [{"message": "Invalid token", "status": 400}], "data": None}, 400))
    return lib.preview(), [(ANILIST, None, sync.NOTE_SIGN_IN)]


def _notes_backoff_stored(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 3)
    lib.state.trackers.update_account(ANILIST, backoff_until=int(NOW) + 300,
                                      backoff_kind="rate")
    return lib.preview(), [(ANILIST, None, sync.NOTE_BACKOFF)]


def _notes_backoff_answered(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 3)
    lib.fake.script(ANILIST, "viewer", reply({}, 429, {"Retry-After": "30"}))
    return lib.preview(), [(ANILIST, None, sync.NOTE_BACKOFF)]


def _notes_unreachable(make_lib):
    lib = make_lib(one(MAL))
    lib.upto("A", 3)
    lib.fake.script(MAL, "user", requests.ConnectionError("offline"))
    return lib.preview(), [(MAL, None, sync.NOTE_READ_FAILED)]


def _notes_other_account(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 3)
    lib.fake.users[ANILIST] = 1
    return lib.preview(), [(ANILIST, None, sync.NOTE_READ_FAILED)]


def _notes_unconfirmed(make_lib, monkeypatch):
    lib = make_lib(series("Fresh", {ANILIST: 30004}))
    lib.upto("Fresh", 3)
    monkeypatch.setattr(sync, "fetch_lists", lambda *a, **k: Fetched(
        {ANILIST: MangaList((), possibly_truncated=True)}, {ANILIST: CIDS[ANILIST]}))
    return lib.preview(), [(ANILIST, "Fresh", sync.NOTE_UNCONFIRMED)]


def _notes_needs_attention(make_lib):
    lib = make_lib(one(MAL))
    lib.upto("A", 3)
    lib.mark("A", MAL, state="needs_attention", last_error="unreachable")
    lib.fake.add(MAL, MID[MAL], "reading", 1)
    return lib.preview(), [(MAL, "A", sync.NOTE_NEEDS_ATTENTION)]


def _notes_not_returned(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 3)
    lib.fake.unknown.add(MID[ANILIST])
    return lib.preview(), [(ANILIST, "A", sync.NOTE_NOT_RETURNED)]


def _notes_out_of_range(make_lib):
    lib = make_lib(one(ANILIST))
    lib.upto("A", 3)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 150_000)
    return lib.preview(), [(ANILIST, "A", sync.NOTE_OUT_OF_RANGE)]


def _notes_reread_at_total(make_lib):
    lib = make_lib(one(MAL))
    lib.upto("A", 17)
    lib.fake.add(MAL, MID[MAL], "completed", 2, total=17, rereading=True)
    return lib.preview(), [(MAL, "A", sync.NOTE_REREAD_AT_TOTAL)]


NOTE_SITES = {
    "not-connected": _notes_not_connected,
    "sign-in-stored": _notes_sign_in_stored,
    "sign-in-answered": _notes_sign_in_answered,
    "backoff-stored": _notes_backoff_stored,
    "backoff-answered": _notes_backoff_answered,
    "unreachable": _notes_unreachable,
    "other-account": _notes_other_account,
    "unconfirmed": _notes_unconfirmed,
    "needs-attention": _notes_needs_attention,
    "not-returned": _notes_not_returned,
    "out-of-range": _notes_out_of_range,
    "reread-at-total": _notes_reread_at_total,
}


@pytest.mark.parametrize("site", sorted(NOTE_SITES))
def test_every_note_site_carries_its_code(make_lib, monkeypatch, site):
    builder = NOTE_SITES[site]
    args = (make_lib, monkeypatch) if site == "unconfirmed" else (make_lib,)
    plan, expected = builder(*args)
    assert _note_codes(plan) == expected
    assert all(n.text for n in plan.notes)


def test_the_read_error_codes_and_the_cli_preview_json_keep_their_shape(every):
    state = every.state
    cases = [
        (sync.AuthRequired("x", provider=ANILIST), sync.NOTE_SIGN_IN),
        (ValueError("no client"), sync.NOTE_SETTINGS),
        (sync.TrackerError("boom", provider=ANILIST), sync.NOTE_READ_FAILED),
        (KeyringUnread("could not read it", provider=ANILIST), sync.NOTE_STORE),
        (TokenStoreError("could not save it", provider=ANILIST), sync.NOTE_READ_FAILED),
    ]
    for error, code in cases:
        text, found = sync._read_error(state, ANILIST, error, NOW)
        assert found == code and text
    # A back-off answered for an older connection changes nothing: read_failed.
    text, found = sync._read_error(state, ANILIST, sync.RateLimited("x", provider=ANILIST,
                                                                    retry_after=5),
                                   NOW, "f" * 32)
    assert found == sync.NOTE_READ_FAILED and sync.CONNECTION_CHANGED_NOTE in text

    from memanga import cli_trackers
    plan = every.preview()
    payload = cli_trackers._sync_payload(plan)
    assert payload["notes"] == [{"provider": n.provider, "title": n.title,
                                 "text": n.text} for n in plan.notes]
    row_keys = {"title", "provider", "kind", "local", "remote", "send", "status_from",
                "status_to", "tag", "at_total", "also_changes"}
    assert all(set(r) == row_keys
               for r in payload["pull"] + payload["push"] + payload["held"])
    assert "code" not in json.dumps(payload["notes"])


PLAN_CHANGES = {
    "connection-gone": (lambda lib: lib.state.trackers.disconnect(MAL),
                        sync.PLAN_CONNECTION),
    "connection-other": (lambda lib: lib.state.trackers.connect_account(
        MAL, 999, "sentinel-other", connection_id="c" * 32, auth_state="ok"),
        sync.PLAN_CONNECTION),
    "removed": (lambda lib: lib.config.set("manga", []), sync.PLAN_LIBRARY),
    "renamed": (lambda lib: lib.config.set("manga", [
        series("Renamed", {ANILIST: 30001, MAL: 40001})]), sync.PLAN_LIBRARY),
    "relinked": (lambda lib: lib.config.set("manga", [
        series("Pulled", {ANILIST: 30099, MAL: 40001})]), sync.PLAN_LIBRARY),
    "link-removed": (lambda lib: lib.config.set("manga", [
        series("Pulled", {ANILIST: 30001})]), sync.PLAN_LIBRARY),
    "progress": (lambda lib: lib.upto("Pulled", 13), sync.PLAN_PROGRESS),
}


def test_a_fresh_plan_holds_its_links_and_is_current(pulled):
    plan = pulled.preview()
    assert plan.links == {("Pulled", ANILIST): 30001, ("Pulled", MAL): 40001}
    assert sync.plan_problem(pulled.config, pulled.state, plan,
                             clock=pulled.clock) is None
    pulled.clock.now += 900
    assert sync.plan_problem(pulled.config, pulled.state, plan,
                             clock=pulled.clock) is None
    pulled.clock.now += 1
    assert sync.plan_problem(pulled.config, pulled.state, plan,
                             clock=pulled.clock) == sync.PLAN_EXPIRED


@pytest.mark.parametrize("change", sorted(PLAN_CHANGES) + ["expired"])
def test_an_outdated_plan_is_refused_before_anything_is_stored(pulled, change):
    plan = pulled.preview()
    if change == "expired":
        pulled.clock.now += 901
        expected = sync.PLAN_EXPIRED
    else:
        mutate, expected = PLAN_CHANGES[change]
        mutate(pulled)
        pulled.config.save()
        pulled.state.save()
    assert sync.plan_problem(pulled.config, pulled.state, plan,
                             clock=pulled.clock) == expected
    before, calls = pulled.files(), len(pulled.fake.calls)
    with pytest.raises(sync.PlanOutdated) as raised:
        pulled.apply(plan, pull=True, push=True, require_current=True)
    assert raised.value.code == expected
    assert pulled.files() == before and len(pulled.fake.calls) == calls
    assert pulled.state.library.get_read_elsewhere_upto("Pulled") in (12, 13)
    assert pulled.state.trackers.get_pending("Pulled", MAL, 40001) is None


def test_the_plan_check_takes_the_first_problem_in_order(pulled):
    plan = pulled.preview()
    pulled.upto("Pulled", 13)                     # progress
    pulled.config.set("manga", [])                # library
    assert sync.plan_problem(pulled.config, pulled.state, plan,
                             clock=pulled.clock) == sync.PLAN_LIBRARY
    pulled.state.trackers.disconnect(MAL)         # connection
    assert sync.plan_problem(pulled.config, pulled.state, plan,
                             clock=pulled.clock) == sync.PLAN_CONNECTION
    pulled.clock.now += 901                       # expired
    assert sync.plan_problem(pulled.config, pulled.state, plan,
                             clock=pulled.clock) == sync.PLAN_EXPIRED


def test_without_the_check_an_old_plan_is_applied_as_before(pulled):
    plan = pulled.preview()
    pulled.clock.now += 3600
    pulled.apply(plan, pull=True, push=True)
    assert [body(w) for w in pulled.fake.writes()] == [update_body(MAL, 40001, 50)]


@pytest.fixture
def resumed(make_lib):
    """A raise from AniList, and a MyAnimeList entry that is dropped there
    and behind: its push and its resume row both need the raise."""
    lib = make_lib(series("Both", {ANILIST: 30001, MAL: 40001}))
    lib.upto("Both", 12)
    lib.fake.add(ANILIST, 30001, "CURRENT", 50)
    lib.fake.add(MAL, 40001, "dropped", 40)
    return lib


def test_what_each_row_depends_on_and_what_is_offered(every):
    plan = every.preview()
    deps = {r.key: sync.depends_on(r) for r in plan.push + plan.held}
    assert deps[("push", "Pulled", MAL)] == (True, False)
    assert deps[("resume", "Dropped", ANILIST)] == (False, True)
    assert {v for k, v in deps.items()
            if k not in (("push", "Pulled", MAL), ("resume", "Dropped", ANILIST))} \
        == {(False, False)}
    pushes, held = sync.offered(plan, pull=False, push=False)
    assert pushes == () and {r.kind for r in held} == {"add_again", "reread"}
    pushes, held = sync.offered(plan, pull=False, push=True)
    assert ("push", "Pulled", MAL) not in {r.key for r in pushes}
    assert {r.kind for r in held} == {"add_again", "resume", "reread"}
    pushes, held = sync.offered(plan, pull=True, push=True)
    assert pushes == plan.push and held == plan.held


def test_a_held_row_whose_need_is_declined_is_ignored_by_the_engine(resumed):
    plan = resumed.preview()
    [resume] = [r for r in plan.held if r.kind == "resume"]
    assert sync.depends_on(resume) == (True, True)
    resumed.apply(plan, pull=False, push=True, held=[resume])   # no raise
    resumed.apply(plan, pull=True, push=False, held=[resume])   # no send
    assert resumed.fake.writes(MAL) == []
    assert resumed.fake.entries[(MAL, 40001)]["status"] == "dropped"
    assert resumed.pending("Both", MAL) is None


def test_an_apply_stopped_from_the_start_stores_the_raise_and_the_marks(pulled):
    plan = pulled.preview()
    calls = len(pulled.fake.calls)
    result = pulled.apply(plan, pull=True, push=True, stop=lambda: True)
    assert len(pulled.fake.calls) == calls
    assert {p.outcome for p in result.drained.pairs} == {sync.WAITING}
    on_disk = State(config_dir=pulled.root)
    assert on_disk.library.get_read_elsewhere_upto("Pulled") == 50
    mark = on_disk.trackers.get_pending("Pulled", MAL, 40001)
    assert (mark["state"], mark["attempts"]) == ("pending", 0)


def test_an_apply_stopped_after_the_first_series_leaves_the_rest(make_lib):
    lib = make_lib(series("A", {ANILIST: 30001}), series("B", {ANILIST: 30002}))
    for title, media_id in (("A", 30001), ("B", 30002)):
        lib.upto(title, 9)
        lib.fake.add(ANILIST, media_id, "CURRENT", 1)
    plan = lib.preview()
    stopped = []
    lib.fake.hook = lambda provider, kind: stopped.append(1) if kind == "save" else None
    result = lib.apply(plan, pull=False, push=True, stop=lambda: bool(stopped))
    assert outcomes(result.drained) == [("A", ANILIST, sync.SENT),
                                        ("B", ANILIST, sync.WAITING)]
    assert lib.pending("A", ANILIST) is None
    mark = lib.pending("B", ANILIST)
    assert (mark["state"], mark["attempts"]) == ("pending", 0)


def test_a_read_stopped_from_the_start_asks_nothing_and_stores_nothing(pulled):
    before = pulled.files()
    plan = pulled.preview(stop=lambda: True)
    assert pulled.fake.calls == [] and pulled.files() == before
    assert plan.read == () and plan.failed == (ANILIST, MAL)
    assert _note_codes(plan) == [(ANILIST, None, sync.NOTE_STOPPED),
                                 (MAL, None, sync.NOTE_STOPPED)]


def test_a_read_stopped_after_the_first_tracker_leaves_the_second_unread(pulled):
    plan = pulled.preview(stop=lambda: bool(pulled.fake.of(ANILIST)))
    assert plan.read == (ANILIST,) and plan.failed == (MAL,)
    assert pulled.fake.of(MAL) == []
    assert _note_codes(plan) == [(MAL, None, sync.NOTE_STOPPED)]


def test_a_read_stopped_before_the_chapter_count_read_leaves_anilist_out(every):
    fake = every.fake
    plan = every.preview(stop=lambda: any(c.kind == "list" for c in fake.of(ANILIST)))
    assert [c.kind for c in fake.of(ANILIST)] == ["viewer", "list"]
    assert ANILIST in plan.failed and fake.of(MAL) == []


# ── A chapter finished while a write is on the wire ─────────────────────

def _finish_during_save(lib, title, label, seen):
    """The reader finishing ``label`` while the provider has the write: the
    read set changes and the Qt thread's ``mark_finished`` runs, on the
    request's own call, so the interleaving is fixed."""
    def during(provider, kind):
        if kind == "save" and not seen:
            lib.state.mark_chapter_read(title, label)
            seen.append(sync.mark_finished(lib.config, lib.state, title, [label],
                                           now=NOW))
    return during


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_chapter_finished_during_the_write_stays_marked_and_goes_next(
        make_lib, provider):
    lib = make_lib(one(provider))
    lib.read("A", "5")
    lib.snap("A", provider, CURRENT[provider], 4)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], CURRENT[provider], 4)
    seen = []
    lib.fake.hook = _finish_during_save(lib, "A", "6", seen)
    [pair] = lib.drain().pairs
    # 5 was captured before the request and is what the provider confirms.
    assert (pair.outcome, pair.progress) == (sync.SENT, 5)
    assert [body(w) for w in lib.fake.writes()] == [update_body(provider, MID[provider], 5)]
    assert seen == [[provider]]  # the waiting mark was left as it was
    assert lib.state.trackers.get_snapshot("A", provider)["remote_progress"] == 5
    assert lib.state.library.get_progress("A") == 6
    mark = lib.pending("A", provider)
    assert mark is not None and mark["state"] == "pending"
    assert sync.overview(lib.config, lib.state)[provider].pending == 1
    # Saved with the drain: a restart finds it too.
    assert State(config_dir=lib.root).trackers.get_pending(
        "A", provider, MID[provider]) is not None
    # The next drain sends the newer chapter and then clears the mark.
    lib.fake.hook = None
    [pair] = lib.drain().pairs
    assert (pair.outcome, pair.progress) == (sync.SENT, 6)
    assert body(lib.fake.writes()[-1]) == update_body(provider, MID[provider], 6)
    assert lib.pending("A", provider) is None


@pytest.mark.parametrize("provider, mode, consent", [
    (MAL, "auto", None),        # the last chapter goes like any other there
    (ANILIST, "explicit", 5),   # confirmed for exactly that chapter
])
def test_a_chapter_above_the_total_finished_during_the_write_clears_the_mark(
        make_lib, provider, mode, consent):
    lib = make_lib(one(provider))
    lib.read("A", "5")
    lib.snap("A", provider, CURRENT[provider], 4, total=5)
    lib.mark("A", provider)
    lib.fake.add(provider, MID[provider], CURRENT[provider], 4, total=5)
    seen = []
    lib.fake.hook = _finish_during_save(lib, "A", "6", seen)
    complete = {("A", provider): consent} if consent else None
    [pair] = lib.drain(mode, complete=complete).pairs
    assert (pair.outcome, pair.progress, pair.at_total) == (sync.SENT, 5, True)
    assert lib.state.library.get_progress("A") == 6
    # 6 clamped to the total 5 is what the provider has: nothing is left.
    assert lib.pending("A", provider) is None
    lib.fake.hook = None
    calls = len(lib.fake.calls)
    assert lib.drain().pairs == ()
    assert len(lib.fake.calls) == calls


def test_a_last_chapter_finished_during_the_write_is_held_for_its_own_consent(make_lib):
    lib = make_lib(one(ANILIST))
    lib.read("A", "5")
    lib.snap("A", ANILIST, "CURRENT", 4, total=12)
    lib.mark("A", ANILIST)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 4, total=12)
    seen = []
    lib.fake.hook = _finish_during_save(lib, "A", "12", seen)
    # A consent for the chapter being written does not reach a newer one.
    [pair] = lib.drain("explicit", complete={("A", ANILIST): 5}).pairs
    assert (pair.outcome, pair.progress, pair.confirmed_last) == (sync.SENT, 5, False)
    assert lib.pending("A", ANILIST) is not None  # 12 is still to go
    lib.fake.hook = None
    # The automatic drain holds it; so does an explicit one with no consent
    # for 12, or with one for another chapter.
    for mode, complete in (("auto", None), ("explicit", None),
                           ("explicit", {("A", ANILIST): 11})):
        lib.mark("A", ANILIST)
        [pair] = lib.drain(mode, complete=complete).pairs
        assert (pair.outcome, pair.progress) == (sync.HELD_LAST, 12)
        assert len(lib.fake.writes()) == 1
        assert lib.pending("A", ANILIST) is None
    assert sync.overview(lib.config, lib.state)[ANILIST].ahead == 1
    # Only a consent bound to 12 sends it.
    lib.mark("A", ANILIST)
    [pair] = lib.drain("explicit", complete={("A", ANILIST): 12}).pairs
    assert (pair.outcome, pair.progress, pair.confirmed_last) == (sync.SENT, 12, True)
    assert body(lib.fake.writes()[-1]) == {"mediaId": MID[ANILIST], "progress": 12}
    assert lib.pending("A", ANILIST) is None
