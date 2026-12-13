"""Tracker providers, errors, remote list entries, the results the
provider clients return, and series links.

A series is linked to a tracker by the provider's public media id,
stored in the series' config entry as ``trackers: {"anilist": {"id": 1}}``.
What the provider's list said about it last (its raw status and
progress) is a snapshot kept in state; see
``memanga.state_stores.trackers``. Tokens are never part of either.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import urlsplit

ANILIST = "anilist"
MAL = "mal"
PROVIDERS = (ANILIST, MAL)
PROVIDER_LABELS = {ANILIST: "AniList", MAL: "MyAnimeList"}

# Both providers use 32-bit signed integers for media and list ids.
MAX_REMOTE_ID = 2**31 - 1

# The App Redirect URL to register for a MyAnimeList client when
# ``trackers.mal.redirect_uri`` is empty.
DEFAULT_MAL_REDIRECT_URI = "http://localhost:38917/oauth/callback"


# ── Errors ──────────────────────────────────────────────────────────────


class TrackerError(Exception):
    """A tracker request did not succeed. The message is shown to the
    user as is, so it never contains a token, a code or a password."""

    def __init__(self, message: str = "", *, provider: Optional[str] = None):
        super().__init__(message)
        self.provider = provider


class AuthRequired(TrackerError):
    """The provider no longer accepts the stored sign-in; the user has to
    connect again."""


class RateLimited(TrackerError):
    """The provider asked to slow down. ``retry_after`` is in seconds,
    or None when the provider did not say."""

    def __init__(
        self,
        message: str = "",
        *,
        provider: Optional[str] = None,
        retry_after: Optional[float] = None,
    ):
        super().__init__(message, provider=provider)
        self.retry_after = retry_after


class Transient(TrackerError):
    """Offline, timed out or a provider-side failure; worth retrying."""


class Permanent(TrackerError):
    """The provider refused the request; retrying it unchanged will not
    help."""


class SignInProblem(Permanent):
    """The provider's token endpoint refused a refresh for a reason that is
    not the sign-in itself (for example an unknown client). It is about the
    connection, not about one series, and the stored tokens are kept."""


def check_provider(provider: Any) -> str:
    """``provider`` when it is a known provider id; raise ValueError."""
    if provider not in PROVIDERS:
        raise ValueError(f"unknown tracker {provider!r}")
    return provider


def remote_id(value: Any) -> Optional[int]:
    """``value`` as a provider media or list id, or None when it is not
    one (not a whole number from 1 to MAX_REMOTE_ID; booleans and text
    do not count)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 1 <= value <= MAX_REMOTE_ID else None


