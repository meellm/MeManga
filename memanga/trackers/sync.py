"""Sending reading progress to the trackers.

Shared by the CLI and the desktop app; nothing here prints or prompts,
and it imports neither the CLI nor Qt.

A series linked to a tracker is *pending* there when its record holds a
mark (see :mod:`memanga.state_stores.trackers`). A mark is a flag with
retry bookkeeping, never a progress value: what is sent is the series'
local progress when it is sent, so any number of finished chapters make
one write. There is no queue of operations.

- :func:`mark_finished` marks the trackers a newly finished chapter may
  move; ``memanga read`` calls it for the chapters it marks read.
- :func:`drain` sends the marked series: for each one it fetches the
  tracker's entry first, then writes at most once, progress only and
  only upward, with a status in the few cases the rules allow. Failures
  are kept on the mark (retry schedule, attention) or on the connection
  (back-off, sign-in), never as provider text.
- :func:`preview` and :func:`apply` are ``memanga tracker sync``: read
  the trackers, show what would be raised here (pull) and sent there
  (push), and do only what the user confirmed. Rows that would re-add a
  removed entry, un-drop one, overwrite a re-read position, or send the
  last chapter to AniList are held for their own confirmation.

No completing status is ever sent. At a series' known last chapter only
the chapter number goes; on AniList even that is held for the user's
consent, and a re-read entry is never written there.
- :func:`overview` counts what is queued, needs attention or is ahead
  locally, for ``tracker status`` and ``doctor``. It only reads.

The caller holds the config folder lock for :func:`drain` and
:func:`apply`. Within one process, one lock per config folder and
tracker keeps two drains from interleaving a fetch and a write. A drain
can run beside a live interface (the desktop app): it can be stopped
between series, and it checks again that a series is still linked
before it stores or sends anything for it.
"""

from __future__ import annotations

import logging
import math
import os
import random
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Set,
    Tuple,
)

from ..state_stores.trackers import (
    MARK_FAILED,
    MARK_NEEDS_ATTENTION,
    MARK_PENDING,
    MARK_RETRYING,
    RECORD_NONE,
    RECORD_SNAPSHOT,
)
from .accounts import REAUTH_REQUIRED, mark_reauth_required
from .http import Budget, ProviderBlocked
from .importer import fetch_lists, open_client
from .mapping import (
    READING,
    add_status,
    chapter_progress,
    clamp_progress,
    export_status,
    is_repeating,
    needs_push,
    valid_progress,
)
from .model import (
    ANILIST,
    MAL,
    PROVIDER_LABELS,
    PROVIDERS,
    AuthRequired,
    Permanent,
    RateLimited,
    RemoteEntry,
    SignInProblem,
    TrackerError,
    Transient,
    check_provider,
    manga_bindings,
    snapshot_record,
)
from .tokens import TokenStore, TokenStoreError

logger = logging.getLogger(__name__)

# ── Rules in numbers ────────────────────────────────────────────────────

# Seconds before the next automatic attempt after attempts 1 to 4, then
# LATER_RETRY_DELAY. Each delay is spread by ±JITTER.
RETRY_DELAYS = (60.0, 300.0, 1800.0, 7200.0)
LATER_RETRY_DELAY = 6 * 3600.0
JITTER = 0.2
# The attempt that ends automatic retries (the mark needs attention).
MAX_ATTEMPTS = 10
# A provider that asked to slow down (429) is left alone this long:
# what it said, else the default, within the bounds.
RATE_BACKOFF_DEFAULT = 60.0
RATE_BACKOFF_MIN = 1.0
RATE_BACKOFF_MAX = 600.0
# A provider that refused service (403) is left alone this long, doubled
# after each further refusal up to the maximum.
BLOCKED_BACKOFF_FIRST = 900.0
BLOCKED_BACKOFF_MAX = 6 * 3600.0

# Account block fields of the back-off.
BACKOFF_UNTIL = "backoff_until"
BACKOFF_KIND = "backoff_kind"
BACKOFF_STEP = "backoff_step"
RATE = "rate"
BLOCKED = "blocked"

# Drain modes: automatic (after reading, after a check) or explicit
# (confirmed rows of `tracker sync`).
AUTO = "auto"
EXPLICIT = "explicit"


@dataclass(frozen=True)
class Limits:
    """How long a drain may take. ``provider_seconds`` bounds one
    tracker's part, ``command_seconds`` the whole drain (None: no
    deadline); ``max_wait`` is the longest pause for pacing a request may
    take; a series is not started with less than ``min_pair_seconds``
    left."""

    provider_seconds: Optional[float]
    command_seconds: Optional[float]
    max_wait: float
    min_pair_seconds: float


# After `memanga read`: 10 s per tracker, 15 s in all, 3 s pauses.
READ_LIMITS = Limits(10.0, 15.0, 3.0, 3.0)
# After `memanga check`: 40 s per tracker, 60 s in all, 5 s pauses. A
# tracker that hangs cannot use the whole minute: the other one always
# gets its turn.
CHECK_LIMITS = Limits(40.0, 60.0, 5.0, 5.0)
# `memanga tracker sync`: no deadline, pauses of up to 75 s.
SYNC_LIMITS = Limits(None, None, 75.0, 0.0)

# Seconds each request takes at the trackers' limits, for the estimate
# `tracker sync` shows (AniList's documented 30 a minute; MyAnimeList's
# spacing). A series costs two requests.
REQUEST_SECONDS = {ANILIST: 2.0, MAL: 1.0}

_DROPPED = {ANILIST: "DROPPED", MAL: "dropped"}
_COMPLETED = {ANILIST: "COMPLETED", MAL: "completed"}

# Providers whose last chapter is sent only with the user's consent for
# that series: AniList marks the series Completed and sets the volumes
# read when the last chapter arrives, even with the chapter number alone.
ASK_AT_TOTAL = frozenset({ANILIST})

# Error codes kept on a mark (the store's closed set).
UNREACHABLE = "unreachable"
REFUSED = "refused"
OUT_OF_RANGE = "out_of_range"
NOT_ON_LIST = "not_on_list"

# ── Results ─────────────────────────────────────────────────────────────

# What happened to one series on one tracker.
SENT = "sent"
ADDED = "added"
UP_TO_DATE = "up_to_date"
REREADING = "rereading"
ABSENT = "not_on_list"
OUT_OF_RANGE_RESULT = "out_of_range"
QUEUED = "queued"
NEEDS_ATTENTION = "needs_attention"
FAILED = "failed"
WAITING = "waiting"
DROPPED_MARK = "dropped"
# A last-chapter update that was not confirmed (or not for this chapter).
HELD_LAST = "held_last_chapter"
# Why a drain left a tracker's remaining series alone when it was stopped.
STOPPED_NOTE = "stopped"
# Why an answer was not recorded: the connection changed during the request.
CONNECTION_CHANGED_NOTE = (
    "the connection changed during the request; nothing was recorded"
)
# Reasons of a HELD_LAST result.
LAST_CHAPTER_HELD = "last chapter held"
LAST_CHAPTER_CHANGED = "the last chapter changed since the preview"
# Outcomes that mean the series is done on that tracker.
DONE = frozenset({SENT, ADDED, UP_TO_DATE})


@dataclass(frozen=True)
class PairResult:
    """One series on one tracker after a drain. ``progress`` is what was
    sent (or would have been, or the tracker's progress when nothing was
    to send); ``status`` the raw status sent with it; ``reason`` a short
    fixed text for the user. ``at_total``: the progress is the series'
    known last chapter there. ``completed_there``: the provider answered
    with its completed status although MeManga sent none.
    ``confirmed_last``: sent under the user's last-chapter consent."""

    title: str
    provider: str
    outcome: str
    progress: Optional[int] = None
    status: Optional[str] = None
    reason: Optional[str] = None
    at_total: bool = False
    completed_there: bool = False
    confirmed_last: bool = False


@dataclass(frozen=True)
class ProviderNote:
    """Why a tracker was left out of (part of) a drain or a sync read.
    ``until`` is the end of a back-off, in Unix seconds."""

    provider: str
    text: str
    until: Optional[int] = None


@dataclass(frozen=True)
class DrainResult:
    pairs: Tuple[PairResult, ...] = ()
    notes: Tuple[ProviderNote, ...] = ()


# ── Small helpers ───────────────────────────────────────────────────────


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat(
        timespec="seconds"
    )


