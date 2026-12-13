"""MyAnimeList client: the signed-in user, their manga list, one list
entry, a search by title, progress updates, and refreshing the sign-in.

Requests go to API v2 with the user's access token as a ``Bearer``
header. The token comes from a
:class:`~memanga.trackers.tokens.RefreshingTokens` (or any object with
the same two methods); it is never logged, shown or stored here.

What the API documents, or was observed to do, and this client relies
on:

- the user is always ``@me``;
- an expired or invalid access token is answered with HTTP 401
  (``invalid_token``). The client then refreshes once and repeats the
  request once; a second 401 means the user has to connect again;
- the token endpoint returns a new refresh token with every refresh and
  the old one is treated as revoked, so the new pair is stored before it
  is used. ``invalid_grant`` or HTTP 401 there means connect again; any
  other refusal leaves the stored tokens as they are;
- the list comes in pages of at most 1,000 entries by ``offset``.
  Without ``nsfw=true`` some series are left out silently. The
  ``paging.next`` link must be an https address of the same list on the
  API host, at most one page ahead, and only its offset is used: every
  page is requested with MeManga's own parameters, so the token is only
  ever sent to the API;
- ``GET /manga`` searches by title: ``q``, ``limit`` (at most 100) and
  ``fields``; without ``fields`` only the id, title and cover come back.
  No length limit of ``q`` is documented; this client does not send a
  text under 3 characters, the minimum community guides give for
  searches. ``num_chapters`` is 0 when it is unknown;
- a series that is not on the list is answered with HTTP 200 and no
  ``my_list_status``; HTTP 404 means the series id itself is unknown;
- ``PATCH /manga/{id}/my_list_status`` takes a form and changes only the
  fields sent. Its answer is the list status alone, without the series
  id or its chapter count;
- HTTP 403 is "DoS detected": the caller backs off
  (:class:`~memanga.trackers.http.ProviderBlocked`). No rate is
  documented; requests are at least ``http.MIN_INTERVAL`` apart.

Every value read from a response is checked for its type and range, and
the ids in it must be the ones asked for; anything else fails the whole
operation with :class:`~memanga.trackers.model.Permanent`, never with a
partial result.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional
from urllib.parse import parse_qs, urlencode, urlsplit

from ..output import register_secret
from .http import Budget, ProviderBlocked, Response, Transport
from .mapping import valid_progress
from .model import (
    MAL,
    MAX_REMOTE_ID,
    Account,
    AuthRequired,
    ListItem,
    MangaList,
    MediaInfo,
    Permanent,
    RateLimited,
    RemoteEntry,
    SignInProblem,
    Transient,
    mal_client_id_problem,
    remote_id,
)
from .tokens import Grant, RefreshingTokens, Tokens, TokenStore, valid_token

API_URL = "https://api.myanimelist.net/v2"
TOKEN_URL = "https://myanimelist.net/v1/oauth2/token"
_API_HOST = "api.myanimelist.net"

# Largest page the list endpoint allows.
PAGE_LIMIT = 1000
# A list that still has more after this many pages is refused rather
# than returned in part.
MAX_PAGES = 50
# Most results one search asks for (the documented maximum of limit).
SEARCH_MAX = 100
# Shortest search text sent; a shorter one is not sent. Not documented
# by the API: chosen from community guidance on MyAnimeList searches.
MIN_SEARCH_TEXT = 3
# Longest search text sent; a longer one is cut.
MAX_SEARCH_TEXT = 64

# The only status MeManga writes, with a progress update: reading. It never
# sends completed: MyAnimeList then also changes the volumes read.
WRITE_STATUSES = ("reading",)

_LIST_FIELDS = "list_status,alternative_titles,media_type,num_chapters,main_picture"
_ENTRY_FIELDS = "my_list_status,num_chapters"
_SEARCH_FIELDS = "alternative_titles,media_type,num_chapters,main_picture"

# Path of the list a ``paging.next`` link may point to: the same list,
# named as ``@me`` or by the user's name.
_LIST_PATH = re.compile(r"/v2/users/(?:@me|[A-Za-z0-9_-]{1,64})/mangalist")
_OFFSET = re.compile(r"[0-9]{1,9}")
_WORD = re.compile(r"[a-z][a-z_]{0,31}")
_CODE = re.compile(r"[a-z_]{1,40}")
_MAX_TEXT = 1000
_MAX_SYNONYMS = 50
_MAX_NAME = 100
_MAX_URL = 2048
# Longest access token lifetime believed, in seconds (one year).
_MAX_EXPIRES_IN = 366 * 24 * 60 * 60

_REJECTED = "MyAnimeList no longer accepts the sign-in; connect again"


# ── Response checks ─────────────────────────────────────────────────────


def _bad(what: str) -> Permanent:
    return Permanent(f"MyAnimeList sent an unexpected {what}", provider=MAL)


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


def _word(value: Any, what: str) -> str:
    if not isinstance(value, str) or not _WORD.fullmatch(value):
        raise _bad(what)
    return value


def _text(value: Any, what: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > _MAX_TEXT:
        raise _bad(what)
    text = " ".join(value.split())
    return text or None


def _search_text(value: str) -> str:
    text = "".join(c if c.isprintable() else " " for c in value)
    return " ".join(text.split())[:MAX_SEARCH_TEXT].strip()


def _object(value: Any, what: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise _bad(what)
    return value


def _optional_object(value: Any, what: str) -> Dict[str, Any]:
    """``value`` as an object; an empty one for null or missing."""
    return {} if value is None else _object(value, what)


def _timestamp(value: Any) -> Optional[int]:
    """An ISO 8601 time with a zone as Unix seconds; None for null."""
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 64:
        raise _bad("list entry")
    try:
        when = datetime.fromisoformat(value)
        if when.tzinfo is None:
            raise ValueError("no time zone")
        seconds = int(when.timestamp())
    except (ValueError, OverflowError, OSError):
        raise _bad("list entry") from None
    if not 0 <= seconds <= 2**53:
        raise _bad("list entry")
    return seconds


def _https_url(value: Any) -> Optional[str]:
    url = _text(value, "cover")
    if url is None or len(url) > _MAX_URL or any(c.isspace() for c in url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc:
        return None
    return url


def _media_info(
    node: Mapping[str, Any],
    *,
    media_id: Optional[int] = None,
    total: Optional[int] = None,
) -> MediaInfo:
    """``title`` first, then the English and Japanese titles, distinct;
    the synonyms; the raw media type; the large cover, else the
    medium one."""
    titles: List[str] = []
    alternative = _optional_object(node.get("alternative_titles"), "title")
    for value in (node.get("title"), alternative.get("en"), alternative.get("ja")):
        text = _text(value, "title")
        if text and text not in titles:
            titles.append(text)
    raw_synonyms = alternative.get("synonyms")
    if raw_synonyms is not None and not isinstance(raw_synonyms, list):
        raise _bad("title")
    synonyms: List[str] = []
    for value in raw_synonyms or ():
        text = _text(value, "title")
        if text and text not in titles and text not in synonyms:
            synonyms.append(text)
    kind = node.get("media_type")
    picture = _optional_object(node.get("main_picture"), "cover")
    return MediaInfo(
        titles=tuple(titles),
        synonyms=tuple(synonyms[:_MAX_SYNONYMS]),
        mal_id=None,
        format=None if kind is None else _word(kind, "series"),
        is_adult=None,
        cover_url=_https_url(picture.get("large")) or _https_url(picture.get("medium")),
        media_id=media_id,
        total=total,
    )


def _list_status(raw: Any, media_id: int, total: Optional[int]) -> RemoteEntry:
    """The list status object of ``media_id`` as a remote entry."""
    status = _object(raw, "list entry")
    rereading = status.get("is_rereading")
    if not isinstance(rereading, bool):
        raise _bad("list entry")
    try:
        return RemoteEntry(
            provider=MAL,
            media_id=media_id,
            status=_word(status.get("status"), "list status"),
            progress=_count(status.get("num_chapters_read"), "progress"),
            total=total,
            repeating=rereading,
            updated_at=_timestamp(status.get("updated_at")),
        )
    except ValueError:
        raise _bad("list entry") from None


def _list_item(row: Any) -> ListItem:
    row = _object(row, "list entry")
    node = _object(row.get("node"), "series")
    media_id = _id(node.get("id"), "series")
    total = _optional_count(node.get("num_chapters"), "chapter count")
    entry = _list_status(row.get("list_status"), media_id, total)
    return ListItem(entry, _media_info(node))


def _next_offset(paging: Any, offset: int) -> Optional[int]:
    """The offset of the next page, or None on the last page. The link
    must be the same list on the API host and move forward by at most
    one page: a longer step would skip entries. A shorter one only reads
    some entries again, which the caller's duplicate check handles."""
    paging = _object(paging, "list")
    link = paging.get("next")
    if link is None:
        return None
    bad = Permanent("MyAnimeList sent an unexpected next page address", provider=MAL)
    if (
        not isinstance(link, str)
        or len(link) > _MAX_URL
        or any(c.isspace() or not c.isprintable() for c in link)
    ):
        raise bad
    try:
        parts = urlsplit(link)
        port = parts.port
    except ValueError:
        raise bad from None
    if (
        parts.scheme != "https"
        or parts.hostname != _API_HOST
        or port not in (None, 443)
        or "@" in parts.netloc
        or parts.fragment
        or not _LIST_PATH.fullmatch(parts.path)
    ):
        raise bad
    values = parse_qs(parts.query, keep_blank_values=True).get("offset", [])
    if len(values) != 1 or not _OFFSET.fullmatch(values[0]):
        raise bad
    found = int(values[0])
    if not offset < found <= offset + PAGE_LIMIT:
        raise bad
    return found


