"""Importing tracker lists into the library: plan, preview, apply; and
linking one series by hand.

Shared by the CLI and the desktop app; nothing here prints or prompts,
and it imports neither the CLI nor Qt.

1. :func:`fetch_lists` reads each provider's whole list after checking
   that the stored sign-in still belongs to the connected account. Only
   reads; the one thing it may write is the connection's own upkeep (a
   due MyAnimeList refresh, or a connection marked ``reauth_required``).
2. :func:`build_plan` turns the lists into a :class:`Plan`: one row per
   series, matched against the library (D9), nothing written. Every row
   starts with no source and no auto-download.
3. The front end changes rows only through the :class:`Plan` methods,
   which apply the same rules a plan file is checked with
   (:func:`load_plan`, :func:`check_plan`).
4. :func:`apply_plan` checks the plan again with the config and state
   locked and writes both files: state first, then the config. A failure
   at any point puts both files back as they were.

Import never sends anything to a provider and never marks anything to
be sent. :func:`link` and :func:`unlink` make no request at all.

The caller holds the config folder lock (``ConfigDirLock``) for
everything here that writes.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import stat
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urlsplit

from .accounts import OK, REAUTH_REQUIRED, client_id_for
from .mapping import (
    COMPLETED,
    ON_HOLD,
    PLAN,
    READING,
    ImportProjection,
    download_baseline,
    import_projection,
    needs_push,
    valid_progress,
)
from .model import (
    ANILIST,
    LINKS_KEY,
    MAL,
    MAX_REMOTE_ID,
    PROVIDER_LABELS,
    PROVIDERS,
    AuthRequired,
    ListItem,
    MangaList,
    RemoteEntry,
    TrackerError,
    bindings_value,
    check_provider,
    manga_bindings,
    remote_id,
    remove_binding,
    set_binding,
    snapshot_record,
)
from .tokens import TokenStore, valid_connection_id

logger = logging.getLogger(__name__)

# ── Plan file ───────────────────────────────────────────────────────────

PLAN_KEY = "memanga_tracker_import"
PLAN_VERSION = 1
MAX_PLAN_BYTES = 32 * 1024 * 1024
MAX_ROWS = 60_000
MAX_PLAN_AGE = timedelta(hours=24)
MAX_CLOCK_SKEW = timedelta(minutes=5)

MAX_ROW_TITLES = 12
MAX_REMOTE_TITLE = 300
MAX_TITLE = 200
MAX_SOURCE_URL = 2048
MAX_PAGE_URL = 2048
_MAX_TEXT = 2000  # candidates, notes and other plain text in a plan
_MAX_WORD = 64  # raw statuses and formats

# Row match states, in the order a preview counts them.
NEW = "new"
SUGGESTED = "suggested"
LINKED = "linked"
NEEDS_CHOICE = "needs_choice"
TITLE_IN_USE = "title_in_use"
SKIPPED = "skipped"
MATCHES = (NEW, SUGGESTED, LINKED, NEEDS_CHOICE, TITLE_IN_USE, SKIPPED)
# Rows that may create an entry, and rows that may link to one.
_CAN_CREATE = frozenset({NEW, TITLE_IN_USE, NEEDS_CHOICE})
_CAN_LINK = frozenset({SUGGESTED, NEEDS_CHOICE, TITLE_IN_USE})

_TOP_KEYS = (PLAN_KEY, "created_at", "connections", "library", "facts", "rows")
_ROW_KEYS = (
    "key",
    "remote",
    "titles",
    "format",
    "cover_url",
    "match",
    "candidates",
    "conflict",
    "note",
    "select",
    "title",
    "link_to",
    "follow",
    "source_url",
    "auto_download",
)
EDITABLE = ("select", "title", "link_to", "follow", "source_url", "auto_download")
_REMOTE_KEYS = (
    "media_id",
    "entry_id",
    "status",
    "repeating",
    "progress",
    "total",
    "updated_at",
)
_HEX64 = re.compile(r"[0-9a-f]{64}")
_DIGITS = re.compile(r"[0-9]{1,10}")
_HOST_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")

# Formats listed but not selected by default.
NOVEL_FORMATS = frozenset({"NOVEL", "light_novel", "novel"})

# Least downloading first: the default to follow when dates cannot decide.
_DROPPED_RANK = 0
_STATUS_RANK = {PLAN: 1, ON_HOLD: 2, COMPLETED: 3, READING: 4}


class PlanError(TrackerError):
    """A plan, a plan file or a row change was refused. Nothing was
    changed. The message never repeats the refused value."""


class Cancelled(TrackerError):
    """The front end cancelled the fetch."""


class LinkConflict(TrackerError):
    """A link was refused. ``owner`` is the series the id is linked to,
    or ``existing_id`` the id the series is already linked to."""

    def __init__(
        self,
        message: str,
        *,
        provider: Optional[str] = None,
        owner: Optional[str] = None,
        existing_id: Optional[int] = None,
    ):
        super().__init__(message, provider=provider)
        self.owner = owner
        self.existing_id = existing_id


class RollbackFailed(TrackerError):
    """A change failed and a file could not be put back as it was. The
    message says which and what to do."""


# ── Small helpers ───────────────────────────────────────────────────────


def _now(now: Optional[datetime]) -> datetime:
    value = now if now is not None else datetime.now(timezone.utc)
    if value.tzinfo is None:
        raise ValueError("now must be an aware datetime")
    return value


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _folder_key(title: str) -> str:
    from ..downloader.naming import _download_folder_key

    return _download_folder_key(title)


def _normalized(title: str) -> str:
    """D9's title key: NFKC, casefolded, punctuation and spaces removed."""
    text = unicodedata.normalize("NFKC", title).casefold()
    return "".join(c for c in text if unicodedata.category(c)[0] not in ("P", "Z", "C"))


def _has_control(text: str) -> bool:
    return any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in text)


def title_problem(value: Any) -> Optional[str]:
    """Why ``value`` cannot be the title of a new series, or None."""
    if not isinstance(value, str):
        return "the title must be text"
    text = value.strip()
    if not text:
        return "the title is empty"
    if len(text) > MAX_TITLE:
        return f"the title is longer than {MAX_TITLE} characters"
    if _has_control(text):
        return "the title contains control characters"
    return None


def _source_host(url: str) -> Optional[str]:
    """The source key of ``url`` (host, lowercase, without ``www.``), or
    None when it is not a plain http(s) address."""
    if len(url) > MAX_SOURCE_URL or any(c.isspace() for c in url) or _has_control(url):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or "@" in parts.netloc:
        return None
    if port is not None or ":" in parts.netloc.rsplit("]", 1)[-1]:
        return None
    host = (parts.hostname or "").rstrip(".")
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if not host or len(host) > 253:
        return None
    if not all(_HOST_LABEL.fullmatch(label) for label in host.split(".")):
        return None
    return host[4:] if host.startswith("www.") else host


def source_url_problem(value: Any) -> Optional[str]:
    """Why ``value`` cannot be a series' source address, or None: an
    http(s) address of at most 2048 characters without user info, port,
    spaces or control characters, on a supported source (the rule of
    ``memanga add`` without ``--force``)."""
    if not isinstance(value, str):
        return "the source address must be text"
    host = _source_host(value)
    if host is None:
        return "the source address is not a plain http(s) address"
    from ..scrapers import list_supported_sources

    if not any(host == s or host.endswith("." + s) for s in list_supported_sources()):
        return "the source address is not on a supported source"
    return None


