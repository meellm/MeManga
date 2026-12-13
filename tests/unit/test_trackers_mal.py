"""MyAnimeList client: user, paged list, single entry, search, progress
update, and token refresh.

The session is faked at the requests boundary and returns real
``requests.Response`` objects shaped like the provider's documented and
observed answers. Tokens live in an in-memory keyring. No network, no
real account data or credentials.
"""

from __future__ import annotations

import io
import json
import logging
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga.trackers import anilist, http, mal, model, tokens
from memanga.trackers.http import (Budget, ProviderBlocked, RateLimiter,
                                   Transport)
from memanga.trackers.mal import MalClient
from memanga.trackers.model import (AuthRequired, MediaInfo, Permanent,
                                    RateLimited, RemoteEntry, Transient)
from memanga.trackers.tokens import Tokens, TokenStore

TOKEN = "mal-access-sentinel-7777"
TOKEN2 = "mal-access-sentinel-8888"
CLIENT_ID = "0123456789abcdef0123456789abcdef"
CID = "c" * 32
OLD = Tokens("old-access-sentinel-1111", "old-refresh-sentinel-2222")
NEW = Tokens("new-access-sentinel-3333", "new-refresh-sentinel-4444")
SECRETS = (TOKEN, TOKEN2, OLD.access, OLD.refresh, NEW.access, NEW.refresh)
LIST_PATH = "/v2/users/@me/mangalist"
SEARCH_PATH = "/v2/manga"
UPDATED = "2026-11-01T10:00:00+00:00"
UPDATED_TS = int(datetime(2026, 11, 1, 10, tzinfo=timezone.utc).timestamp())


class _SystemKeyringUsed(BaseException):
    pass


@pytest.fixture(autouse=True)
def _no_system_keyring(monkeypatch):
    def refuse():
        raise _SystemKeyringUsed("the system keyring was used")
    monkeypatch.setattr(tokens, "_system_keyring", refuse)


def reply(payload, status=200, headers=None):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict(headers or {"Content-Type": "application/json"})
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    resp.raw = io.BytesIO(body)
    return resp


class FakeSession:
    def __init__(self, *replies, log=None):
        self.replies = list(replies)
        self.calls = []
        self.log = log

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if self.log is not None:
            self.log.append(("request", method, url,
                             kwargs["headers"].get("Authorization")))
        return self.replies.pop(0)


class Clock:
    def __init__(self, now=1000.0, wall=1_700_000_000.0):
        self.now = now
        self.wall_offset = wall - now
        self.slept = []

    def __call__(self):
        return self.now

    def wall(self):
        return self.now + self.wall_offset

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class StaticTokens:
    def __init__(self):
        self.token = TOKEN
        self.calls = []

    def access_token(self, *, budget=None):
        self.calls.append("access")
        return self.token

    def refresh_after_rejection(self, rejected, *, budget=None):
        self.calls.append(("refresh", rejected))
        self.token = TOKEN2
        return self.token


class MemoryKeyring:
    def __init__(self, log):
        self.values = {}
        self.log = log

    def get_password(self, service, key):
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.log.append(("set", key))
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        if (service, key) not in self.values:
            raise RuntimeError("not there")
        del self.values[(service, key)]


def make_transport(session, clock=None, limiter=None):
    clock = clock or Clock()
    limiter = limiter or RateLimiter(clock=clock, wall=clock.wall)
    return Transport("mal", session=session, limiter=limiter, clock=clock,
                     sleep=clock.sleep)


def client(*replies, clock=None, limiter=None):
    session = FakeSession(*replies)
    tokens_ = StaticTokens()
    return MalClient(tokens_, transport=make_transport(session, clock, limiter)), session, tokens_


def connected(tmp_path, *replies, expires_at=None):
    """A client on a real token store and refresh, sharing one event log
    between the keyring and the session."""
    log = []
    keyring = MemoryKeyring(log)
    store = TokenStore(tmp_path, keyring=keyring)
    store.save("mal", CID, OLD)
    log.clear()
    session = FakeSession(*replies, log=log)
    transport = make_transport(session)
    refreshing = mal.mal_tokens(store, CID, CLIENT_ID, transport=transport,
                                expires_at=expires_at)
    return MalClient(refreshing, transport=transport), session, store, keyring, log


def status(progress=3, *, state="reading", rereading=False, **extra):
    return {"status": state, "num_chapters_read": progress, "is_rereading": rereading,
            "num_volumes_read": 0, "score": 0, "updated_at": UPDATED, **extra}


def row(media_id, *, chapters=0, **list_status):
    return {"node": {"id": media_id, "title": f"Series {media_id}",
                     "num_chapters": chapters},
            "list_status": status(**list_status)}


def next_link(offset, path=LIST_PATH, extra="&limit=1000&nsfw=true&fields=list_status"):
    return f"https://api.myanimelist.net{path}?offset={offset}{extra}"


def page(rows, link=None):
    return reply({"data": rows, "paging": {"next": link} if link else {}})


def grant(access=NEW.access, refresh=NEW.refresh, expires_in=2592000, **extra):
    body = {"token_type": "Bearer", "expires_in": expires_in,
            "access_token": access, "refresh_token": refresh, **extra}
    return reply({k: v for k, v in body.items() if v is not None})