def _error_code(data: Mapping[str, Any]) -> Optional[str]:
    """The provider's ``error`` code when it is a plain word, else None.
    The ``message`` is never used."""
    code = data.get("error")
    if isinstance(code, str) and _CODE.fullmatch(code):
        return code
    return None


def _classify(response: Response, *, not_found: str) -> Dict[str, Any]:
    """The JSON object of a 200 answer; the matching TrackerError
    otherwise. 401 is handled by the caller first."""
    status = response.status
    if status == 200:
        return response.data
    if status == 401:
        raise AuthRequired(_REJECTED, provider=MAL)
    if status == 403:
        raise ProviderBlocked(
            "MyAnimeList refused the connection for now (HTTP 403)", provider=MAL
        )
    if status == 404:
        raise Permanent(not_found, provider=MAL)
    if status == 400:
        code = _error_code(response.data)
        raise Permanent(
            "MyAnimeList refused the values sent" + (f" ({code})" if code else ""),
            provider=MAL,
        )
    raise Permanent(f"MyAnimeList refused the request (HTTP {status})", provider=MAL)


# ── Token endpoint ──────────────────────────────────────────────────────


def _grant(response: Response) -> Grant:
    """Tokens from a token endpoint answer. ``invalid_grant`` or HTTP
    401 → AuthRequired; 403 → ProviderBlocked; any other refusal, or an
    answer without usable tokens → SignInProblem (a Permanent about the
    connection, such as an unknown client), with the provider's error
    code. The stored tokens are kept in every case.

    ``expires_in`` is only advisory: a value that is missing or not a
    whole number of seconds from 1 s to one year is read as unknown,
    and the grant is kept, so a rotated refresh token is never thrown
    away for it."""
    status = response.status
    code = _error_code(response.data)
    if status == 401 or code == "invalid_grant":
        raise AuthRequired(_REJECTED, provider=MAL)
    if status == 403:
        raise ProviderBlocked(
            "MyAnimeList refused the connection for now (HTTP 403)", provider=MAL
        )
    if status != 200:
        raise SignInProblem(
            "MyAnimeList refused the sign-in request"
            + (f" ({code})" if code else f" (HTTP {status})"),
            provider=MAL,
        )
    data = response.data
    access = data.get("access_token")
    refresh = data.get("refresh_token")
    # Register before any check can fail: nothing may log them.
    for value in (access, refresh):
        if isinstance(value, str):
            register_secret(value)
    bad_answer = SignInProblem(
        "MyAnimeList sent an unexpected sign-in answer", provider=MAL
    )
    token_type = data.get("token_type")
    if not isinstance(token_type, str) or token_type.casefold() != "bearer":
        raise bad_answer
    if not valid_token(access) or (refresh is not None and not valid_token(refresh)):
        raise bad_answer
    expires_in = data.get("expires_in")
    if (
        isinstance(expires_in, bool)
        or not isinstance(expires_in, int)
        or not 1 <= expires_in <= _MAX_EXPIRES_IN
    ):
        expires_in = None
    return Grant(Tokens(access, refresh), expires_in)