def _unix(text: Any) -> Optional[float]:
    if not isinstance(text, str):
        return None
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when.timestamp() if when.tzinfo is not None else None


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def at_total(send: Any, total: Any) -> bool:
    """Whether ``send`` is the series' known last chapter: ``total`` is a
    whole number of at least 1 and equals ``send``."""
    if isinstance(total, bool) or not isinstance(total, int) or total < 1:
        return False
    return send == total


def auto_sync_enabled(config: Any) -> bool:
    """``trackers.auto_sync``; on unless set to false."""
    return config.get("trackers.auto_sync", True) is not False


def _library(config: Any) -> Dict[str, Dict[str, Any]]:
    """Config entries by title."""
    found: Dict[str, Dict[str, Any]] = {}
    for entry in config.get("manga", []) or []:
        if isinstance(entry, dict) and isinstance(entry.get("title"), str):
            found.setdefault(entry["title"], entry)
    return found


def _local_status(entry: Optional[Dict[str, Any]]) -> Any:
    return (entry or {}).get("status", READING)


def _new_mark(now: float) -> Dict[str, Any]:
    return {"since": _iso(now), "state": MARK_PENDING, "attempts": 0}


def _stopped_mark(mark: Dict[str, Any], state: str, error: str) -> Dict[str, Any]:
    """``mark`` moved to a state automatic drains skip, with ``error``."""
    kept = {k: mark[k] for k in ("since", "attempts") if k in mark}
    return {**kept, "state": state, "last_error": error}


def retry_delay(attempts: int, rand: Callable[[], float] = random.random) -> float:
    """Seconds before the next automatic attempt after ``attempts``
    failed ones, spread by ±JITTER."""
    base = (
        RETRY_DELAYS[attempts - 1]
        if 1 <= attempts <= len(RETRY_DELAYS)
        else LATER_RETRY_DELAY
    )
    return base * (1.0 + JITTER * (2.0 * rand() - 1.0))


def backoff_of(
    block: Optional[Dict[str, Any]], now: float
) -> Optional[Tuple[str, int]]:
    """``(kind, until)`` of the provider's back-off when it is still on."""
    if not block:
        return None
    until = _number(block.get(BACKOFF_UNTIL))
    if until is None or until <= now:
        return None
    kind = block.get(BACKOFF_KIND)
    return (kind if kind in (RATE, BLOCKED) else RATE), int(until)


def _same_connection(state: Any, provider: str, connection_id: Optional[str]) -> bool:
    """Whether ``connection_id`` (when given) is still the provider's
    connection. An answer to a request made on an older connection (an
    account switch or a disconnect meanwhile) must not change the
    current one; the same rule as ``mark_reauth_required``."""
    if connection_id is None:
        return True
    block = state.trackers.get_account(provider)
    return block is not None and block.get("connection_id") == connection_id


def _set_rate_backoff(
    state: Any,
    provider: str,
    retry_after: Any,
    now: float,
    connection_id: Optional[str] = None,
) -> Optional[int]:
    """Record a 429 back-off; None (nothing recorded) when the request was
    made on another connection than the current one."""
    if not _same_connection(state, provider, connection_id):
        return None
    wait = _number(retry_after)
    wait = RATE_BACKOFF_DEFAULT if wait is None else wait
    wait = min(max(wait, RATE_BACKOFF_MIN), RATE_BACKOFF_MAX)
    until = int(math.ceil(now + wait))
    state.trackers.update_account(
        provider, **{BACKOFF_UNTIL: until, BACKOFF_KIND: RATE}
    )
    return until


def _set_blocked_backoff(
    state: Any, provider: str, now: float, connection_id: Optional[str] = None
) -> Optional[int]:
    """Record a 403 back-off; None as for :func:`_set_rate_backoff`."""
    if not _same_connection(state, provider, connection_id):
        return None
    block = state.trackers.get_account(provider) or {}
    step = block.get(BACKOFF_STEP)
    if isinstance(step, bool) or not isinstance(step, int) or step < 0:
        step = 0
    step = min(step, 16)
    wait = min(BLOCKED_BACKOFF_FIRST * (2**step), BLOCKED_BACKOFF_MAX)
    until = int(math.ceil(now + wait))
    state.trackers.update_account(
        provider,
        **{BACKOFF_UNTIL: until, BACKOFF_KIND: BLOCKED, BACKOFF_STEP: step + 1},
    )
    return until


def _clear_backoff(
    state: Any, provider: str, connection_id: Optional[str] = None
) -> None:
    if not _same_connection(state, provider, connection_id):
        return
    block = state.trackers.get_account(provider) or {}
    if any(key in block for key in (BACKOFF_UNTIL, BACKOFF_KIND, BACKOFF_STEP)):
        state.trackers.update_account(
            provider, **{BACKOFF_UNTIL: None, BACKOFF_KIND: None, BACKOFF_STEP: None}
        )


def backoff_text(provider: str, until: int) -> str:
    """The line "PROVIDER asked MeManga to wait until HH:MM" (local time)."""
    when = datetime.fromtimestamp(until).strftime("%H:%M")
    return f"{PROVIDER_LABELS[provider]} asked MeManga to wait until {when}"


_drain_locks: Dict[Tuple[str, str], threading.Lock] = {}
_drain_locks_guard = threading.Lock()


def _drain_lock(state: Any, provider: str) -> threading.Lock:
    key = (os.path.abspath(str(state.config_dir)), provider)
    with _drain_locks_guard:
        if key not in _drain_locks:
            _drain_locks[key] = threading.Lock()
        return _drain_locks[key]


# ── Marks ───────────────────────────────────────────────────────────────


def _may_move(progress: Any, remote: Any, total: Any, furthest: bool) -> bool:
    """Whether a finished chapter is worth asking the tracker about, whose
    last known progress is ``remote``. Above it, yes. The furthest chapter
    read here always, as the entry there may have been set back since; the
    send reads it before it writes."""
    if needs_push(clamp_progress(progress, total), remote):
        return True
    return furthest and valid_progress(remote) is not None


def mark_finished(
    config: Any,
    state: Any,
    title: str,
    labels: Iterable[Any],
    *,
    now: Optional[float] = None,
) -> List[str]:
    """Mark the trackers that the chapters ``labels``, newly finished in
    ``title`` and already marked read here, may move. Returns the
    providers marked.

    For each tracker the series is linked to and connected (a connection
    that needs a new sign-in included): the highest progress among the
    labels, clamped to the tracker's known total, must be above the
    tracker's last known progress (unknown counts as 0), or the furthest
    read here, as the list may have changed. A mark already
    waiting stays as it is; one that needed attention after repeated
    failures to reach the tracker starts again; a failed one, or one for
    an entry removed from the list, is left alone. In memory only: the
    caller saves.
    """
    now = time.time() if now is None else now
    entry = _library(config).get(title)
    if entry is None:
        return []
    values = [p for p in (chapter_progress(label) for label in labels) if p is not None]
    if not values:
        return []
    progress = max(values)
    here = state.library.get_progress(title)
    furthest = here is not None and progress >= here
    marked: List[str] = []
    for provider, media_id in manga_bindings(entry).items():
        if state.trackers.get_account(provider) is None:
            continue
        remote: Any = None
        total: Any = None
        if state.trackers.record_state(title, provider, media_id) == RECORD_SNAPSHOT:
            snap = state.trackers.get_snapshot(title, provider) or {}
            remote, total = snap.get("remote_progress"), snap.get("remote_total")
        if not _may_move(progress, remote, total, furthest):
            continue
        mark = state.trackers.get_pending(title, provider, media_id)
        if mark is not None:
            if mark["state"] in (MARK_PENDING, MARK_RETRYING):
                marked.append(provider)
                continue
            if not (
                mark["state"] == MARK_NEEDS_ATTENTION
                and mark.get("last_error") == UNREACHABLE
            ):
                continue
        state.trackers.set_pending(title, provider, media_id, _new_mark(now))
        marked.append(provider)
    return marked


# ── Overview ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Overview:
    """Counts for one tracker. ``pending`` holds marks waiting or being
    retried; ``ahead`` series whose local progress is above the tracker's
    last known one with no mark (a series never seen on that list counts
    from 0; a damaged record is not counted). ``backoff_until`` is set while the
    tracker asked MeManga to wait."""

    provider: str
    pending: int = 0
    needs_attention: int = 0
    failed: int = 0
    ahead: int = 0
    backoff_until: Optional[int] = None
    backoff_kind: Optional[str] = None


