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
  start, when the network is back, after a library check, after a new
  connection, and on a timer.
- ``sync_preview`` / ``sync_apply``: Sync now on Settings → Trackers. The
  read is stored at once (each linked series' entry, or that it is not on
  the list), and nothing here or there changes; the apply does what the
  user ticked, after the engine checked that the read is still current. From the read until the request
  ends no automatic job starts, so Apply finds what the read saw.
- ``import_fetch`` / ``import_apply``: Import from the trackers. The read
  stores nothing but connection upkeep and leaves the plan's session in
  the request; Import runs the engine's ``apply_plan`` unchanged, sends
  nothing, marks nothing to be sent and starts no check. From the read
  until the request ends no automatic job starts, so a drain cannot store
  tracker details that the plan's older ones would replace.
- ``link`` / ``unlink``: Link and Unlink on a series' Detail page. They run
  the engine's ``link`` and ``unlink`` unchanged: local, offline, no
  request, no keyring and no connection needed, nothing marked to be sent.
  A replace is a second request with the id it replaces, checked on this
  thread. They go to the front of the queue like the account jobs, but
  automatic jobs are not held for them.
- ``search``: the entries of one tracker whose title matches a text, for
  picking the one to link. One request with the account's client inside a
  short budget; stores nothing but connection upkeep. Not one of the "one
  tracker action at a time" requests: it never makes another request
  ``busy``. It waits behind a running job and goes before waiting
  automatic ones.
- Account jobs for Settings → Trackers: ``status`` (the keyring facts),
  ``verify`` (the identity request and, for the same or a first account,
  the save), ``commit`` (the save after an account switch was confirmed)
  and ``disconnect``. They go to the front of the queue and stop a
  running drain between series, so a save never overlaps a drain.

A MyAnimeList sign-in has its own daemon thread, ``memanga-tracker-signin``:
the loopback listener's wait (or the wait for a pasted address) and the
code exchange run there, so a stalled drain cannot use up a short-lived
code. That thread never touches the keyring, the state or the config; the
tokens it gets are handed to the tracker thread in memory.

Requests from the Qt thread return a request number at once and do no
I/O. Their results stay in the service, in a mailbox per request; the bus
carries only the number (``tracker_request_update``), and the Qt thread
takes the results with :meth:`TrackerService.take`. So an account name, a
sign-in address or pasted text never travels on the bus. A cancelled
request gets nothing more, and nothing is stored for it unless its save
had already started.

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
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

THREAD_NAME = "memanga-tracker"
SIGNIN_THREAD_NAME = "memanga-tracker-signin"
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
# {"request": number}: results wait in the service (take()).
EVENT_REQUEST = "tracker_request_update"
# {"provider", "change": "connected" | "disconnected"} after a save, or
# {"provider", "change": "failed", "kind": "connect" | "disconnect",
#  "code", "error"} when a save that had started failed (code and class
# name only), so the outcome is told even when its dialog was closed.
EVENT_ACCOUNTS_CHANGED = "tracker_accounts_changed"
# {}: the job that ran when the service was paused has ended.
EVENT_IDLE = "tracker_idle"

FINISH = "finish"
DRAIN_ALL = "drain_all"
STATUS = "status"
VERIFY = "verify"
COMMIT = "commit"
DISCONNECT = "disconnect"
SYNC_PREVIEW = "sync_preview"
SYNC_APPLY = "sync_apply"
IMPORT_FETCH = "import_fetch"
IMPORT_APPLY = "import_apply"
LINK = "link"
UNLINK = "unlink"
SEARCH = "search"
_ACCOUNT_JOBS = (VERIFY, COMMIT, DISCONNECT)
# Jobs that go to the front of the queue and end a running drain.
_FRONT_JOBS = _ACCOUNT_JOBS + (
    SYNC_PREVIEW, SYNC_APPLY, IMPORT_FETCH, IMPORT_APPLY, LINK, UNLINK)
# Automatic jobs, held back while a sync request is open.
_AUTOMATIC_JOBS = (FINISH, DRAIN_ALL)
REASONS = ("finish", "startup", "online", "check", "timer", "connect", "sync")
SKIP_AUTO_SYNC_OFF = "auto_sync_off"
SKIP_OFFLINE = "offline"
SKIP_NOT_CONNECTED = "not_connected"
SKIP_STOPPED = "stopped"

# How the user sends a held update or signs in again: in the app, since
# the CLI cannot run while the app holds the folder lock.
SYNC_ACTION = "open Settings → Trackers and press Sync now"
CONNECT_ACTION = "open Settings → Trackers and reconnect {label}"

# Request kinds, the steps a request reports, and failure codes.
KIND_STATUS = "status"
KIND_CONNECT = "connect"
KIND_DISCONNECT = "disconnect"
KIND_SYNC = "sync"
KIND_IMPORT = "import"
KIND_LINK = "link"  # Link and Unlink on the Detail page
KIND_SEARCH = "search"  # entries matching a title, for the link dialog
# Requests during which no automatic job starts.
_HOLDING_KINDS = (KIND_SYNC, KIND_IMPORT)
STEP_STATUS = "status"
STEP_STARTED = "started"
STEP_CHECKING = "checking"
STEP_CONFIRM = "confirm"
STEP_SAVING = "saving"
STEP_CONNECTED = "connected"
STEP_DISCONNECTED = "disconnected"
STEP_FAILED = "failed"
STEP_PREVIEW = "preview"
STEP_DONE = "done"
STEP_OUTDATED = "outdated"
STEP_READING = "reading"  # import: {provider, step} before each request
STEP_PLAN = "plan"  # import: the session is ready (import_session)
STEP_REFUSED = "refused"  # import: the engine refused Import; still open
STEP_LINKED = "linked"  # link: {id, changed, replaced}
STEP_UNLINKED = "unlinked"  # unlink: {removed}
STEP_FOUND = "found"  # search: {provider, matches: [{id, titles, format, total, cover_url}]}
CANCELLED = "cancelled"
TIMED_OUT = "timed_out"
NOT_ACCEPTED = "not_accepted"
REFUSED = "refused"
PORT_IN_USE = "port_in_use"
NO_LISTENER = "no_listener"
UNREACHABLE = "unreachable"
TRY_LATER = "try_later"
SIGN_IN_REFUSED = "sign_in_refused"
REQUEST_FAILED = "request_failed"
CONFLICT = "conflict"
STORE_FAILED = "store_failed"
STORE_UNREAD = "store_unread"
# A save that may have stopped part way (a disconnect after its tokens
# went, a reconnect of the same account): nothing is claimed either way.
UNFINISHED = "unfinished"
BUSY = "busy"
INTERNAL = "internal"
# Import read failures beside the ones above (FetchRefused's own codes),
# and a failed Import whose file could not be put back.
NOT_CONNECTED = "not_connected"
ANOTHER_ACCOUNT = "another_account"
SETTINGS = "settings"
CONNECTION_CHANGED = "connection_changed"
SIGN_IN = "sign_in"
ROLLBACK_CONFIG = "rollback_config"
ROLLBACK_STATE = "rollback_state"
# Link and Unlink failures beside busy, internal and the two above.
REF = "ref"  # not an id or that tracker's https manga page: {text}
OTHER_ID = "other_id"  # the series is linked to another id: {existing_id, id}
OWNER = "owner"  # that entry is linked to another series: {owner}
CHANGED = "changed"  # the link is not the one a replace was about
GONE = "gone"  # the series is not in the library
LOAD_ERROR = "load_error"
FILES = "files"
# A search: seconds for its requests, the longest pacing pause, results asked.
SEARCH_SECONDS = 10.0
SEARCH_MAX_WAIT = 3.0
SEARCH_LIMIT = 5
_PLAN_KEYS = ("providers", "truncated", "read_at", "counts", "totals")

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