def query(call):
    return parse_qs(urlsplit(call["url"]).query)


def hit(media_id, title="Title", **node):
    return {"node": {"id": media_id, "title": title, **node}}


def hits(*rows):
    return reply({"data": list(rows), "paging": {}})


def assert_secret_free(text):
    for secret in SECRETS:
        assert secret not in text


USER = {"id": 41, "name": "reader", "birthday": "2000-01-01", "location": "Somewhere",
        "joined_at": "2020-01-01T00:00:00+00:00"}

OPERATIONS = {
    "user": (lambda c: c.user(), lambda: reply(USER)),
    "list": (lambda c: c.manga_list(), lambda: page([row(5)])),
    "entry": (lambda c: c.entry(5), lambda: reply({"id": 5, "my_list_status": status()})),
    "search": (lambda c: c.search_manga("one"), lambda: hits(hit(5))),
    "save": (lambda c: c.save_progress(5, 4), lambda: reply(status(4))),
}


# ── Shared shapes ───────────────────────────────────────────────────────

def test_both_clients_share_the_result_shapes():
    for name in ("Account", "MediaInfo", "ListItem", "MangaList"):
        assert getattr(anilist, name) is getattr(model, name)
        assert getattr(mal, name) is getattr(model, name)


# ── User ────────────────────────────────────────────────────────────────