def overview(
    config: Any, state: Any, *, now: Optional[float] = None
) -> Dict[str, Overview]:
    """Counts per tracker, in provider order. Reads only."""
    now = time.time() if now is None else now
    library = _library(config)
    found: Dict[str, Overview] = {}
    for provider in PROVIDERS:
        block = state.trackers.get_account(provider)
        if block is None:
            found[provider] = Overview(provider)
            continue
        counts = {MARK_PENDING: 0, MARK_NEEDS_ATTENTION: 0, MARK_FAILED: 0}
        ahead = 0
        for title, entry in library.items():
            media_id = manga_bindings(entry).get(provider)
            if media_id is None:
                continue
            mark = state.trackers.get_pending(title, provider, media_id)
            if mark is not None:
                key = MARK_PENDING if mark["state"] == MARK_RETRYING else mark["state"]
                counts[key] += 1
                continue
            record = state.trackers.record_state(title, provider, media_id)
            if record == RECORD_SNAPSHOT:
                snap = state.trackers.get_snapshot(title, provider) or {}
            elif record == RECORD_NONE:
                # Never seen on that list (for example a last chapter held
                # for a series AniList has not listed): unknown counts as 0.
                snap = {}
            else:
                continue
            target = state.library.get_progress(title)
            if target is not None and needs_push(
                clamp_progress(target, snap.get("remote_total")),
                snap.get("remote_progress"),
            ):
                ahead += 1
        backoff = backoff_of(block, now)
        found[provider] = Overview(
            provider,
            pending=counts[MARK_PENDING],
            needs_attention=counts[MARK_NEEDS_ATTENTION],
            failed=counts[MARK_FAILED],
            ahead=ahead,
            backoff_until=backoff[1] if backoff else None,
            backoff_kind=backoff[0] if backoff else None,
        )
    return found


# ── Drain ───────────────────────────────────────────────────────────────


def _status_to_send(
    provider: str,
    local_status: Any,
    entry: RemoteEntry,
    send: int,
    *,
    resume: bool,
) -> Optional[str]:
    """The status to send with ``send``, or None for progress only.

    Only the current status is ever sent, and only below the known last
    chapter: a planned or paused entry read here, or a dropped one the user
    confirmed (``resume``). At the last chapter the chapter number goes
    alone. A completing status is never sent."""
    if at_total(send, entry.total):
        return None
    if entry.status == _DROPPED[provider]:
        return add_status(provider) if resume and local_status == READING else None
    status = export_status(
        provider,
        local_status=local_status,
        remote_status=entry.status,
        remote_repeating=entry.repeating,
        progress=send,
        remote_total=entry.total,
    )
    return status if status == add_status(provider) else None


class _Stop(Exception):
    """Stop the provider's drain; ``note`` says why."""

    def __init__(self, note: ProviderNote):
        super().__init__(note.text)
        self.note = note