def _saved_text(config: Any, key: str) -> str:
    value = config.get(key, "")
    return value if isinstance(value, str) else ""


def _secret(text: Any) -> None:
    if isinstance(text, str) and text:
        from ..output import register_secret

        register_secret(text)
        register_secret(text.strip())


@dataclass(frozen=True, eq=False, repr=False)
class Result:
    """One step of a request. ``kind`` is ``status``, ``connect``,
    ``disconnect``, ``sync``, ``import``, ``link`` or ``search``; ``code`` is set for a failure; ``data`` holds what the
    step reports (for a connect, the account name). The repr shows the
    request, kind and step only."""

    request: int
    kind: str
    step: str
    code: Optional[str] = None
    provider: Optional[str] = None
    data: Dict[str, Any] = field(default_factory=dict)

    def __repr__(self) -> str:
        return f"Result(request={self.request}, kind={self.kind!r}, step={self.step!r})"


class _Request:
    """What the service holds for one request: never published."""

    def __init__(self, rid: int, kind: str, provider: Optional[str]):
        self.rid = rid
        self.kind = kind
        self.provider = provider
        # Ends a listener wait: a cancel, the paste form, shutdown.
        self.stop_listen = threading.Event()
        # A pasted address arrived, or the request ended.
        self.wake = threading.Event()
        self.cancelled = False
        self.saving = False
        self.finished = False
        self.confirmed = False
        self.paste_mode = False
        self.forget_links = False
        self.client_id = ""
        self.redirect_uri = ""
        self.text: Optional[str] = None  # AniList paste, or a link's typed text
        self.title: Optional[str] = None  # the series of a link or unlink
        self.replace_id: Optional[int] = None  # the id a link replaces
        self.pasted: Optional[str] = None  # MyAnimeList paste
        self.tokens: Any = None  # MyAnimeList tokens, until verify
        self.expires_at: Optional[float] = None
        self.slot: Any = None  # (verified, plan) while a switch is asked
        self.sync_stop = threading.Event()  # Stop, or the dialog closed
        self.apply_args: Any = None  # (pull, push, held rows) once asked
        self.providers: Tuple[str, ...] = ()  # an import's trackers to read
        self.query = ""  # a search's text (a library title)

    def forget(self) -> None:
        self.text = self.pasted = None
        self.tokens = self.slot = None
        self.apply_args = None

    def __repr__(self) -> str:
        return f"_Request({self.rid}, {self.kind!r})"


