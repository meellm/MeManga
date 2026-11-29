"""AniList client: viewer, chunked list, single entry, progress update.

The session is faked at the requests boundary and returns real
``requests.Response`` objects shaped like the provider's documented and
observed answers. No network, no real account data.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import re

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga.trackers import anilist
from memanga.trackers.anilist import AniListClient
from memanga.trackers.http import ProviderBlocked, RateLimiter, Transport
from memanga.trackers.model import (AuthRequired, Permanent, RateLimited,
                                    RemoteEntry, Transient)


def _b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


# Token-shaped sentinel whose own expiry claim is long past: the client
# never reads it, the provider's answer decides.
TOKEN = ".".join([_b64('{"alg":"none"}'), _b64('{"exp":1,"sub":"424242"}'),
                  "c2VudGluZWwtc2lnbmF0dXJl"])
USER = 77


def gql(payload, status=200, headers=None):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict(headers or {"Content-Type": "application/json"})
    resp.raw = io.BytesIO(json.dumps(payload).encode())
    return resp


class FakeSession:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.replies.pop(0)

    def bodies(self):
        return [call["json"] for call in self.calls]


def _no_sleep(seconds):
    raise AssertionError("the client slept")


def client(*replies):
    session = FakeSession(*replies)
    clock = lambda: 0.0  # noqa: E731
    transport = Transport("anilist", session=session,
                          limiter=RateLimiter(clock=clock, wall=lambda: 1_700_000_000.0),
                          clock=clock, sleep=_no_sleep)
    return AniListClient(TOKEN, transport=transport), session


def entry(media_id, *, entry_id=None, user_id=USER, status="CURRENT", progress=3,
          chapters=None, **media):
    return {
        "id": entry_id or media_id + 9000, "userId": user_id, "mediaId": media_id,
        "status": status, "progress": progress, "updatedAt": 1_700_000_100,
        "media": {"id": media_id, "type": "MANGA", "chapters": chapters, **media},
    }


def chunk(groups, more, owner=USER):
    return gql({"data": {"MediaListCollection": {
        "hasNextChunk": more, "user": {"id": owner},
        "lists": [{"entries": g} for g in groups]}}})


def invalid_token(status=400):
    return gql({"errors": [{"message": "Invalid token", "status": 400}], "data": None},
               status)


ABSENT = {"errors": [{"message": "Not Found.", "status": 404}],
          "data": {"MediaList": None}}

OPERATIONS = {
    "viewer": lambda c: c.viewer(),
    "list": lambda c: c.manga_list(USER),
    "entry": lambda c: c.entry(USER, 5),
    "save": lambda c: c.save_progress(USER, 5, 4),
}


# ── Token handling ──────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", ["", "two words", "line\nbreak", "x" * 9000, None])
def test_malformed_token_is_refused_without_echo(bad):
    with pytest.raises(ValueError) as info:
        AniListClient(bad)
    assert "two words" not in str(info.value) and "line" not in str(info.value)


def test_viewer_sends_the_token_only_as_a_bearer_header():
    c, session = client(gql({"data": {"Viewer": {"id": USER, "name": "reader"}}}))
    assert TOKEN not in repr(c)
    account = c.viewer()
    assert (account.id, account.name) == (USER, "reader")
    call = session.calls[0]
    assert call["url"] == anilist.API_URL
    assert call["method"] == "POST"
    assert call["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in json.dumps(call["json"])


@pytest.mark.parametrize("viewer", [{"id": "77", "name": "reader"},
                                    {"id": USER, "name": ""},
                                    {"id": USER},
                                    None])
def test_viewer_with_bad_fields_fails(viewer):
    c, _ = client(gql({"data": {"Viewer": viewer}}))
    with pytest.raises(Permanent):
        c.viewer()


# ── Error classification ────────────────────────────────────────────────

@pytest.mark.parametrize("operation", OPERATIONS)
def test_invalid_token_is_auth_required_on_every_operation(operation):
    c, _ = client(invalid_token())
    with pytest.raises(AuthRequired) as info:
        OPERATIONS[operation](c)
    assert TOKEN not in str(info.value)


@pytest.mark.parametrize("message", ["Bad request", "Invalid token expired",
                                     "Not invalid token"])
def test_other_400_is_permanent_not_auth(message):
    c, _ = client(gql({"errors": [{"message": message, "status": 400}], "data": None},
                      400))
    with pytest.raises(Permanent):
        c.viewer()


def test_bare_401_is_auth_required():
    c, _ = client(gql({"data": None}, 401))
    with pytest.raises(AuthRequired):
        c.viewer()


def test_html_401_is_auth_required():
    resp = requests.Response()
    resp.status_code = 401
    resp.headers = CaseInsensitiveDict({"Content-Type": "text/html"})
    resp.raw = io.BytesIO(b"<html>401 Authorization Required</html>")
    c, _ = client(resp)
    with pytest.raises(AuthRequired) as info:
        c.viewer()
    assert "html" not in str(info.value) and TOKEN not in str(info.value)


def test_validation_error_names_the_fields():
    c, _ = client(gql({"data": None, "errors": [{
        "message": "validation", "status": 400,
        "validation": {"progress": ["The progress may not be greater than 50."],
                       "<script>": ["dropped"]}}]}, 400))
    with pytest.raises(Permanent) as info:
        c.save_progress(USER, 5, 60)
    text = str(info.value)
    assert "progress: The progress may not be greater than 50." in text
    assert "script" not in text and len(text) < 300


@pytest.mark.parametrize("status, error", [(400, Permanent), (404, Permanent),
                                           (500, Transient), (429, RateLimited),
                                           (401, AuthRequired), (403, ProviderBlocked),
                                           (None, Permanent)])
def test_http_200_errors_reject_partial_data(status, error):
    c, _ = client(gql({"data": {"Viewer": {"id": USER, "name": "reader"}},
                       "errors": [{"message": "partial", "status": status}]}))
    with pytest.raises(error):
        c.viewer()


def test_json_403_is_provider_back_off():
    c, _ = client(gql({"data": None, "errors": [
        {"message": "The AniList API has been temporarily disabled", "status": 403}]},
        403))
    with pytest.raises(ProviderBlocked):
        c.viewer()


def test_invalid_token_wins_over_http_403():
    c, _ = client(gql({"errors": [{"message": "Invalid token", "status": 403}],
                       "data": None}, 403))
    with pytest.raises(AuthRequired):
        c.viewer()


# ── Single entry ────────────────────────────────────────────────────────

def test_entry_absent_only_for_the_exact_answer():
    c, session = client(gql(ABSENT, 404))
    assert c.entry(USER, 5) is None
    assert session.calls[0]["json"]["variables"] == {"userId": USER, "mediaId": 5}


@pytest.mark.parametrize("payload", [
    {"errors": [{"message": "Not Found.", "status": 404}], "data": None},
    {"errors": [{"message": "Not Found.", "status": 400}], "data": {"MediaList": None}},
    {"errors": [{"message": "Not Found.", "status": 404}],
     "data": {"MediaList": None, "Viewer": None}},
    {"data": {"MediaList": None}},
    {"errors": [{"message": "Not Found.", "status": 404}],
     "data": {"MediaList": entry(5)}},
])
def test_other_404_on_entry_is_permanent(payload):
    c, _ = client(gql(payload, 404))
    with pytest.raises(Permanent):
        c.entry(USER, 5)


@pytest.mark.parametrize("operation", ["viewer", "list", "save"])
def test_404_on_other_operations_is_never_absence(operation):
    c, _ = client(gql(ABSENT, 404))
    with pytest.raises(Permanent):
        OPERATIONS[operation](c)


def test_entry_present():
    c, _ = client(gql({"data": {"MediaList": entry(5, entry_id=321, status="REPEATING",
                                                     progress=12, chapters=40)}}))
    assert c.entry(USER, 5) == RemoteEntry(
        provider="anilist", media_id=5, status="REPEATING", progress=12, total=40,
        repeating=True, updated_at=1_700_000_100, entry_id=321)


@pytest.mark.parametrize("raw", [entry(5, user_id=USER + 1), entry(6),
                                 {**entry(5), "media": {"id": 6, "type": "MANGA"}},
                                 {**entry(5), "media": {"id": 5, "type": "ANIME"}}])
def test_entry_of_another_user_or_series_fails(raw):
    c, _ = client(gql({"data": {"MediaList": raw}}))
    with pytest.raises(Permanent):
        c.entry(USER, 5)


@pytest.mark.parametrize("progress", [None, "5", True, -1, 5.0, 2**31])
def test_malformed_progress_fails_closed(progress):
    c, _ = client(gql({"data": {"MediaList": entry(5, progress=progress)}}))
    with pytest.raises(Permanent):
        c.entry(USER, 5)
    c, _ = client(chunk([[entry(1), entry(5, progress=progress)]], False))
    with pytest.raises(Permanent):
        c.manga_list(USER)


def test_unknown_status_text_is_kept_raw_and_bad_status_fails():
    c, _ = client(gql({"data": {"MediaList": entry(5, status="ARCHIVED")}}))
    assert c.entry(USER, 5).status == "ARCHIVED"
    for bad in ("current", "CURRENT; x", None, 3):
        c, _ = client(gql({"data": {"MediaList": entry(5, status=bad)}}))
        with pytest.raises(Permanent):
            c.entry(USER, 5)


# ── Whole list ──────────────────────────────────────────────────────────

def test_list_reads_every_chunk_and_custom_list_once_per_series():
    first = chunk([
        [entry(1, status="CURRENT", idMal=11, title={"userPreferred": "One",
                                                       "romaji": "One", "english": "1"}),
         entry(2, status="PLANNING")],
        # A custom list repeats series 2 with the same list entry.
        [entry(2, status="PLANNING")],
    ], True)
    second = chunk([
        # Hidden from the status lists: only in a custom list.
        [entry(3, status="PAUSED", synonyms=["Third", "One"])],
    ], False)
    c, session = client(first, second)
    result = c.manga_list(USER)
    assert [i.entry.media_id for i in result.items] == [1, 2, 3]
    assert result.possibly_truncated is False
    one = result.items[0]
    assert one.media.titles == ("One", "1") and one.media.mal_id == 11
    assert result.items[2].media.synonyms == ("Third", "One")
    variables = [b["variables"] for b in session.bodies()]
    assert variables == [{"userId": USER, "chunk": 1, "perChunk": 500},
                         {"userId": USER, "chunk": 2, "perChunk": 500}]
    query = session.bodies()[0]["query"]
    assert "type: MANGA" in query and "forceSingleCompletedList: true" in query


@pytest.mark.parametrize("second", [
    gql({"data": None}, 502),
    invalid_token(),
    chunk([[{"id": 1}]], False),
    gql({"data": {"MediaListCollection": None}}),
])
def test_failing_later_chunk_returns_nothing(second):
    c, _ = client(chunk([[entry(1)]], True), second)
    with pytest.raises((Transient, Permanent, AuthRequired)):
        c.manga_list(USER)


@pytest.mark.parametrize("groups, owner", [
    ([[entry(1, entry_id=500)], [entry(1, entry_id=501)]], USER),
    ([[entry(1), entry(2, user_id=USER + 1)]], USER),
    ([[entry(1)]], USER + 1),
])
def test_list_identity_problems_fail(groups, owner):
    c, _ = client(chunk(groups, False, owner=owner))
    with pytest.raises(Permanent):
        c.manga_list(USER)


def test_list_that_never_ends_is_refused():
    c, session = client(chunk([[entry(1)]], True), chunk([[entry(2)]], True))
    with pytest.raises(Permanent):
        c.manga_list(USER, max_chunks=2)
    assert len(session.calls) == 2


def test_list_at_the_provider_cap_is_flagged(monkeypatch, caplog):
    monkeypatch.setattr(anilist, "COLLECTION_CAP", 2)
    c, _ = client(chunk([[entry(1), entry(2)]], False))
    with caplog.at_level(logging.WARNING, logger="memanga.trackers.anilist"):
        result = c.manga_list(USER)
    assert result.possibly_truncated is True
    assert "may have left out" in caplog.text


# ── Progress update ─────────────────────────────────────────────────────

def _arguments(query):
    found = re.search(r"SaveMediaListEntry\(([^)]*)\)", query)
    return {part.split(":")[0].strip() for part in found.group(1).split(",")}


def test_progress_update_sends_only_progress():
    c, session = client(gql({"data": {"SaveMediaListEntry": entry(5, progress=4)}}))
    saved = c.save_progress(USER, 5, 4)
    assert (saved.media_id, saved.progress) == (5, 4)
    body = session.bodies()[0]
    assert body["variables"] == {"mediaId": 5, "progress": 4}
    assert _arguments(body["query"]) == {"mediaId", "progress"}
    assert "status" not in body["query"].split("{")[0]


def test_progress_update_with_status():
    c, session = client(gql({"data": {"SaveMediaListEntry": entry(5, progress=40)}}))
    c.save_progress(USER, 5, 40, status="CURRENT")
    body = session.bodies()[0]
    assert body["variables"] == {"mediaId": 5, "progress": 40, "status": "CURRENT"}
    assert _arguments(body["query"]) == {"mediaId", "progress", "status"}


@pytest.mark.parametrize("kwargs", [{"progress": 100_000}, {"progress": -1},
                                    {"progress": True}, {"progress": 3, "status": "DROPPED"},
                                    {"progress": 3, "status": "PLANNING"},
                                    {"progress": 3, "status": "COMPLETED"}])
def test_progress_update_refuses_what_is_never_written(kwargs):
    c, session = client()
    with pytest.raises(ValueError):
        c.save_progress(USER, 5, **kwargs)
    assert session.calls == []


@pytest.mark.parametrize("saved", [entry(5, progress=3), entry(6, progress=4),
                                   entry(5, progress=4, user_id=USER + 1), None])
def test_progress_update_response_must_match_the_request(saved):
    c, _ = client(gql({"data": {"SaveMediaListEntry": saved}}))
    with pytest.raises(Permanent):
        c.save_progress(USER, 5, 4)


# ── Chapter counts of series not on the list ────────────────────────────

def page(*media):
    return gql({"data": {"Page": {"media": list(media)}}})


def manga(media_id, chapters=None, kind="MANGA"):
    return {"id": media_id, "type": kind, "chapters": chapters}


def test_series_totals_reads_one_page():
    c, session = client(page(manga(5, 17), manga(6)))
    assert c.series_totals([5, 6, 5]) == {5: 17, 6: None}
    [body] = session.bodies()
    assert body["variables"] == {"ids": [5, 6], "perPage": 50}
    assert "media(id_in: $ids, type: MANGA) { id type chapters }" in body["query"]
    assert "mutation" not in body["query"]


def test_series_totals_asks_fifty_at_a_time():
    ids = list(range(1, 52))
    c, session = client(page(*[manga(i, i) for i in ids[:50]]), page(manga(51, 3)))
    found = c.series_totals(ids)
    assert len(found) == 51 and found[51] == 3
    assert [len(b["variables"]["ids"]) for b in session.bodies()] == [50, 1]


def test_series_totals_of_nothing_makes_no_request():
    c, session = client()
    assert c.series_totals([]) == {}
    assert session.calls == []


def test_a_series_that_is_not_returned_is_left_out():
    c, _ = client(page(manga(5, 17)))
    assert c.series_totals([5, 6]) == {5: 17}


@pytest.mark.parametrize("item", [manga(7, 17), manga(5, 17, kind="ANIME"),
                                  manga(5, -1), {"id": 5, "type": "MANGA",
                                                 "chapters": "17"}])
def test_series_totals_refuses_what_was_not_asked_for(item):
    c, _ = client(page(item))
    with pytest.raises(Permanent):
        c.series_totals([5])


def test_series_totals_refuses_bad_ids_before_a_request():
    c, session = client()
    with pytest.raises(ValueError):
        c.series_totals([5, 0])
    assert session.calls == []