class _Drain:
    def __init__(
        self,
        config: Any,
        state: Any,
        mode: str,
        *,
        limits: Limits,
        resume: Set[Tuple[str, str]],
        reread: Set[Tuple[str, str]],
        complete: Dict[Tuple[str, str], int],
        stop: Optional[Callable[[], bool]],
        token_store: Any,
        transports: Dict[str, Any],
        clock: Callable[[], float],
        monotonic: Callable[[], float],
        sleep: Callable[[float], None],
        rand: Callable[[], float],
    ):
        self.config = config
        self.state = state
        self.mode = mode
        self.limits = limits
        self.resume = resume
        self.reread = reread
        self.complete = complete
        self.stop = stop
        self.token_store = token_store
        self.transports = transports
        self.clock = clock
        self.monotonic = monotonic
        self.sleep = sleep
        self.rand = rand
        self.library = _library(config)
        self.results: List[PairResult] = []
        self.notes: List[ProviderNote] = []
        self.command = Budget(limits.command_seconds, max_wait=0, clock=monotonic)

    # ── One provider ───────────────────────────────────────────────────

    def provider(self, provider: str, wanted: Optional[Set[Tuple[str, str]]]) -> None:
        with _drain_lock(self.state, provider):
            todo = [
                (title, media_id)
                for title, media_id in self.state.trackers.pending_pairs(provider)
                if wanted is None or (title, provider) in wanted
            ]
            if not todo:
                return
            label = PROVIDER_LABELS[provider]
            ready: List[Tuple[str, int, Dict[str, Any]]] = []
            for title, media_id in todo:
                entry = self.library.get(title)
                mark = self.state.trackers.get_pending(title, provider, media_id)
                if mark is None:
                    continue
                if entry is None or manga_bindings(entry).get(provider) != media_id:
                    self.state.trackers.clear_pending(title, provider)
                    self._result(
                        title, provider, DROPPED_MARK, reason="no longer linked"
                    )
                    continue
                if self.state.library.get_progress(title) is None:
                    self.state.trackers.clear_pending(title, provider)
                    self._result(title, provider, DROPPED_MARK, reason="nothing read")
                    continue
                if self.mode == AUTO:
                    if mark["state"] in (MARK_NEEDS_ATTENTION, MARK_FAILED):
                        self._result(
                            title,
                            provider,
                            WAITING,
                            reason="needs `memanga tracker sync`",
                        )
                        continue
                    due = _unix(mark.get("next_attempt_at"))
                    if due is not None and due > self.clock():
                        self._result(title, provider, WAITING, reason="retry scheduled")
                        continue
                ready.append((title, media_id, mark))
            if not ready:
                return
            if self._stopping():
                self._stopped(ProviderNote(provider, STOPPED_NOTE), ready)
                return
            try:
                self._gate(provider)
                budget = self._budget()
                opened = self._open(provider)
            except _Stop as stop:
                self._stopped(stop.note, ready)
                return
            for n, (title, media_id, mark) in enumerate(ready):
                if self._stopping():
                    self._stopped(ProviderNote(provider, STOPPED_NOTE), ready[n:])
                    return
                left = budget.remaining()
                if left is not None and left < self.limits.min_pair_seconds:
                    self._stopped(
                        ProviderNote(provider, f"{label}: no time left"), ready[n:]
                    )
                    return
                try:
                    self._pair(provider, opened, budget, title, media_id, mark)
                except _Stop as stop:
                    self._stopped(stop.note, ready[n:])
                    return

    def _stopping(self) -> bool:
        return self.stop is not None and bool(self.stop())

    def _still_linked(
        self, title: str, provider: str, media_id: int, connection_id: str
    ) -> bool:
        """Whether ``title`` is still in the library, linked to
        ``media_id``, on the connection this drain opened (the library and
        the connection may change while a request runs). Called before any
        result of a series is stored. When not, the result is discarded:
        nothing is stored for it and no state entry is created. Only this
        series' own mark on this connection goes; a new link, a renamed
        series or another connection keeps its data. A write that already
        reached the provider is not undone."""
        entry = _library(self.config).get(title)
        block = self.state.trackers.get_account(provider)
        same = block is not None and block.get("connection_id") == connection_id
        if (
            same
            and entry is not None
            and manga_bindings(entry).get(provider) == media_id
        ):
            return True
        store = self.state.trackers
        if same and store.get_pending(title, provider, media_id) is not None:
            store.clear_pending(title, provider)
        self._result(title, provider, DROPPED_MARK, reason="no longer linked")
        return False

    def _budget(self) -> Budget:
        seconds = self.limits.provider_seconds
        left = self.command.remaining()
        if left is not None:
            seconds = left if seconds is None else min(seconds, left)
        return Budget(seconds, max_wait=self.limits.max_wait, clock=self.monotonic)

    def _gate(self, provider: str) -> None:
        """Raise _Stop when the provider may not be asked now."""
        label = PROVIDER_LABELS[provider]
        block = self.state.trackers.get_account(provider)
        if block is None:
            raise _Stop(ProviderNote(provider, f"{label} is not connected"))
        if block.get("auth_state") == REAUTH_REQUIRED:
            raise _Stop(
                ProviderNote(
                    provider,
                    f"{label} needs a new sign-in; run `memanga tracker connect {provider}`",
                )
            )
        backoff = backoff_of(block, self.clock())
        if backoff is None:
            return
        kind, until = backoff
        if self.mode == EXPLICIT:
            if kind == BLOCKED:
                return  # one probe; another refusal doubles the back-off
            wait = until - self.clock()
            if wait <= self.limits.max_wait:
                self.sleep(max(0.0, wait))
                return
        raise _Stop(ProviderNote(provider, backoff_text(provider, until), until))

    def _open(self, provider: str) -> Any:
        try:
            return open_client(
                self.config,
                self.state,
                provider,
                self.token_store,
                transport=self.transports.get(provider),
            )
        except AuthRequired as e:
            block = self.state.trackers.get_account(provider) or {}
            cid = block.get("connection_id")
            if isinstance(cid, str):
                mark_reauth_required(self.state, provider, cid, save=False)
            raise _Stop(ProviderNote(provider, str(e))) from None
        except TrackerError as e:
            raise _Stop(ProviderNote(provider, str(e))) from None

    def _stopped(self, note: ProviderNote, pairs: Iterable[Tuple[Any, ...]]) -> None:
        self.notes.append(note)
        for item in pairs:
            self._result(item[0], note.provider, WAITING, reason=note.text)

    def _result(self, title: str, provider: str, outcome: str, **extra: Any) -> None:
        self.results.append(PairResult(title, provider, outcome, **extra))

    # ── One series ─────────────────────────────────────────────────────

    def _pair(
        self,
        provider: str,
        opened: Any,
        budget: Budget,
        title: str,
        media_id: int,
        mark: Dict[str, Any],
    ) -> None:
        store = self.state.trackers
        before = store.record_state(title, provider, media_id)
        target = self.state.library.get_progress(title)
        if target is None:  # pragma: no cover - checked before
            store.clear_pending(title, provider)
            return
        try:
            entry = self._fetch(provider, opened, media_id, budget)
        except Exception as e:
            self._failure(provider, opened, title, media_id, mark, e)
            return
        if not self._still_linked(title, provider, media_id, opened.connection_id):
            return
        now = self.clock()
        pair = (title, provider)
        label = PROVIDER_LABELS[provider]
        if entry is None:
            if before != RECORD_NONE:
                # Removed from the list at the provider after MeManga saw
                # it there: never recreated without the user's say-so.
                store.set_pending(
                    title,
                    provider,
                    media_id,
                    _stopped_mark(mark, MARK_NEEDS_ATTENTION, NOT_ON_LIST),
                )
                self._result(title, provider, ABSENT, reason="no longer on your list")
                return
            if target < 1:
                store.clear_pending(title, provider)
                self._result(title, provider, UP_TO_DATE, progress=0)
                return
            send, total = target, None
            if provider == ANILIST:
                # The answer to an absent entry has no chapter count: read
                # it, so that an add is clamped and a last chapter is held.
                try:
                    totals = opened.client.series_totals([media_id], budget=budget)
                except Exception as e:
                    self._failure(provider, opened, title, media_id, mark, e)
                    return
                if not self._still_linked(
                    title, provider, media_id, opened.connection_id
                ):
                    return
                if media_id not in totals:
                    store.set_pending(
                        title,
                        provider,
                        media_id,
                        _stopped_mark(mark, MARK_FAILED, REFUSED),
                    )
                    self._result(
                        title,
                        provider,
                        FAILED,
                        reason=f"{label} did not return the linked series",
                    )
                    return
                total = totals[media_id]
                send = clamp_progress(target, total)
            last = at_total(send, total)
            confirmed = last and provider in ASK_AT_TOTAL
            if confirmed and not self._last_chapter_consent(title, provider, send):
                return
            self._write(
                provider,
                opened,
                budget,
                title,
                media_id,
                mark,
                None,
                send,
                add_status(provider),
                ADDED,
                last=last,
                confirmed=confirmed,
                total=total,
            )
            return
        store.set_snapshot(title, provider, snapshot_record(entry, _iso(now)))
        if valid_progress(entry.progress) is None:
            store.set_pending(
                title,
                provider,
                media_id,
                _stopped_mark(mark, MARK_FAILED, OUT_OF_RANGE),
            )
            self._result(
                title,
                provider,
                OUT_OF_RANGE_RESULT,
                reason=f"progress on {PROVIDER_LABELS[provider]} is outside the "
                "supported range",
            )
            return
        send = clamp_progress(target, entry.total)
        if not needs_push(send, entry.progress):
            store.clear_pending(title, provider)
            self._result(title, provider, UP_TO_DATE, progress=entry.progress)
            return
        last = at_total(send, entry.total)
        confirmed = False
        if is_repeating(provider, entry.status, entry.repeating):
            # Reaching the total ends a re-read at the provider, with an
            # unknown effect on its re-read counter: never sent.
            if last or not (self.mode == EXPLICIT and pair in self.reread):
                store.clear_pending(title, provider)
                where = " and at its last chapter" if last else ""
                self._result(
                    title,
                    provider,
                    REREADING,
                    progress=entry.progress,
                    at_total=last,
                    reason=f"being re-read on {label}{where}; not sent",
                )
                return
            status = None
        elif last and provider in ASK_AT_TOTAL:
            if not self._last_chapter_consent(title, provider, send):
                return
            status = None
            confirmed = True
        else:
            status = _status_to_send(
                provider,
                _local_status(self.library.get(title)),
                entry,
                send,
                resume=self.mode == EXPLICIT and pair in self.resume,
            )
        self._write(
            provider,
            opened,
            budget,
            title,
            media_id,
            mark,
            entry,
            send,
            status,
            SENT,
            last=last,
            confirmed=confirmed,
            total=entry.total,
        )

    def _last_chapter_consent(self, title: str, provider: str, send: int) -> bool:
        """Whether the user confirmed sending ``send`` as the last chapter
        of this series in this command. When not, nothing is sent, the
        mark is cleared (a consent is never kept for a later write) and the
        result says why."""
        given = self.complete.get((title, provider)) if self.mode == EXPLICIT else None
        if given == send:
            return True
        self.state.trackers.clear_pending(title, provider)
        self._result(
            title,
            provider,
            HELD_LAST,
            progress=send,
            at_total=True,
            reason=LAST_CHAPTER_HELD if given is None else LAST_CHAPTER_CHANGED,
        )
        return False

    def _fetch(
        self, provider: str, opened: Any, media_id: int, budget: Budget
    ) -> Optional[RemoteEntry]:
        if provider == ANILIST:
            return opened.client.entry(opened.account_id, media_id, budget=budget)
        return opened.client.entry(media_id, budget=budget)

    def _write(
        self,
        provider: str,
        opened: Any,
        budget: Budget,
        title: str,
        media_id: int,
        mark: Dict[str, Any],
        fetched: Optional[RemoteEntry],
        send: int,
        status: Optional[str],
        outcome: str,
        *,
        last: bool = False,
        confirmed: bool = False,
        total: Optional[int] = None,
    ) -> None:
        """Write ``send`` (clamped with ``total``) and store the answer.
        A chapter finished while the write was on the wire keeps the series
        marked, so the next drain sends it (or holds it for its own
        consent)."""
        store = self.state.trackers
        try:
            if provider == ANILIST:
                saved = opened.client.save_progress(
                    opened.account_id, media_id, send, status=status, budget=budget
                )
            else:
                saved = opened.client.save_progress(
                    media_id, send, status=status, budget=budget
                )
        except Exception as e:
            self._failure(provider, opened, title, media_id, mark, e)
            return
        if provider == MAL:
            # The answer has no chapter count; keep the fetched one.
            saved = replace(saved, total=fetched.total if fetched else None)
        if (
            fetched is not None
            and fetched.entry_id is not None
            and saved.entry_id not in (None, fetched.entry_id)
        ):
            logger.info(
                "The %s list entry of a series changed", PROVIDER_LABELS[provider]
            )
        completed = _COMPLETED[provider]
        completed_there = saved.status == completed and (
            fetched is None or fetched.status != completed
        )
        if completed_there and not confirmed:
            logger.warning(
                "%s marked a series Completed by itself after a progress update",
                PROVIDER_LABELS[provider],
            )
        # The library and the reading may have changed while the write was
        # on the wire. One update under the config and state locks (the
        # engine's order; no request is made while they are held): a series
        # no longer linked on this connection gets nothing stored (the
        # write stands at the provider); else the answer is stored, and the
        # mark goes only when the answer covers the progress here as it is
        # now, clamped to the known total and raised only. A chapter
        # finished meanwhile keeps the series marked; nothing above a known
        # total keeps it marked.
        with self.config._lock, self.state._lock:
            if not self._still_linked(title, provider, media_id, opened.connection_id):
                return
            store.set_snapshot(
                title, provider, snapshot_record(saved, _iso(self.clock()))
            )
            current = self.state.library.get_progress(title)
            limit = saved.total if saved.total else total
            if current is not None and needs_push(
                clamp_progress(current, limit), saved.progress
            ):
                kept = store.get_pending(title, provider, media_id)
                if kept is None or kept["state"] != MARK_PENDING:
                    store.set_pending(
                        title, provider, media_id, _new_mark(self.clock())
                    )
            else:
                store.clear_pending(title, provider)
        # A last-chapter consent was for this one write and value: it is
        # never used again, also not for a newer chapter of the series.
        if confirmed:
            self.complete.pop((title, provider), None)
        _clear_backoff(self.state, provider, opened.connection_id)
        self._result(
            title,
            provider,
            outcome,
            progress=send,
            status=status,
            at_total=last,
            completed_there=completed_there,
            confirmed_last=confirmed,
        )

    def _failure(
        self,
        provider: str,
        opened: Any,
        title: str,
        media_id: int,
        mark: Dict[str, Any],
        error: BaseException,
    ) -> None:
        """Record what ``error`` means (H7); raise _Stop when the rest of
        the provider's series must wait."""
        if not isinstance(error, (TrackerError, ValueError)):
            raise error
        store = self.state.trackers
        label = PROVIDER_LABELS[provider]
        now = self.clock()
        if isinstance(error, RateLimited):
            # ProviderBlocked is a RateLimited too.
            cid = opened.connection_id
            if isinstance(error, ProviderBlocked):
                until = _set_blocked_backoff(self.state, provider, now, cid)
            else:
                until = _set_rate_backoff(
                    self.state, provider, error.retry_after, now, cid
                )
            if until is None:
                # The connection changed during the request: its answer is
                # discarded and the rest of this drain's series wait.
                raise _Stop(ProviderNote(provider, CONNECTION_CHANGED_NOTE))
            raise _Stop(ProviderNote(provider, backoff_text(provider, until), until))
        if isinstance(error, AuthRequired):
            mark_reauth_required(self.state, provider, opened.connection_id, save=False)
            raise _Stop(
                ProviderNote(
                    provider,
                    f"{label} no longer accepts the sign-in; run "
                    f"`memanga tracker connect {provider}`",
                )
            )
        if isinstance(error, SignInProblem):
            raise _Stop(ProviderNote(provider, str(error)))
        if isinstance(error, (Permanent, Transient)) and not self._still_linked(
            title, provider, media_id, opened.connection_id
        ):
            return
        if isinstance(error, Permanent):
            store.set_pending(
                title, provider, media_id, _stopped_mark(mark, MARK_FAILED, REFUSED)
            )
            self._result(title, provider, FAILED, reason=str(error))
            return
        if isinstance(error, Transient):
            attempts = mark.get("attempts", 0) + 1
            new: Dict[str, Any] = {
                "since": mark.get("since") or _iso(now),
                "attempts": attempts,
                "last_error": UNREACHABLE,
            }
            if attempts >= MAX_ATTEMPTS:
                new["state"] = MARK_NEEDS_ATTENTION
                outcome = NEEDS_ATTENTION
            else:
                new["state"] = MARK_RETRYING
                new["next_attempt_at"] = _iso(now + retry_delay(attempts, self.rand))
                outcome = QUEUED
            store.set_pending(title, provider, media_id, new)
            self._result(title, provider, outcome, reason=str(error))
            return
        if isinstance(error, ValueError):
            raise _Stop(
                ProviderNote(
                    provider,
                    f"{label} could not be used with the current settings "
                    f"(trackers.{provider}.client_id)",
                )
            )
        raise _Stop(ProviderNote(provider, str(error)))


