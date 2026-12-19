"""AniList client: the signed-in user, their manga list, one list entry,
the chapter counts of series, a search by title, and progress updates.

AniList has one GraphQL endpoint. A request is authenticated with the
user's access token as a ``Bearer`` header; the token comes from the
caller (the sign-in and token storage are elsewhere) and is never logged,
shown or stored here.

What the API documents and this client relies on:

- the user is never inferred, even when signed in: list queries name the
  user id from ``Viewer``;
- a list entry has its own id; the series is its ``mediaId``;
- ``MediaListCollection`` returns the list in chunks of at most 500,
  grouped by status and by custom list. A series hidden from the status
  lists appears only in a custom list, and a series in several groups
  appears once per group; entries are therefore read from every group
  and kept once per ``mediaId``. The collection holds at most the 11,000
  most recently updated entries;
- errors arrive in ``errors[]``, also with HTTP 200. A response with
  errors is never used for its data;
- an invalid token is answered with HTTP 400 and the message
  ``Invalid token``; a series that is not on the list is HTTP 404 with
  ``MediaList: null``;
- HTTP 403, or an error with status 403, means the API is disabled for
  now or the address is blocked. Unless the message is ``Invalid token``,
  it is not about the token: the caller backs off
  (:class:`~memanga.trackers.http.ProviderBlocked`);
- ``Page`` takes at most 50 per page, and ``Page.media(id_in, type)``
  filters by series id and type. ``Media.chapters`` is the chapter count
  when the series is complete, so it is unknown for a running series.
  What a page leaves out (an unknown id, for example) is not documented;
  a series that is not returned is treated as not found.
- ``Page.media(search, type, sort)`` searches by title; ``type: MANGA``
  covers the formats ``MANGA``, ``NOVEL`` and ``ONE_SHOT``. Without an
  ``isAdult`` argument no adult filter is asked for, as in the list.

Every value read from a response is checked for its type and range, and
the ids in it must be the ones asked for; anything else fails the whole
operation with :class:`~memanga.trackers.model.Permanent`, never with a
partial result.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from ..output import redact, register_secret
from .http import Budget, ProviderBlocked, Response, Transport
from .mapping import valid_progress
from .model import (
    ANILIST,
    MAX_REMOTE_ID,
    Account,
    AuthRequired,
    ListItem,
    MangaList,
    MediaInfo,
    Permanent,
    RateLimited,
    RemoteEntry,
    Transient,
    remote_id,
)

logger = logging.getLogger(__name__)

API_URL = "https://graphql.anilist.co"

# Largest chunk the collection query allows.
PER_CHUNK = 500
# The collection holds at most this many entries; a list this long may
# be missing its least recently updated ones.
COLLECTION_CAP = 11_000
# Enough chunks for the whole collection, with room to spare. A list that
# still has more after this is refused rather than returned in part.
MAX_CHUNKS = 30

# The only status MeManga writes, with a progress update: current. It
# never sends COMPLETED.
WRITE_STATUSES = ("CURRENT",)
# Largest page of series the totals read asks for (the documented maximum
# of perPage).
TOTALS_PER_PAGE = 50
# Most results one search asks for (the documented maximum of perPage).
SEARCH_MAX = 50
# Longest search text sent; a longer one is cut.
MAX_SEARCH_TEXT = 200

# Error messages that mean the token is not accepted, compared after
# strip() and casefold(). Exact, never a substring.
_INVALID_TOKEN_MESSAGES = frozenset({"invalid token"})

# RFC 6750 b64token.
_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]+=*")
MAX_TOKEN_LENGTH = 8192

_ENUM = re.compile(r"[A-Z][A-Z_]{0,31}")
_FIELD = re.compile(r"[A-Za-z][A-Za-z0-9_.]{0,39}")
_MAX_TEXT = 1000
_MAX_SYNONYMS = 50
_MAX_REASON = 200
_MAX_NAME = 100

_ENTRY_FIELDS = "id userId mediaId status progress updatedAt"

_VIEWER_QUERY = "query { Viewer { id name } }"

_COLLECTION_QUERY = (
    "query ($userId: Int!, $chunk: Int!, $perChunk: Int!) {"
    " MediaListCollection(userId: $userId, type: MANGA, chunk: $chunk,"
    " perChunk: $perChunk, forceSingleCompletedList: true) {"
    " hasNextChunk user { id } lists { entries { " + _ENTRY_FIELDS + " media {"
    " id idMal type format chapters isAdult synonyms"
    " title { userPreferred romaji english native } coverImage { large } } } } } }"
)

_ENTRY_QUERY = (
    "query ($userId: Int!, $mediaId: Int!) {"
    " MediaList(userId: $userId, mediaId: $mediaId, type: MANGA) {"
    " " + _ENTRY_FIELDS + " media { id type chapters } } }"
)


_TOTALS_QUERY = (
    "query ($ids: [Int], $perPage: Int) {"
    " Page(page: 1, perPage: $perPage) {"
    " media(id_in: $ids, type: MANGA) { id type chapters } } }"
)

_SEARCH_QUERY = (
    "query ($search: String!, $perPage: Int!) {"
    " Page(page: 1, perPage: $perPage) {"
    " media(search: $search, type: MANGA, sort: SEARCH_MATCH) {"
    " id idMal type format chapters isAdult synonyms"
    " title { userPreferred romaji english native } coverImage { large } } } }"
)


def _save_mutation(with_status: bool) -> str:
    """The update mutation with exactly the arguments that are sent."""
    params = "$mediaId: Int!, $progress: Int!"
    args = "mediaId: $mediaId, progress: $progress"
    if with_status:
        params += ", $status: MediaListStatus!"
        args += ", status: $status"
    return (
        f"mutation ({params}) {{ SaveMediaListEntry({args}) {{"
        f" {_ENTRY_FIELDS} media {{ id type chapters }} }} }}"
    )


# ── Response checks ─────────────────────────────────────────────────────


def _bad(what: str) -> Permanent:
    return Permanent(f"AniList sent an unexpected {what}", provider=ANILIST)


def _clean_text(value: str) -> str:
    text = "".join(c if c.isprintable() else " " for c in value)
    return redact(" ".join(text.split()))


def _search_text(value: str) -> str:
    text = "".join(c if c.isprintable() else " " for c in value)
    return " ".join(text.split())[:MAX_SEARCH_TEXT].strip()


def _validation_reason(validation: Any) -> str:
    """Field names and messages of a validation error, at most
    _MAX_REASON characters. Only names that look like field names are
    kept."""
    if not isinstance(validation, Mapping):
        return ""
    parts = []
    for field, messages in validation.items():
        if not isinstance(field, str) or not _FIELD.fullmatch(field):
            continue
        texts = []
        if isinstance(messages, list):
            texts = [_clean_text(m) for m in messages if isinstance(m, str)]
        text = "; ".join(t for t in texts if t)
        parts.append(f"{field}: {text}" if text else field)
    reason = ", ".join(parts)
    if len(reason) > _MAX_REASON:
        reason = reason[: _MAX_REASON - 1] + "…"
    return reason


def _error_status(error: Mapping[str, Any]) -> Optional[int]:
    status = error.get("status")
    if isinstance(status, bool) or not isinstance(status, int):
        return None
    return status


def _errors(data: Mapping[str, Any]) -> Optional[List[Mapping[str, Any]]]:
    """The response's errors, None when there are none. A malformed
    ``errors`` value fails."""
    errors = data.get("errors")
    if errors is None:
        return None
    if (
        not isinstance(errors, list)
        or not errors
        or not all(isinstance(e, Mapping) for e in errors)
    ):
        raise _bad("error response")
    return errors


def _is_invalid_token(error: Mapping[str, Any]) -> bool:
    message = error.get("message")
    return (
        isinstance(message, str)
        and message.strip().casefold() in _INVALID_TOKEN_MESSAGES
    )


def _is_absent(response: Response, errors: Optional[List[Mapping[str, Any]]]) -> bool:
    """The exact "not on the list" answer to the single-entry query."""
    return (
        response.status == 404
        and errors is not None
        and all(_error_status(e) == 404 for e in errors)
        and response.data.get("data") == {"MediaList": None}
    )


def _classify(
    response: Response, *, absent_ok: bool = False
) -> Optional[Dict[str, Any]]:
    """The ``data`` object of a successful response; None for the exact
    absence answer when ``absent_ok``. Raises the matching TrackerError
    otherwise."""
    errors = _errors(response.data)
    status = response.status
    if status == 401 or (errors and any(_is_invalid_token(e) for e in errors)):
        raise AuthRequired(
            "AniList no longer accepts the sign-in; connect again", provider=ANILIST
        )
    if absent_ok and _is_absent(response, errors):
        return None
    if status == 403:
        raise ProviderBlocked(
            "AniList refused the connection for now (HTTP 403)", provider=ANILIST
        )
    if errors:
        statuses = [_error_status(e) for e in errors]
        if 401 in statuses:
            raise AuthRequired(
                "AniList no longer accepts the sign-in; connect again",
                provider=ANILIST,
            )
        if 429 in statuses:
            raise RateLimited(
                "AniList asked to slow down", provider=ANILIST, retry_after=None
            )
        if 403 in statuses:
            raise ProviderBlocked(
                "AniList refused the connection for now (HTTP 403)", provider=ANILIST
            )
        if any(s is not None and s >= 500 for s in statuses):
            raise Transient("AniList had a problem; try again later", provider=ANILIST)
        for error in errors:
            if error.get("message") == "validation":
                reason = _validation_reason(error.get("validation"))
                raise Permanent(
                    "AniList refused the values sent"
                    + (f" ({reason})" if reason else ""),
                    provider=ANILIST,
                )
        raise Permanent(
            f"AniList refused the request (HTTP {status})", provider=ANILIST
        )
    if status != 200:
        raise Permanent(
            f"AniList refused the request (HTTP {status})", provider=ANILIST
        )
    data = response.data.get("data")
    if not isinstance(data, dict):
        raise _bad("response")
    return data


def _id(value: Any, what: str) -> int:
    found = remote_id(value)
    if found is None:
        raise _bad(what)
    return found


def _count(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _bad(what)
    if not 0 <= value <= MAX_REMOTE_ID:
        raise _bad(what)
    return value


def _optional_count(value: Any, what: str) -> Optional[int]:
    return None if value is None else _count(value, what)


def _enum(value: Any, what: str) -> str:
    if not isinstance(value, str) or not _ENUM.fullmatch(value):
        raise _bad(what)
    return value


def _text(value: Any, what: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > _MAX_TEXT:
        raise _bad(what)
    text = " ".join(value.split())
    return text or None


def _object(value: Any, what: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise _bad(what)
    return value


def _optional_object(value: Any, what: str) -> Dict[str, Any]:
    """``value`` as an object; an empty one for null."""
    return {} if value is None else _object(value, what)


def _cover(value: Any) -> Optional[str]:
    cover = _optional_object(value, "cover")
    url = _text(cover.get("large"), "cover")
    if url is None or len(url) > 2048 or any(c.isspace() for c in url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc:
        return None
    return url


def _media_info(
    media: Mapping[str, Any],
    *,
    media_id: Optional[int] = None,
    total: Optional[int] = None,
) -> MediaInfo:
    titles: List[str] = []
    title = _optional_object(media.get("title"), "title")
    for key in ("userPreferred", "romaji", "english", "native"):
        text = _text(title.get(key), "title")
        if text and text not in titles:
            titles.append(text)
    raw_synonyms = media.get("synonyms")
    if raw_synonyms is not None and not isinstance(raw_synonyms, list):
        raise _bad("title")
    synonyms: List[str] = []
    for value in raw_synonyms or ():
        text = _text(value, "title")
        if text and text not in titles and text not in synonyms:
            synonyms.append(text)
    is_adult = media.get("isAdult")
    if is_adult is not None and not isinstance(is_adult, bool):
        raise _bad("series")
    mal = media.get("idMal")
    kind = media.get("format")
    return MediaInfo(
        titles=tuple(titles),
        synonyms=tuple(synonyms[:_MAX_SYNONYMS]),
        mal_id=None if mal is None else _id(mal, "series"),
        format=None if kind is None else _enum(kind, "series"),
        is_adult=is_adult,
        cover_url=_cover(media.get("coverImage")),
        media_id=media_id,
        total=total,
    )


def _entry(
    raw: Any, *, user_id: int, media_id: Optional[int] = None
) -> Tuple[RemoteEntry, Dict[str, Any]]:
    """The list entry in ``raw`` and its media object. Its user must be
    ``user_id``, and its series ``media_id`` when given."""
    entry = _object(raw, "list entry")
    if _id(entry.get("userId"), "list entry") != user_id:
        raise Permanent("AniList sent a list entry of another user", provider=ANILIST)
    found_media = _id(entry.get("mediaId"), "list entry")
    if media_id is not None and found_media != media_id:
        raise Permanent("AniList sent a list entry of another series", provider=ANILIST)
    media = _object(entry.get("media"), "series")
    if _id(media.get("id"), "series") != found_media or media.get("type") != "MANGA":
        raise _bad("series")
    status = _enum(entry.get("status"), "list status")
    progress = _count(entry.get("progress"), "progress")
    try:
        remote = RemoteEntry(
            provider=ANILIST,
            media_id=found_media,
            status=status,
            progress=progress,
            total=_optional_count(media.get("chapters"), "chapter count"),
            repeating=status == "REPEATING",
            updated_at=_optional_count(entry.get("updatedAt"), "list entry"),
            entry_id=_id(entry.get("id"), "list entry"),
        )
    except ValueError:
        raise _bad("list entry") from None
    return remote, media


# ── Client ──────────────────────────────────────────────────────────────


class AniListClient:
    """AniList operations for one signed-in user.

    ``token`` is the user's access token. It is only checked for its
    shape (not decoded, and its expiry is not consulted: the provider's
    answer decides) and registered so the log masks it. ``transport``
    carries the requests; tests inject one with a fake session.

    Every method takes an optional :class:`~memanga.trackers.http.Budget`
    and makes as few requests as it needs, without retrying.
    """

    def __init__(self, token: str, *, transport: Optional[Transport] = None):
        if (
            not isinstance(token, str)
            or len(token) > MAX_TOKEN_LENGTH
            or not _TOKEN.fullmatch(token)
        ):
            raise ValueError("not an AniList access token")
        register_secret(token)
        self._token = token
        self._transport = transport if transport is not None else Transport(ANILIST)
        if self._transport.provider != ANILIST:
            raise ValueError("the transport is not for AniList")

    def __repr__(self) -> str:
        return "AniListClient()"

    def _post(
        self, query: str, variables: Optional[Dict[str, Any]], budget: Optional[Budget]
    ) -> Response:
        body: Dict[str, Any] = {"query": query}
        if variables:
            body["variables"] = variables
        return self._transport.send(
            "POST",
            API_URL,
            headers={"Authorization": f"Bearer {self._token}"},
            json_body=body,
            budget=budget,
        )

    def _request(
        self, query: str, variables: Optional[Dict[str, Any]], budget: Optional[Budget]
    ) -> Dict[str, Any]:
        data = _classify(self._post(query, variables, budget))
        if data is None:
            raise _bad("response")
        return data

    def viewer(self, *, budget: Optional[Budget] = None) -> Account:
        """The user the token belongs to."""
        data = self._request(_VIEWER_QUERY, None, budget)
        viewer = _object(data.get("Viewer"), "account")
        name = viewer.get("name")
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > _MAX_NAME
            or not name.isprintable()
        ):
            raise _bad("account")
        return Account(id=_id(viewer.get("id"), "account"), name=name.strip())

    def manga_list(
        self,
        user_id: int,
        *,
        budget: Optional[Budget] = None,
        max_chunks: int = MAX_CHUNKS,
    ) -> MangaList:
        """The whole manga list of ``user_id``, custom lists included,
        one item per series.

        Reads chunk after chunk until the provider says there is no more.
        Any failing chunk fails the whole call; a list longer than
        ``max_chunks`` chunks is refused.
        """
        if remote_id(user_id) is None:
            raise ValueError("user id must be a positive whole number")
        if (
            isinstance(max_chunks, bool)
            or not isinstance(max_chunks, int)
            or not 1 <= max_chunks <= 100
        ):
            raise ValueError("max_chunks must be from 1 to 100")
        items: Dict[int, ListItem] = {}
        for chunk in range(1, max_chunks + 1):
            data = self._request(
                _COLLECTION_QUERY,
                {"userId": user_id, "chunk": chunk, "perChunk": PER_CHUNK},
                budget,
            )
            more = self._read_chunk(data, user_id, items)
            if not more:
                break
        else:
            raise Permanent(
                "the AniList list is longer than MeManga can read", provider=ANILIST
            )
        truncated = len(items) >= COLLECTION_CAP
        if truncated:
            logger.warning(
                "AniList returned %d list entries; the provider may have "
                "left out the least recently updated ones",
                len(items),
            )
        return MangaList(items=tuple(items.values()), possibly_truncated=truncated)

    @staticmethod
    def _read_chunk(
        data: Mapping[str, Any], user_id: int, items: Dict[int, ListItem]
    ) -> bool:
        """Add the chunk's entries to ``items``; whether more chunks
        follow."""
        collection = _object(data.get("MediaListCollection"), "list")
        # Each entry names its user too; that check always applies.
        owner = collection.get("user")
        if (
            owner is not None
            and _id(_object(owner, "list").get("id"), "list") != user_id
        ):
            raise Permanent("AniList sent the list of another user", provider=ANILIST)
        more = collection.get("hasNextChunk")
        if not isinstance(more, bool):
            raise _bad("list")
        groups = collection.get("lists")
        if groups is None:
            groups = []
        if not isinstance(groups, list):
            raise _bad("list")
        for group in groups:
            if group is None:
                continue
            entries = _object(group, "list").get("entries")
            if entries is None:
                continue
            if not isinstance(entries, list):
                raise _bad("list")
            for raw in entries:
                if raw is None:
                    continue
                entry, media = _entry(raw, user_id=user_id)
                known = items.get(entry.media_id)
                if known is None:
                    items[entry.media_id] = ListItem(entry, _media_info(media))
                elif known.entry.entry_id != entry.entry_id:
                    raise Permanent(
                        "AniList listed one series as two list entries",
                        provider=ANILIST,
                    )
                elif known.entry != entry:
                    raise Transient(
                        "the AniList list changed while it was read; try again",
                        provider=ANILIST,
                    )
        return more

    def entry(
        self, user_id: int, media_id: int, *, budget: Optional[Budget] = None
    ) -> Optional[RemoteEntry]:
        """The list entry of ``user_id`` for the series ``media_id``, or
        None when the series is not on that user's list."""
        if remote_id(user_id) is None or remote_id(media_id) is None:
            raise ValueError("ids must be positive whole numbers")
        response = self._post(
            _ENTRY_QUERY, {"userId": user_id, "mediaId": media_id}, budget
        )
        data = _classify(response, absent_ok=True)
        if data is None:
            return None
        found, _media = _entry(
            data.get("MediaList"), user_id=user_id, media_id=media_id
        )
        return found

    def series_totals(
        self, media_ids: Any, *, budget: Optional[Budget] = None
    ) -> Dict[int, Optional[int]]:
        """The chapter count of each series in ``media_ids`` (None when
        AniList does not know it), read in pages of TOTALS_PER_PAGE, one
        request per page and none for an empty list. A series AniList does
        not return is left out of the result. An item that is not one of
        the ids asked for, or not a manga, fails the call."""
        ids: List[int] = []
        for value in media_ids:
            if remote_id(value) is None:
                raise ValueError("ids must be positive whole numbers")
            if value not in ids:
                ids.append(value)
        found: Dict[int, Optional[int]] = {}
        for start in range(0, len(ids), TOTALS_PER_PAGE):
            asked = ids[start : start + TOTALS_PER_PAGE]
            data = self._request(
                _TOTALS_QUERY, {"ids": asked, "perPage": TOTALS_PER_PAGE}, budget
            )
            page = _object(data.get("Page"), "series list")
            media = page.get("media")
            if not isinstance(media, list):
                raise _bad("series list")
            for raw in media:
                item = _object(raw, "series")
                media_id = _id(item.get("id"), "series")
                if media_id not in asked or item.get("type") != "MANGA":
                    raise _bad("series")
                chapters = _optional_count(item.get("chapters"), "chapter count")
                if media_id in found and found[media_id] != chapters:
                    raise _bad("series list")
                found[media_id] = chapters
        return found

    def search_manga(
        self, text: str, *, limit: int = 10, budget: Optional[Budget] = None
    ) -> List[MediaInfo]:
        """Series whose title matches ``text``, best match first, at most
        ``limit`` (1 to SEARCH_MAX; other numbers are brought into that
        range). One request; none, and an empty result, for a text that
        is empty once cleaned. Light novels and one-shots are included
        and told apart by ``format``; adult series are not filtered and
        carry ``is_adult``. Each result has its ``media_id`` and, when
        AniList knows it, its chapter count in ``total``. A series
        without any title is left out. An item that is not a manga, or
        any other unexpected value, fails the call."""
        if not isinstance(text, str):
            raise ValueError("search text must be text")
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be a whole number")
        wanted = max(1, min(limit, SEARCH_MAX))
        search = _search_text(text)
        if not search:
            return []
        data = self._request(
            _SEARCH_QUERY, {"search": search, "perPage": wanted}, budget
        )
        page = _object(data.get("Page"), "series list")
        media = page.get("media")
        if not isinstance(media, list):
            raise _bad("series list")
        found: Dict[int, MediaInfo] = {}
        for raw in media:
            item = _object(raw, "series")
            media_id = _id(item.get("id"), "series")
            if item.get("type") != "MANGA":
                raise _bad("series")
            info = _media_info(
                item,
                media_id=media_id,
                total=_optional_count(item.get("chapters"), "chapter count"),
            )
            if info.titles and media_id not in found:
                found[media_id] = info
        return list(found.values())[:wanted]

    def save_progress(
        self,
        user_id: int,
        media_id: int,
        progress: int,
        *,
        status: Optional[str] = None,
        budget: Optional[Budget] = None,
    ) -> RemoteEntry:
        """Set the progress of ``media_id`` on the list, and its status
        when ``status`` is given (``CURRENT`` only). The series is added
        when it is not listed. Nothing else is sent.

        ``user_id`` is the signed-in user; the saved entry must be theirs,
        for ``media_id``, with the progress sent, or the call fails.
        """
        if remote_id(user_id) is None or remote_id(media_id) is None:
            raise ValueError("ids must be positive whole numbers")
        if valid_progress(progress) is None:
            raise ValueError("progress is outside the supported range")
        if status is not None and status not in WRITE_STATUSES:
            raise ValueError("MeManga only writes CURRENT")
        variables: Dict[str, Any] = {"mediaId": media_id, "progress": progress}
        if status is not None:
            variables["status"] = status
        data = self._request(_save_mutation(status is not None), variables, budget)
        saved, _media = _entry(
            data.get("SaveMediaListEntry"), user_id=user_id, media_id=media_id
        )
        if saved.progress != progress:
            raise Permanent(
                "AniList did not save the progress that was sent", provider=ANILIST
            )
        return saved