# ── Library view ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Local:
    """What matching and the plan rules need from the current library."""

    titles: Dict[str, Dict[str, int]]  # exact title -> bindings
    casefolded: frozenset
    folder_keys: frozenset
    bound: Dict[Tuple[str, int], str]  # (provider, media id) -> title
    digest: str

    @classmethod
    def of(cls, config: Any) -> "_Local":
        titles: Dict[str, Dict[str, int]] = {}
        bound: Dict[Tuple[str, int], str] = {}
        rows = []
        folded, keys = set(), set()
        for entry in config.get("manga", []) or []:
            if not isinstance(entry, dict) or not isinstance(entry.get("title"), str):
                continue
            title = entry["title"]
            ids = manga_bindings(entry)
            titles.setdefault(title, ids)
            for provider, media_id in ids.items():
                bound.setdefault((provider, media_id), title)
            key = _folder_key(title)
            folded.add(title.casefold())
            keys.add(key)
            rows.append([title, key, bindings_value(ids)])
        rows.sort(key=_canonical)
        return cls(titles, frozenset(folded), frozenset(keys), bound, _sha256(rows))

    def title_free(self, title: str) -> bool:
        return (
            title.casefold() not in self.casefolded
            and _folder_key(title) not in self.folder_keys
        )


def library_digest(config: Any) -> str:
    """The ``library`` hash of a plan: titles, folder keys and links of
    the current series. Status, mode and sources are left out."""
    return _Local.of(config).digest


# ── Rows and plans ──────────────────────────────────────────────────────


@dataclass
class Row:
    """One series of the fetched lists. The six fields after ``note`` are
    the editable ones; change them through the :class:`Plan` methods."""

    key: str
    remote: Dict[str, RemoteEntry]
    titles: Tuple[str, ...]
    format: Optional[str]
    cover_url: Optional[str]
    match: str
    candidates: Tuple[str, ...]
    conflict: bool
    note: str
    select: bool = False
    title: Optional[str] = None
    link_to: Optional[str] = None
    follow: str = ""
    source_url: Optional[str] = None
    auto_download: bool = False

    @property
    def providers(self) -> Tuple[str, ...]:
        return tuple(p for p in PROVIDERS if p in self.remote)

    @property
    def progress(self) -> int:
        """X: the highest progress of the row's providers."""
        values = [valid_progress(e.progress) for e in self.remote.values()]
        return max((v for v in values if v is not None), default=0)

    @property
    def projection(self) -> Optional[ImportProjection]:
        entry = self.remote.get(self.follow)
        if entry is None:
            return None
        return import_projection(self.follow, entry.status, entry.repeating)

    @property
    def status(self) -> Optional[str]:
        """The local status of a series this row creates."""
        projection = self.projection
        return projection.status if projection is not None else None

    @property
    def creates(self) -> bool:
        return self.select and self.link_to is None and self.match in _CAN_CREATE

    @property
    def links(self) -> bool:
        return self.select and self.link_to is not None

    @property
    def new_title(self) -> Optional[str]:
        return self.title.strip() if isinstance(self.title, str) else None

    def facts(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "remote": {p: _remote_dict(e) for p, e in self.remote.items()},
            "titles": list(self.titles),
            "format": self.format,
            "cover_url": self.cover_url,
            "match": self.match,
            "candidates": list(self.candidates),
            "conflict": self.conflict,
            "note": self.note,
        }

    def to_dict(self) -> Dict[str, Any]:
        data = self.facts()
        data.update(
            select=self.select,
            title=self.title,
            link_to=self.link_to,
            follow=self.follow,
            source_url=self.source_url,
            auto_download=self.auto_download,
        )
        return data


def _remote_dict(entry: RemoteEntry) -> Dict[str, Any]:
    return {
        "media_id": entry.media_id,
        "entry_id": entry.entry_id,
        "status": entry.status,
        "repeating": entry.repeating,
        "progress": entry.progress,
        "total": entry.total,
        "updated_at": entry.updated_at,
    }


def _row_key(remote: Dict[str, RemoteEntry]) -> str:
    return "+".join(f"{p}:{remote[p].media_id}" for p in PROVIDERS if p in remote)


@dataclass(frozen=True)
class Totals:
    """What applying the plan as it stands does."""

    add: int
    link: int
    auto_download: int
    refresh: int


@dataclass
class Plan:
    """An import plan: what was fetched, how each series matches, and the
    user's choices. ``connections`` holds the ``connection_id`` of each
    fetched provider; a plan never holds an account id, account name or
    token."""

    created_at: str
    connections: Dict[str, str]
    library: str
    rows: List[Row]
    _local: Optional[_Local] = field(default=None, repr=False, compare=False)

    def facts_digest(self) -> str:
        return _sha256(
            {
                "created_at": self.created_at,
                "connections": self.connections,
                "library": self.library,
                "rows": [row.facts() for row in self.rows],
            }
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            PLAN_KEY: PLAN_VERSION,
            "created_at": self.created_at,
            "connections": dict(self.connections),
            "library": self.library,
            "facts": self.facts_digest(),
            "rows": [row.to_dict() for row in self.rows],
        }

    def row(self, key: str) -> Row:
        for row in self.rows:
            if row.key == key:
                return row
        raise PlanError("there is no such row in the plan")

    def counts(self) -> Dict[str, int]:
        found = Counter(row.match for row in self.rows)
        return {match: found.get(match, 0) for match in MATCHES}

    def totals(self) -> Totals:
        return Totals(
            add=sum(1 for r in self.rows if r.creates),
            link=sum(1 for r in self.rows if r.links),
            auto_download=sum(1 for r in self.rows if r.creates and r.auto_download),
            refresh=sum(1 for r in self.rows if r.match == LINKED),
        )

    def reading_rows(self) -> List[Row]:
        """Selected rows that create a reading series: the ones a source
        is offered for."""
        return [r for r in self.rows if r.creates and r.status == READING]

    def can_auto_download(self, key: str) -> bool:
        """Whether auto-download may be switched on for the row now."""
        row = self.row(key)
        if row.auto_download:
            return True
        trial = replace(row, auto_download=True)
        return _row_problem(trial, self._local) is None

    # Edits. Each applies the row rules (G3) and changes nothing when
    # they refuse; the whole plan is checked again by check_plan.

    def _edit(self, key: str, **changes: Any) -> Row:
        row = self.row(key)
        trial = replace(row, **changes)
        problem = _row_problem(trial, self._local)
        if problem is None and _shares_a_title(self.rows, trial):
            problem = _UNRESOLVED.format(where=f"row {trial.key}")
        if problem is not None:
            raise PlanError(problem)
        for name, value in changes.items():
            setattr(row, name, value)
        return row

    def set_select(self, key: str, value: bool) -> Row:
        if not isinstance(value, bool):
            raise PlanError("select must be true or false")
        return self._edit(key, select=value)

    def set_title(self, key: str, value: str) -> Row:
        problem = title_problem(value)
        if problem is not None:
            raise PlanError(problem)
        return self._edit(key, title=value.strip())

    def set_link(self, key: str, value: Optional[str]) -> Row:
        return self._edit(key, link_to=value)

    def set_follow(self, key: str, provider: str) -> Row:
        return self._edit(key, follow=provider)

    def set_source(self, key: str, url: Optional[str]) -> Row:
        if url is not None:
            if not isinstance(url, str):
                raise PlanError("the source address must be text")
            url = url.strip()
        return self._edit(key, source_url=url)

    def set_auto_download(self, key: str, value: bool) -> Row:
        if not isinstance(value, bool):
            raise PlanError("auto_download must be true or false")
        return self._edit(key, auto_download=value)


_UNRESOLVED = "{where}: choose a series to link to, or a title that is not in use"