def drain(
    config: Any,
    state: Any,
    mode: str,
    *,
    pairs: Optional[Iterable[Tuple[str, str]]] = None,
    providers: Optional[Iterable[str]] = None,
    limits: Optional[Limits] = None,
    resume: Iterable[Tuple[str, str]] = (),
    reread: Iterable[Tuple[str, str]] = (),
    complete: Optional[Mapping[Tuple[str, str], int]] = None,
    stop: Optional[Callable[[], bool]] = None,
    token_store: Any = None,
    transports: Optional[Dict[str, Any]] = None,
    clock: Callable[[], float] = time.time,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    rand: Callable[[], float] = random.random,
) -> DrainResult:
    """Send the marked series (H3), tracker by tracker in provider order.

    Only series with a mark are sent; ``pairs`` (``(title, provider)``)
    and ``providers`` narrow that further. ``mode`` is ``auto`` (the
    retry schedule and back-offs are honoured; marks that need attention
    or failed are skipped) or ``explicit`` (confirmed rows of
    ``tracker sync``; ``resume`` and ``reread`` name the held rows the
    user confirmed, ``complete`` the confirmed last chapters by series,
    used only when the fresh fetch gives the same chapter). Each series is
    fetched before any write and written at most once. The state is saved
    once, at the end, also when interrupted. The config is never written.

    ``stop`` (called before each tracker's first request and before each
    series) ends the drain early when it returns true: the series not yet
    started are ``waiting``, their marks untouched and no attempt counted.
    A request already sent is not interrupted; its result is recorded. A
    series renamed, removed or relinked meanwhile gets nothing stored or
    sent (``dropped``, "no longer linked").
    """
    if mode not in (AUTO, EXPLICIT):
        raise ValueError("mode must be auto or explicit")
    if limits is None:
        limits = SYNC_LIMITS if mode == EXPLICIT else CHECK_LIMITS
    wanted = None if pairs is None else {(t, check_provider(p)) for t, p in pairs}
    scope = PROVIDERS if providers is None else [check_provider(p) for p in providers]
    run = _Drain(
        config,
        state,
        mode,
        limits=limits,
        resume=set(resume),
        reread=set(reread),
        complete=dict(complete or {}),
        stop=stop,
        token_store=token_store or TokenStore(state.config_dir, automatic=mode == AUTO),
        transports=transports or {},
        clock=clock,
        monotonic=monotonic,
        sleep=sleep,
        rand=rand,
    )
    try:
        for provider in PROVIDERS:
            if provider in scope:
                run.provider(provider, wanted)
    finally:
        state.flush()
    return DrainResult(tuple(run.results), tuple(run.notes))


# ── tracker sync: preview and apply ─────────────────────────────────────

# Row kinds.
PULL = "pull"
PUSH = "push"
ADD_AGAIN = "add_again"
RESUME = "resume"
REREAD = "reread"
LAST_CHAPTER = "last_chapter"
# Push tags.
TAG_QUEUED = "queued"
TAG_AHEAD = "ahead"
TAG_AFTER_PULL = "after_pull"
TAG_NEW = "new"


@dataclass(frozen=True)
class SyncRow:
    """One line of the sync preview.

    ``pull``: raise the progress here to ``send``, from ``provider``.
    ``push``: send ``send`` to ``provider`` (``tag`` says why), with
    ``status_to`` when a status goes with it. Held rows (``add_again``,
    ``resume``, ``reread``, ``last_chapter``) need their own confirmation.
    ``after_pull`` rows exist only because of the pull and go when it is
    declined. ``at_total``: ``send`` is the series' known last chapter on
    that provider.
    """

    kind: str
    title: str
    provider: str
    local: int
    remote: Optional[int]
    send: int
    status_from: Optional[str] = None
    status_to: Optional[str] = None
    tag: Optional[str] = None
    after_pull: bool = False
    at_total: bool = False

    @property
    def key(self) -> Tuple[str, str, str]:
        return (self.kind, self.title, self.provider)


def needs_last_chapter_consent(row: SyncRow) -> bool:
    """Whether confirming ``row`` also confirms sending the series' last
    chapter to a provider that then marks it Completed and sets the
    volumes read (AniList). The question or flag for such a row must say
    so."""
    return (
        row.at_total
        and row.provider in ASK_AT_TOTAL
        and row.kind in (LAST_CHAPTER, ADD_AGAIN)
    )


@dataclass(frozen=True)
class SyncNote:
    """A line of the sync preview that is not a row. ``text`` is the
    CLI's wording; ``code`` says what the note is about (``NOTE_*``), so
    another front end can word it without parsing the text."""

    text: str
    provider: Optional[str] = None
    title: Optional[str] = None
    code: Optional[str] = None


