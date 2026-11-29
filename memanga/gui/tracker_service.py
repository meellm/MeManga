"""Tracker work for the desktop app, off the Qt thread.

One daemon thread, ``memanga-tracker``, runs the tracker jobs one at a
time, in order: every request to a provider, every keyring read and every
drain happens there, never on the Qt thread. The Qt thread only reads
state, marks a newly finished chapter in memory, and queues work. Results
go out through the app's ``EventBus``, which the Qt thread polls; no Qt
object is created or touched on the tracker thread (Qt: "QObject and all
of its subclasses are not thread-safe"; GUI classes "can only be used from
the main thread").

This module imports no PySide6. ``memanga.trackers.sync`` is imported only
when a linked series needs it.

Jobs:

- ``finish(title)``: after the reader finished a chapter of a linked
  series. The read set and the marks are saved first, in one save, before
  any request; then this series' due marks are sent within the read
  budget.
- ``drain_all(reason)``: every due mark within the check budget, after the
  start, when the network is back, after a library check, and on a timer.

Automatic jobs never send a completing status, an AniList last chapter, a
re-read entry or an add of a removed entry, and never use a consent: the
drain runs in its automatic mode and is never given one.

Closing the app stops the running drain between series and waits a short
grace for it. A request still running after that is abandoned with the
thread, which is safe: a mark stays until a fetch proves it is not needed,
so the next start fetches again and sends at most once. DNS, the TLS
handshake and an OS keyring prompt are not bounded by any timeout; a stall
there costs tracker time only, never the interface.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from datetime import datetime
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

THREAD_NAME = "memanga-tracker"
# Seconds closing the app waits for a running tracker job.
SHUTDOWN_GRACE = 3.0
# When the automatic drains start, in milliseconds (Qt timers).
START_DELAY_MS = 10_000
ONLINE_DELAY_MS = 2_000
# The retry timer: the next due time plus slack, within these bounds, in
# seconds; with updates waiting but no due time, the longest delay.
TIMER_SLACK = 2.0
TIMER_MIN = 30.0
TIMER_MAX = 15 * 60.0
# More series to report than this in one job: one summary notification.
SUMMARY_THRESHOLD = 3

EVENT_STARTED = "tracker_sync_started"
EVENT_FINISHED = "tracker_sync_finished"

FINISH = "finish"
DRAIN_ALL = "drain_all"
REASONS = ("finish", "startup", "online", "check", "timer")
SKIP_AUTO_SYNC_OFF = "auto_sync_off"
SKIP_OFFLINE = "offline"
SKIP_NOT_CONNECTED = "not_connected"
SKIP_STOPPED = "stopped"

# How the user sends a held update or signs in again. One place, so the
# Sync now and Settings pages can replace the commands later.
SYNC_ACTION = 'run memanga tracker sync "{title}"'
CONNECT_ACTION = "run memanga tracker connect {provider}"

_PAIR_KEYS = ("title", "provider", "outcome", "progress", "at_total", "completed_there")
_SUMMARY_KEYS = (
    "connected",
    "auth_state",
    "pending",
    "needs_attention",
    "failed",
    "ahead",
    "backoff_until",
)
_LABELS = {"anilist": "AniList", "mal": "MyAnimeList"}


def _linked(entry: Optional[Dict[str, Any]]) -> bool:
    links = (entry or {}).get("trackers")
    return isinstance(links, dict) and bool(links)


def _entry(config: Any, title: str) -> Optional[Dict[str, Any]]:
    for entry in config.get("manga", []) or []:
        if isinstance(entry, dict) and entry.get("title") == title:
            return entry
    return None


class TrackerService:
    """The app's tracker thread and its job queue.

    ``get_config`` / ``get_state`` return the app's current objects (they
    are replaced when the app reloads its data). ``network`` returns the
    network monitor, or None. ``token_store``, ``transports``, ``clock``,
    ``monotonic`` and ``sleep`` are passed to the drains (tests inject
    them).
    """

    def __init__(
        self,
        events: Any,
        get_config: Callable[[], Any],
        get_state: Callable[[], Any],
        *,
        network: Optional[Callable[[], Any]] = None,
        token_store: Any = None,
        transports: Optional[Dict[str, Any]] = None,
        clock: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._events = events
        self._get_config = get_config
        self._get_state = get_state
        self._network = network
        self._token_store = token_store
        self._transports = transports
        self._clock = clock
        self._monotonic = monotonic
        self._sleep = sleep
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._jobs: Deque[Tuple[str, Optional[str], str]] = deque()
        self._thread: Optional[threading.Thread] = None
        self._closed = False
        self._running = False
        self._stop = threading.Event()

    # ── Qt thread ──────────────────────────────────────────────────────

    def chapter_finished(self, title: str, labels: Iterable[Any]) -> bool:
        """The reader newly finished ``labels`` of ``title``. Marks the
        trackers they put the series ahead of, in memory (no disk, keyring
        or network), and queues a ``finish`` job when there is something
        to send. Never raises. Returns whether a job is queued."""
        config, state = self._get_config(), self._get_state()
        entry = _entry(config, title)
        if not _linked(entry):
            return False
        try:
            from ..trackers import sync
            from ..trackers.model import manga_bindings

            marked = sync.mark_finished(config, state, title, list(labels))
            waiting = any(
                state.trackers.get_pending(title, provider, media_id) is not None
                for provider, media_id in manga_bindings(entry).items()
            )
        except Exception as e:
            logger.warning("Tracker update not queued (%s)", type(e).__name__)
            return False
        if not (marked or waiting):
            return False
        return self._enqueue(FINISH, title, FINISH)

    def request_drain(self, reason: str) -> bool:
        """Queue a drain of every due mark, when auto-sync is on, a tracker
        is connected and the app is not known to be offline. At most one
        waits in the queue. Reads state only. Returns whether one is
        queued (or already waiting)."""
        if reason not in REASONS:
            raise ValueError("unknown reason")
        if self._skip(self._get_config(), self._get_state()) is not None:
            return False
        return self._enqueue(DRAIN_ALL, None, reason)

    def shutdown(self, grace: float = SHUTDOWN_GRACE) -> bool:
        """Refuse new jobs, drop the queued ones, stop the running drain
        between series and wait up to ``grace`` seconds for it. Returns
        whether the thread ended; a job still running is abandoned with
        the daemon thread."""
        with self._lock:
            self._closed = True
            self._stop.set()
            self._jobs.clear()
            self._wake.notify_all()
            thread = self._thread
        if thread is None:
            return True
        thread.join(grace)
        # join() returns None either way; is_alive() says which it was.
        return not thread.is_alive()

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._running or bool(self._jobs)

    # ── Queue ──────────────────────────────────────────────────────────

    def _enqueue(self, kind: str, title: Optional[str], reason: str) -> bool:
        with self._lock:
            if self._closed:
                return False
            if any(job[0] == kind and job[1] == title for job in self._jobs):
                return True
            self._jobs.append((kind, title, reason))
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._serve, name=THREAD_NAME, daemon=True
                )
                self._thread.start()
            self._wake.notify()
            return True

    def _serve(self) -> None:
        while True:
            with self._lock:
                while not self._jobs and not self._closed:
                    self._wake.wait()
                if self._closed:
                    return
                job = self._jobs.popleft()
                self._running = True
            try:
                self._run(*job)
            except Exception as e:  # never ends the thread
                logger.warning("Tracker job failed (%s)", type(e).__name__)
            finally:
                with self._lock:
                    self._running = False

    # ── Tracker thread ─────────────────────────────────────────────────

    def _offline(self) -> bool:
        monitor = self._network() if self._network is not None else None
        return monitor is not None and not monitor.is_online

    def _skip(self, config: Any, state: Any) -> Optional[str]:
        if config.get("trackers.auto_sync", True) is False:
            return SKIP_AUTO_SYNC_OFF
        if not any(state.trackers.get_account(p) for p in _LABELS):
            return SKIP_NOT_CONNECTED
        if self._offline():
            return SKIP_OFFLINE
        return None

    def _run(self, kind: str, title: Optional[str], reason: str) -> None:
        config, state = self._get_config(), self._get_state()
        self._events.publish(EVENT_STARTED, {"reason": reason, "title": title})
        payload: Dict[str, Any] = {
            "reason": reason,
            "title": title,
            "skipped": None,
            "error": None,
            "pairs": [],
            "summary": {},
            "next_due": None,
        }
        try:
            if kind == FINISH:
                # The read set and the marks reach disk before any request.
                state.flush()
            if self._stop.is_set():
                payload["skipped"] = SKIP_STOPPED
            else:
                payload["skipped"] = self._skip(config, state)
            if payload["skipped"] is None:
                from ..trackers import sync

                kwargs: Dict[str, Any] = {
                    "stop": self._stop.is_set,
                    "token_store": self._token_store,
                    "transports": self._transports,
                    "clock": self._clock,
                    "monotonic": self._monotonic,
                    "sleep": self._sleep,
                }
                if kind == FINISH:
                    kwargs["pairs"] = [(title, provider) for provider in _LABELS]
                    kwargs["limits"] = sync.READ_LIMITS
                else:
                    kwargs["limits"] = sync.CHECK_LIMITS
                result = sync.drain(config, state, sync.AUTO, **kwargs)
                payload["pairs"] = [pair_payload(p) for p in result.pairs]
                if self._stop.is_set():
                    payload["skipped"] = SKIP_STOPPED
        except Exception as e:
            name = type(e).__name__
            logger.warning("Tracker update not sent (internal error: %s)", name)
            payload["error"] = name
        try:
            payload["summary"] = summary(config, state)
            payload["next_due"] = next_due(config, state)
        except Exception as e:
            logger.warning("Tracker counts not read (%s)", type(e).__name__)
        self._events.publish(EVENT_FINISHED, payload)


# ── Payloads (no secrets: codes, counts and library titles only) ────────


def pair_payload(pair: Any) -> Dict[str, Any]:
    return {key: getattr(pair, key) for key in _PAIR_KEYS}


def summary(config: Any, state: Any) -> Dict[str, Dict[str, Any]]:
    """Per provider: connected, the stored sign-in state and the counts.
    State only (no keyring)."""
    from ..trackers import sync

    counts = sync.overview(config, state)
    found: Dict[str, Dict[str, Any]] = {}
    for provider, row in counts.items():
        block = state.trackers.get_account(provider)
        found[provider] = {
            "connected": block is not None,
            "auth_state": (block or {}).get("auth_state"),
            "pending": row.pending,
            "needs_attention": row.needs_attention,
            "failed": row.failed,
            "ahead": row.ahead,
            "backoff_until": row.backoff_until,
        }
    return found


def next_due(config: Any, state: Any) -> Optional[float]:
    """The earliest retry time (Unix seconds) among marks that wait for
    one, on connected trackers; None when no mark has a time. Store reads
    only."""
    from ..trackers.model import manga_bindings

    earliest: Optional[float] = None
    for entry in config.get("manga", []) or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("title"), str):
            continue
        for provider, media_id in manga_bindings(entry).items():
            if state.trackers.get_account(provider) is None:
                continue
            mark = state.trackers.get_pending(entry["title"], provider, media_id)
            if mark is None or mark["state"] not in ("pending", "retrying"):
                continue
            text = mark.get("next_attempt_at")
            try:
                when = datetime.fromisoformat(text).timestamp() if text else None
            except (TypeError, ValueError):
                when = None
            if when is not None and math.isfinite(when):
                earliest = when if earliest is None else min(earliest, when)
    return earliest


def timer_delay(payload: Dict[str, Any], now: float) -> Optional[float]:
    """Seconds until the retry timer should fire after a job, or None for
    no timer: the next due time plus slack, within TIMER_MIN and
    TIMER_MAX; with updates waiting but no due time, TIMER_MAX."""
    due = payload.get("next_due")
    if isinstance(due, (int, float)) and not isinstance(due, bool):
        return min(max(due - now + TIMER_SLACK, TIMER_MIN), TIMER_MAX)
    waiting = any(
        isinstance(row, dict) and row.get("connected") and row.get("pending")
        for row in (payload.get("summary") or {}).values()
    )
    return TIMER_MAX if waiting else None


# ── Notifications ───────────────────────────────────────────────────────

_SENT = ("sent", "added")
_QUEUED = ("queued", "waiting")


def _series_notice(pair: Dict[str, Any]) -> Optional[Tuple[str, str, bool]]:
    """``(type, text, needs_user)`` for one series' outcome, or None."""
    provider = pair.get("provider")
    label = _LABELS.get(provider, "The tracker")
    title = pair.get("title") or ""
    outcome = pair.get("outcome")
    sync_hint = SYNC_ACTION.format(title=title)
    if outcome in _SENT:
        if pair.get("completed_there"):
            return (
                "warn",
                f"{label}: {title} chapter {pair.get('progress')} was sent, and "
                f"{label} marked it Completed by itself; the volumes read there "
                "may have changed.",
                False,
            )
        if pair.get("at_total") and provider == "mal":
            return (
                "system",
                f"{label}: {title} is at its last chapter there. MeManga does not "
                f"mark it Completed on {label}, because {label} then also changes "
                "the volumes read; set it there yourself when you want.",
                False,
            )
        return None
    if outcome == "held_last_chapter":
        return (
            "warn",
            f"{label}: {title} was not sent: chapter {pair.get('progress')} is the "
            f"last chapter there, and {label} would mark the series Completed and "
            f"set the volumes read. To send it, {sync_hint}.",
            True,
        )
    if outcome == "rereading":
        if pair.get("at_total"):
            text = (
                f"{label}: {title} is being re-read there and is at its last "
                f"chapter; it was not sent. Finish the re-read on {label}."
            )
        else:
            text = (
                f"{label}: {title} is being re-read there; it was not sent. To "
                f"send it, {sync_hint}."
            )
        return ("warn", text, True)
    if outcome == "not_on_list":
        return (
            "warn",
            f"{label}: {title} is no longer on your list there; it was not "
            f"sent. To add it again, {sync_hint}.",
            True,
        )
    if outcome == "failed":
        return ("warn", f"{label} refused the update of {title}; it was not sent.", True)
    if outcome == "out_of_range":
        return (
            "warn",
            f"{label}: the progress of {title} there is outside the supported "
            "range; it was not sent.",
            True,
        )
    if outcome == "needs_attention":
        return (
            "warn",
            f"{label}: {title} could not be sent after repeated tries; automatic "
            f"tries have stopped. To try again, {sync_hint}.",
            True,
        )
    return None