def _shares_a_title(rows: Iterable[Row], row: Row) -> bool:
    """Whether a selected title-in-use or needs-choice row that creates
    a series still has the title (or download folder) of another row
    that would create one. Such rows have no winner: the user renames or
    links one of them first."""
    if not (row.creates and row.match in (NEEDS_CHOICE, TITLE_IN_USE)):
        return False
    title = row.new_title or ""
    folded, key = title.casefold(), _folder_key(title)
    for other in rows:
        if other.key == row.key or other.match not in _CAN_CREATE:
            continue
        if other.link_to is not None or other.new_title is None:
            continue
        if other.new_title.casefold() == folded or _folder_key(other.new_title) == key:
            return True
    return False


def _row_problem(row: Row, local: Optional[_Local]) -> Optional[str]:
    """Why the row's editable fields break a rule (G3), or None. Rules
    that need the library are applied when ``local`` is given."""
    where = f"row {row.key}"
    if row.follow not in row.remote:
        return f"{where}: follow must name a tracker of the row"
    if row.match in (LINKED, SKIPPED):
        if (
            row.select
            or row.title is not None
            or row.link_to is not None
            or row.source_url is not None
            or row.auto_download
        ):
            return f"{where}: a {row.match} row cannot be selected or changed"
        return None
    if row.projection is None:
        return f"{where}: the tracker status is not known"
    if row.match in _CAN_CREATE:
        problem = title_problem(row.title)
        if problem is not None:
            return f"{where}: {problem}"
    elif row.title is not None:
        return f"{where}: a title is only set on a row that creates a series"
    if row.link_to is not None:
        if row.match not in _CAN_LINK or row.link_to not in row.candidates:
            return (
                f"{where}: link_to must be one of the row's candidates; use "
                "tracker link for any other series"
            )
    if row.select:
        if row.match == SUGGESTED and row.link_to is None:
            return f"{where}: choose the series to link to, or do not select it"
        if row.match in (NEEDS_CHOICE, TITLE_IN_USE) and row.link_to is None:
            title = row.new_title
            if local is not None and (title is None or not local.title_free(title)):
                return _UNRESOLVED.format(where=where)
    if row.source_url is not None:
        if row.match not in _CAN_CREATE or row.link_to is not None:
            return f"{where}: a source is only set on a row that creates a series"
        problem = source_url_problem(row.source_url)
        if problem is not None:
            return f"{where}: {problem}"
    if row.auto_download:
        if not row.creates:
            return f"{where}: auto-download needs a selected row that creates a series"
        projection = row.projection
        if (
            projection is None
            or projection.status != READING
            or not projection.allow_auto_download
        ):
            return f"{where}: auto-download is only for a series being read"
        if row.source_url is None:
            return f"{where}: auto-download needs a source"
        if row.progress < 1:
            return (
                f"{where}: auto-download needs progress of at least 1 on the "
                "tracker; import it as manual and switch later"
            )
    return None


def _plan_problem(plan: Plan, local: _Local) -> Optional[str]:
    """Rules over the selected rows together (G3), or None."""
    new_titles: Set[str] = set()
    new_keys: Set[str] = set()
    targets: Set[Tuple[str, str]] = set()
    taken: Set[Tuple[str, int]] = set()
    for row in plan.rows:
        problem = _row_problem(row, local)
        if problem is None and _shares_a_title(plan.rows, row):
            problem = _UNRESOLVED.format(where=f"row {row.key}")
        if problem is not None:
            return problem
        if row.match == LINKED:
            provider = row.providers[0]
            media_id = row.remote[provider].media_id
            if (
                len(row.remote) != 1
                or len(row.candidates) != 1
                or local.bound.get((provider, media_id)) != row.candidates[0]
            ):
                return "the library changed since this plan was made"
            continue
        if not row.select:
            continue
        where = f"row {row.key}"
        for provider, entry in row.remote.items():
            pair = (provider, entry.media_id)
            owner = local.bound.get(pair)
            if owner is not None:
                return (
                    f"{where}: that tracker entry is already linked to another series"
                )
            if pair in taken:
                return f"{where}: that tracker entry is in two rows"
            taken.add(pair)
        if row.link_to is not None:
            ids = local.titles.get(row.link_to)
            if ids is None:
                return "the library changed since this plan was made"
            for provider in row.providers:
                if provider in ids:
                    return (
                        f"{where}: the series is already linked on "
                        f"{PROVIDER_LABELS[provider]}; import never replaces a link"
                    )
                if (row.link_to, provider) in targets:
                    return f"{where}: two rows link the same series on one tracker"
                targets.add((row.link_to, provider))
            continue
        title = row.new_title or ""
        folded, key = title.casefold(), _folder_key(title)
        if not local.title_free(title):
            return f"{where}: the title is already in the library"
        if folded in new_titles or key in new_keys:
            return f"{where}: two new series would have the same title or folder"
        new_titles.add(folded)
        new_keys.add(key)
    return None


# ── Fetching ────────────────────────────────────────────────────────────


@dataclass(frozen=True, repr=False)
class Opened:
    """A client for a stored connection. ``account_id`` is the account
    the connection was made for; it never leaves this object."""

    provider: str
    connection_id: str
    account_id: int
    client: Any

    def __repr__(self) -> str:
        return f"Opened({self.provider!r})"


def open_client(
    config: Any,
    state: Any,
    provider: str,
    token_store: Optional[TokenStore] = None,
    *,
    transport: Any = None,
) -> Opened:
    """A client for ``provider``'s stored connection. No request; reads
    the token store. Raises TrackerError ("connect first") when there is
    no usable connection, AuthRequired when it needs a new sign-in.

    A MyAnimeList refresh made later by the client records the new
    expiry in the account block and saves the state (connection upkeep).
    """
    check_provider(provider)
    label = PROVIDER_LABELS[provider]
    block = state.trackers.get_account(provider)
    if block is None:
        raise TrackerError(
            f"{label} is not connected; connect it first.", provider=provider
        )
    connection_id = block.get("connection_id")
    account_id = remote_id(block["account"].get("id"))
    if not valid_connection_id(connection_id) or account_id is None:
        raise AuthRequired(
            f"The {label} connection is incomplete; connect again.", provider=provider
        )
    if block.get("auth_state") == REAUTH_REQUIRED:
        raise AuthRequired(
            f"{label} no longer accepts the stored sign-in; connect again.",
            provider=provider,
        )
    store = token_store if token_store is not None else TokenStore(state.config_dir)
    tokens = store.load(provider, connection_id)
    if tokens is None:
        raise AuthRequired(
            f"The {label} sign-in is missing; connect again.", provider=provider
        )
    if provider == ANILIST:
        from .anilist import AniListClient

        try:
            client: Any = AniListClient(tokens.access, transport=transport)
        except ValueError:
            raise AuthRequired(
                "The stored AniList sign-in is not usable; connect again.",
                provider=ANILIST,
            ) from None
        return Opened(ANILIST, connection_id, account_id, client)

    from .mal import MalClient, mal_tokens

    def recorded(expires_at: Optional[float], location: str) -> None:
        current = state.trackers.get_account(MAL)
        if current is None or current.get("connection_id") != connection_id:
            return
        state.trackers.update_account(
            MAL,
            expires_at=None if expires_at is None else int(expires_at),
            token_store=location,
            auth_state=OK,
        )
        state.save()

    expires_at = block.get("expires_at")
    if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
        expires_at = None
    refreshing = mal_tokens(
        store,
        connection_id,
        client_id_for(config, MAL),
        transport=transport,
        expires_at=expires_at,
        on_refresh=recorded,
    )
    return Opened(
        MAL, connection_id, account_id, MalClient(refreshing, transport=transport)
    )