# Note codes.
NOTE_NOT_CONNECTED = "not_connected"
NOTE_SIGN_IN = "sign_in"
NOTE_BACKOFF = "backoff"
NOTE_SETTINGS = "settings"
NOTE_STORE = "store_unread"
NOTE_READ_FAILED = "read_failed"
NOTE_STOPPED = "stopped"
NOTE_UNCONFIRMED = "unconfirmed"
NOTE_NEEDS_ATTENTION = "needs_attention"
NOTE_NOT_RETURNED = "not_returned"
NOTE_OUT_OF_RANGE = "out_of_range"
NOTE_REREAD_AT_TOTAL = "reread_at_total"

# How long a plan may be applied after its read, in seconds.
PLAN_MAX_AGE = 900.0
# Why a plan may no longer be applied (plan_problem).
PLAN_EXPIRED = "expired"
PLAN_CONNECTION = "connection"
PLAN_LIBRARY = "library"
PLAN_PROGRESS = "progress"


class PlanOutdated(Exception):
    """``apply(require_current=True)`` refused a plan; ``code`` is one of
    the ``PLAN_*`` values. Nothing was stored or sent."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SyncPlan:
    """What ``tracker sync`` would do. ``read`` are the trackers whose
    entries were read; ``failed`` those that could not be. ``links`` are
    the linked series of the trackers read, as they were at the read
    (``(title, provider): media id``), so :func:`plan_problem` can tell
    whether the library changed since."""

    pull: Tuple[SyncRow, ...]
    push: Tuple[SyncRow, ...]
    held: Tuple[SyncRow, ...]
    notes: Tuple[SyncNote, ...]
    read: Tuple[str, ...]
    failed: Tuple[str, ...]
    fetched_at: float
    entries: Dict[Tuple[str, str], Optional[RemoteEntry]] = field(
        default_factory=dict, repr=False
    )
    connections: Dict[str, str] = field(default_factory=dict, repr=False)
    # Chapter counts read for linked series not on the AniList list.
    totals: Dict[Tuple[str, str], Optional[int]] = field(
        default_factory=dict, repr=False
    )
    links: Dict[Tuple[str, str], int] = field(default_factory=dict, repr=False)

    @property
    def empty(self) -> bool:
        return not (self.pull or self.push or self.held)


_MARK_NOTES = {
    UNREACHABLE: "could not be reached after repeated tries",
    REFUSED: "the last update was refused",
    OUT_OF_RANGE: "its progress there is outside the supported range",
    NOT_ON_LIST: "no longer on your list there",
}


class _ReadFailed(Exception):
    def __init__(self, text: str, code: str = NOTE_READ_FAILED):
        super().__init__(text)
        self.text = text
        self.code = code


def _read_error(
    state: Any,
    provider: str,
    error: BaseException,
    now: float,
    connection_id: Optional[str] = None,
) -> Tuple[str, str]:
    """What a failed sync read means for the user, and its note code;
    back-off is recorded and saved at once (connection upkeep), on the
    connection the read was made on only."""
    label = PROVIDER_LABELS[provider]
    if isinstance(error, RateLimited):
        if isinstance(error, ProviderBlocked):
            until = _set_blocked_backoff(state, provider, now, connection_id)
        else:
            until = _set_rate_backoff(
                state, provider, error.retry_after, now, connection_id
            )
        if until is None:
            return f"{label}: {CONNECTION_CHANGED_NOTE}", NOTE_READ_FAILED
        state.save()
        return backoff_text(provider, until), NOTE_BACKOFF
    if isinstance(error, AuthRequired):
        return (
            f"{label} no longer accepts the sign-in; run "
            f"`memanga tracker connect {provider}`",
            NOTE_SIGN_IN,
        )
    if isinstance(error, ValueError):
        return (
            f"{label} could not be used with the current settings "
            f"(trackers.{provider}.client_id)",
            NOTE_SETTINGS,
        )
    if isinstance(error, TokenStoreError):
        return str(error), NOTE_STORE
    return str(error) or f"{label} could not be read", NOTE_READ_FAILED


def preview(
    config: Any,
    state: Any,
    *,
    target: Optional[str] = None,
    providers: Optional[Iterable[str]] = None,
    token_store: Any = None,
    transports: Optional[Dict[str, Any]] = None,
    clock: Callable[[], float] = time.time,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    stop: Optional[Callable[[], bool]] = None,
) -> SyncPlan:
    """Read the trackers and work out the sync rows (H10). Reads only;
    the one thing it may write is connection upkeep (a due MyAnimeList
    refresh, a connection marked as needing a new sign-in, a back-off the
    tracker asked for), saved at once.

    With ``target`` one entry is fetched per linked tracker; without, the
    whole list. For linked series not on the AniList list, one more read
    gives their chapter counts (50 per request). Each tracker is read on
    its own: one that fails is noted and left out. A series missing from a
    list that may be truncated is noted, not offered to add. Every note
    carries a ``NOTE_*`` code.

    ``stop`` is asked before each tracker and before the AniList
    chapter-count read; when it returns true, that tracker is not read
    (``failed``, with a ``stopped`` note). A request already sent is not
    interrupted.
    """
    transports = transports or {}
    token_store = token_store or TokenStore(state.config_dir)
    library = _library(config)
    if target is not None:
        if target not in library:
            raise ValueError("unknown series")
        titles = [target]
    else:
        titles = list(library)
    scope = PROVIDERS if providers is None else [check_provider(p) for p in providers]
    notes: List[SyncNote] = []
    read: List[str] = []
    failed: List[str] = []
    entries: Dict[Tuple[str, str], Optional[RemoteEntry]] = {}
    unconfirmed: Set[Tuple[str, str]] = set()
    connections: Dict[str, str] = {}
    totals: Dict[Tuple[str, str], Optional[int]] = {}
    links: Dict[Tuple[str, str], int] = {}
    for provider in PROVIDERS:
        if provider not in scope:
            continue
        linked = [
            (title, media_id)
            for title in titles
            for p, media_id in manga_bindings(library[title]).items()
            if p == provider
        ]
        if not linked:
            continue
        label = PROVIDER_LABELS[provider]
        block = state.trackers.get_account(provider)
        if block is None:
            notes.append(
                SyncNote(f"{label} is not connected", provider, code=NOTE_NOT_CONNECTED)
            )
            failed.append(provider)
            continue
        if stop is not None and stop():
            notes.append(SyncNote(f"{label} was not read", provider, code=NOTE_STOPPED))
            failed.append(provider)
            continue
        try:
            got = _read_provider(
                config,
                state,
                provider,
                block,
                linked,
                single=target is not None,
                token_store=token_store,
                transport=transports.get(provider),
                clock=clock,
                monotonic=monotonic,
                sleep=sleep,
                stop=stop,
            )
        except _ReadFailed as e:
            notes.append(SyncNote(e.text, provider, code=e.code))
            failed.append(provider)
            continue
        found, truncated, connection_id, series = got
        connections[provider] = connection_id
        read.append(provider)
        for title, media_id in linked:
            links[(title, provider)] = media_id
            if media_id in found or not truncated:
                entry = found.get(media_id)
                entries[(title, provider)] = entry
                if entry is None and media_id in series:
                    totals[(title, provider)] = series[media_id]
            else:
                unconfirmed.add((title, provider))
                notes.append(
                    SyncNote(
                        f"not confirmed: the {label} list may be incomplete; run "
                        f'`memanga tracker sync "{title}"`',
                        provider,
                        title,
                        NOTE_UNCONFIRMED,
                    )
                )
    pull, push, held = _rows(config, state, library, titles, entries, totals, notes)
    return SyncPlan(
        tuple(pull),
        tuple(push),
        tuple(held),
        tuple(notes),
        tuple(read),
        tuple(failed),
        clock(),
        entries,
        connections,
        totals,
        links,
    )


def _read_provider(
    config: Any,
    state: Any,
    provider: str,
    block: Dict[str, Any],
    linked: List[Tuple[str, int]],
    *,
    single: bool,
    token_store: Any,
    transport: Any,
    clock: Callable[[], float],
    monotonic: Callable[[], float],
    sleep: Callable[[float], None],
    stop: Optional[Callable[[], bool]] = None,
) -> Tuple[Dict[int, Optional[RemoteEntry]], bool, str, Dict[int, Optional[int]]]:
    """``({media id: entry or None (absent)}, possibly truncated,
    connection id, {media id: chapter count} of the linked series not on
    an AniList list)``. Raises _ReadFailed."""
    label = PROVIDER_LABELS[provider]
    if block.get("auth_state") == REAUTH_REQUIRED:
        raise _ReadFailed(
            f"{label} needs a new sign-in; run `memanga tracker connect {provider}`",
            NOTE_SIGN_IN,
        )
    backoff = backoff_of(block, clock())
    if backoff is not None and backoff[0] == RATE:
        wait = backoff[1] - clock()
        if wait > SYNC_LIMITS.max_wait:
            raise _ReadFailed(
                backoff_text(provider, backoff[1]) + "; skipped", NOTE_BACKOFF
            )
        sleep(max(0.0, wait))
    budget = Budget(None, max_wait=SYNC_LIMITS.max_wait, clock=monotonic)
    found: Dict[int, Optional[RemoteEntry]] = {}
    try:
        opened: Any = None
        if not single:
            fetched = fetch_lists(
                config,
                state,
                [provider],
                token_store=token_store,
                transports={provider: transport} if transport is not None else None,
                budget=budget,
            )
            items = fetched.lists[provider]
            found.update({item.entry.media_id: item.entry for item in items.items})
            truncated = items.possibly_truncated
            connection_id = fetched.connections[provider]
        else:
            opened = open_client(
                config, state, provider, token_store, transport=transport
            )
            _read_entries(state, provider, opened, linked, found, budget)
            truncated, connection_id = False, opened.connection_id
        series: Dict[int, Optional[int]] = {}
        absent: List[int] = []
        for _title, media_id in linked:
            if (
                found.get(media_id) is None
                and (media_id in found or not truncated)
                and media_id not in absent
            ):
                absent.append(media_id)
        if provider == ANILIST and absent:
            if stop is not None and stop():
                raise _ReadFailed(f"{label} was not read", NOTE_STOPPED)
            if opened is None:
                opened = open_client(
                    config, state, provider, token_store, transport=transport
                )
            try:
                series = opened.client.series_totals(absent, budget=budget)
            except AuthRequired:
                mark_reauth_required(state, provider, opened.connection_id)
                raise
        return found, truncated, connection_id, series
    except (TrackerError, ValueError) as e:
        text, code = _read_error(
            state, provider, e, clock(), block.get("connection_id")
        )
        raise _ReadFailed(text, code) from None


def _read_entries(
    state: Any,
    provider: str,
    opened: Any,
    linked: List[Tuple[str, int]],
    found: Dict[int, Optional[RemoteEntry]],
    budget: Budget,
) -> None:
    """Check whose sign-in this is, then fetch each linked entry into
    ``found`` (None when the series is not on the list)."""
    label = PROVIDER_LABELS[provider]
    try:
        if provider == ANILIST:
            account = opened.client.viewer(budget=budget)
        else:
            account = opened.client.user(budget=budget)
        if account.id != opened.account_id:
            raise TrackerError(
                f"The stored {label} sign-in belongs to another account; "
                "connect again.",
                provider=provider,
            )
        for _title, media_id in linked:
            if provider == ANILIST:
                found[media_id] = opened.client.entry(
                    opened.account_id, media_id, budget=budget
                )
            else:
                found[media_id] = opened.client.entry(media_id, budget=budget)
    except AuthRequired:
        mark_reauth_required(state, provider, opened.connection_id)
        raise
    current = state.trackers.get_account(provider)
    if current is None or current.get("connection_id") != opened.connection_id:
        raise TrackerError(
            f"The {label} connection changed while it was read.", provider=provider
        )


def _rows(
    config: Any,
    state: Any,
    library: Dict[str, Dict[str, Any]],
    titles: List[str],
    entries: Dict[Tuple[str, str], Optional[RemoteEntry]],
    totals: Dict[Tuple[str, str], Optional[int]],
    notes: List[SyncNote],
) -> Tuple[List[SyncRow], List[SyncRow], List[SyncRow]]:
    pull: List[SyncRow] = []
    push: List[SyncRow] = []
    held: List[SyncRow] = []
    for title in titles:
        entry_config = library[title]
        bindings = manga_bindings(entry_config)
        local = state.library.get_progress(title) or 0
        read_here = [
            (p, entries[(title, p)]) for p in PROVIDERS if (title, p) in entries
        ]
        best: Optional[Tuple[int, str]] = None
        for provider, entry in read_here:
            if entry is None or valid_progress(entry.progress) is None:
                continue
            if entry.progress > local and (best is None or entry.progress > best[0]):
                best = (entry.progress, provider)
        if best is not None:
            pull.append(SyncRow(PULL, title, best[1], local, best[0], best[0]))
        after = max(local, best[0]) if best is not None else local
        status_here = _local_status(entry_config)
        for provider, entry in read_here:
            label = PROVIDER_LABELS[provider]
            media_id = bindings[provider]
            mark = state.trackers.get_pending(title, provider, media_id)
            if mark is not None and mark["state"] in (
                MARK_NEEDS_ATTENTION,
                MARK_FAILED,
            ):
                why = _MARK_NOTES.get(mark.get("last_error"), "needs attention")
                notes.append(
                    SyncNote(
                        f"{title} on {label}: {why}",
                        provider,
                        title,
                        NOTE_NEEDS_ATTENTION,
                    )
                )
            if entry is None:
                if after < 1:
                    continue
                total: Optional[int] = None
                if provider == ANILIST:
                    if (title, provider) not in totals:
                        notes.append(
                            SyncNote(
                                f"{title} on {label}: {label} did not return this "
                                "series; it is not added",
                                provider,
                                title,
                                NOTE_NOT_RETURNED,
                            )
                        )
                        continue
                    total = totals[(title, provider)]
                send = clamp_progress(after, total)
                last = at_total(send, total)
                record = state.trackers.record_state(title, provider, media_id)
                if record != RECORD_NONE:
                    kind = ADD_AGAIN
                elif last and provider in ASK_AT_TOTAL:
                    kind = LAST_CHAPTER
                else:
                    kind = PUSH
                row = SyncRow(
                    kind,
                    title,
                    provider,
                    local,
                    None,
                    send,
                    status_to=add_status(provider),
                    tag=None if kind == ADD_AGAIN else TAG_NEW,
                    after_pull=local < 1,
                    at_total=last,
                )
                (push if kind == PUSH else held).append(row)
                continue
            if valid_progress(entry.progress) is None:
                notes.append(
                    SyncNote(
                        f"{title} on {label}: its progress there is outside the "
                        "supported range",
                        provider,
                        title,
                        NOTE_OUT_OF_RANGE,
                    )
                )
                continue
            send_after = clamp_progress(after, entry.total)
            if not needs_push(send_after, entry.progress):
                continue
            after_pull = not needs_push(
                clamp_progress(local, entry.total), entry.progress
            )
            last = at_total(send_after, entry.total)
            if is_repeating(provider, entry.status, entry.repeating):
                if last:
                    notes.append(
                        SyncNote(
                            f"{title} on {label}: being re-read there and at its "
                            f"last chapter; not sent. Finish the re-read on {label}.",
                            provider,
                            title,
                            NOTE_REREAD_AT_TOTAL,
                        )
                    )
                    continue
                held.append(
                    SyncRow(
                        REREAD,
                        title,
                        provider,
                        local,
                        entry.progress,
                        send_after,
                        status_from=entry.status,
                        after_pull=after_pull,
                    )
                )
                continue
            tag = TAG_AFTER_PULL if after_pull else (TAG_QUEUED if mark else TAG_AHEAD)
            if last and provider in ASK_AT_TOTAL:
                held.append(
                    SyncRow(
                        LAST_CHAPTER,
                        title,
                        provider,
                        local,
                        entry.progress,
                        send_after,
                        status_from=entry.status,
                        tag=tag,
                        after_pull=after_pull,
                        at_total=True,
                    )
                )
                continue
            status_to = _status_to_send(
                provider, status_here, entry, send_after, resume=False
            )
            push.append(
                SyncRow(
                    PUSH,
                    title,
                    provider,
                    local,
                    entry.progress,
                    send_after,
                    status_from=entry.status,
                    status_to=status_to,
                    tag=tag,
                    after_pull=after_pull,
                    at_total=last,
                )
            )
            if (
                not last
                and entry.status == _DROPPED[provider]
                and status_here == READING
            ):
                held.append(
                    SyncRow(
                        RESUME,
                        title,
                        provider,
                        local,
                        entry.progress,
                        send_after,
                        status_from=entry.status,
                        status_to=add_status(provider),
                        after_pull=after_pull,
                    )
                )
    return pull, push, held


def depends_on(row: SyncRow) -> Tuple[bool, bool]:
    """``(needs the pull, needs the push)``: an "after the pull" row exists
    only because of the pull; a ``resume`` row is the status that goes
    with its progress push."""
    return row.after_pull, row.kind == RESUME


def offered(
    plan: SyncPlan, *, pull: bool, push: bool
) -> Tuple[Tuple[SyncRow, ...], Tuple[SyncRow, ...]]:
    """``(push rows, held rows)`` that may be applied when the pull and
    the push are answered so: the one rule for every front end."""

    def met(row: SyncRow) -> bool:
        needs_pull, needs_push = depends_on(row)
        return (pull or not needs_pull) and (push or not needs_push)

    pushes = tuple(r for r in plan.push if push and met(r))
    return pushes, tuple(r for r in plan.held if met(r))


def plan_problem(
    config: Any,
    state: Any,
    plan: SyncPlan,
    *,
    clock: Callable[[], float] = time.time,
    max_age: float = PLAN_MAX_AGE,
) -> Optional[str]:
    """Why ``plan`` may no longer be applied (a ``PLAN_*`` code), or None.
    Reads only. In order: the read is older than ``max_age``; a tracker
    read for it is no longer connected, or to another connection; a
    linked series of the read is gone or linked to another id; the
    progress here of a series with a row changed. Series linked after the
    read were never offered and are not a problem."""
    if clock() - plan.fetched_at > max_age:
        return PLAN_EXPIRED
    for provider, connection_id in plan.connections.items():
        block = state.trackers.get_account(provider)
        if block is None or block.get("connection_id") != connection_id:
            return PLAN_CONNECTION
    library = _library(config)
    for (title, provider), media_id in plan.links.items():
        entry = library.get(title)
        if entry is None or manga_bindings(entry).get(provider) != media_id:
            return PLAN_LIBRARY
    for row in plan.pull + plan.push + plan.held:
        if (state.library.get_progress(row.title) or 0) != row.local:
            return PLAN_PROGRESS
    return None


@dataclass(frozen=True)
class SyncResult:
    """What :func:`apply` did: the series whose progress was raised here,
    the pairs it sent, and the drain's results."""

    pulled: Tuple[SyncRow, ...]
    confirmed: Tuple[Tuple[str, str], ...]
    drained: DrainResult