def _count(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


# ── Remote list entries ─────────────────────────────────────────────────


@dataclass(frozen=True)
class RemoteEntry:
    """One entry of the user's list on a provider, as the provider gave it.

    ``status`` is the provider's raw value (AniList ``CURRENT``, MAL
    ``reading``, ...), never a local status. ``repeating`` is AniList's
    ``REPEATING`` status or MAL's ``is_rereading``. ``total`` is the
    provider's chapter count; None or 0 means unknown. ``updated_at`` is
    the provider's last change in Unix seconds, when known.
    """

    provider: str
    media_id: int
    status: str
    progress: int = 0
    total: Optional[int] = None
    repeating: bool = False
    updated_at: Optional[int] = None
    entry_id: Optional[int] = None

    def __post_init__(self):
        check_provider(self.provider)
        if remote_id(self.media_id) is None:
            raise ValueError("media id must be a positive whole number")
        if not isinstance(self.status, str) or not self.status.strip():
            raise ValueError("status must be text")
        if _count(self.progress) is None:
            raise ValueError("progress must be a whole number of at least 0")
        if self.total is not None and _count(self.total) is None:
            raise ValueError("total must be a whole number of at least 0")
        if not isinstance(self.repeating, bool):
            raise ValueError("repeating must be true or false")
        if self.updated_at is not None and _count(self.updated_at) is None:
            raise ValueError("updated_at must be a whole number of seconds")
        if self.entry_id is not None and remote_id(self.entry_id) is None:
            raise ValueError("entry id must be a positive whole number")


@dataclass(frozen=True)
class Account:
    """The signed-in user of a provider."""

    id: int
    name: str


@dataclass(frozen=True)
class MediaInfo:
    """What a provider's list says about a series, for matching and display.

    ``titles`` are distinct and the provider's main title comes first; it
    may be empty. ``mal_id`` is a MyAnimeList id another provider holds for
    the series, as a cross-reference. ``media_id`` is the series' id on
    the provider and ``total`` its chapter count when the provider knows
    it; both are set for a search result and None for a list item, whose
    entry holds them. ``format`` is the provider's raw text.
    ``cover_url`` is an https address or None.
    """

    titles: Tuple[str, ...] = ()
    synonyms: Tuple[str, ...] = ()
    mal_id: Optional[int] = None
    format: Optional[str] = None
    is_adult: Optional[bool] = None
    cover_url: Optional[str] = None
    media_id: Optional[int] = None
    total: Optional[int] = None


@dataclass(frozen=True)
class ListItem:
    """One series on the user's list."""

    entry: RemoteEntry
    media: MediaInfo


@dataclass(frozen=True)
class MangaList:
    """The user's whole manga list on a provider, one item per series.

    ``possibly_truncated`` is True when the list reached a provider's
    collection cap, so its least recently updated entries may be missing.
    """

    items: Tuple[ListItem, ...]
    possibly_truncated: bool = False


# Fields of a snapshot record in state that describe the remote entry.
# The store adds ``connection_id``; other keys (sync bookkeeping) are kept.
SNAPSHOT_FIELDS = (
    "media_id",
    "entry_id",
    "remote_status",
    "remote_repeating",
    "remote_progress",
    "remote_total",
    "remote_updated_at",
    "fetched_at",
)


def snapshot_record(entry: RemoteEntry, fetched_at: str) -> Dict[str, Any]:
    """The state record for ``entry``, fetched at ``fetched_at`` (an ISO
    time)."""
    if not isinstance(fetched_at, str) or not fetched_at:
        raise ValueError("fetched_at must be a time")
    return {
        "media_id": entry.media_id,
        "entry_id": entry.entry_id,
        "remote_status": entry.status,
        "remote_repeating": entry.repeating,
        "remote_progress": entry.progress,
        "remote_total": entry.total,
        "remote_updated_at": entry.updated_at,
        "fetched_at": fetched_at,
    }


def entry_from_record(provider: str, record: Any) -> Optional[RemoteEntry]:
    """The remote entry a state record describes, or None when the record
    is not a usable snapshot (hand-edited, or from another version)."""
    if not isinstance(record, Mapping):
        return None
    try:
        return RemoteEntry(
            provider=provider,
            media_id=record.get("media_id"),
            status=record.get("remote_status"),
            progress=record.get("remote_progress", 0),
            total=record.get("remote_total"),
            repeating=record.get("remote_repeating", False),
            updated_at=record.get("remote_updated_at"),
            entry_id=record.get("entry_id"),
        )
    except ValueError:
        return None


# ── Series links (config entry ``trackers``) ────────────────────────────

LINKS_KEY = "trackers"


def binding_problem(value: Any) -> Optional[str]:
    """Why ``value`` is not a valid ``trackers`` value of a series, or
    None. Strict: only known providers, each ``{"id": positive number}``
    and nothing else. Used where data comes from outside (backups)."""
    if not isinstance(value, Mapping):
        return "expected an object"
    for provider, link in value.items():
        if provider not in PROVIDERS:
            return "unknown tracker"
        if not isinstance(link, Mapping) or set(link) != {"id"}:
            return 'expected {"id": NUMBER} for each tracker'
        if remote_id(link["id"]) is None:
            return "tracker id must be a positive whole number"
    return None


def parse_bindings(value: Any) -> Dict[str, int]:
    """``{provider: media id}`` from a series' ``trackers`` value.

    Lenient: anything malformed (a hand edit, a newer version's extra
    data) is left out instead of failing, so a bad link never breaks
    reading the library.
    """
    if not isinstance(value, Mapping):
        return {}
    found = {}
    for provider in PROVIDERS:
        link = value.get(provider)
        if isinstance(link, Mapping):
            media_id = remote_id(link.get("id"))
            if media_id is not None:
                found[provider] = media_id
    return found


def bindings_value(ids: Mapping[str, int]) -> Dict[str, Dict[str, int]]:
    """The stored form of ``{provider: media id}``, in provider order."""
    return {p: {"id": ids[p]} for p in PROVIDERS if p in ids}


def manga_bindings(manga: Mapping[str, Any]) -> Dict[str, int]:
    """``{provider: media id}`` of a series config entry."""
    return parse_bindings(manga.get(LINKS_KEY)) if isinstance(manga, Mapping) else {}


def set_binding(manga: Dict[str, Any], provider: str, media_id: int) -> bool:
    """Link the series entry ``manga`` to ``media_id`` on ``provider``, in
    place (for ``Config.update_manga``). Returns whether it changed.
    Malformed links on the entry are dropped."""
    check_provider(provider)
    if remote_id(media_id) is None:
        raise ValueError("tracker id must be a positive whole number")
    ids = manga_bindings(manga)
    before = manga.get(LINKS_KEY)
    ids[provider] = media_id
    manga[LINKS_KEY] = bindings_value(ids)
    return manga[LINKS_KEY] != before


def remove_binding(manga: Dict[str, Any], provider: str) -> bool:
    """Unlink the series entry ``manga`` from ``provider``, in place.
    Returns whether a link was removed. The key goes when no link is
    left."""
    check_provider(provider)
    ids = manga_bindings(manga)
    if provider not in ids:
        return False
    del ids[provider]
    if ids:
        manga[LINKS_KEY] = bindings_value(ids)
    else:
        manga.pop(LINKS_KEY, None)
    return True


# ── Settings checks (``trackers.*`` config keys) ────────────────────────
# Messages never contain the value: a pasted secret must not be echoed.

_ANILIST_CLIENT_ID = re.compile(r"[0-9]{1,12}")
# A MyAnimeList client ID is an opaque token; accept URL-safe characters.
_MAL_CLIENT_ID = re.compile(r"[A-Za-z0-9._~-]{1,128}")
_LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


def anilist_client_id_problem(value: str) -> Optional[str]:
    """Why ``value`` is not an AniList client ID (or empty), or None."""
    if value == "" or _ANILIST_CLIENT_ID.fullmatch(value):
        return None
    return (
        "expected the AniList client ID (digits only); MeManga never "
        "needs the client secret"
    )


def mal_client_id_problem(value: str) -> Optional[str]:
    """Why ``value`` is not a MyAnimeList client ID (or empty), or None."""
    if value == "" or _MAL_CLIENT_ID.fullmatch(value):
        return None
    return "expected the MyAnimeList client ID (letters, digits, '.', '_', '~' or '-')"


def redirect_uri_problem(value: str) -> Optional[str]:
    """Why ``value`` is not a loopback redirect address (or empty), or None.

    It must be ``http://`` on ``localhost``, ``127.0.0.1`` or ``[::1]``
    with a port and a path, and nothing else (no user, query or
    fragment): MeManga listens there, on this computer only.
    """
    if value == "":
        return None
    reason = (
        "expected http://localhost:PORT/PATH, http://127.0.0.1:PORT/PATH "
        "or http://[::1]:PORT/PATH"
    )
    if any(c.isspace() for c in value):
        return reason
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return reason
    if (
        parts.scheme != "http"
        or parts.hostname not in _LOOPBACK_HOSTS
        or "@" in parts.netloc
        or port is None
        or not 1 <= port <= 65535
        or not parts.path.startswith("/")
        or parts.query
        or parts.fragment
        or "?" in value
        or "#" in value
    ):
        return reason
    return None