@dataclass(frozen=True)
class Fetched:
    """The fetched lists by provider, the ``connection_id`` each was read
    for, and warnings to show (a list that may be truncated)."""

    lists: Dict[str, MangaList]
    connections: Dict[str, str]
    warnings: Tuple[str, ...] = ()


def _check_cancel(cancel: Optional[Callable[[], bool]]) -> None:
    if cancel is not None and cancel():
        raise Cancelled("Cancelled. Nothing was changed.")


def _mark_reauth(state: Any, provider: str, connection_id: str) -> None:
    block = state.trackers.get_account(provider)
    if block is None or block.get("connection_id") != connection_id:
        return
    try:
        state.trackers.update_account(provider, auth_state=REAUTH_REQUIRED)
        state.save()
    except Exception as e:  # the sign-in error is what the user needs
        logger.debug("Could not record the sign-in state (%s)", type(e).__name__)


def fetch_lists(
    config: Any,
    state: Any,
    providers: Iterable[str],
    cancel: Optional[Callable[[], bool]] = None,
    *,
    token_store: Optional[TokenStore] = None,
    transports: Optional[Dict[str, Any]] = None,
) -> Fetched:
    """Read the whole list of each provider (G4).

    For each one: the stored connection must be usable; the provider
    must say the sign-in belongs to the connected account; the whole list
    is read; the connection must still be the same afterwards. Any
    failure stops the fetch: a partial list is never returned.
    ``cancel()`` is asked between steps.
    """
    wanted = set(providers)
    for provider in wanted:
        check_provider(provider)
    ordered = [p for p in PROVIDERS if p in wanted]
    if not ordered:
        raise ValueError("no tracker to fetch")
    lists: Dict[str, MangaList] = {}
    connections: Dict[str, str] = {}
    warnings: List[str] = []
    for provider in ordered:
        label = PROVIDER_LABELS[provider]
        _check_cancel(cancel)
        opened = open_client(
            config,
            state,
            provider,
            token_store,
            transport=(transports or {}).get(provider),
        )
        try:
            if provider == ANILIST:
                account = opened.client.viewer()
            else:
                account = opened.client.user()
            if account.id != opened.account_id:
                raise TrackerError(
                    f"The stored {label} sign-in belongs to another account; "
                    "connect again. Nothing was changed.",
                    provider=provider,
                )
            _check_cancel(cancel)
            if provider == ANILIST:
                fetched = opened.client.manga_list(account.id)
            else:
                fetched = opened.client.manga_list()
        except AuthRequired:
            _mark_reauth(state, provider, opened.connection_id)
            raise
        except ValueError:
            # A setting the client refuses, such as a MyAnimeList client
            # ID that is no longer set when the sign-in has to be renewed.
            raise TrackerError(
                f"{label} could not be read with the current settings "
                f"(trackers.{provider}.client_id). Nothing was changed.",
                provider=provider,
            ) from None
        block = state.trackers.get_account(provider)
        if block is None or block.get("connection_id") != opened.connection_id:
            raise TrackerError(
                f"The {label} connection changed while its list was read; "
                "nothing was changed.",
                provider=provider,
            )
        lists[provider] = fetched
        connections[provider] = opened.connection_id
        if fetched.possibly_truncated:
            warnings.append(
                f"{label} returned {len(fetched.items)} entries; the provider "
                "may have left out the least recently updated ones."
            )
    _check_cancel(cancel)
    return Fetched(lists, connections, tuple(warnings))


# ── Building a plan ─────────────────────────────────────────────────────


def _item_titles(items: Iterable[ListItem]) -> Tuple[str, ...]:
    seen: List[str] = []
    for item in items:
        for text in (*item.media.titles, *item.media.synonyms):
            if (
                isinstance(text, str)
                and text.strip()
                and len(text) <= MAX_REMOTE_TITLE
                and not _has_control(text)
                and text not in seen
            ):
                seen.append(text)
    return tuple(seen[:MAX_ROW_TITLES])


def _rank(provider: str, entry: RemoteEntry) -> int:
    projection = import_projection(provider, entry.status, entry.repeating)
    if projection is None:
        return 99
    if not projection.allow_auto_download:
        return _DROPPED_RANK
    return _STATUS_RANK.get(projection.status, 99)


def _projection_label(provider: str, entry: RemoteEntry) -> Tuple[Any, ...]:
    projection = import_projection(provider, entry.status, entry.repeating)
    if projection is None:
        return (None,)
    return (projection.status, projection.allow_auto_download)


def default_follow(
    remote: Dict[str, RemoteEntry], prefer: Optional[str] = None
) -> Tuple[str, bool, str]:
    """``(follow, conflict, note)`` for a row (G5)."""
    providers = [p for p in PROVIDERS if p in remote]
    if len(providers) == 1:
        return providers[0], False, ""
    labels = {_projection_label(p, remote[p]) for p in providers}
    conflict = len(labels) > 1
    reason = ""
    if prefer in remote:
        follow = prefer
        reason = "chosen with --prefer"
    else:
        times = {p: remote[p].updated_at for p in providers}
        values = list(times.values())
        if all(v is not None for v in values) and len(set(values)) == len(values):
            follow = max(providers, key=lambda p: times[p] or 0)
            reason = "updated later"
        else:
            follow = min(
                providers, key=lambda p: (_rank(p, remote[p]), providers.index(p))
            )
            reason = "the dates could not decide"
    note = ""
    if conflict:
        sides = " · ".join(
            f"{PROVIDER_LABELS[p]}: {remote[p].status}" for p in providers
        )
        note = f"{sides}; following {PROVIDER_LABELS[follow]} ({reason})"
    return follow, conflict, note


def _dropped_note(provider: str, entry: RemoteEntry) -> str:
    projection = import_projection(provider, entry.status, entry.repeating)
    if projection is not None and not projection.allow_auto_download:
        return f"Plan to read · dropped on {PROVIDER_LABELS[provider]}"
    return ""


def _join(*notes: str) -> str:
    return "; ".join(n for n in notes if n)


def _first_title(titles: Tuple[str, ...]) -> Optional[str]:
    for text in titles:
        if title_problem(text) is None:
            return text.strip()
    return None


def _skip_reason(provider: str, entry: RemoteEntry) -> Optional[str]:
    label = PROVIDER_LABELS[provider]
    if import_projection(provider, entry.status, entry.repeating) is None:
        return f"skipped: {label} status not known to this version"
    if valid_progress(entry.progress) is None:
        return f"skipped: {label} progress is outside the supported range"
    return None