def note_not_on_list(config: Any, state: Any, plan: SyncPlan) -> bool:
    """Note the linked series the plan's read did not find on a list, and
    drop the note of those it found, on the connection that was read.
    Returns whether a note changed; the state is not saved here."""
    library = _library(config)
    changed = False
    for provider, connection in plan.connections.items():
        if not _same_connection(state, provider, connection):
            continue
        links = {t: manga_bindings(e).get(provider) for t, e in library.items()}
        missing: Set[int] = set()
        found: Set[int] = set()
        for (title, name), entry in plan.entries.items():
            media_id = links.get(title)
            if name != provider or media_id is None:
                continue
            if media_id == plan.links.get((title, name)):
                (missing if entry is None else found).add(media_id)
        linked = {media_id for media_id in links.values() if media_id is not None}
        changed |= state.trackers.set_not_on_list(
            provider, missing, linked - found, _iso(plan.fetched_at)
        )
    return changed


def keep_read(config: Any, state: Any, plan: SyncPlan) -> bool:
    """Store what the plan's read found: the entry of each linked series
    on a list, and which are not on it. Progress here, marks and sends are
    left alone. Returns whether anything changed; the state is not saved
    here."""
    store = state.trackers
    library = _library(config)
    changed = False
    for (title, provider), entry in plan.entries.items():
        media_id = manga_bindings(library.get(title, {})).get(provider)
        if entry is None or media_id != entry.media_id:
            continue
        block = store.get_account(provider)
        if block is None or block.get("connection_id") != plan.connections.get(
            provider
        ):
            continue
        record = snapshot_record(entry, _iso(plan.fetched_at))
        store.set_snapshot(title, provider, record)
        changed = True
    return note_not_on_list(config, state, plan) or changed


