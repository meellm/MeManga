"""What the Detail page shows about a series' trackers and read progress.

Pure functions of a config entry and the state: no PySide6, no keyring,
no request, and nothing of ``memanga.trackers`` beyond the model and the
mapping, which the Qt thread already has. A view says what MeManga has
stored, never what a sync would do: Sync now on Settings → Trackers
decides that.

A view holds no account name, account id, connection id or token fact.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from ..chapters import chapter_value, format_chapter_value
from ..state_stores.trackers import (
    MARK_FAILED,
    MARK_NEEDS_ATTENTION,
    MARK_PENDING,
    MARK_RETRYING,
    RECORD_DAMAGED,
    RECORD_NONE,
    RECORD_SNAPSHOT,
)
from ..trackers.mapping import clamp_progress, download_baseline, needs_push, valid_progress
from ..trackers.model import ANILIST, MAL, PROVIDERS, entry_from_record, manga_bindings, remote_id

_PAGES = {ANILIST: "https://anilist.co/manga/{}", MAL: "https://myanimelist.net/manga/{}"}
_REAUTH = "reauth_required"

# Sync states, in the order they are decided (see ``_sync``).
NOT_CONNECTED = "not_connected"
QUEUED = "queued"
RETRYING = "retrying"
NEEDS_ATTENTION = "needs_attention"
FAILED = "failed"
DAMAGED = "damaged"
AHEAD = "ahead"
BEHIND = "behind"
UP_TO_DATE = "up_to_date"
NOT_ON_LIST = "not_on_list"
# The states that mean an update waits to be sent.
WAITING = (QUEUED, RETRYING, NEEDS_ATTENTION, FAILED)


@dataclass(frozen=True)
class PairView:
    """One series on one tracker. ``record`` is ``none``, ``snapshot`` or
    ``damaged``; the stored entry's fields are None unless it is a
    snapshot. ``absent`` means that the last read did not find the series on
    the list; ``fetched_at`` is the time of that read then, and the other
    fields of the entry are None. ``here`` is the read progress here. ``sync`` is one of the
    states above, or None."""

    provider: str
    linked: bool = False
    media_id: Optional[int] = None
    url: Optional[str] = None
    connected: bool = False
    sign_in: bool = False
    record: str = RECORD_NONE
    status: Optional[str] = None
    repeating: bool = False
    progress: Optional[int] = None
    total: Optional[int] = None
    fetched_at: Optional[str] = None
    absent: bool = False
    here: Optional[int] = None
    sync: Optional[str] = None
    retry_at: Optional[float] = None
    error: Optional[str] = None


@dataclass(frozen=True)
class ProgressFacts:
    """``downloaded`` is the number of downloaded chapters; ``progress`` the
    read progress (``LibraryStore.get_progress``); ``upto`` the progress a
    tracker reported. ``baseline`` is what
    ``LibraryStore.ensure_download_baseline`` would write, for a series
    with nothing downloaded, else None. ``held`` is the size of a first
    batch held back as suspicious, or None. ``from_chapter`` is the "I'm on
    chapter N" the next check starts at, or None when the start is
    ``last_chapter``."""

    downloaded: int
    last_chapter: Optional[str]
    progress: Optional[int]
    upto: Optional[int]
    has_source: bool
    auto: bool
    baseline: Optional[str]
    held: Optional[int]
    from_chapter: Optional[str] = None


def page_url(provider: str, media_id: Any) -> Optional[str]:
    """The tracker's manga page of ``media_id``, built from the stored id
    only; None for anything that is not an id."""
    if provider not in _PAGES or remote_id(media_id) is None:
        return None
    return _PAGES[provider].format(media_id)


def _timestamp(value: Any) -> Optional[float]:
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return when.timestamp() if when.tzinfo is not None else None


def _sync(
    linked: bool,
    connected: bool,
    record: str,
    mark: Optional[Dict[str, Any]],
    here: Optional[int],
    progress: Optional[int],
    total: Optional[int],
    absent: bool,
) -> Tuple[Optional[str], Optional[float], Optional[str]]:
    """``(sync, retry_at, error)``, decided in the order of the table: a
    waiting mark first, then the stored record, then the progress."""
    if not linked:
        return None, None, None
    if not connected:
        return NOT_CONNECTED, None, None
    if mark is not None:
        state = mark.get("state")
        if state == MARK_PENDING:
            return QUEUED, None, None
        if state == MARK_RETRYING:
            when = _timestamp(mark.get("next_attempt_at"))
            return (RETRYING, when, None) if when is not None else (QUEUED, None, None)
        if state in (MARK_NEEDS_ATTENTION, MARK_FAILED):
            error = mark.get("last_error")
            return state, None, error if isinstance(error, str) else None
    if record == RECORD_DAMAGED:
        return DAMAGED, None, None
    if absent and record == RECORD_SNAPSHOT:
        return NOT_ON_LIST, None, None
    if here is not None and needs_push(clamp_progress(here, total), progress):
        return AHEAD, None, None
    if absent:
        return NOT_ON_LIST, None, None
    if record == RECORD_SNAPSHOT and progress is not None and progress > (here or 0):
        return BEHIND, None, None
    if record == RECORD_SNAPSHOT:
        return UP_TO_DATE, None, None
    return None, None, None


def _absent_at(
    state: Any, provider: str, media_id: int, fetched_at: Optional[str]
) -> Optional[str]:
    """When the series was last found missing on the list, or None when it
    was not, or when the stored entry was read later. Storing an entry
    drops the time, so with the same second the entry is the older one."""
    noted = state.trackers.not_on_list_at(provider, media_id)
    missing, read = _timestamp(noted), _timestamp(fetched_at)
    if missing is None or (read is not None and read > missing):
        return None
    return noted


def pair_view(entry: Dict[str, Any], state: Any, provider: str) -> PairView:
    title = entry.get("title", "")
    media_id = manga_bindings(entry).get(provider)
    linked = media_id is not None
    block = state.trackers.get_account(provider)
    connected = block is not None
    sign_in = connected and block.get("auth_state") == _REAUTH
    here = state.library.get_progress(title)
    if not linked:
        return PairView(provider, connected=connected, sign_in=sign_in, here=here)
    assert media_id is not None
    record = state.trackers.record_state(title, provider, media_id) if connected else RECORD_NONE
    status = progress = total = fetched_at = None
    repeating = False
    if record == RECORD_SNAPSHOT:
        snap = state.trackers.get_snapshot(title, provider) or {}
        remote = entry_from_record(provider, snap)
        if remote is not None:
            status, repeating = remote.status, remote.repeating
            progress, total = remote.progress, remote.total or None
            fetched = snap.get("fetched_at")
            fetched_at = fetched if isinstance(fetched, str) else None
        else:
            record = RECORD_DAMAGED
    missing = _absent_at(state, provider, media_id, fetched_at)
    absent = missing is not None and record != RECORD_DAMAGED
    if absent:
        status = progress = total = None
        repeating, fetched_at = False, missing
    mark = state.trackers.get_pending(title, provider, media_id) if connected else None
    sync, retry_at, error = _sync(linked, connected, record, mark, here, progress, total, absent)
    return PairView(
        provider,
        linked=True,
        media_id=media_id,
        url=page_url(provider, media_id),
        connected=connected,
        sign_in=sign_in,
        record=record,
        status=status,
        repeating=repeating,
        progress=progress,
        total=total,
        fetched_at=fetched_at,
        absent=absent,
        here=here,
        sync=sync,
        retry_at=retry_at,
        error=error,
    )


def pair_views(entry: Dict[str, Any], state: Any) -> Tuple[PairView, ...]:
    """AniList, then MyAnimeList: both always."""
    return tuple(pair_view(entry, state, provider) for provider in PROVIDERS)


def is_auto(entry: Dict[str, Any]) -> bool:
    """A missing mode means auto."""
    return (entry.get("mode") or "auto") != "manual"


def progress_facts(entry: Dict[str, Any], state: Any) -> ProgressFacts:
    from ..downloader.sources import manga_has_source

    title = entry.get("title", "")
    library = state.library
    downloaded = len(library.get_downloaded(title) or [])
    last = library.get_last_chapter(title)
    last_chapter = str(last) if last not in (None, "") else None
    upto = library.get_read_elsewhere_upto(title)
    waiting, from_chapter = chapter_value(entry.get("external_threshold")), None
    if waiting and waiting > (upto or 0):
        from_chapter = format_chapter_value(waiting)
    elif waiting is not None:
        last_chapter = str(upto) if upto else None
    held_record = state.backups.get_suspicious_batch(title)
    held = held_record.get("count") if isinstance(held_record, dict) else None
    held = held if isinstance(held, int) and not isinstance(held, bool) and held > 0 else None
    return ProgressFacts(
        downloaded=downloaded,
        last_chapter=last_chapter,
        progress=valid_progress(library.get_progress(title)),
        upto=upto,
        has_source=manga_has_source(entry),
        auto=is_auto(entry),
        baseline=download_baseline(upto, last) if downloaded == 0 else None,
        held=held,
        from_chapter=from_chapter,
    )