def build_plan(
    config: Any,
    state: Any,
    fetched: Fetched,
    prefer: Optional[str] = None,
    statuses: Optional[Iterable[str]] = None,
    now: Optional[datetime] = None,
) -> Plan:
    """The import plan for ``fetched`` against the current library.
    Reads only. Rows are in a fixed order (provider, then media id), so
    the same lists and library always give the same plan.

    ``prefer`` is the provider a merged row follows by default;
    ``statuses`` keeps only rows whose followed status projects to one of
    them.
    """
    del state  # the plan depends on the library and the lists only
    if prefer is not None:
        check_provider(prefer)
    created_at = _iso(_now(now))
    local = _Local.of(config)
    providers = [p for p in PROVIDERS if p in fetched.lists]
    items: Dict[str, List[ListItem]] = {
        p: sorted(fetched.lists[p].items, key=lambda i: i.entry.media_id)
        for p in providers
    }

    rows: List[Row] = []
    loose: Dict[Tuple[str, int], ListItem] = {}
    for provider in providers:
        for item in items[provider]:
            entry = item.entry
            remote = {provider: entry}
            reason = _skip_reason(provider, entry)
            bound_title = local.bound.get((provider, entry.media_id))
            if reason is not None:
                rows.append(_fixed_row(remote, item, SKIPPED, (), reason))
            elif bound_title is not None:
                rows.append(
                    _fixed_row(
                        remote,
                        item,
                        LINKED,
                        (bound_title,),
                        _dropped_note(provider, entry),
                    )
                )
            else:
                loose[(provider, entry.media_id)] = item

    # Cross-provider ids (D9 step 2), from AniList's idMal. Ambiguous ones
    # (two AniList entries naming one MAL id) are never used.
    mal_refs: Counter = Counter()
    for item in items.get(ANILIST, ()):
        if remote_id(item.media.mal_id) is not None:
            mal_refs[item.media.mal_id] += 1
    bound_via_anilist: Dict[int, str] = {}
    for item in items.get(ANILIST, ()):
        mal_id = item.media.mal_id
        title = local.bound.get((ANILIST, item.entry.media_id))
        if (
            title is not None
            and remote_id(mal_id) is not None
            and mal_refs[mal_id] == 1
        ):
            bound_via_anilist[mal_id] = title

    groups: List[Tuple[Dict[str, ListItem], Optional[str]]] = []
    used: Set[Tuple[str, int]] = set()
    for provider in providers:
        for item in items[provider]:
            pair = (provider, item.entry.media_id)
            if pair not in loose or pair in used:
                continue
            used.add(pair)
            group = {provider: item}
            target: Optional[str] = None
            if provider == ANILIST:
                mal_id = item.media.mal_id
                if remote_id(mal_id) is not None and mal_refs[mal_id] == 1:
                    partner = (MAL, mal_id)
                    if partner in loose and partner not in used:
                        group[MAL] = loose[partner]
                        used.add(partner)
                    elif partner in local.bound:
                        owner = local.bound[partner]
                        if ANILIST not in local.titles.get(owner, {}):
                            target = owner
            else:
                owner = bound_via_anilist.get(item.entry.media_id)
                if owner is not None and MAL not in local.titles.get(owner, {}):
                    target = owner
            groups.append((group, target))

    claimed: Set[Tuple[str, str]] = set()
    for group, target in groups:
        if target is not None:
            for provider in group:
                claimed.add((target, provider))

    pending: List[Tuple[Row, List[str]]] = []
    candidate_use: Counter = Counter()
    by_key = {}
    for title in local.titles:
        by_key.setdefault(_normalized(title), []).append(title)
    for group, target in groups:
        remote = {p: group[p].entry for p in PROVIDERS if p in group}
        ordered_items = [group[p] for p in PROVIDERS if p in group]
        titles = _item_titles(ordered_items)
        follow, conflict, note = default_follow(remote, prefer)
        note = _join(note, _dropped_note(follow, remote[follow]))
        media = ordered_items[0].media
        cover = next(
            (i.media.cover_url for i in ordered_items if i.media.cover_url), None
        )
        row = Row(
            key=_row_key(remote),
            remote=remote,
            titles=titles,
            format=media.format if isinstance(media.format, str) else None,
            cover_url=cover,
            match=NEW,
            candidates=(),
            conflict=conflict,
            note=note,
            follow=follow,
        )
        new_title = _first_title(titles)
        if target is not None:
            row.match, row.candidates, row.link_to = SUGGESTED, (target,), target
            rows.append(row)
            continue
        if new_title is None:
            row.match, row.note = SKIPPED, _join(note, "skipped: no usable title")
            rows.append(row)
            continue
        row.title = new_title
        keys = {_normalized(t) for t in titles} - {""}
        matched = sorted({t for k in keys for t in by_key.get(k, ())})
        blocked = [
            t
            for t in matched
            if any(p in local.titles[t] or (t, p) in claimed for p in remote)
        ]
        allowed = [t for t in matched if t not in blocked]
        for t in allowed:
            candidate_use[t] += 1
        if blocked:
            row.match, row.candidates = TITLE_IN_USE, tuple(allowed)
        elif allowed:
            row.match, row.candidates = NEEDS_CHOICE, tuple(allowed)  # decided below
        pending.append((row, allowed))

    # Exactly one local and one remote candidate: suggested. A new title
    # taken in the library, or shared by two new rows: title in use for
    # all of them, with no winner.
    new_rows = [r for r, _ in pending if r.match == NEW]
    folded = Counter((r.new_title or "").casefold() for r in new_rows)
    folder = Counter(_folder_key(r.new_title or "") for r in new_rows)
    for row, allowed in pending:
        if (
            row.match == NEEDS_CHOICE
            and len(allowed) == 1
            and candidate_use[allowed[0]] == 1
        ):
            row.match, row.link_to = SUGGESTED, allowed[0]
            row.title = None
        elif row.match == NEW:
            title = row.new_title or ""
            if (
                not local.title_free(title)
                or folded[title.casefold()] > 1
                or folder[_folder_key(title)] > 1
            ):
                row.match = TITLE_IN_USE
        rows.append(row)

    for row in rows:
        if row.match in (NEW, SUGGESTED):
            row.select = row.format not in NOVEL_FORMATS
        if row.match == SUGGESTED:
            row.title = None
    if statuses is not None:
        keep = set(statuses)
        rows = [r for r in rows if r.match != SKIPPED and r.status in keep]
    rows.sort(key=_row_order)
    connections = {
        p: fetched.connections[p] for p in PROVIDERS if p in fetched.connections
    }
    plan = Plan(created_at, connections, local.digest, rows, local)
    for row in rows:  # every default passes the rules it is checked with
        problem = _row_problem(row, local)
        if problem is not None:  # pragma: no cover - a bug, not user input
            raise AssertionError(problem)
    return plan


def _row_order(row: Row) -> Tuple[int, int]:
    first = row.providers[0]
    return PROVIDERS.index(first), row.remote[first].media_id


def _fixed_row(
    remote: Dict[str, RemoteEntry],
    item: ListItem,
    match: str,
    candidates: Tuple[str, ...],
    note: str,
) -> Row:
    provider = next(iter(remote))
    return Row(
        key=_row_key(remote),
        remote=remote,
        titles=_item_titles([item]),
        format=item.media.format if isinstance(item.media.format, str) else None,
        cover_url=item.media.cover_url,
        match=match,
        candidates=candidates,
        conflict=False,
        note=note,
        follow=provider,
    )


# ── Plan files ──────────────────────────────────────────────────────────


def dump_plan(plan: Plan) -> str:
    """The plan file text (UTF-8 JSON)."""
    return json.dumps(plan.to_dict(), indent=2, ensure_ascii=False) + "\n"


class _Refused(ValueError):
    pass