def apply(
    config: Any,
    state: Any,
    plan: SyncPlan,
    *,
    pull: bool,
    push: bool,
    held: Iterable[SyncRow] = (),
    token_store: Any = None,
    transports: Optional[Dict[str, Any]] = None,
    clock: Callable[[], float] = time.time,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    rand: Callable[[], float] = random.random,
    require_current: bool = False,
    stop: Optional[Callable[[], bool]] = None,
) -> SyncResult:
    """Do what the user confirmed (H10).

    With ``require_current`` the plan is checked first
    (:func:`plan_problem`); a problem raises :class:`PlanOutdated` before
    anything is stored or sent. Rows are chosen by :func:`offered`, so a
    held row whose pull or push was declined is ignored, whoever passes
    it. ``stop`` goes to the drain: raises and marks are stored first; a
    stop leaves the series not yet started ``waiting``, with no attempt
    counted.

    The fetched entries are stored, and which linked series are not on
    the list; with ``pull``, the progress here is
    raised (``read_elsewhere_upto``, which marks the cached chapter
    list read elsewhere: never downloads, mode, sources, status or the
    last chapter); with ``push``, the push rows are marked (``after the
    pull`` ones only when the pull was confirmed), together with the
    confirmed ``held`` rows: an "add again" clears the old record first,
    so its consent outlives a failed attempt. A mark whose series is no
    longer ahead is cleared. Then the state is saved and exactly the
    confirmed pairs are drained, each fetched again before its write.

    A row in ``held`` means the user agreed to everything that row does: a
    row that sends a last chapter to AniList passes its chapter number as
    that consent, and the drain uses it only when its fresh fetch gives
    the same number. Push rows never carry that consent.
    """
    if require_current:
        problem = plan_problem(config, state, plan, clock=clock)
        if problem is not None:
            raise PlanOutdated(problem)
    store = state.trackers
    library = _library(config)
    now = clock()
    keep_read(config, state, plan)
    pulled: List[SyncRow] = []
    if pull:
        for row in plan.pull:
            state.library.raise_read_elsewhere_upto(row.title, row.send)
            pulled.append(row)
    held_keys = {row.key for row in held}
    pushes, offered_held = offered(plan, pull=pull, push=push)
    chosen: List[SyncRow] = list(pushes)
    chosen += [r for r in offered_held if r.key in held_keys]
    confirmed: List[Tuple[str, str]] = []
    resume: Set[Tuple[str, str]] = set()
    reread: Set[Tuple[str, str]] = set()
    complete: Dict[Tuple[str, str], int] = {}
    for row in chosen:
        pair = (row.title, row.provider)
        media_id = manga_bindings(library.get(row.title, {})).get(row.provider)
        if media_id is None:
            continue
        if row.kind == ADD_AGAIN:
            store.clear_snapshot(row.title, row.provider)
        elif row.kind == RESUME:
            resume.add(pair)
        elif row.kind == REREAD:
            reread.add(pair)
        if row.key in held_keys and needs_last_chapter_consent(row):
            complete[pair] = row.send
        mark = store.get_pending(row.title, row.provider, media_id)
        if mark is None or mark["state"] in (MARK_NEEDS_ATTENTION, MARK_FAILED):
            store.set_pending(row.title, row.provider, media_id, _new_mark(now))
        if pair not in confirmed:
            confirmed.append(pair)
    for (title, provider), entry in plan.entries.items():
        if (title, provider) in confirmed or entry is None:
            continue
        media_id = manga_bindings(library.get(title, {})).get(provider)
        if media_id is None or store.get_pending(title, provider, media_id) is None:
            continue
        if valid_progress(entry.progress) is None:
            continue
        target = state.library.get_progress(title)
        if not needs_push(
            clamp_progress(target, entry.total) if target is not None else None,
            entry.progress,
        ):
            store.clear_pending(title, provider)
    state.save()
    drained = DrainResult()
    if confirmed:
        drained = drain(
            config,
            state,
            EXPLICIT,
            pairs=confirmed,
            limits=SYNC_LIMITS,
            resume=resume,
            reread=reread,
            complete=complete,
            stop=stop,
            token_store=token_store,
            transports=transports,
            clock=clock,
            monotonic=monotonic,
            sleep=sleep,
            rand=rand,
        )
    return SyncResult(tuple(pulled), tuple(confirmed), drained)


def estimate_seconds(rows: Iterable[SyncRow]) -> float:
    """About how long sending ``rows`` takes at the trackers' limits."""
    return sum(2 * REQUEST_SECONDS.get(row.provider, 1.0) for row in rows)