class TrackerService:
    """The app's tracker thread and its job queue.

    ``get_config`` / ``get_state`` return the app's current objects (they
    are replaced when the app reloads its data). ``network`` returns the
    network monitor, or None. ``token_store``, ``transports``, ``clock``,
    ``monotonic`` and ``sleep`` are passed to the drains and the account
    jobs; ``signin_transport`` (the MyAnimeList token endpoint),
    ``listener`` (a factory taking the sign-in), ``listener_clock`` and
    ``signin_timeout`` to the sign-in thread. Tests inject them.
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
        signin_transport: Any = None,
        listener: Optional[Callable[[Any], Any]] = None,
        listener_clock: Callable[[], float] = time.monotonic,
        signin_timeout: Optional[float] = None,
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
        self._signin_transport = signin_transport
        self._listener = listener
        self._listener_clock = listener_clock
        self._signin_timeout = signin_timeout
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._jobs: Deque[Tuple[str, Optional[str], str, Optional[int]]] = deque()
        self._thread: Optional[threading.Thread] = None
        self._signin_thread: Optional[threading.Thread] = None
        self._closed = False
        self._running: Optional[str] = None  # the kind of the running job
        self._paused = False
        self._stop = threading.Event()
        # Stops a running drain for an account job or a pause; not the
        # shutdown flag.
        self._interrupt = threading.Event()
        self._requests: Dict[int, _Request] = {}
        self._mail: Dict[int, List[Result]] = {}
        self._next_rid = 0
        self._active: Optional[_Request] = None  # sign-in or disconnect
        self._status_rid: Optional[int] = None  # a status job waiting

    # ── Qt thread ──────────────────────────────────────────────────────

    def chapter_finished(self, title: str, labels: Iterable[Any]) -> bool:
        """The reader newly finished ``labels`` of ``title``. Marks the
        trackers they may move, in memory (no disk, keyring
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
        """Refuse new jobs and requests, drop the queued ones, end every
        request (a listener closes its port within its poll), stop the
        running drain between series and wait up to ``grace`` seconds in
        all for the tracker thread, then the sign-in thread. Returns
        whether both ended; a job still running is abandoned with its
        daemon thread."""
        with self._lock:
            self._closed = True
            self._stop.set()
            self._jobs.clear()
            for req in self._requests.values():
                req.cancelled = True
                req.stop_listen.set()
                req.wake.set()
                req.forget()
            self._mail.clear()
            self._active = None
            self._status_rid = None
            self._wake.notify_all()
            threads = [t for t in (self._thread, self._signin_thread) if t is not None]
        deadline = time.monotonic() + grace
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        # join() returns None either way; is_alive() says which it was.
        return not any(thread.is_alive() for thread in threads)

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._running is not None or bool(self._jobs)

    @property
    def account_active(self) -> bool:
        """A sign-in, a save or a disconnect is under way or queued."""
        with self._lock:
            return (
                self._active is not None
                or self._running in _FRONT_JOBS
                or any(job[0] in _FRONT_JOBS for job in self._jobs)
            )

    # ── Qt thread: account requests (no I/O; results via take()) ───────

    def request_status(self) -> int:
        """Ask for the keyring facts of both providers (``status``
        result). At most one waits; asking again while it waits returns
        its number."""
        with self._lock:
            if self._status_rid is not None:
                return self._status_rid
            req = self._new_locked(KIND_STATUS, None)
            if not self._closed:
                self._status_rid = req.rid
        self._enqueue(STATUS, None, STATUS, rid=req.rid)
        return req.rid

    def connect_anilist(self, text: Any) -> int:
        """Connect AniList with the pasted token or address ``text``. The
        caller clears its field; the text stays only in this request
        until the tracker thread reads it."""
        _secret(text)
        with self._lock:
            req = self._new_locked(KIND_CONNECT, "anilist")
            busy = self._account_busy_locked()
            if not busy and not self._closed:
                req.text = text if isinstance(text, str) else ""
                self._active = req
        if busy:
            self._end(req, STEP_FAILED, BUSY)
        else:
            self._enqueue(VERIFY, None, KIND_CONNECT, rid=req.rid, front=True)
        return req.rid

    def begin_mal(self, listen: bool = True) -> int:
        """Start a MyAnimeList sign-in with the saved client ID and
        redirect address. With ``listen`` the loopback listener is bound
        before the ``started`` result (which holds the address to open);
        without it the user pastes the address (:meth:`paste_mal`)."""
        from ..trackers.model import DEFAULT_MAL_REDIRECT_URI

        config = self._get_config()
        client_id = _saved_text(config, "trackers.mal.client_id")
        redirect_uri = (
            _saved_text(config, "trackers.mal.redirect_uri") or DEFAULT_MAL_REDIRECT_URI
        )
        with self._lock:
            req = self._new_locked(KIND_CONNECT, "mal")
            busy = self._account_busy_locked()
            if not busy and not self._closed:
                req.client_id, req.redirect_uri = client_id, redirect_uri
                req.paste_mode = not listen
                self._active = req
                thread = threading.Thread(
                    target=self._mal_signin,
                    args=(req, bool(listen)),
                    name=SIGNIN_THREAD_NAME,
                    daemon=True,
                )
                self._signin_thread = thread
                thread.start()
        if busy:
            self._end(req, STEP_FAILED, BUSY)
        return req.rid

    def stop_listening(self, rid: int) -> bool:
        """The paste form was opened: close the listener's port and keep
        the same sign-in waiting for a pasted address."""
        with self._lock:
            req = self._requests.get(rid)
            if not self._signing_in(req) or req.paste_mode:
                return False
            req.paste_mode = True
            req.stop_listen.set()
            return True

    def paste_mal(self, rid: int, text: Any) -> bool:
        """Hand the pasted redirected address to the sign-in."""
        _secret(text)
        with self._lock:
            req = self._requests.get(rid)
            if not self._signing_in(req) or not req.paste_mode or req.pasted is not None:
                return False
            req.pasted = text if isinstance(text, str) else ""
            req.wake.set()
            return True

    def confirm(self, rid: int) -> bool:
        """The account switch was confirmed: save it."""
        with self._lock:
            req = self._requests.get(rid)
            if (
                req is None
                or req.cancelled
                or req.slot is None
                or req.saving
                or req.confirmed
            ):
                return False
            req.confirmed = True
        return self._enqueue(COMMIT, None, KIND_CONNECT, rid=rid, front=True)

    def disconnect(self, provider: str, forget_links: bool = False) -> int:
        """Forget the provider's connection (and, when asked, its links)."""
        with self._lock:
            req = self._new_locked(KIND_DISCONNECT, provider)
            busy = self._account_busy_locked()
            if not busy and not self._closed:
                req.forget_links = bool(forget_links)
                self._active = req
        if busy:
            self._end(req, STEP_FAILED, BUSY)
        else:
            self._enqueue(DISCONNECT, None, KIND_DISCONNECT, rid=req.rid, front=True)
        return req.rid

    def sync_preview(self) -> int:
        """Read every connected tracker for Sync now (``preview`` result).
        One tracker action at a time: ``busy`` while a sign-in, an account
        job, another sync or an import is open, or while the service is
        paused."""
        with self._lock:
            req = self._new_locked(KIND_SYNC, None)
            busy = self._account_busy_locked() or self._paused
            if not busy and not self._closed:
                self._active = req
        if busy:
            self._end(req, STEP_FAILED, BUSY)
        else:
            self._enqueue(SYNC_PREVIEW, None, KIND_SYNC, rid=req.rid, front=True)
        return req.rid

    def sync_apply(
        self, rid: int, pull: bool, push: bool, held: Iterable[Any] = ()
    ) -> bool:
        """Apply the read of ``rid``: raise when ``pull``, send when
        ``push``, and the held rows named by their keys (``[kind, title,
        provider]``), exactly those. False, and nothing runs, for an
        unknown key, a request without a read, or a second call."""
        with self._lock:
            req = self._requests.get(rid)
            if (
                req is None
                or req.kind != KIND_SYNC
                or req.cancelled
                or req.finished
                or req.slot is None
                or req.apply_args is not None
            ):
                return False
            by_key = {tuple(row.key): row for row in req.slot.held}
            try:
                keys = [tuple(key) for key in held]
            except TypeError:
                return False
            if any(key not in by_key for key in keys):
                return False
            req.apply_args = (bool(pull), bool(push), [by_key[key] for key in keys])
        return self._enqueue(SYNC_APPLY, None, KIND_SYNC, rid=rid, front=True)

    def sync_stop(self, rid: int) -> bool:
        """Stop the apply of ``rid`` between two series; what was done
        stays and the result says so."""
        with self._lock:
            req = self._requests.get(rid)
            if (
                req is None
                or req.kind != KIND_SYNC
                or req.finished
                or req.apply_args is None
            ):
                return False
            req.sync_stop.set()
            return True

    def import_fetch(self, providers: Iterable[str]) -> int:
        """Read the whole list of each of ``providers`` for Import from the
        trackers: ``reading`` results (``{provider, step}``) before each
        request, then ``plan`` once the session is ready
        (:meth:`import_session`), or ``failed`` with a code. One tracker
        action at a time: ``busy`` while a sign-in, an account job, a sync
        or another import is open, or while the service is paused. The
        read stores nothing but connection upkeep."""
        asked = set(providers)
        wanted = tuple(p for p in _LABELS if p in asked)
        if not wanted or len(wanted) != len(asked):
            raise ValueError("unknown or no tracker to read")
        with self._lock:
            req = self._new_locked(KIND_IMPORT, None)
            busy = self._account_busy_locked() or self._paused
            if not busy and not self._closed:
                req.providers = wanted
                self._active = req
        if busy:
            self._end(req, STEP_FAILED, BUSY)
        else:
            self._enqueue(IMPORT_FETCH, None, KIND_IMPORT, rid=req.rid, front=True)
        return req.rid

    def import_session(self, rid: int) -> Any:
        """The session of ``rid`` once its ``plan`` result was posted, for
        the review on the Qt thread; None before, after the request ended,
        and for any other request."""
        with self._lock:
            req = self._requests.get(rid)
            if (
                req is None
                or req.kind != KIND_IMPORT
                or req.cancelled
                or req.finished
            ):
                return None
            return req.slot

    def import_apply(self, rid: int) -> bool:
        """Import the session of ``rid``: ``done``, or ``refused`` with the
        engine's code (the request stays open: an edit may cure it), or
        ``failed``. False, and nothing runs, for a request without a
        session or while its Import is queued or running."""
        with self._lock:
            req = self._requests.get(rid)
            if (
                req is None
                or req.kind != KIND_IMPORT
                or req.cancelled
                or req.finished
                or req.slot is None
                or req.apply_args is not None
            ):
                return False
            req.apply_args = True
        return self._enqueue(IMPORT_APPLY, None, KIND_IMPORT, rid=rid, front=True)

    def link(
        self, title: str, provider: str, text: Any, replace_id: Optional[int] = None
    ) -> int:
        """Link the series ``title`` on ``provider`` to the id or page
        address ``text`` (``linked`` result), offline. With ``replace_id``
        an existing link to that id is replaced; the series must still be
        linked to it when the job runs (else ``changed``). One tracker
        action at a time: ``busy`` while a sign-in, an account job, a sync,
        an import or another link is open, or while the service is paused.
        The text stays in this request until the job reads it."""
        return self._link_request(LINK, title, provider, text, replace_id)

    def unlink(self, title: str, provider: str) -> int:
        """Remove the series' link to ``provider`` and its stored details
        (``unlinked`` result), offline. ``busy`` as for :meth:`link`."""
        return self._link_request(UNLINK, title, provider, None, None)

    def search(self, provider: str, text: Any) -> int:
        """The entries on ``provider`` whose title matches ``text``:
        ``found`` with at most SEARCH_LIMIT ``matches``, or ``failed`` with
        a code. Not a tracker action: other requests are never ``busy``
        because of it, and it is accepted while one is open. Refused at
        once with ``busy`` while the service is paused. Reads no state:
        the job's first step is the account check (``not_connected``,
        before any keyring read or request), so a job holding the
        library locks never holds up the caller."""
        if provider not in _LABELS:
            raise ValueError("unknown tracker")
        with self._lock:
            req = self._new_locked(KIND_SEARCH, provider)
            req.query = text if isinstance(text, str) else ""
            paused = self._paused
        if paused:
            self._end(req, STEP_FAILED, BUSY, {"provider": provider})
        else:
            self._enqueue(SEARCH, None, KIND_SEARCH, rid=req.rid, ahead=True)
        return req.rid

    def _link_request(
        self,
        job: str,
        title: str,
        provider: str,
        text: Any,
        replace_id: Optional[int],
    ) -> int:
        if provider not in _LABELS:
            raise ValueError("unknown tracker")
        with self._lock:
            req = self._new_locked(KIND_LINK, provider)
            busy = self._account_busy_locked() or self._paused
            if not busy and not self._closed:
                req.title = title
                req.text = text if isinstance(text, str) else ""
                req.replace_id = replace_id
                self._active = req
        if busy:
            self._end(req, STEP_FAILED, BUSY)
        else:
            self._enqueue(job, None, KIND_LINK, rid=req.rid, front=True)
        return req.rid

    def cancel(self, rid: int) -> bool:
        """End request ``rid``: its sign-in stops, its queued jobs are
        dropped and nothing more is delivered for it. True when no save
        of it had started, so nothing is stored, now or later (what a
        finished sync read did not find on the list stays); False when
        its save started (it runs to its end; tracker_accounts_changed
        reports the outcome). For an import: True while no Import of it
        runs (nothing is stored but upkeep); False while it runs, and the
        request goes on to its outcome. A link or unlink likewise: True
        until its job starts, nothing written; False after."""
        with self._lock:
            req = self._requests.get(rid)
            if req is None:
                return True
            if req.kind in (KIND_IMPORT, KIND_LINK) and req.saving:
                # Import, link and unlink are local, short and not
                # interruptible: they run to their end and their outcome
                # is posted as usual.
                return False
            started = req.saving
            req.cancelled = True
            req.stop_listen.set()
            req.wake.set()
            req.sync_stop.set()  # an apply under way ends between series
            req.forget()
            self._jobs = deque(job for job in self._jobs if job[3] != rid)
            self._mail.pop(rid, None)
            if self._status_rid == rid:
                self._status_rid = None
            if self._active is req:
                self._active = None
            if not self._paused and not any(job[0] in _FRONT_JOBS for job in self._jobs):
                self._interrupt.clear()
            self._wake.notify_all()  # held-back automatic jobs may start
            return not started

    def take(self, rid: int) -> List[Result]:
        """The results of ``rid`` that arrived since the last call."""
        with self._lock:
            return self._mail.pop(rid, [])

    def pause(self) -> bool:
        """Start no new job until :meth:`resume`; a running drain stops
        between series. Returns whether the thread is idle now; if not,
        ``tracker_idle`` follows when the running job ends."""
        with self._lock:
            self._paused = True
            if self._running is not None:
                self._interrupt.set()
            return self._running is None

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            if not any(job[0] in _FRONT_JOBS for job in self._jobs):
                self._interrupt.clear()
            self._wake.notify_all()

    # ── Requests ───────────────────────────────────────────────────────

    def _new_locked(self, kind: str, provider: Optional[str]) -> _Request:
        self._next_rid += 1
        req = _Request(self._next_rid, kind, provider)
        self._requests[req.rid] = req
        return req

    def _account_busy_locked(self) -> bool:
        signin = self._signin_thread
        return self._active is not None or (signin is not None and signin.is_alive())

    def _signing_in(self, req: Optional[_Request]) -> bool:
        return (
            req is not None
            and req.kind == KIND_CONNECT
            and req.provider == "mal"
            and not req.cancelled
            and not req.finished
            and req.tokens is None
        )

    def _gone(self, req: _Request) -> bool:
        with self._lock:
            return req.cancelled or self._closed

    def _post(
        self,
        req: _Request,
        step: str,
        code: Optional[str] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Put a result in the request's mailbox and say so on the bus;
        dropped unread when the request was cancelled."""
        result = Result(req.rid, req.kind, step, code, req.provider, dict(data or {}))
        with self._lock:
            if req.cancelled or self._closed:
                return False
            self._mail.setdefault(req.rid, []).append(result)
        self._events.publish(EVENT_REQUEST, {"request": req.rid})
        return True

    def _end(
        self,
        req: _Request,
        step: str,
        code: Optional[str] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        """The request's last result."""
        self._post(req, step, code, data)
        with self._lock:
            req.finished = True
            req.forget()
            req.stop_listen.set()
            req.wake.set()
            if self._active is req:
                self._active = None
            self._wake.notify_all()

    def _fail(
        self,
        req: _Request,
        error: BaseException,
        *,
        saving: bool = False,
        partial: bool = False,
    ) -> None:
        name = type(error).__name__
        logger.info("Tracker %s did not finish (%s)", req.kind, name)
        code, data = _failure(error, saving=saving, kind=req.kind, partial=partial)
        self._end(req, STEP_FAILED, code, data)
        if req.saving:
            # Its dialog may be gone (cancel returned False): the bus
            # tells the outcome, with no name, input or engine text.
            self._events.publish(
                EVENT_ACCOUNTS_CHANGED,
                {
                    "provider": req.provider,
                    "change": "failed",
                    "kind": req.kind,
                    "code": code,
                    "error": data.get("error"),
                },
            )

    # ── Queue ──────────────────────────────────────────────────────────

    def _enqueue(
        self,
        kind: str,
        title: Optional[str],
        reason: str,
        *,
        rid: Optional[int] = None,
        front: bool = False,
        ahead: bool = False,
    ) -> bool:
        with self._lock:
            if self._closed:
                return False
            if rid is None and any(
                job[0] == kind and job[1] == title for job in self._jobs
            ):
                return True
            job = (kind, title, reason, rid)
            if front:
                # An account job: before any drain, and a running drain
                # stops between series.
                self._jobs.appendleft(job)
                self._interrupt.set()
            elif ahead:
                # A search: before the waiting automatic jobs, and a
                # running drain is left to end.
                at = next((n for n, waiting in enumerate(self._jobs)
                           if waiting[0] in _AUTOMATIC_JOBS), len(self._jobs))
                self._jobs.insert(at, job)
            else:
                self._jobs.append(job)
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._serve, name=THREAD_NAME, daemon=True
                )
                self._thread.start()
            self._wake.notify()
            return True

    def _next_locked(self) -> Optional[int]:
        """The index of the next job that may start, or None. While a sync
        or an import request is open, automatic jobs wait (the read must
        stay what Apply or Import finds); status and front jobs do not."""
        if self._paused:
            return None
        syncing = self._active is not None and self._active.kind in _HOLDING_KINDS
        for n, job in enumerate(self._jobs):
            if syncing and job[0] in _AUTOMATIC_JOBS:
                continue
            return n
        return None

    def _serve(self) -> None:
        while True:
            with self._lock:
                while not self._closed and self._next_locked() is None:
                    self._wake.wait()
                if self._closed:
                    return
                n = self._next_locked()
                assert n is not None
                job = self._jobs[n]
                del self._jobs[n]
                if job[0] in _FRONT_JOBS:
                    self._interrupt.clear()
                if job[0] == STATUS and self._status_rid == job[3]:
                    self._status_rid = None
                self._running = job[0]
            try:
                self._run(*job)
            except Exception as e:  # never ends the thread
                logger.warning("Tracker job failed (%s)", type(e).__name__)
            finally:
                with self._lock:
                    self._running = None
                    idle = self._paused and not self._closed
                if idle:
                    self._events.publish(EVENT_IDLE, {})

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

    def _stopping(self) -> bool:
        return self._stop.is_set() or self._interrupt.is_set()

    def _run(
        self, kind: str, title: Optional[str], reason: str, rid: Optional[int] = None
    ) -> None:
        if kind in (STATUS, VERIFY, COMMIT, DISCONNECT, SYNC_PREVIEW, SYNC_APPLY,
                    IMPORT_FETCH, IMPORT_APPLY, LINK, UNLINK, SEARCH):
            with self._lock:
                req = self._requests.get(rid) if rid is not None else None
                if req is None or req.cancelled or self._closed:
                    return
            {
                STATUS: self._status_job,
                VERIFY: self._verify_job,
                COMMIT: self._commit_job,
                DISCONNECT: self._disconnect_job,
                SYNC_PREVIEW: self._sync_preview_job,
                SYNC_APPLY: self._sync_apply_job,
                IMPORT_FETCH: self._import_fetch_job,
                IMPORT_APPLY: self._import_apply_job,
                LINK: self._link_job,
                UNLINK: self._unlink_job,
                SEARCH: self._search_job,
            }[kind](req)
            return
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
                    "stop": self._stopping,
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

    def _transport(self, provider: str) -> Any:
        return (self._transports or {}).get(provider)

    def _status_job(self, req: _Request) -> None:
        config, state = self._get_config(), self._get_state()
        try:
            from ..trackers import accounts
            from ..trackers.tokens import TokenStore

            rows = accounts.status(config, state, self._token_store)
            store = self._token_store or TokenStore(state.config_dir)
            data: Dict[str, Any] = {
                "rows": {
                    row.provider: {
                        "connected": row.connected,
                        "account": row.account,
                        "auth_state": row.auth_state,
                        "reason": row.reason,
                        "token_store": row.token_store,
                        "expires_at": row.expires_at,
                        "days_left": row.days_left,
                    }
                    for row in rows
                },
                "token_file": str(store.path),
                "summary": summary(config, state),
            }
        except Exception as e:
            logger.warning("Tracker status not read (%s)", type(e).__name__)
            self._end(req, STEP_FAILED, INTERNAL, {"error": type(e).__name__})
            return
        self._end(req, STEP_STATUS, None, data)

    def _verify_job(self, req: _Request) -> None:
        """Identity request and plan; the save follows in this job unless
        the account changes (then the user is asked)."""
        with self._lock:
            text, req.text = req.text, None
            tokens_, expires_at = req.tokens, req.expires_at
            req.tokens = None
        provider = req.provider
        assert provider is not None
        state = self._get_state()
        try:
            from ..trackers import accounts, auth
            from ..trackers.tokens import Tokens

            if provider == "anilist":
                tokens_ = Tokens(auth.extract_anilist_token(text))
            del text
            self._post(req, STEP_CHECKING)
            verified = accounts.verify(
                provider,
                tokens_,
                expires_at=expires_at,
                transport=self._transport(provider),
            )
            plan = accounts.plan_connect(state, provider, verified.account)
        except Exception as e:
            self._fail(req, e)
            return
        with self._lock:
            if req.cancelled or self._closed:
                return
            if plan.kind == accounts.SWITCH:
                req.slot = (verified, plan)
            else:
                req.saving = True
        if plan.kind == accounts.SWITCH:
            self._post(
                req,
                STEP_CONFIRM,
                data={
                    "old_name": plan.old_name,
                    "new_name": plan.new_name,
                    "snapshots": plan.snapshots,
                    "pending": plan.pending,
                },
            )
            return
        self._commit(req, verified, plan)

    def _commit_job(self, req: _Request) -> None:
        with self._lock:
            if req.slot is None or req.saving:
                return
            verified, plan = req.slot
            req.saving = True
        self._commit(req, verified, plan)

    def _commit(self, req: _Request, verified: Any, plan: Any) -> None:
        provider = req.provider
        assert provider is not None
        self._post(req, STEP_SAVING)
        state = self._get_state()
        try:
            from ..trackers import accounts
            from ..trackers.tokens import FILE, plaintext_token_notice

            result = accounts.commit_connect(
                state.config_dir,
                state,
                provider,
                verified,
                plan,
                token_store=self._token_store,
            )
        except Exception as e:
            # A same-account save replaces the tokens before the state is
            # saved, so then nothing can be said about what is kept.
            self._fail(req, e, saving=True, partial=plan.kind == "same")
            return
        finally:
            with self._lock:
                req.slot = None
        data = {
            "plan": result.kind,
            "name": verified.account.name,
            "expires_at": verified.expires_at if provider == "anilist" else None,
            "token_store": result.token_store,
            "token_file": str(result.token_file),
            "notice": (
                plaintext_token_notice(result.token_file)
                if result.token_store == FILE
                else None
            ),
            "warnings": list(result.warnings),
        }
        del verified, plan
        self._end(req, STEP_CONNECTED, None, data)
        self._events.publish(
            EVENT_ACCOUNTS_CHANGED, {"provider": provider, "change": "connected"}
        )

    def _disconnect_job(self, req: _Request) -> None:
        provider = req.provider
        assert provider is not None
        with self._lock:
            # A cancel that came after _run's check, before this point,
            # returned True: nothing may be removed then.
            if req.cancelled or self._closed:
                return
            req.saving = True
        self._post(req, STEP_SAVING)
        config, state = self._get_config(), self._get_state()
        try:
            from ..trackers import accounts

            result = accounts.disconnect(
                config,
                state,
                provider,
                forget_links=req.forget_links,
                token_store=self._token_store,
            )
        except Exception as e:
            self._fail(req, e)
            return
        self._end(
            req,
            STEP_DISCONNECTED,
            None,
            {
                "connected": result.connected,
                "snapshots": result.snapshots,
                "links": result.links,
                "links_removed": result.links_removed,
                "pending": result.pending,
                "warnings": list(result.warnings),
            },
        )
        if result.connected:
            self._events.publish(
                EVENT_ACCOUNTS_CHANGED,
                {
                    "provider": provider,
                    "change": "disconnected",
                    "sign_in_left": bool(result.warnings),
                },
            )

    # ── Sync now ───────────────────────────────────────────────────────

    def _engine_kwargs(self) -> Dict[str, Any]:
        return {
            "token_store": self._token_store,
            "transports": self._transports,
            "clock": self._clock,
            "monotonic": self._monotonic,
            "sleep": self._sleep,
        }

    def _sync_preview_job(self, req: _Request) -> None:
        """The read. The plan stays in the request, never in a result. What
        was read is kept at once; a plan with nothing to apply also ends the
        request."""
        config, state = self._get_config(), self._get_state()
        try:
            from ..trackers import sync

            connected = [p for p in _LABELS if state.trackers.get_account(p)]
            plan = sync.preview(
                config,
                state,
                providers=connected,
                stop=lambda: self._stop.is_set() or req.cancelled,
                **self._engine_kwargs(),
            )
            data = sync_preview_payload(plan)
        except Exception as e:
            name = type(e).__name__
            logger.warning("Tracker sync read did not finish (%s)", name)
            self._end(req, STEP_FAILED, INTERNAL, {"error": name, "phase": "read"})
            return
        with self._lock:
            if req.cancelled or self._closed:
                return
            req.slot = plan
        if plan.empty or not plan.read:
            self._end(req, STEP_PREVIEW, None, data)
            if plan.read:
                self._keep_read(req, plan)
        else:
            kept = self._keep_review(plan)
            self._post(req, STEP_PREVIEW, data=data)
            if kept:
                self._events.publish("library_updated", {"action": "tracker_sync"})

    def _keep_review(self, plan: Any) -> bool:
        """Store what the read found, whatever is ticked in the review.
        Returns whether that changed anything."""
        from ..state import StateError
        from ..trackers import sync

        state = self._get_state()
        changed = sync.keep_read(self._get_config(), state, plan)
        if changed:
            try:
                state.save()
            except (StateError, OSError) as e:
                logger.warning("Tracker read not saved (%s)", type(e).__name__)
        return changed

    def _finished_sync(self, req: _Request) -> Dict[str, Any]:
        """The ``tracker_sync_finished`` payload of a Sync now that did
        nothing yet."""
        return {
            "reason": KIND_SYNC,
            "title": None,
            "skipped": None,
            "error": None,
            "pairs": [],
            "summary": {},
            "next_due": None,
            "request": req.rid,
            "raised": 0,
            "stopped": False,
        }

    def _keep_read(self, req: _Request, plan: Any) -> None:
        """Store the entries of a read that found nothing to do, as
        ``memanga tracker sync`` does. When the file cannot be written they
        stay in memory, and the next save writes them."""
        from ..state import StateError
        from ..trackers import sync

        config, state = self._get_config(), self._get_state()
        try:
            sync.apply(
                config, state, plan, pull=False, push=False, **self._engine_kwargs()
            )
        except (StateError, OSError) as e:
            logger.warning("Tracker read not saved (%s)", type(e).__name__)
        payload = self._finished_sync(req)
        payload["summary"] = summary(config, state)
        payload["next_due"] = next_due(config, state)
        self._events.publish(EVENT_FINISHED, payload)

    def _sync_apply_job(self, req: _Request) -> None:
        """Apply what was ticked, if the read is still current. Its stop is
        the shutdown flag or this request's own (Stop, or the dialog
        closed), never the interrupt of a front job."""
        with self._lock:
            if req.cancelled or self._closed or req.apply_args is None:
                return
            plan = req.slot
            pull, push, rows = req.apply_args
        config, state = self._get_config(), self._get_state()
        from ..trackers import sync

        try:
            problem = sync.plan_problem(config, state, plan, clock=self._clock)
        except Exception as e:
            self._end(
                req, STEP_FAILED, INTERNAL, {"error": type(e).__name__, "phase": "read"}
            )
            return
        if problem is not None:
            self._end(req, STEP_OUTDATED, problem)
            return
        with self._lock:
            if req.cancelled or self._closed:
                return
            req.saving = True  # from here a cancel stops, it does not undo
        self._events.publish(EVENT_STARTED, {"reason": KIND_SYNC, "title": None})
        payload = self._finished_sync(req)
        result = None
        try:
            result = sync.apply(
                config,
                state,
                plan,
                pull=pull,
                push=push,
                held=rows,
                require_current=True,
                stop=lambda: self._stop.is_set() or req.sync_stop.is_set(),
                **self._engine_kwargs(),
            )
        except sync.PlanOutdated as e:
            payload["skipped"] = "outdated"
            self._end(req, STEP_OUTDATED, e.code)
        except Exception as e:
            name = type(e).__name__
            logger.warning("Tracker sync did not finish (%s)", name)
            payload["error"] = name
            self._end(req, STEP_FAILED, INTERNAL, {"error": name, "phase": "apply"})
        try:
            payload["summary"] = summary(config, state)
            payload["next_due"] = next_due(config, state)
        except Exception as e:
            logger.warning("Tracker counts not read (%s)", type(e).__name__)
        if result is not None:
            done = sync_done_payload(result, payload["summary"])
            payload["pairs"] = [pair_payload(p) for p in result.drained.pairs]
            payload["raised"] = len(result.pulled)
            payload["stopped"] = done["stopped"]
            self._end(req, STEP_DONE, None, done)
            if result.pulled:
                self._events.publish("library_updated", {"action": "tracker_sync"})
        self._events.publish(EVENT_FINISHED, payload)

    def _import_fetch_job(self, req: _Request) -> None:
        """The read for Import: the lists, the plan and its session. It
        stores nothing but connection upkeep. A cancelled read posts
        nothing."""
        config, state = self._get_config(), self._get_state()
        from ..trackers import importer

        current: Dict[str, Optional[str]] = {"provider": None}

        def on_step(provider: str, step: str) -> None:
            current["provider"] = provider
            self._post(req, STEP_READING, data={"provider": provider, "step": step})

        try:
            fetched = importer.fetch_lists(
                config,
                state,
                req.providers,
                cancel=lambda: self._stop.is_set() or req.cancelled,
                token_store=self._token_store,
                transports=self._transports,
                on_step=on_step,
            )
        except importer.Cancelled:
            return
        except Exception as e:
            if self._gone(req):
                return
            code, data = _import_read_failure(e, current["provider"])
            logger.info("Tracker import read did not finish (%s)", data["error"])
            self._end(req, STEP_FAILED, code, data)
            return
        try:
            from . import tracker_import

            now = datetime.fromtimestamp(self._clock(), timezone.utc)
            session = tracker_import.make_session(config, state, fetched, now)
        except Exception as e:
            # The lists were read: no tracker is to blame. Class name only.
            if self._gone(req):
                return
            name = type(e).__name__
            logger.warning("Tracker import plan was not made (%s)", name)
            self._end(req, STEP_FAILED, INTERNAL, {"provider": None, "error": name})
            return
        with self._lock:
            if req.cancelled or self._closed:
                return
            req.slot = session
        self._post(
            req,
            STEP_PLAN,
            data={
                "providers": list(session.providers),
                "truncated": [
                    {"provider": p, "count": n} for p, n in session.truncated
                ],
                "read_at": session.read_at,
                "counts": session.counts(),
                "totals": session.totals(),
            },
        )

    def _import_apply_job(self, req: _Request) -> None:
        """Import: the engine's ``apply_plan`` with the service clock, and
        nothing else. No drain, no check, no notification."""
        with self._lock:
            session = req.slot
            if req.cancelled or self._closed or session is None:
                return
            req.saving = True
        session.freeze()
        config, state = self._get_config(), self._get_state()
        from ..trackers import importer

        now = datetime.fromtimestamp(self._clock(), timezone.utc)
        try:
            result = session.apply(config, state, now)
        except importer.PlanError as e:
            # Nothing was changed. The request stays open: an edit may
            # cure the refusal, and Import may be asked again.
            session.thaw()
            with self._lock:
                req.saving = False
                req.apply_args = None
            self._post(req, STEP_REFUSED, e.code or INTERNAL, {"key": e.key})
            return
        except importer.RollbackFailed as e:
            code = ROLLBACK_STATE if e.file == "state" else ROLLBACK_CONFIG
            logger.warning("Tracker import failed and was not put back (%s)", e.file)
            self._end(req, STEP_FAILED, code, {"error": type(e).__name__})
            return
        except Exception as e:
            name = type(e).__name__
            logger.warning("Tracker import did not finish (%s)", name)
            self._end(req, STEP_FAILED, INTERNAL, {"error": name})
            return
        self._end(req, STEP_DONE, None, import_done_payload(result, state))
        if result.config_saved:
            self._events.publish("library_updated", {"action": "tracker_import"})

    # ── Link and Unlink ────────────────────────────────────────────────

    def _link_start(self, req: _Request) -> Optional[str]:
        """Mark the request as started, under the lock, and take its text;
        None when it was cancelled before (then nothing is written)."""
        with self._lock:
            if req.cancelled or self._closed:
                return None
            req.saving = True
            text, req.text = req.text, None
        self._post(req, STEP_SAVING)
        return text or ""

    def _link_failed(
        self, req: _Request, error: BaseException, media_id: Optional[int] = None
    ) -> None:
        """The code of a failed link or unlink: fixed texts, ids, a library
        title and class names only, never the typed text."""
        try:
            from ..trackers import importer
        except Exception:  # then it is an internal failure
            importer = None
        if importer is not None and isinstance(error, importer.LinkConflict):
            if error.existing_id is not None:
                self._end(req, STEP_FAILED, OTHER_ID,
                          {"existing_id": error.existing_id, "id": media_id})
            else:
                self._end(req, STEP_FAILED, OWNER, {"owner": error.owner})
            return
        if importer is not None and isinstance(error, importer.RollbackFailed):
            code = ROLLBACK_STATE if error.file == "state" else ROLLBACK_CONFIG
            logger.warning("Tracker link failed and was not put back (%s)", error.file)
            self._end(req, STEP_FAILED, code, {"error": type(error).__name__})
            return
        if (
            importer is not None
            and isinstance(error, importer.PlanError)
            and error.code in (LOAD_ERROR, FILES)
        ):
            self._end(req, STEP_FAILED, error.code, {})
            return
        name = type(error).__name__
        logger.warning("Tracker link did not finish (%s)", name)
        self._end(req, STEP_FAILED, INTERNAL, {"error": name})

    def _link_job(self, req: _Request) -> None:
        """The engine's ``link``, and nothing else: no request, no keyring,
        no stored entry, no mark, no change to status, mode or sources.
        Results are posted after the config and state locks are let go."""
        text = self._link_start(req)
        if text is None:
            return
        provider, title = req.provider, req.title
        assert provider is not None and title is not None
        config, state = self._get_config(), self._get_state()
        media_id: Optional[int] = None
        refused: Optional[str] = None
        result: Any = None
        try:
            from ..trackers import importer
            from ..trackers.model import manga_bindings

            try:
                media_id = importer.parse_media_ref(provider, text)
            except ValueError as e:
                refused = str(e)
            finally:
                del text
            if refused is None:
                with config._lock, state._lock:
                    entry = _entry(config, title)
                    replace = req.replace_id is not None
                    if entry is None:
                        refused = GONE
                    elif replace and manga_bindings(entry).get(provider) != req.replace_id:
                        refused = CHANGED
                    else:
                        result = importer.link(
                            config, state, title, provider, media_id, replace=replace
                        )
        except Exception as e:
            self._link_failed(req, e, media_id)
            return
        if result is None:
            if refused in (GONE, CHANGED):
                self._end(req, STEP_FAILED, refused)
            else:
                # The engine's fixed sentence; it never repeats the input.
                self._end(req, STEP_FAILED, REF, {"text": refused})
            return
        self._end(
            req,
            STEP_LINKED,
            None,
            {"id": media_id, "changed": result.changed, "replaced": result.replaced},
        )
        if result.changed:
            self._events.publish("library_updated", {"action": "tracker_link", "title": title})

    def _unlink_job(self, req: _Request) -> None:
        """The engine's ``unlink``, and nothing else."""
        if self._link_start(req) is None:
            return
        provider, title = req.provider, req.title
        assert provider is not None and title is not None
        config, state = self._get_config(), self._get_state()
        removed: Optional[bool] = None
        try:
            from ..trackers import importer

            with config._lock, state._lock:
                if _entry(config, title) is not None:
                    removed = importer.unlink(config, state, title, provider)
        except Exception as e:
            self._link_failed(req, e)
            return
        if removed is None:
            self._end(req, STEP_FAILED, GONE)
            return
        self._end(req, STEP_UNLINKED, None, {"removed": removed})
        if removed:
            self._events.publish("library_updated", {"action": "tracker_link", "title": title})

    def _search_job(self, req: _Request) -> None:
        """One search with the account's client. Without an account it
        ends ``not_connected`` before any keyring read or request. Stores
        nothing but connection upkeep; a cancelled search posts nothing."""
        config, state = self._get_config(), self._get_state()
        provider = req.provider
        assert provider is not None
        try:
            from ..trackers import importer
            from ..trackers.http import Budget

            opened = importer.open_client(
                config, state, provider, self._token_store,
                transport=self._transport(provider),
            )
            budget = Budget(SEARCH_SECONDS, max_wait=SEARCH_MAX_WAIT,
                            clock=self._monotonic)
            found = opened.client.search_manga(
                req.query, limit=SEARCH_LIMIT, budget=budget
            )
            rows = [row for row in map(search_row, found) if row is not None]
        except Exception as e:
            if self._gone(req):
                return
            code, data = _import_read_failure(e, provider)
            logger.info("Tracker search did not finish (%s)", data["error"])
            self._end(req, STEP_FAILED, code, data)
            return
        self._end(req, STEP_FOUND, None, {"provider": provider, "matches": rows})

    # ── Sign-in thread (MyAnimeList) ───────────────────────────────────

    def _mal_signin(self, req: _Request, listen: bool) -> None:
        try:
            self._mal_steps(req, listen)
        except Exception as e:
            if not self._gone(req):
                self._fail(req, e)

    def _mal_steps(self, req: _Request, listen: bool) -> None:
        """The listener (or the paste), then the code exchange. No
        keyring, state or config write happens on this thread."""
        from ..trackers import auth, mal

        sign_in = auth.begin_mal(req.client_id, req.redirect_uri)
        timeout = (
            self._signin_timeout
            if self._signin_timeout is not None
            else auth.LISTEN_TIMEOUT
        )
        started = {
            "url": sign_in.url,
            "port": sign_in.port,
            "minutes": int(timeout // 60),
        }
        code: Optional[str] = None
        if listen and not req.stop_listen.is_set():
            factory = self._listener or (
                lambda s: auth.LoopbackListener(s, clock=self._listener_clock)
            )
            with factory(sign_in) as listener:
                self._post(req, STEP_STARTED, data={**started, "listening": True})
                try:
                    code = listener.wait(timeout, req.stop_listen)
                except auth.SignInCancelled:
                    if not req.stop_listen.is_set():
                        raise  # declined at the provider
                    if self._gone(req):
                        return
                    code = None  # the paste form was opened
            # Leaving the block closed every socket.
        else:
            self._post(req, STEP_STARTED, data={**started, "listening": False})
        if code is None:
            text = self._wait_for_paste(req)
            if text is None:
                return
            code = auth.parse_mal_redirect(text, sign_in)
            del text
        if self._gone(req):
            return
        grant = mal.exchange_code(
            req.client_id,
            code,
            sign_in.verifier,
            sign_in.redirect_uri,
            transport=self._signin_transport,
        )
        expires_at = None if grant.expires_in is None else self._clock() + grant.expires_in
        with self._lock:
            if req.cancelled or self._closed:
                return
            req.tokens, req.expires_at = grant.tokens, expires_at
        del grant, code
        self._enqueue(VERIFY, None, KIND_CONNECT, rid=req.rid, front=True)

    def _wait_for_paste(self, req: _Request) -> Optional[str]:
        while True:
            with self._lock:
                if req.cancelled or self._closed:
                    return None
                text, req.pasted = req.pasted, None
                if text is None:
                    req.wake.clear()
            if text is not None:
                return text
            req.wake.wait(0.2)


def _failure(
    error: BaseException,
    *,
    saving: bool = False,
    kind: Optional[str] = None,
    partial: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    """The failure code of a request and what its sentence needs. Only
    fixed engine sentences and class names: never input or tokens."""
    from ..trackers import accounts, auth
    from ..trackers.model import (
        AuthRequired,
        RateLimited,
        SignInProblem,
        TrackerError,
        Transient,
    )

    name = type(error).__name__
    if kind == KIND_DISCONNECT and not isinstance(error, accounts.DisconnectFailed):
        # The tokens may already be gone when the state or config save
        # fails: say only that it did not finish.
        return UNFINISHED, {"error": name, "kind": KIND_DISCONNECT}
    if saving:
        if isinstance(error, accounts.ConnectConflict):
            return CONFLICT, {}
        if partial:
            return UNFINISHED, {"error": name, "kind": KIND_CONNECT}
        return STORE_FAILED, {"error": name}
    if isinstance(error, auth.ListenerUnavailable):
        return (PORT_IN_USE if error.in_use else NO_LISTENER), {"port": error.port}
    if isinstance(error, auth.SignInTimedOut):
        return TIMED_OUT, {"text": str(error)}
    if isinstance(error, AuthRequired):
        return NOT_ACCEPTED, {"text": str(error)}
    if isinstance(error, auth.SignInError):
        return REFUSED, {"text": str(error)}
    if isinstance(error, accounts.ConnectConflict):
        return CONFLICT, {}
    if isinstance(error, accounts.DisconnectFailed):
        return STORE_FAILED, {"text": str(error)}
    # The provider's own words (its error code) stay in the engine
    # message, which is dropped: a class name only.
    if isinstance(error, RateLimited):  # ProviderBlocked included
        return TRY_LATER, {"error": name}
    if isinstance(error, Transient):  # offline, timeout, 5xx, OutOfTime
        return UNREACHABLE, {"error": name}
    if isinstance(error, SignInProblem):  # before Permanent: a subclass
        return SIGN_IN_REFUSED, {"error": name}
    if isinstance(error, TrackerError):
        return REQUEST_FAILED, {"error": name}
    return INTERNAL, {"error": name}


def _import_read_failure(
    error: BaseException, provider: Optional[str]
) -> Tuple[str, Dict[str, Any]]:
    """The code of a failed import read, and its data: the tracker and a
    class name only."""
    from ..trackers.importer import FetchRefused
    from ..trackers.model import AuthRequired, RateLimited, TrackerError, Transient
    from ..trackers.tokens import TokenStoreError

    name = type(error).__name__
    provider = getattr(error, "provider", None) or provider
    if isinstance(error, FetchRefused):
        code = error.code
    elif isinstance(error, AuthRequired):
        code = SIGN_IN
    elif isinstance(error, RateLimited):  # ProviderBlocked included
        code = TRY_LATER
    elif isinstance(error, TokenStoreError):
        code = STORE_UNREAD
    elif isinstance(error, Transient):  # offline, timeout, 5xx
        code = UNREACHABLE
    elif isinstance(error, TrackerError):
        code = REQUEST_FAILED
    else:
        code = INTERNAL
    return code, {"provider": provider, "error": name}


# ── Payloads (no secrets: codes, counts and library titles only) ────────


def import_done_payload(result: Any, state: Any) -> Dict[str, Any]:
    """What Import did: library titles and numbers only. ``after`` is the
    download baseline the series got (chapters after it download at the
    next library check)."""
    return {
        "added": list(result.added),
        "linked": list(result.linked),
        "refreshed": result.refreshed,
        "auto_download": [
            {"title": title, "after": state.get_last_chapter(title)}
            for title in result.auto_download
        ],
        "ahead": result.ahead,
        "config_saved": result.config_saved,
        "state_saved": result.state_saved,
    }


def search_row(info: Any) -> Optional[Dict[str, Any]]:
    """One search result as plain values; None without an id or a title."""
    if info.media_id is None or not info.titles:
        return None
    return {"id": info.media_id, "titles": list(info.titles), "format": info.format,
            "total": info.total, "cover_url": info.cover_url}


def pair_payload(pair: Any) -> Dict[str, Any]:
    return {key: getattr(pair, key) for key in _PAIR_KEYS}


def sync_row_payload(row: Any) -> Dict[str, Any]:
    """One preview row for the dialog: plain values, and what it needs
    from the engine's own rules (no rule is re-derived in the app)."""
    from ..trackers import sync

    needs_pull, needs_push = sync.depends_on(row)
    return {
        "key": list(row.key),
        "kind": row.kind,
        "title": row.title,
        "provider": row.provider,
        "local": row.local,
        "remote": row.remote,
        "send": row.send,
        "status_from": row.status_from,
        "status_to": row.status_to,
        "tag": row.tag,
        "at_total": row.at_total,
        "needs_pull": needs_pull,
        "needs_push": needs_push,
        "last_chapter": sync.needs_last_chapter_consent(row),
        "seconds": sync.estimate_seconds([row]),
    }


def sync_preview_payload(plan: Any) -> Dict[str, Any]:
    """The read for the dialog. Notes travel as codes, never as the
    engine's text (which names commands)."""
    return {
        "read": list(plan.read),
        "failed": list(plan.failed),
        "fetched_at": plan.fetched_at,
        "pull": [sync_row_payload(r) for r in plan.pull],
        "push": [sync_row_payload(r) for r in plan.push],
        "held": [sync_row_payload(r) for r in plan.held],
        "notes": [
            {"code": n.code, "provider": n.provider, "title": n.title}
            for n in plan.notes
        ],
    }


def sync_done_payload(result: Any, counts: Dict[str, Any]) -> Dict[str, Any]:
    """What an apply did: library titles and chapter numbers only."""
    from ..trackers import sync

    stopped = any(note.text == sync.STOPPED_NOTE for note in result.drained.notes)
    return {
        "raised": [{"title": r.title, "send": r.send} for r in result.pulled],
        "stopped": stopped,
        "summary": counts,
        "pairs": [
            {
                "title": p.title,
                "provider": p.provider,
                "outcome": p.outcome,
                "progress": p.progress,
                "at_total": p.at_total,
                "completed_there": p.completed_there,
                "confirmed_last": p.confirmed_last,
                "reading": p.status is not None,
                "changed": p.reason == sync.LAST_CHAPTER_CHANGED,
            }
            for p in result.drained.pairs
        ],
    }


def sync_counts(pairs: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    """sent / not sent / still queued of an apply's pairs. Already up to
    date and nothing to send count in none."""
    found = {"sent": 0, "not_sent": 0, "queued": 0}
    for pair in pairs:
        outcome = pair.get("outcome")
        if outcome in _SENT:
            found["sent"] += 1
        elif outcome in _QUEUED:
            found["queued"] += 1
        elif outcome not in ("up_to_date", "dropped"):
            found["not_sent"] += 1
    return found


def sync_closed_notice(payload: Dict[str, Any]) -> Tuple[str, str, str]:
    """``(type, notification, toast)`` for a sync whose dialog closed while
    it was applied: the outcome goes to Notifications instead."""
    from . import tracker_texts as texts

    if payload.get("error"):
        # The counts are unknown: raises and sends may have happened
        # before the failure. Class name only.
        return (
            "error",
            texts.sync_closed_failed_text(payload.get("error")),
            texts.SYNC_CLOSED_FAILED_TOAST,
        )
    if payload.get("skipped") == "outdated":
        text = texts.SYNC_CLOSED_OUTDATED
        return "system", text, texts.sync_closed_toast(stopped=False)
    counts = sync_counts(payload.get("pairs") or [])
    stopped = bool(payload.get("stopped"))
    text = texts.sync_closed_text(
        stopped=stopped,
        raised=int(payload.get("raised") or 0),
        sent=counts["sent"],
        not_sent=counts["not_sent"],
        queued=counts["queued"],
    )
    return ("warn" if stopped else "system"), text, texts.sync_closed_toast(stopped)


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
    # A Sync now apply reports in its dialog (or, closed, in one notice of
    # its own): no per-series notification for it.
    pairs = [] if payload.get("reason") == KIND_SYNC else payload.get("pairs") or []
    for pair in pairs:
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
                    f"sign in, {CONNECT_ACTION.format(label=label)}.",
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