def _pairs(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    found: Dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise _Refused("a key appears twice")
        found[key] = value
    return found


def _constant(name: str) -> Any:
    raise _Refused("NaN and Infinity are not allowed")


def _refuse(reason: str) -> PlanError:
    return PlanError(f"The plan file is not valid: {reason}. Nothing was changed.")


def _exact(value: Any, kind: type) -> bool:
    return type(value) is kind


def _optional(value: Any, kind: type) -> bool:
    return value is None or type(value) is kind


def _text(value: Any, limit: int) -> bool:
    return _exact(value, str) and len(value) <= limit and not _has_control(value)


def load_plan(data: Any) -> Plan:
    """Parse and check a plan file's content (``bytes`` or ``str``). Raises
    PlanError for anything that is not exactly a version 1 plan whose
    facts are unchanged (G3). The library rules are applied later, by
    :func:`check_plan`."""
    if isinstance(data, str):
        raw = data.encode("utf-8", "surrogatepass")
    elif isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
    else:
        raise TypeError("data must be bytes or text")
    if len(raw) > MAX_PLAN_BYTES:
        raise _refuse("it is larger than 32 MiB")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _refuse("it is not UTF-8 text") from None
    try:
        top = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except _Refused as e:
        raise _refuse(str(e)) from None
    except (ValueError, RecursionError):
        raise _refuse("it is not JSON, or nested too deeply") from None
    if not isinstance(top, dict):
        raise _refuse("it is not a JSON object")
    version = top.get(PLAN_KEY)
    if not _exact(version, int) or version != PLAN_VERSION:
        raise PlanError(
            "This is not a MeManga tracker import plan of a version this "
            "MeManga knows. Nothing was changed."
        )
    if set(top) != set(_TOP_KEYS):
        raise _refuse("a top-level field is unknown or missing")
    created_at = top["created_at"]
    if not _text(created_at, 64) or _parse_time(created_at) is None:
        raise _refuse("created_at is not a time")
    connections = top["connections"]
    if (
        not isinstance(connections, dict)
        or not connections
        or not set(connections) <= set(PROVIDERS)
        or not all(valid_connection_id(v) for v in connections.values())
    ):
        raise _refuse("connections is not valid")
    for name in ("library", "facts"):
        if not _exact(top[name], str) or not _HEX64.fullmatch(top[name]):
            raise _refuse(f"{name} is not a hash")
    raw_rows = top["rows"]
    if not isinstance(raw_rows, list):
        raise _refuse("rows is not a list")
    if len(raw_rows) > MAX_ROWS:
        raise _refuse(f"it has more than {MAX_ROWS} rows")
    rows = [_load_row(n, value, connections) for n, value in enumerate(raw_rows, 1)]
    if len({row.key for row in rows}) != len(rows):
        raise _refuse("two rows have the same key")
    plan = Plan(
        created_at,
        {p: connections[p] for p in PROVIDERS if p in connections},
        top["library"],
        rows,
    )
    if plan.facts_digest() != top["facts"]:
        raise PlanError(
            "The tracker data in this plan was changed; make a new plan. "
            "Nothing was changed."
        )
    for row in rows:
        problem = _row_problem(row, None)
        if problem is not None:
            raise PlanError(f"{problem}. Nothing was changed.")
    return plan


def _load_row(n: int, value: Any, connections: Dict[str, str]) -> Row:
    where = f"row {n}"
    if not isinstance(value, dict) or set(value) != set(_ROW_KEYS):
        raise _refuse(f"{where} has an unknown or missing field")
    remote_raw = value["remote"]
    if (
        not isinstance(remote_raw, dict)
        or not remote_raw
        or not set(remote_raw) <= set(connections)
    ):
        raise _refuse(f"{where}: remote is not valid")
    remote: Dict[str, RemoteEntry] = {}
    for provider in PROVIDERS:
        if provider not in remote_raw:
            continue
        fields = remote_raw[provider]
        if not isinstance(fields, dict) or set(fields) != set(_REMOTE_KEYS):
            raise _refuse(f"{where}: a remote entry has an unknown or missing field")
        if not (
            _exact(fields["media_id"], int)
            and _optional(fields["entry_id"], int)
            and _text(fields["status"], _MAX_WORD)
            and _exact(fields["repeating"], bool)
            and _exact(fields["progress"], int)
            and _optional(fields["total"], int)
            and _optional(fields["updated_at"], int)
        ):
            raise _refuse(f"{where}: a remote entry has a field of the wrong type")
        try:
            remote[provider] = RemoteEntry(provider=provider, **fields)
        except ValueError:
            raise _refuse(f"{where}: a remote entry is not valid") from None
    match = value["match"]
    if not _exact(match, str) or match not in MATCHES:
        raise _refuse(f"{where}: match is not valid")
    if match != SKIPPED:
        for provider, entry in remote.items():
            if _skip_reason(provider, entry) is not None:
                raise _refuse(f"{where}: a tracker status or progress is not usable")
    if match == LINKED and len(remote) != 1:
        raise _refuse(f"{where}: a linked row names one tracker")
    titles = value["titles"]
    if (
        not isinstance(titles, list)
        or len(titles) > MAX_ROW_TITLES
        or not all(_text(t, MAX_REMOTE_TITLE) for t in titles)
    ):
        raise _refuse(f"{where}: titles is not valid")
    candidates = value["candidates"]
    if not isinstance(candidates, list) or not all(
        _exact(t, str) and len(t) <= _MAX_TEXT for t in candidates
    ):
        raise _refuse(f"{where}: candidates is not valid")
    if match in (LINKED, SUGGESTED) and len(candidates) != 1:
        raise _refuse(f"{where}: candidates is not valid")
    checks = (
        _optional(value["format"], str)
        and (value["format"] is None or len(value["format"]) <= _MAX_WORD),
        _optional(value["cover_url"], str)
        and (value["cover_url"] is None or len(value["cover_url"]) <= MAX_SOURCE_URL),
        _exact(value["conflict"], bool),
        _exact(value["note"], str) and len(value["note"]) <= _MAX_TEXT,
        _exact(value["select"], bool),
        _optional(value["title"], str),
        _optional(value["link_to"], str),
        _exact(value["follow"], str),
        _optional(value["source_url"], str),
        _exact(value["auto_download"], bool),
    )
    if not all(checks):
        raise _refuse(f"{where} has a field of the wrong type")
    key = value["key"]
    if not _exact(key, str) or key != _row_key(remote):
        raise _refuse(f"{where}: key does not match its tracker entries")
    title = value["title"]
    return Row(
        key=key,
        remote=remote,
        titles=tuple(titles),
        format=value["format"],
        cover_url=value["cover_url"],
        match=match,
        candidates=tuple(candidates),
        conflict=value["conflict"],
        note=value["note"],
        select=value["select"],
        title=title.strip() if isinstance(title, str) else None,
        link_to=value["link_to"],
        follow=value["follow"],
        source_url=value["source_url"],
        auto_download=value["auto_download"],
    )


def _parse_time(text: str) -> Optional[datetime]:
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        return None
    return value if value.tzinfo is not None else None


def read_plan_file(path: Any) -> Plan:
    """:func:`load_plan` of the file at ``path``: a regular file of at
    most 32 MiB, read with a cap."""
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError as e:
        raise PlanError(
            f"Could not read {path}: {e.strerror or type(e).__name__}."
        ) from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise PlanError(f"{path} is not a regular file. Nothing was changed.")
        if info.st_size > MAX_PLAN_BYTES:
            raise _refuse("it is larger than 32 MiB")
        chunks: List[bytes] = []
        size = 0
        while size <= MAX_PLAN_BYTES:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except OSError as e:
        raise PlanError(
            f"Could not read {path}: {e.strerror or type(e).__name__}."
        ) from None
    finally:
        os.close(fd)
    return load_plan(b"".join(chunks))


def write_plan_file(path: Any, plan: Plan) -> None:
    """Write the plan to a new file at ``path``, readable by the user
    only (``0600``). An existing file is never replaced."""
    path = Path(path)
    data = dump_plan(plan).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        raise PlanError(f"{path} already exists; choose a new file name.") from None
    except OSError as e:
        raise PlanError(
            f"Could not create {path}: {e.strerror or type(e).__name__}."
        ) from None
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException as e:
        try:
            os.unlink(path)
        except OSError:
            pass
        if isinstance(e, OSError):
            raise PlanError(
                f"Could not write {path}: {e.strerror or type(e).__name__}."
            ) from None
        raise


# ── Checking a plan ─────────────────────────────────────────────────────


def check_plan(
    plan: Plan, config: Any, state: Any, now: Optional[datetime] = None
) -> None:
    """Refuse a plan that is stale, for another connection, for another
    library, or whose rows break a rule (G3). Reads only."""
    if config.load_error or state.load_error:
        raise PlanError(
            "The config or state file could not be loaded. Nothing was changed."
        )
    created = _parse_time(plan.created_at)
    current = _now(now)
    if created is None or created - current > MAX_CLOCK_SKEW:
        raise PlanError(
            "This plan is dated in the future; make a new plan. Nothing was changed."
        )
    if current - created > MAX_PLAN_AGE:
        raise PlanError(
            "This plan is older than 24 hours; make a new plan. Nothing was changed."
        )
    for provider, connection_id in plan.connections.items():
        block = state.trackers.get_account(provider)
        if block is None or block.get("connection_id") != connection_id:
            raise PlanError(
                "This plan is for another connection "
                f"({PROVIDER_LABELS[provider]}); make a new plan. Nothing was changed."
            )
    local = _Local.of(config)
    if local.digest != plan.library:
        raise PlanError(
            "The library changed since this plan was made; make a new plan. "
            "Nothing was changed."
        )
    problem = _plan_problem(plan, local)
    if problem is not None:
        raise PlanError(f"{problem}. Nothing was changed.")
    plan._local = local


# ── Writing config and state together ───────────────────────────────────

_MISSING = object()


def _read_bytes(path: Path) -> Optional[bytes]:
    """The file's bytes, or None when it does not exist. Raises OSError."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _put_back(path: Path, original: Optional[bytes]) -> None:
    from ..persist import atomic_write_bytes

    if original is None:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
    else:
        atomic_write_bytes(path, original)


def _commit(
    config: Any,
    state: Any,
    titles: Iterable[str],
    change: Callable[[List[Any]], Any],
) -> Tuple[Any, bool, bool]:
    """Run ``change(new_manga)`` and save state, then config (G6).

    ``change`` edits a deep copy of the config ``manga`` list and the
    state in memory (only the series in ``titles`` and the tracker
    account blocks). On any exception the in-memory data is put back,
    each primary file that differs from its bytes before is written back
    (or removed when it did not exist), and the exception is raised
    again; RollbackFailed when a file could not be put back.

    Returns ``(change result, state saved, config saved)``. The caller
    holds the config folder lock.
    """
    with config._lock, state._lock:
        if config.load_error or state.load_error:
            raise PlanError(
                "The config or state file could not be loaded. Nothing was changed."
            )
        paths = (Path(state.state_path), Path(config.config_path))
        try:
            originals = {path: _read_bytes(path) for path in paths}
        except OSError as e:
            raise PlanError(
                f"Could not read the library files ({e.strerror or type(e).__name__}). "
                "Nothing was changed."
            ) from None
        touched = sorted(set(titles))
        manga_before = copy.deepcopy(config.get("manga"))
        with state._locked() as data:
            manga_state = data.get("manga", {})
            saved = {
                t: copy.deepcopy(manga_state[t]) if t in manga_state else _MISSING
                for t in touched
            }
            accounts_before = (
                copy.deepcopy(data["trackers"]) if "trackers" in data else _MISSING
            )

        def state_changed() -> bool:
            with state._locked() as data:
                manga_now = data.get("manga", {})
                if any(manga_now.get(t, _MISSING) != saved[t] for t in touched):
                    return True
                return data.get("trackers", _MISSING) != accounts_before

        dirty_before = state._dirty
        state_saved = config_saved = False
        try:
            new_manga = (
                copy.deepcopy(manga_before) if isinstance(manga_before, list) else []
            )
            result = change(new_manga)
            config_changed = new_manga != manga_before
            if config_changed:
                import yaml

                # Rehearsal: the new list must serialize before anything is saved.
                yaml.dump(new_manga, default_flow_style=False, allow_unicode=True)
                config.set("manga", new_manga)
            if state_changed():
                state.save()
                state_saved = True
            if config_changed:
                config.save()
                config_saved = True
        except BaseException as error:
            config.set("manga", copy.deepcopy(manga_before))
            with state._locked() as data:
                for title in touched:
                    value = saved[title]
                    if value is _MISSING:
                        data.get("manga", {}).pop(title, None)
                    else:
                        data.setdefault("manga", {})[title] = copy.deepcopy(value)
                if accounts_before is _MISSING:
                    data.pop("trackers", None)
                else:
                    data["trackers"] = copy.deepcopy(accounts_before)
                # Unsaved changes made before this call are still unsaved;
                # this call's own are gone, so nothing new is left to flush.
                state._dirty = dirty_before
            failed = []
            for path in paths:
                try:
                    if _read_bytes(path) == originals[path]:
                        continue
                except OSError:
                    pass
                try:
                    _put_back(path, originals[path])
                except BaseException as e:
                    logger.debug(
                        "Could not put %s back (%s)", path.name, type(e).__name__
                    )
                    failed.append(path)
            if failed:
                if paths[1] in failed:
                    message = (
                        "The change failed and config.yaml could not be put back as "
                        "it was; check the library before going on."
                    )
                else:
                    message = (
                        "The change failed and state.json could not be put back as "
                        "it was: tracker details were saved, the library was not "
                        "changed. Run the import again."
                    )
                raise RollbackFailed(message) from error
            raise
        return result, state_saved, config_saved


# ── Applying a plan ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class ImportResult:
    """What :func:`apply_plan` did. ``ahead`` counts the series whose
    local progress is ahead of a tracker (nothing is sent for them)."""

    added: Tuple[str, ...]
    linked: Tuple[str, ...]
    refreshed: int
    auto_download: Tuple[str, ...]
    ahead: int
    state_saved: bool
    config_saved: bool


def _store_snapshot(
    state: Any, title: str, provider: str, entry: RemoteEntry, fetched_at: str
) -> None:
    if not state.trackers.set_snapshot(
        title, provider, snapshot_record(entry, fetched_at)
    ):
        raise PlanError(
            f"{PROVIDER_LABELS[provider]} is not connected any more; make a new plan. "
            "Nothing was changed."
        )


def apply_plan(
    plan: Plan, config: Any, state: Any, now: Optional[datetime] = None
) -> ImportResult:
    """Apply the plan (G6). No request is made and nothing is marked to
    be sent.

    New series get ``mode`` (manual, or auto when opted in), no source or
    the chosen one, their links, the provider's cover, the tracker
    progress as ``read_elsewhere_upto`` and, when opted in, the download
    baseline. A link to an existing series adds the link and its
    snapshot only. Linked series get their snapshot refreshed. The caller
    holds the config folder lock.
    """
    current = _now(now)
    with config._lock, state._lock:
        check_plan(plan, config, state, current)
        fetched_at = plan.created_at
        stamp = _iso(current)
        titles: Set[str] = set()
        for row in plan.rows:
            if row.match == LINKED:
                titles.add(row.candidates[0])
            elif row.links:
                titles.add(row.link_to or "")
            elif row.creates:
                titles.add(row.new_title or "")

        def change(
            new_manga: List[Any],
        ) -> Tuple[List[str], List[str], int, List[str], int]:
            entries = {
                e["title"]: e
                for e in new_manga
                if isinstance(e, dict) and isinstance(e.get("title"), str)
            }
            added: List[str] = []
            linked: List[str] = []
            autos: List[str] = []
            refreshed = 0
            for row in plan.rows:
                if row.match == LINKED:
                    provider = row.providers[0]
                    _store_snapshot(
                        state,
                        row.candidates[0],
                        provider,
                        row.remote[provider],
                        fetched_at,
                    )
                    refreshed += 1
                elif row.links:
                    target = row.link_to or ""
                    for provider, entry in row.remote.items():
                        set_binding(entries[target], provider, entry.media_id)
                        _store_snapshot(state, target, provider, entry, fetched_at)
                    linked.append(target)
                elif row.creates:
                    title = row.new_title or ""
                    projection = row.projection
                    assert projection is not None
                    sources: List[Dict[str, str]] = []
                    if row.source_url is not None:
                        host = _source_host(row.source_url)
                        sources.append({"url": row.source_url, "source": host or ""})
                    entry_config: Dict[str, Any] = {
                        "title": title,
                        "status": projection.status,
                        "mode": "auto" if row.auto_download else "manual",
                        "sources": sources,
                        LINKS_KEY: bindings_value(
                            {p: e.media_id for p, e in row.remote.items()}
                        ),
                    }
                    if row.cover_url:
                        entry_config["cover_url"] = row.cover_url
                    new_manga.append(entry_config)
                    entries[title] = entry_config
                    progress = row.progress
                    if progress >= 1:
                        state.library.raise_read_elsewhere_upto(title, progress)
                    for provider, entry in row.remote.items():
                        _store_snapshot(state, title, provider, entry, fetched_at)
                    if row.auto_download:
                        baseline = download_baseline(
                            progress, state.library.get_last_chapter(title)
                        )
                        if baseline is not None:
                            state.library.set_last_chapter(title, baseline)
                        autos.append(title)
                    added.append(title)
            for provider in plan.connections:
                state.trackers.update_account(provider, last_import_at=stamp)
            ahead = sum(
                1
                for title in sorted(titles)
                if _is_ahead(state, title, plan.connections)
            )
            return added, linked, refreshed, autos, ahead

        (added, linked, refreshed, autos, ahead), state_saved, config_saved = _commit(
            config, state, titles, change
        )
    return ImportResult(
        tuple(added),
        tuple(linked),
        refreshed,
        tuple(autos),
        ahead,
        state_saved,
        config_saved,
    )


def _is_ahead(state: Any, title: str, providers: Iterable[str]) -> bool:
    target = state.library.get_progress(title)
    for provider in providers:
        snap = state.trackers.get_snapshot(title, provider)
        if snap is not None and needs_push(target, snap.get("remote_progress")):
            return True
    return False


# ── Manual links ────────────────────────────────────────────────────────

_PAGE_HOSTS = {ANILIST: "anilist.co", MAL: "myanimelist.net"}


def parse_media_ref(provider: str, text: Any) -> int:
    """The media id in ``text``: a number from 1 to 2³¹−1, or the https
    address of the provider's manga page (``anilist.co/manga/<id>[/…]``,
    ``myanimelist.net/manga/<id>[/…]``, ``www.`` allowed; query and
    fragment ignored). Raises ValueError with a message that does not
    repeat the input."""
    check_provider(provider)
    label = PROVIDER_LABELS[provider]
    if not isinstance(text, str):
        raise ValueError("expected an id or a page address")
    value = text.strip()
    if _DIGITS.fullmatch(value):
        media_id = remote_id(int(value))
        if media_id is None:
            raise ValueError(f"{label} ids are numbers from 1 to {MAX_REMOTE_ID}.")
        return media_id
    if value.isascii() and value.isdigit():
        raise ValueError(f"{label} ids are numbers from 1 to {MAX_REMOTE_ID}.")
    problem = f"Expected the {label} id of the series, or the address of its {label} manga page."
    if (
        len(value) > MAX_PAGE_URL
        or any(c.isspace() for c in value)
        or _has_control(value)
    ):
        raise ValueError(problem)
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError(problem) from None
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    for other, other_host in _PAGE_HOSTS.items():
        if other != provider and host == other_host:
            raise ValueError(
                f"That address is on {PROVIDER_LABELS[other]}; give the {label} page or id."
            )
    if host != _PAGE_HOSTS[provider] or parts.scheme not in ("http", "https"):
        raise ValueError(problem)
    if parts.scheme != "https":
        raise ValueError(f"Use the https address of the {label} page.")
    if "@" in parts.netloc or port is not None or ":" in parts.netloc:
        raise ValueError(problem)
    segments = parts.path.split("/")
    if len(segments) >= 2 and segments[1] == "anime":
        raise ValueError(f"That is an anime page; give the {label} manga page.")
    if (
        len(segments) < 3
        or segments[1] != "manga"
        or not _DIGITS.fullmatch(segments[2])
    ):
        raise ValueError(problem)
    media_id = remote_id(int(segments[2]))
    if media_id is None:
        raise ValueError(f"{label} ids are numbers from 1 to {MAX_REMOTE_ID}.")
    return media_id


def _entry_of(manga: Any, title: str) -> Optional[Dict[str, Any]]:
    for entry in manga or []:
        if isinstance(entry, dict) and entry.get("title") == title:
            return entry
    return None


def _raw_snapshot(state: Any, title: str, provider: str) -> Any:
    records = state.library.get_entry(title).get("tracker_sync")
    return records.get(provider) if isinstance(records, dict) else None


@dataclass(frozen=True)
class LinkResult:
    """``changed`` is False when the series was already linked to that
    id. ``replaced`` is the id a ``replace`` link removed."""

    changed: bool
    replaced: Optional[int] = None


def link(
    config: Any,
    state: Any,
    title: str,
    provider: str,
    media_id: int,
    *,
    replace: bool = False,
) -> LinkResult:
    """Link the series ``title`` (exact) to ``media_id`` on ``provider``.

    Offline: no request, no snapshot and nothing marked to be sent; the
    provider need not be connected. An id already linked to another
    series is refused; another id on the same series only with
    ``replace``, which also drops the old snapshot. Status, mode and
    sources are not touched. The caller holds the config folder lock.
    """
    check_provider(provider)
    if remote_id(media_id) is None:
        raise ValueError("tracker id must be a positive whole number")
    label = PROVIDER_LABELS[provider]
    with config._lock, state._lock:
        manga = config.get("manga", []) or []
        entry = _entry_of(manga, title)
        if entry is None:
            raise TrackerError("That series is not in the library.", provider=provider)
        current = manga_bindings(entry).get(provider)
        if current == media_id:
            return LinkResult(False)
        for other in manga:
            if (
                other is not entry
                and isinstance(other, dict)
                and manga_bindings(other).get(provider) == media_id
            ):
                owner = other.get("title")
                raise LinkConflict(
                    f"{label} {media_id} is already linked to '{owner}'.",
                    provider=provider,
                    owner=owner if isinstance(owner, str) else None,
                )
        if current is not None and not replace:
            raise LinkConflict(
                f"'{title}' is already linked to {label} {current}.",
                provider=provider,
                existing_id=current,
            )

        def change(new_manga: List[Any]) -> None:
            target = _entry_of(new_manga, title)
            assert target is not None
            set_binding(target, provider, media_id)
            record = _raw_snapshot(state, title, provider)
            if record is not None and (
                not isinstance(record, dict) or record.get("media_id") != media_id
            ):
                state.trackers.clear_snapshot(title, provider)

        _commit(config, state, [title], change)
    return LinkResult(True, current)


def unlink(config: Any, state: Any, title: str, provider: str) -> bool:
    """Remove the series' link to ``provider`` and its snapshot. Nothing
    is sent; the entry on the provider's list stays. Returns whether
    anything was removed. The caller holds the config folder lock."""
    check_provider(provider)
    with config._lock, state._lock:
        entry = _entry_of(config.get("manga", []) or [], title)
        if entry is None:
            raise TrackerError("That series is not in the library.", provider=provider)
        if (
            provider not in manga_bindings(entry)
            and _raw_snapshot(state, title, provider) is None
        ):
            return False

        def change(new_manga: List[Any]) -> None:
            target = _entry_of(new_manga, title)
            assert target is not None
            remove_binding(target, provider)
            state.trackers.clear_snapshot(title, provider)

        _commit(config, state, [title], change)
    return True