def test_user_keeps_only_id_and_name_and_sends_the_token_as_bearer():
    c, session, _ = client(reply(USER))
    assert TOKEN not in repr(c)
    account = c.user()
    assert account == model.Account(id=41, name="reader")
    call = session.calls[0]
    assert (call["method"], call["url"]) == ("GET", f"{mal.API_URL}/users/@me")
    assert call["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert call["json"] is None and "data" not in call


@pytest.mark.parametrize("user", [{"id": "41", "name": "reader"}, {"id": 41, "name": ""},
                                  {"id": 41}, {"id": True, "name": "reader"},
                                  {"id": 41, "name": "bad\nname"}])
def test_user_with_bad_fields_fails(user):
    c, _, _ = client(reply(user))
    with pytest.raises(Permanent):
        c.user()


# ── List ────────────────────────────────────────────────────────────────

def test_list_reads_every_page_with_nsfw_and_keeps_each_series_once():
    c, session, _ = client(page([row(5), row(6)], next_link(2)),
                           page([row(6), row(7)]))
    result = c.manga_list()
    assert [item.entry.media_id for item in result.items] == [5, 6, 7]
    assert result.possibly_truncated is False
    assert len(session.calls) == 2
    for call, offset in zip(session.calls, ("0", "2")):
        assert urlsplit(call["url"]).path == LIST_PATH
        params = query(call)
        assert params["nsfw"] == ["true"]
        assert params["limit"] == [str(mal.PAGE_LIMIT)]
        assert params["offset"] == [offset]
        assert params["fields"] == [mal._LIST_FIELDS]


def test_only_the_offset_of_the_next_link_is_used():
    link = next_link(1000, "/v2/users/reader_1/mangalist", "&nsfw=false&fields=x&limit=1")
    c, session, _ = client(page([row(5)], link), page([row(6)]))
    c.manga_list()
    second = session.calls[1]
    assert urlsplit(second["url"]).netloc == "api.myanimelist.net"
    assert urlsplit(second["url"]).path == LIST_PATH
    assert query(second) == {"limit": ["1000"], "offset": ["1000"], "nsfw": ["true"],
                             "fields": [mal._LIST_FIELDS]}


@pytest.mark.parametrize("link", [
    "http://api.myanimelist.net/v2/users/@me/mangalist?offset=2",
    "https://evil.example/v2/users/@me/mangalist?offset=2",
    "https://api.myanimelist.net.evil.example/v2/users/@me/mangalist?offset=2",
    "https://user:pw@api.myanimelist.net/v2/users/@me/mangalist?offset=2",
    "https://api.myanimelist.net:8443/v2/users/@me/mangalist?offset=2",
    "https://api.myanimelist.net/v2/manga/1?offset=2",
    "https://api.myanimelist.net/v2/users/@me/animelist?offset=2",
    "https://api.myanimelist.net/v2/users/../mangalist?offset=2",
    "https://api.myanimelist.net/v2/users/@me/mangalist?limit=2",
    "https://api.myanimelist.net/v2/users/@me/mangalist?offset=0",
    "https://api.myanimelist.net/v2/users/@me/mangalist?offset=-2",
    "https://api.myanimelist.net/v2/users/@me/mangalist?offset=2&offset=4",
    "https://api.myanimelist.net/v2/users/@me/mangalist?offset=2#more",
    "https://api.myanimelist.net/v2/users/@me/mangalist?offset=2 ",
    "/v2/users/@me/mangalist?offset=2",
    123,
])
def test_a_next_link_elsewhere_stops_the_read(link):
    c, session, _ = client(page([row(5)], link), page([row(6)]))
    with pytest.raises(Permanent):
        c.manga_list()
    assert len(session.calls) == 1


def test_a_next_link_more_than_one_page_ahead_stops_the_read():
    c, session, _ = client(page([row(5)], next_link(mal.PAGE_LIMIT + 1)), page([row(6)]))
    with pytest.raises(Permanent):
        c.manga_list()
    assert len(session.calls) == 1


def test_the_step_limit_follows_the_page_size(monkeypatch):
    monkeypatch.setattr(mal, "PAGE_LIMIT", 2)
    c, session, _ = client(page([row(5), row(6)], next_link(3)), page([row(7)]))
    with pytest.raises(Permanent):
        c.manga_list()
    assert len(session.calls) == 1


@pytest.mark.parametrize("step", [1, 2, mal.PAGE_LIMIT])
def test_a_next_link_up_to_one_page_ahead_is_followed(step):
    c, session, _ = client(page([row(5), row(6)], next_link(step)),
                           page([row(6), row(7)]))
    result = c.manga_list()
    assert [item.entry.media_id for item in result.items] == [5, 6, 7]
    assert query(session.calls[1])["offset"] == [str(step)]


def test_list_that_changes_between_pages_is_transient():
    c, _, _ = client(page([row(5), row(6)], next_link(2)),
                     page([row(6, progress=9)]))
    with pytest.raises(Transient):
        c.manga_list()


def test_failing_later_page_returns_nothing():
    c, _, _ = client(page([row(5)], next_link(2)), reply(b"", 500))
    with pytest.raises(Transient):
        c.manga_list()


def test_list_that_never_ends_is_refused():
    c, session, _ = client(page([row(5)], next_link(2)), page([row(6)], next_link(4)))
    with pytest.raises(Permanent):
        c.manga_list(max_pages=2)
    assert len(session.calls) == 2


def test_list_fields_fill_the_shared_shapes():
    raw = row(5, chapters=0, progress=12, rereading=True)
    raw["node"].update(
        title="Main", media_type="light_novel",
        alternative_titles={"en": "English", "ja": "日本語", "synonyms": ["Main", "Alt"]},
        main_picture={"medium": "https://cdn.example/m.jpg",
                      "large": "https://cdn.example/l.jpg"})
    plain = row(6)
    plain["node"]["main_picture"] = {"medium": "https://cdn.example/m6.jpg",
                                     "large": "http://cdn.example/l6.jpg"}
    c, _, _ = client(page([raw, plain]))
    first, second = c.manga_list().items
    assert first.entry == RemoteEntry(provider="mal", media_id=5, status="reading",
                                      progress=12, total=0, repeating=True,
                                      updated_at=UPDATED_TS, entry_id=None)
    assert first.media == model.MediaInfo(titles=("Main", "English", "日本語"),
                                          synonyms=("Alt",), mal_id=None,
                                          format="light_novel", is_adult=None,
                                          cover_url="https://cdn.example/l.jpg")
    assert second.media.cover_url == "https://cdn.example/m6.jpg"
    assert second.entry.total == 0


def _broken(change):
    raw = row(5)
    change(raw)
    return raw


MALFORMED_ROWS = {
    "progress text": lambda r: r["list_status"].update(num_chapters_read="3"),
    "progress negative": lambda r: r["list_status"].update(num_chapters_read=-1),
    "progress null": lambda r: r["list_status"].update(num_chapters_read=None),
    "progress bool": lambda r: r["list_status"].update(num_chapters_read=True),
    "progress float": lambda r: r["list_status"].update(num_chapters_read=3.0),
    "rereading text": lambda r: r["list_status"].update(is_rereading="false"),
    "rereading missing": lambda r: r["list_status"].pop("is_rereading"),
    "status odd": lambda r: r["list_status"].update(status="Reading!"),
    "status missing": lambda r: r["list_status"].pop("status"),
    "updated not a time": lambda r: r["list_status"].update(updated_at="yesterday"),
    "updated without zone": lambda r: r["list_status"].update(updated_at="2026-11-01T10:00:00"),
    "id text": lambda r: r["node"].update(id="5"),
    "id bool": lambda r: r["node"].update(id=True),
    "id zero": lambda r: r["node"].update(id=0),
    "chapters text": lambda r: r["node"].update(num_chapters="12"),
    "title not text": lambda r: r["node"].update(title=5),
    "synonyms not a list": lambda r: r["node"].update(alternative_titles={"synonyms": "Alt"}),
    "media type odd": lambda r: r["node"].update(media_type="Light Novel"),
    "no list status": lambda r: r.pop("list_status"),
    "list status not an object": lambda r: r.update(list_status="reading"),
}


@pytest.mark.parametrize("name", MALFORMED_ROWS)
def test_malformed_list_rows_fail_closed(name):
    c, _, _ = client(page([row(4), _broken(MALFORMED_ROWS[name])]))
    with pytest.raises(Permanent):
        c.manga_list()


@pytest.mark.parametrize("body", [{"data": {}, "paging": {}}, {"data": [row(5)]},
                                  {"data": [row(5)], "paging": []}, {"data": [None]}])
def test_malformed_list_pages_fail_closed(body):
    c, _, _ = client(reply(body))
    with pytest.raises(Permanent):
        c.manga_list()


# ── Single entry ────────────────────────────────────────────────────────

@pytest.mark.parametrize("body", [{"id": 5, "num_chapters": 147},
                                  {"id": 5, "num_chapters": 147, "my_list_status": None}])
def test_entry_not_on_the_list_is_absent(body):
    c, session, _ = client(reply(body))
    assert c.entry(5) is None
    call = session.calls[0]
    assert urlsplit(call["url"]).path == "/v2/manga/5"
    assert query(call) == {"fields": ["my_list_status,num_chapters"]}


def test_entry_404_is_a_bad_link_not_absence():
    c, _, _ = client(reply({"error": "not_found", "message": "x"}, 404))
    with pytest.raises(Permanent) as info:
        c.entry(5)
    assert "not found" in str(info.value)


def test_entry_present():
    c, _, _ = client(reply({"id": 5, "num_chapters": 147,
                            "my_list_status": status(40, state="on_hold")}))
    assert c.entry(5) == RemoteEntry(provider="mal", media_id=5, status="on_hold",
                                     progress=40, total=147, repeating=False,
                                     updated_at=UPDATED_TS)


@pytest.mark.parametrize("body", [
    {"id": 6, "my_list_status": status()},
    {"my_list_status": status()},
    {"id": 5, "my_list_status": "reading"},
    {"id": 5, "my_list_status": {"status": "reading"}},
    {"id": 5, "num_chapters": -1, "my_list_status": status()},
])
def test_malformed_or_foreign_entry_fails(body):
    c, _, _ = client(reply(body))
    with pytest.raises(Permanent):
        c.entry(5)


# ── Search ──────────────────────────────────────────────────────────────

def test_search_sends_one_request_with_the_text_limit_and_nsfw():
    c, session, tokens_ = client(hits())
    assert c.search_manga("  one\tpiece\n ", limit=5) == []
    [call] = session.calls
    assert call["method"] == "GET"
    parts = urlsplit(call["url"])
    assert parts.hostname == "api.myanimelist.net"
    assert parts.path == SEARCH_PATH
    assert query(call) == {
        "q": ["one piece"], "limit": ["5"], "nsfw": ["true"],
        "fields": ["alternative_titles,media_type,num_chapters,main_picture"]}
    assert call["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert tokens_.calls == ["access"]


def test_search_fills_the_shared_shape():
    c, _, _ = client(hits(hit(
        13, "One Piece", media_type="manga", num_chapters=1100,
        alternative_titles={"en": "One Piece", "ja": "ワンピース",
                            "synonyms": ["OP", "One Piece"]},
        main_picture={"medium": "https://cdn.example/m.jpg",
                      "large": "https://cdn.example/l.jpg"})))
    assert c.search_manga("one piece") == [MediaInfo(
        titles=("One Piece", "ワンピース"), synonyms=("OP",), mal_id=None,
        format="manga", is_adult=None, cover_url="https://cdn.example/l.jpg",
        media_id=13, total=1100)]


def test_search_keeps_the_order_and_shows_the_format():
    c, _, _ = client(hits(hit(1, media_type="manga"),
                          hit(2, media_type="light_novel", num_chapters=0),
                          hit(3, media_type="one_shot", num_chapters=1),
                          hit(4, media_type="manhwa"),
                          hit(5)))
    result = c.search_manga("title")
    # 0 and a missing count are both unknown.
    assert [(m.media_id, m.format, m.total) for m in result] == [
        (1, "manga", None), (2, "light_novel", None), (3, "one_shot", 1),
        (4, "manhwa", None), (5, None, None)]


@pytest.mark.parametrize("text", ["", "   ", "\t\n", "\x00\x1f", "a", "ab", " ab ",
                                  "a\x00", "a \n"])
def test_search_of_a_short_text_makes_no_request(text):
    c, session, tokens_ = client()
    assert c.search_manga(text) == []
    assert session.calls == []
    assert tokens_.calls == []


@pytest.mark.parametrize("text, sent", [("abc", "abc"), (" a  b ", "a b"),
                                        ("呪術廻", "呪術廻")])
def test_search_sends_a_text_of_three_characters(text, sent):
    c, session, _ = client(hits())
    c.search_manga(text)
    [call] = session.calls
    assert query(call)["q"] == [sent]


@pytest.mark.parametrize("limit, sent", [(0, "1"), (-3, "1"), (1, "1"), (100, "100"),
                                         (500, "100")])
def test_search_limit_is_brought_into_range(limit, sent):
    c, session, _ = client(hits())
    c.search_manga("one", limit=limit)
    assert query(session.calls[0])["limit"] == [sent]


def test_search_default_limit_is_ten_and_cuts_a_longer_answer():
    c, session, _ = client(hits(*[hit(i) for i in range(1, 13)]))
    result = c.search_manga("title")
    assert query(session.calls[0])["limit"] == ["10"]
    assert len(result) == 10
    assert result[-1].media_id == 10


@pytest.mark.parametrize("call", [
    lambda c: c.search_manga(None),
    lambda c: c.search_manga(5),
    lambda c: c.search_manga("one", limit=True),
    lambda c: c.search_manga("one", limit="5"),
    lambda c: c.search_manga("one", limit=2.0),
    # Checked before the short-text rule.
    lambda c: c.search_manga("a", limit="5"),
])
def test_search_refuses_bad_arguments_before_a_request(call):
    c, session, _ = client()
    with pytest.raises(ValueError):
        call(c)
    assert session.calls == []


def test_search_cuts_a_long_text():
    c, session, _ = client(hits())
    c.search_manga("a" * 300)
    assert query(session.calls[0])["q"] == ["a" * 64]


@pytest.mark.parametrize("answer", [
    lambda: reply({}),
    lambda: reply({"data": None}),
    lambda: reply({"data": {}}),
    lambda: hits(None),
    lambda: hits("x"),
    lambda: hits({}),
    lambda: hits({"node": None}),
    lambda: hits({"node": {"title": "T"}}),
    lambda: hits(hit(0)),
    lambda: hits(hit(True)),
    lambda: hits(hit("5")),
    lambda: hits(hit(5, num_chapters=-1)),
    lambda: hits(hit(5, num_chapters="12")),
    lambda: hits(hit(5, num_chapters=True)),
    lambda: hits(hit(5, title=5)),
    lambda: hits(hit(5, alternative_titles={"synonyms": "Alt"})),
    lambda: hits(hit(5, alternative_titles="x")),
    lambda: hits(hit(5, media_type="Light Novel")),
    lambda: hits(hit(5, main_picture="x")),
    # A good row followed by a bad one: no partial result.
    lambda: hits(hit(1), hit(0)),
])
def test_search_fails_closed_on_a_malformed_answer(answer):
    c, _, _ = client(answer())
    with pytest.raises(Permanent):
        c.search_manga("one")


def test_search_skips_untitled_and_repeated_series():
    c, _, _ = client(hits(hit(1, "A"), hit(2, None), hit(1, "A again"), hit(3, "C")))
    result = c.search_manga("title")
    assert [(m.media_id, m.titles) for m in result] == [(1, ("A",)), (3, ("C",))]


def test_search_keeps_a_series_with_an_unusable_cover():
    c, _, _ = client(hits(hit(1, main_picture={"medium": "http://cdn.example/m.jpg"})))
    [result] = c.search_manga("title")
    assert result.media_id == 1
    assert result.cover_url is None


@pytest.mark.parametrize("body", [
    {"data": [hit(1)]},
    {"data": [hit(1)], "paging": {"next": "https://evil.example/x"}},
], ids=["no-paging", "foreign-next"])
def test_search_does_not_read_the_paging(body):
    c, session, _ = client(reply(body))
    assert [m.media_id for m in c.search_manga("title")] == [1]
    assert len(session.calls) == 1


def test_search_404_is_permanent():
    c, session, _ = client(reply({"error": "not_found"}, 404))
    with pytest.raises(Permanent):
        c.search_manga("one")
    assert len(session.calls) == 1


def test_search_refused_text_names_the_code_only():
    c, _, _ = client(reply({"message": "invalid q", "error": "bad_request"}, 400))
    with pytest.raises(Permanent) as info:
        c.search_manga("one")
    assert "bad_request" in str(info.value)
    assert "invalid q" not in str(info.value)


def test_search_rate_limit_is_not_retried():
    c, session, tokens_ = client(reply(b"", 429, {"Retry-After": "30"}))
    with pytest.raises(RateLimited) as info:
        c.search_manga("one")
    assert info.value.retry_after == 30
    assert len(session.calls) == 1
    assert tokens_.calls == ["access"]


# ── Progress update ─────────────────────────────────────────────────────

SAVED = status(4, score=7, priority=0, num_times_reread=0, reread_value=0, tags=[],
               comments="")


def test_progress_update_sends_only_progress():
    c, session, _ = client(reply(SAVED))
    saved = c.save_progress(5, 4)
    call = session.calls[0]
    assert (call["method"], call["url"]) == ("PATCH", f"{mal.API_URL}/manga/5/my_list_status")
    assert call["data"] == {"num_chapters_read": "4"}
    assert call["json"] is None
    assert saved == RemoteEntry(provider="mal", media_id=5, status="reading", progress=4,
                                total=None, repeating=False, updated_at=UPDATED_TS)


@pytest.mark.parametrize("state", mal.WRITE_STATUSES)
def test_progress_update_with_status(state):
    c, session, _ = client(reply(status(4, state=state)))
    c.save_progress(5, 4, status=state)
    assert session.calls[0]["data"] == {"num_chapters_read": "4", "status": state}


@pytest.mark.parametrize("sent, answered", [("reading", "completed"),
                                            ("reading", "on_hold")])
def test_progress_update_answer_must_hold_the_status_sent(sent, answered):
    c, _, _ = client(reply(status(4, state=answered)))
    with pytest.raises(Permanent) as info:
        c.save_progress(5, 4, status=sent)
    assert "status" in str(info.value)


@pytest.mark.parametrize("answered", ["reading", "completed", "on_hold", "dropped",
                                      "plan_to_read"])
def test_progress_update_without_status_accepts_any_status(answered):
    c, session, _ = client(reply(status(4, state=answered)))
    assert c.save_progress(5, 4).status == answered
    assert session.calls[0]["data"] == {"num_chapters_read": "4"}


@pytest.mark.parametrize("kwargs", [
    {"media_id": 5, "progress": 4, "status": "dropped"},
    {"media_id": 5, "progress": 4, "status": "plan_to_read"},
    {"media_id": 5, "progress": 4, "status": "completed"},
    {"media_id": 5, "progress": -1},
    {"media_id": 5, "progress": 100_000},
    {"media_id": 5, "progress": True},
    {"media_id": 0, "progress": 4},
])
def test_progress_update_refuses_what_is_never_written(kwargs):
    c, session, tokens_ = client()
    with pytest.raises(ValueError):
        c.save_progress(**kwargs)
    assert session.calls == [] and tokens_.calls == []


@pytest.mark.parametrize("answer", [status(5), {**status(4), "id": 6},
                                    {"num_chapters_read": 4}])
def test_progress_update_answer_must_match_the_request(answer):
    c, _, _ = client(reply(answer))
    with pytest.raises(Permanent):
        c.save_progress(5, 4)


# ── Error classification ────────────────────────────────────────────────

@pytest.mark.parametrize("operation", OPERATIONS)
@pytest.mark.parametrize("answer", [lambda: reply({"error": "forbidden"}, 403),
                                    lambda: reply(b"<html>DoS</html>", 403)],
                         ids=["json", "html"])
def test_403_is_provider_back_off_not_auth(operation, answer):
    c, session, tokens_ = client(answer())
    with pytest.raises(ProviderBlocked):
        OPERATIONS[operation][0](c)
    assert len(session.calls) == 1 and tokens_.calls == ["access"]


@pytest.mark.parametrize("operation", OPERATIONS)
def test_400_is_permanent_with_the_code_only(operation):
    c, _, tokens_ = client(reply({"error": "invalid_parameters", "message": TOKEN}, 400))
    with pytest.raises(Permanent) as info:
        OPERATIONS[operation][0](c)
    assert "invalid_parameters" in str(info.value)
    assert_secret_free(str(info.value))
    assert tokens_.calls == ["access"]


@pytest.mark.parametrize("operation", OPERATIONS)
@pytest.mark.parametrize("rejection", [
    lambda: reply({"error": "invalid_token"}, 401,
                  {"WWW-Authenticate": 'Bearer error="invalid_token"'}),
    lambda: reply(b"", 401),
], ids=["json", "empty"])
def test_401_refreshes_once_and_repeats_once(operation, rejection):
    run, success = OPERATIONS[operation]
    c, session, tokens_ = client(rejection(), success())
    run(c)
    assert tokens_.calls == ["access", ("refresh", TOKEN)]
    assert [call["headers"]["Authorization"] for call in session.calls] == [
        f"Bearer {TOKEN}", f"Bearer {TOKEN2}"]
    assert session.calls[0]["url"] == session.calls[1]["url"]


@pytest.mark.parametrize("operation", OPERATIONS)
def test_second_401_means_connect_again(operation):
    c, session, tokens_ = client(reply({"error": "invalid_token"}, 401),
                                 reply({"error": "invalid_token"}, 401))
    with pytest.raises(AuthRequired):
        OPERATIONS[operation][0](c)
    assert len(session.calls) == 2
    assert tokens_.calls == ["access", ("refresh", TOKEN)]


@pytest.mark.parametrize("operation", OPERATIONS)
def test_5xx_is_transient_without_refresh(operation):
    c, _, tokens_ = client(reply(b"", 503))
    with pytest.raises(Transient):
        OPERATIONS[operation][0](c)
    assert tokens_.calls == ["access"]


# ── Pacing ──────────────────────────────────────────────────────────────

def test_requests_are_spaced_and_a_no_wait_budget_never_sleeps():
    clock = Clock()
    limiter = RateLimiter(clock=clock, wall=clock.wall, min_interval=1.0)
    c, session, _ = client(reply(USER), reply(USER), clock=clock, limiter=limiter)
    c.user()
    with pytest.raises(RateLimited):
        c.user(budget=Budget(max_wait=0, clock=clock))
    assert len(session.calls) == 1 and clock.slept == []
    c.user()
    assert clock.slept == [pytest.approx(1.0)]
    assert len(session.calls) == 2


def test_mal_requests_are_a_second_apart_by_default():
    assert http.MIN_INTERVAL["mal"] == 1.0
    assert http.shared_limiter("mal")._min_interval == 1.0
    assert http.shared_limiter("anilist")._min_interval == 0.0


# ── Refresh through the token store ─────────────────────────────────────

def test_rotated_tokens_are_stored_before_the_request_is_repeated(tmp_path):
    c, session, store, _, log = connected(
        tmp_path, reply({"error": "invalid_token"}, 401), grant(), reply(USER))
    assert c.user().id == 41
    requests_ = [entry for entry in log if entry[0] == "request"]
    assert [(method, url) for _r, method, url, _a in requests_] == [
        ("GET", f"{mal.API_URL}/users/@me"), ("POST", mal.TOKEN_URL),
        ("GET", f"{mal.API_URL}/users/@me")]
    assert requests_[0][3] == f"Bearer {OLD.access}"
    assert requests_[1][3] is None
    assert requests_[2][3] == f"Bearer {NEW.access}"
    stored = [entry for entry in log if entry[0] == "set"]
    assert [key.rsplit(":", 1)[1] for _s, key in stored] == ["refresh", "access"]
    assert log.index(stored[-1]) < log.index(requests_[2])
    assert store.load("mal", CID) == NEW
    token_call = session.calls[1]
    assert token_call["data"] == {"client_id": CLIENT_ID, "grant_type": "refresh_token",
                                  "refresh_token": OLD.refresh}
    assert "client_secret" not in token_call["data"]


def test_expired_token_is_refreshed_before_the_first_request(tmp_path):
    c, _, store, _, log = connected(tmp_path, grant(), reply(USER), expires_at=1.0)
    c.user()
    requests_ = [entry for entry in log if entry[0] == "request"]
    assert [url for _r, _m, url, _a in requests_] == [mal.TOKEN_URL, f"{mal.API_URL}/users/@me"]
    assert requests_[1][3] == f"Bearer {NEW.access}"
    assert store.load("mal", CID) == NEW


@pytest.mark.parametrize("answer, error", [
    (lambda: reply({"error": "invalid_grant", "message": OLD.refresh}, 400), AuthRequired),
    (lambda: reply({"error": "invalid_client"}, 401), AuthRequired),
    (lambda: reply(b"", 401), AuthRequired),
    (lambda: reply({"error": "invalid_request", "message": OLD.refresh}, 400), Permanent),
    (lambda: reply({"error": "forbidden"}, 403), ProviderBlocked),
    (lambda: reply(b"", 502), Transient),
    (lambda: grant(access=None), Permanent),
    (lambda: grant(token_type="mac"), Permanent),
    (lambda: grant(refresh="two words"), Permanent),
])
def test_failed_refresh_keeps_the_stored_tokens(tmp_path, answer, error):
    c, session, store, keyring, _ = connected(
        tmp_path, reply({"error": "invalid_token"}, 401), answer())
    before = dict(keyring.values)
    with pytest.raises(error) as info:
        c.user()
    assert keyring.values == before
    assert store.load("mal", CID) == OLD
    assert len(session.calls) == 2  # the request is not repeated
    assert_secret_free(str(info.value))


@pytest.mark.parametrize("expires_in", [0, -5, "3600", True, 3600.5,
                                        mal._MAX_EXPIRES_IN + 1, None])
def test_unusable_expiry_is_unknown_and_the_tokens_are_kept(expires_in):
    session = FakeSession(grant(expires_in=expires_in))
    result = mal.refresh_grant(CLIENT_ID, OLD.refresh, transport=make_transport(session))
    assert result.expires_in is None
    assert result.tokens == NEW


def test_unusable_expiry_still_stores_the_rotated_tokens(tmp_path):
    c, _, store, _, _ = connected(tmp_path, reply({"error": "invalid_token"}, 401),
                                  grant(expires_in="soon"), reply(USER))
    assert c.user().id == 41
    assert store.load("mal", CID) == NEW
    assert c._tokens.expires_at is None


def test_a_grant_that_cannot_be_saved_is_dropped_and_refreshed_once_more(
        tmp_path, monkeypatch):
    class AccessUnwritable(MemoryKeyring):
        def set_password(self, service, key, value):
            if key.endswith(":access") and value != OLD.access:
                raise RuntimeError(f"backend detail {value}")
            super().set_password(service, key, value)

    def no_file(*args, **kwargs):
        raise OSError(13, "Permission denied")

    log = []
    keyring = AccessUnwritable(log)
    store = TokenStore(tmp_path, keyring=keyring)
    store.save("mal", CID, OLD)
    monkeypatch.setattr(tokens, "atomic_write_text", no_file)
    session = FakeSession(grant(), reply({"error": "invalid_grant"}, 400), log=log)
    transport = make_transport(session)
    refreshing = mal.mal_tokens(store, CID, CLIENT_ID, transport=transport,
                                expires_at=1.0)
    c = MalClient(refreshing, transport=transport)

    with pytest.raises(tokens.TokenStoreError) as info:
        c.user()
    assert "connect again" in str(info.value)
    assert_secret_free(str(info.value))
    assert refreshing.expires_at == 1.0
    assert [call["url"] for call in session.calls] == [mal.TOKEN_URL]
    # The verified new refresh token stays beside the previous access token.
    assert store.load("mal", CID) == Tokens(OLD.access, NEW.refresh)

    with pytest.raises(AuthRequired):
        c.user()
    assert [call["url"] for call in session.calls] == [mal.TOKEN_URL, mal.TOKEN_URL]
    assert session.calls[1]["data"]["refresh_token"] == NEW.refresh
    sent = [entry[3] for entry in log if entry[0] == "request"]
    assert f"Bearer {NEW.access}" not in sent


def test_other_400_names_its_code(tmp_path):
    c, _, _, _, _ = connected(tmp_path, reply({"error": "invalid_token"}, 401),
                              reply({"error": "invalid_request"}, 400))
    with pytest.raises(Permanent) as info:
        c.user()
    assert "invalid_request" in str(info.value)


def test_nothing_secret_is_logged(tmp_path, caplog):
    c, _, _, _, _ = connected(tmp_path, reply({"error": "invalid_token"}, 401),
                              grant(), reply({"error": "x", "message": NEW.access}, 400))
    with caplog.at_level(logging.DEBUG, logger="memanga"):
        with pytest.raises(Permanent):
            c.user()
    assert caplog.records
    assert_secret_free(caplog.text)
    assert "Authorization" not in caplog.text


@pytest.mark.parametrize("client_id", ["", "has space", None])
def test_refresh_needs_a_client_id(client_id):
    session = FakeSession()
    with pytest.raises(ValueError):
        mal.refresh_grant(client_id, OLD.refresh, transport=make_transport(session))
    assert session.calls == []


# ── Authorization code exchange (sign-in) ───────────────────────────────

AUTH_CODE = "def502authcodesentinel01234"
VERIFIER = "v" * 86
REDIRECT = "http://localhost:38917/oauth/callback"


def exchange(*replies):
    session = FakeSession(*replies)
    return session, (lambda: mal.exchange_code(
        CLIENT_ID, AUTH_CODE, VERIFIER, REDIRECT, transport=make_transport(session)))


def test_code_exchange_sends_exactly_the_documented_form():
    session, run = exchange(grant())
    result = run()
    assert result.tokens == NEW and result.expires_in == 2592000
    call, = session.calls
    assert (call["method"], call["url"]) == ("POST", mal.TOKEN_URL)
    assert call["data"] == {"client_id": CLIENT_ID, "grant_type": "authorization_code",
                            "code": AUTH_CODE, "code_verifier": VERIFIER,
                            "redirect_uri": REDIRECT}
    assert "Authorization" not in call["headers"]
    assert call["allow_redirects"] is False


@pytest.mark.parametrize("answer", [
    reply({"error": "invalid_grant", "message": "bad"}, 400),
    reply({"error": "invalid_client"}, 401),
    reply(b"", 401),
])
def test_refused_code_is_a_fixed_message(answer):
    session, run = exchange(answer)
    with pytest.raises(AuthRequired) as info:
        run()
    assert str(info.value) == "MyAnimeList did not accept the sign-in. Start again."
    assert AUTH_CODE not in str(info.value) and len(session.calls) == 1


@pytest.mark.parametrize("answer, error, detail", [
    (reply({"error": "invalid_request"}, 400), Permanent, "invalid_request"),
    (reply({}, 503), Transient, "HTTP 503"),
    (reply({"error": "x"}, 403), http.ProviderBlocked, "HTTP 403"),
    (grant(refresh=None), Permanent, "no refresh token"),
    (grant(token_type="mac"), Permanent, "unexpected"),
])
def test_other_exchange_failures_keep_their_class(answer, error, detail):
    session, run = exchange(answer)
    with pytest.raises(error) as info:
        run()
    assert "could not complete the MyAnimeList sign-in" in str(info.value)
    assert detail in str(info.value)
    assert_secret_free(str(info.value))
    assert AUTH_CODE not in str(info.value) and VERIFIER not in str(info.value)


@pytest.mark.parametrize("args", [
    ("", AUTH_CODE, VERIFIER, REDIRECT),
    (CLIENT_ID, "", VERIFIER, REDIRECT),
    (CLIENT_ID, "has space", VERIFIER, REDIRECT),
    (CLIENT_ID, AUTH_CODE, "short", REDIRECT),
    (CLIENT_ID, AUTH_CODE, VERIFIER, ""),
])
def test_code_exchange_checks_its_input_before_sending(args):
    session = FakeSession()
    with pytest.raises(ValueError):
        mal.exchange_code(*args, transport=make_transport(session))
    assert session.calls == []


def test_code_and_verifier_are_registered_as_secrets():
    from memanga.output import redact
    _, run = exchange(grant())
    run()
    assert AUTH_CODE not in redact(f"x {AUTH_CODE} {VERIFIER}")
    assert VERIFIER not in redact(f"x {AUTH_CODE} {VERIFIER}")


# ── Token endpoint refusals about the connection ──────────────

@pytest.mark.parametrize("answer", [
    lambda: reply({"error": "invalid_client"}, 400),
    lambda: reply({"error": "unauthorized_client"}, 400),
    lambda: reply({"message": "no code"}, 400),
    lambda: grant(access=None),
    lambda: grant(token_type="mac"),
])
def test_a_refusal_not_about_the_grant_is_a_sign_in_problem(answer):
    session = FakeSession(answer())
    with pytest.raises(model.SignInProblem) as info:
        mal.refresh_grant(CLIENT_ID, OLD.refresh, transport=make_transport(session))
    assert isinstance(info.value, Permanent)  # still a Permanent for older callers
    assert_secret_free(str(info.value))


@pytest.mark.parametrize("answer, error", [
    (lambda: reply({"error": "invalid_grant"}, 400), AuthRequired),
    (lambda: reply({"error": "invalid_client"}, 401), AuthRequired),
    (lambda: reply({"error": "forbidden"}, 403), ProviderBlocked),
])
def test_grant_and_service_refusals_are_not_sign_in_problems(answer, error):
    session = FakeSession(answer())
    with pytest.raises(error) as info:
        mal.refresh_grant(CLIENT_ID, OLD.refresh, transport=make_transport(session))
    assert not isinstance(info.value, model.SignInProblem)


def test_a_sign_in_problem_during_a_request_keeps_the_stored_tokens(tmp_path):
    c, session, store, keyring, _ = connected(
        tmp_path, reply({"error": "invalid_token"}, 401), reply({"error": "invalid_client"}, 400))
    before = dict(keyring.values)
    with pytest.raises(model.SignInProblem):
        c.user()
    assert keyring.values == before and store.load("mal", CID) == OLD
    assert len(session.calls) == 2


def test_a_code_exchange_refusal_keeps_the_sign_in_problem_class():
    session, run = exchange(reply({"error": "invalid_client"}, 400))
    with pytest.raises(model.SignInProblem) as info:
        run()
    assert "could not complete the MyAnimeList sign-in" in str(info.value)