def refresh_grant(
    client_id: str,
    refresh_token: str,
    *,
    transport: Optional[Transport] = None,
    budget: Optional[Budget] = None,
) -> Grant:
    """Exchange ``refresh_token`` for new tokens at the token endpoint.

    Sends ``client_id``, ``grant_type`` and ``refresh_token`` as a form
    and no client secret (an application without one). Makes one
    request, never retries, and stores nothing: the caller saves the
    grant (see :class:`~memanga.trackers.tokens.RefreshingTokens`).
    """
    if (
        not isinstance(client_id, str)
        or not client_id
        or mal_client_id_problem(client_id) is not None
    ):
        raise ValueError("not a MyAnimeList client ID")
    if not valid_token(refresh_token):
        raise ValueError("not a refresh token")
    register_secret(refresh_token)
    transport = transport if transport is not None else Transport(MAL)
    if transport.provider != MAL:
        raise ValueError("the transport is not for MyAnimeList")
    response = transport.send(
        "POST",
        TOKEN_URL,
        form_body={
            "client_id": client_id,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        budget=budget,
    )
    return _grant(response)


_SIGN_IN_REFUSED = "MyAnimeList did not accept the sign-in. Start again."
# RFC 7636 code_verifier: 43 to 128 unreserved characters.
_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
# What the redirect parser accepts as an authorization code.
_AUTH_CODE = re.compile(r"[\x21-\x7e]{1,4096}")


def exchange_code(
    client_id: str,
    code: str,
    verifier: str,
    redirect_uri: str,
    *,
    transport: Optional[Transport] = None,
    budget: Optional[Budget] = None,
) -> Grant:
    """Exchange the authorization ``code`` of a sign-in for tokens.

    Sends exactly ``client_id``, ``grant_type=authorization_code``,
    ``code``, ``code_verifier`` and ``redirect_uri`` (the one the
    authorization request used) as a form, and no client secret: MeManga
    is a public client. Makes one request, never retries and stores
    nothing.

    The answer must hold a refresh token; without one the sign-in could
    not be kept, so it fails with Permanent. ``invalid_grant`` or HTTP 401
    → AuthRequired ("did not accept the sign-in"); any other failure keeps
    its class and says the sign-in could not be completed.
    """
    if (
        not isinstance(client_id, str)
        or not client_id
        or mal_client_id_problem(client_id) is not None
    ):
        raise ValueError("not a MyAnimeList client ID")
    if not isinstance(code, str) or not _AUTH_CODE.fullmatch(code):
        raise ValueError("not an authorization code")
    if not isinstance(verifier, str) or not _VERIFIER.fullmatch(verifier):
        raise ValueError("not a code verifier")
    if not isinstance(redirect_uri, str) or not redirect_uri:
        raise ValueError("the redirect address is needed")
    register_secret(code)
    register_secret(verifier)
    transport = transport if transport is not None else Transport(MAL)
    if transport.provider != MAL:
        raise ValueError("the transport is not for MyAnimeList")
    try:
        response = transport.send(
            "POST",
            TOKEN_URL,
            form_body={
                "client_id": client_id,
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
            },
            budget=budget,
        )
        grant = _grant(response)
    except AuthRequired:
        raise AuthRequired(_SIGN_IN_REFUSED, provider=MAL) from None
    except RateLimited as e:
        raise type(e)(
            f"could not complete the MyAnimeList sign-in ({e})",
            provider=MAL,
            retry_after=e.retry_after,
        ) from None
    except (Transient, Permanent) as e:
        raise type(e)(
            f"could not complete the MyAnimeList sign-in ({e})", provider=MAL
        ) from None
    if grant.tokens.refresh is None:
        raise Permanent(
            "could not complete the MyAnimeList sign-in (no refresh token was sent)",
            provider=MAL,
        )
    return grant


def mal_tokens(
    store: TokenStore,
    connection_id: str,
    client_id: str,
    *,
    transport: Optional[Transport] = None,
    expires_at: Optional[float] = None,
    on_refresh: Any = None,
) -> RefreshingTokens:
    """The refreshing access token of a MyAnimeList connection, using
    ``client_id`` at the token endpoint."""
    transport = transport if transport is not None else Transport(MAL)

    def refresh(refresh_token: str, budget: Any) -> Grant:
        return refresh_grant(
            client_id, refresh_token, transport=transport, budget=budget
        )

    return RefreshingTokens(
        store,
        MAL,
        connection_id,
        refresh,
        expires_at=expires_at,
        on_refresh=on_refresh,
    )


# ── Client ──────────────────────────────────────────────────────────────


class MalClient:
    """MyAnimeList operations for the signed-in user.

    ``tokens`` gives the access token to send (``access_token(budget=)``)
    and a new one after a rejection (``refresh_after_rejection(token,
    budget=)``), as :class:`~memanga.trackers.tokens.RefreshingTokens`
    does. ``transport`` carries the requests; tests inject one with a
    fake session.

    Every method takes an optional :class:`~memanga.trackers.http.Budget`
    and makes as few requests as it needs: one refresh and one repeat
    after a 401, nothing more. Requests are spaced by the transport, so a
    budget with ``max_wait`` 0 fails a second request within the spacing
    with ``RateLimited`` instead of sleeping.
    """

    def __init__(self, tokens: Any, *, transport: Optional[Transport] = None):
        if not callable(getattr(tokens, "access_token", None)) or not callable(
            getattr(tokens, "refresh_after_rejection", None)
        ):
            raise ValueError("tokens must give access tokens and refresh them")
        self._tokens = tokens
        self._transport = transport if transport is not None else Transport(MAL)
        if self._transport.provider != MAL:
            raise ValueError("the transport is not for MyAnimeList")

    def __repr__(self) -> str:
        return "MalClient()"

    def _send(
        self,
        method: str,
        url: str,
        token: str,
        form: Optional[Mapping[str, str]],
        budget: Optional[Budget],
    ) -> Optional[Response]:
        """One request; None when the token was rejected."""
        try:
            response = self._transport.send(
                method,
                url,
                headers={"Authorization": f"Bearer {token}"},
                form_body=form,
                budget=budget,
            )
        except AuthRequired:
            # A 401 without a JSON body (transport); the same as below.
            return None
        return None if response.status == 401 else response

    def _request(
        self,
        method: str,
        url: str,
        *,
        not_found: str,
        form: Optional[Mapping[str, str]] = None,
        budget: Optional[Budget] = None,
    ) -> Dict[str, Any]:
        token = self._tokens.access_token(budget=budget)
        response = self._send(method, url, token, form, budget)
        if response is None:
            token = self._tokens.refresh_after_rejection(token, budget=budget)
            response = self._send(method, url, token, form, budget)
            if response is None:
                raise AuthRequired(_REJECTED, provider=MAL)
        return _classify(response, not_found=not_found)

    def user(self, *, budget: Optional[Budget] = None) -> Account:
        """The user the token belongs to: id and name only, whatever else
        the provider sends."""
        data = self._request(
            "GET",
            f"{API_URL}/users/@me",
            not_found="MyAnimeList did not find the signed-in user",
            budget=budget,
        )
        name = data.get("name")
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > _MAX_NAME
            or not name.isprintable()
        ):
            raise _bad("account")
        return Account(id=_id(data.get("id"), "account"), name=name.strip())

    @staticmethod
    def _list_url(offset: int) -> str:
        query = urlencode(
            [
                ("limit", PAGE_LIMIT),
                ("offset", offset),
                ("nsfw", "true"),
                ("fields", _LIST_FIELDS),
            ],
            safe=",",
        )
        return f"{API_URL}/users/@me/mangalist?{query}"

    def manga_list(
        self, *, budget: Optional[Budget] = None, max_pages: int = MAX_PAGES
    ) -> MangaList:
        """The user's whole manga list, adult series included, one item
        per series.

        Reads page after page until there is no next page. Any failing
        page fails the whole call; a list longer than ``max_pages`` pages
        is refused. ``possibly_truncated`` is always False.
        """
        if (
            isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or not 1 <= max_pages <= 100
        ):
            raise ValueError("max_pages must be from 1 to 100")
        items: Dict[int, ListItem] = {}
        offset = 0
        for _page in range(max_pages):
            data = self._request(
                "GET",
                self._list_url(offset),
                not_found="MyAnimeList did not find the list",
                budget=budget,
            )
            rows = data.get("data")
            if not isinstance(rows, list):
                raise _bad("list")
            for row in rows:
                item = _list_item(row)
                known = items.get(item.entry.media_id)
                if known is None:
                    items[item.entry.media_id] = item
                elif known.entry != item.entry:
                    raise Transient(
                        "the MyAnimeList list changed while it was read; try again",
                        provider=MAL,
                    )
            following = _next_offset(data.get("paging"), offset)
            if following is None:
                break
            offset = following
        else:
            raise Permanent(
                "the MyAnimeList list is longer than MeManga can read", provider=MAL
            )
        return MangaList(items=tuple(items.values()), possibly_truncated=False)

    def entry(
        self, media_id: int, *, budget: Optional[Budget] = None
    ) -> Optional[RemoteEntry]:
        """The list entry for the series ``media_id``, or None when the
        series is not on the list. An unknown series id fails with
        Permanent; it is never read as "not on the list"."""
        if remote_id(media_id) is None:
            raise ValueError("media id must be a positive whole number")
        query = urlencode([("fields", _ENTRY_FIELDS)], safe=",")
        data = self._request(
            "GET",
            f"{API_URL}/manga/{media_id}?{query}",
            not_found="the linked series was not found on MyAnimeList",
            budget=budget,
        )
        if _id(data.get("id"), "series") != media_id:
            raise Permanent("MyAnimeList sent another series", provider=MAL)
        status = data.get("my_list_status")
        if status is None:
            return None
        total = _optional_count(data.get("num_chapters"), "chapter count")
        return _list_status(status, media_id, total)

    def search_manga(
        self, text: str, *, limit: int = 10, budget: Optional[Budget] = None
    ) -> List[MediaInfo]:
        """Series whose title matches ``text``, in the provider's order, at
        most ``limit`` (1 to SEARCH_MAX; other numbers are brought into
        that range). One request; none, and an empty result, for a text
        shorter than MIN_SEARCH_TEXT characters once cleaned. Novels,
        one-shots and the other kinds are included and told apart by
        ``format``; adult series are included and not marked. Each result
        has its ``media_id`` and, when MyAnimeList knows it, its chapter
        count in ``total``. A series without any title is left out. Any
        other unexpected value fails the call."""
        if not isinstance(text, str):
            raise ValueError("search text must be text")
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be a whole number")
        wanted = max(1, min(limit, SEARCH_MAX))
        search = _search_text(text)
        if len(search) < MIN_SEARCH_TEXT:
            return []
        query = urlencode(
            [
                ("q", search),
                ("limit", wanted),
                ("nsfw", "true"),
                ("fields", _SEARCH_FIELDS),
            ],
            safe=",",
        )
        data = self._request(
            "GET",
            f"{API_URL}/manga?{query}",
            not_found="MyAnimeList did not find the search",
            budget=budget,
        )
        rows = data.get("data")
        if not isinstance(rows, list):
            raise _bad("series list")
        found: Dict[int, MediaInfo] = {}
        for raw in rows:
            node = _object(_object(raw, "series").get("node"), "series")
            media_id = _id(node.get("id"), "series")
            # 0 is the provider's "unknown".
            total = _optional_count(node.get("num_chapters"), "chapter count") or None
            info = _media_info(node, media_id=media_id, total=total)
            if info.titles and media_id not in found:
                found[media_id] = info
        return list(found.values())[:wanted]

    def save_progress(
        self,
        media_id: int,
        progress: int,
        *,
        status: Optional[str] = None,
        budget: Optional[Budget] = None,
    ) -> RemoteEntry:
        """Set the chapters read of ``media_id``, and its status when
        ``status`` is given (``reading`` only). The series is added when it
        is not listed. Nothing else is sent.

        The answer must hold the progress sent, and the status when one
        was sent, or the call fails. It names no series and no chapter
        count, so the returned entry's ``total`` is None.
        """
        if remote_id(media_id) is None:
            raise ValueError("media id must be a positive whole number")
        if valid_progress(progress) is None:
            raise ValueError("progress is outside the supported range")
        if status is not None and status not in WRITE_STATUSES:
            raise ValueError("MeManga only writes reading")
        form: Dict[str, str] = {"num_chapters_read": str(progress)}
        if status is not None:
            form["status"] = status
        data = self._request(
            "PATCH",
            f"{API_URL}/manga/{media_id}/my_list_status",
            not_found="the linked series was not found on MyAnimeList",
            form=form,
            budget=budget,
        )
        found = data.get("id")
        if found is not None and _id(found, "series") != media_id:
            raise Permanent("MyAnimeList saved another series", provider=MAL)
        saved = _list_status(data, media_id, None)
        if saved.progress != progress:
            raise Permanent(
                "MyAnimeList did not save the progress that was sent", provider=MAL
            )
        if status is not None and saved.status != status:
            raise Permanent(
                "MyAnimeList did not save the status that was sent", provider=MAL
            )
        return saved