def notices(
    payload: Dict[str, Any], seen: Set[str]
) -> Tuple[List[Tuple[str, str]], Optional[str]]:
    """What the app shows for one finished job: ``([(type, text)], toast
    or None)``. ``seen`` holds what was already said this session and is
    updated in place (a new sign-in is asked for once per connection, an
    internal error once). Only a completion (reason ``finish``) can toast,
    once, when something needs the user."""
    notes: List[Tuple[str, str]] = []
    series: List[Tuple[str, str, bool]] = []
    sent = queued = not_sent = 0
    for pair in payload.get("pairs") or []:
        outcome = pair.get("outcome")
        if outcome in _SENT:
            sent += 1
        elif outcome in _QUEUED:
            queued += 1
        elif outcome not in ("up_to_date", "dropped"):
            not_sent += 1
        found = _series_notice(pair)
        if found is not None:
            series.append(found)
    needs_user = any(found[2] for found in series)
    if len(series) > SUMMARY_THRESHOLD:
        notes.append(
            (
                "warn" if needs_user else "system",
                f"Tracker updates: {sent} sent, {queued} queued, {not_sent} not sent.",
            )
        )
    else:
        notes.extend((ntype, text) for ntype, text, _user in series)

    for provider, row in (payload.get("summary") or {}).items():
        key = f"signin:{provider}"
        if not isinstance(row, dict) or row.get("auth_state") != "reauth_required":
            seen.discard(key)
            continue
        waiting = (row.get("pending") or 0) + (row.get("needs_attention") or 0)
        if waiting and key not in seen:
            seen.add(key)
            label = _LABELS.get(provider, provider)
            noun = "update is" if waiting == 1 else "updates are"
            notes.append(
                (
                    "warn",
                    f"{label} needs a new sign-in; {waiting} {noun} waiting. To "
                    f"sign in, {CONNECT_ACTION.format(provider=provider)}.",
                )
            )
    error = payload.get("error")
    if error and "error" not in seen:
        seen.add("error")
        notes.append(
            ("error", f"Tracker updates could not be sent (internal error: {error}).")
        )
    toast = None
    if payload.get("reason") == "finish" and needs_user:
        toast = "Tracker update not sent (details in Notifications)"
    return notes, toast
