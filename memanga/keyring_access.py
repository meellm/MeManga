"""The system keyring, with a bound on how long a caller waits for it.

A keyring call can wait for a person: on Linux the Secret Service opens a
prompt to unlock the default collection (or to create one, for a write when
there is none) and waits for its answer without a time limit; Keychain on macOS
shows an access dialog. Every call here runs on one daemon thread,
``memanga-keyring``, and its caller waits at most a set time
(:data:`WAIT_S` unless :func:`set_default_wait` changed it). A call still
unanswered makes every later call fail at once, so there is never a second
prompt and nothing queues behind the first; when it ends, its answer is
dropped (a write that landed late is taken back) and calls work again.
The thread is a daemon, so a call nobody answers never holds the process
at exit.

The keyring functions are looked up on the ``keyring`` module when a call
runs, so a test that replaces one of them is followed.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

WAIT_S = 120.0
_STEP_S = 0.25
THREAD_NAME = "memanga-keyring"
_SECRET_SERVICE = "keyring.backends.SecretService.Keyring"
_ASK_UNTOLD = (
    "keyring.backends.macOS",
    "keyring.backends.kwallet",
    "keyring.backends.libsecret",
)
_SESSION_COLLECTION = "/org/freedesktop/secrets/collection/session"


class KeyringFailed(Exception):
    """The keyring is missing or its backend raised, whatever type that was
    (each backend has its own). ``locked``: a password may be saved all the
    same. ``missing``: this machine has no keyring, so none can be. The
    message never holds the backend's own words."""

    def __init__(
        self, message: str, *, locked: bool = False, missing: bool = False
    ) -> None:
        super().__init__(message)
        self.locked = locked
        self.missing = missing


class KeyringUnanswered(KeyringFailed):
    """The keyring did not answer in time, an earlier call is still waiting
    for it, or reading it would open a prompt nobody asked for."""

    def __init__(self, message: str) -> None:
        super().__init__(message, locked=True)


class _Job:
    def __init__(self, fn: Callable[[], Any], undo: Callable[[], Any] | None) -> None:
        self.fn, self.undo = fn, undo
        self.done = threading.Event()
        self.value: Any = None
        self.error: BaseException | None = None
        self.started = self.abandoned = False


_lock = threading.Lock()
# "jobs": the running thread's queue; "stuck": a job that outlived its wait.
_state: dict[str, Any] = {
    "wait": WAIT_S,
    "jobs": None,
    "stuck": None,
    "running": None,
    "refused": False,
}
_settled = threading.Event()  # set while no call is unanswered
_settled.set()
_closing = threading.Event()


def set_default_wait(seconds: float) -> None:
    """How long a call without its own ``wait`` waits for an answer."""
    _state["wait"] = float(seconds)


def stop_waiting() -> None:
    """The app closes: a read that waits for the user, now or later, waits
    the default time at most from here. A write keeps its own time."""
    _closing.set()


def settled(timeout: float | None = None) -> bool:
    """Wait until no call is unanswered (its late end and its undo are
    done); False if that took longer than ``timeout`` seconds."""
    return _settled.wait(timeout)


def reset() -> None:
    """Forget an unanswered call and restore the default wait (tests). A
    thread still busy with a call is left to end on its own."""
    with _lock:
        _state["wait"] = WAIT_S
        _state["stuck"] = None
        _state["refused"] = False
        _settled.set()
        _closing.clear()
        running = _state["running"]
        if running is not None:
            running.abandoned = True
            _state["jobs"] = _state["running"] = None


def call(
    fn: Callable[[], Any],
    *,
    wait: float | None = None,
    undo: Callable[[], Any] | None = None,
    ends_at_close: bool = False,
) -> Any:
    """``fn()`` on the keyring thread: its value, or KeyringFailed from
    its exception. Raises KeyringUnanswered after ``wait`` seconds, or at once
    while an earlier call is unanswered. ``undo`` runs on that thread if
    ``fn`` ends without an exception after its caller stopped waiting.
    ``ends_at_close``: :func:`stop_waiting` shortens the wait."""
    seconds = _state["wait"] if wait is None else wait
    job = _Job(fn, undo)
    with _lock:
        if _state["stuck"] is not None:
            raise KeyringUnanswered("an earlier keyring call has not ended")
        jobs = _state["jobs"]
        if jobs is None:
            jobs = queue.SimpleQueue()
            thread = threading.Thread(
                target=_serve, args=(jobs,), name=THREAD_NAME, daemon=True
            )
            try:
                thread.start()
            except RuntimeError as refused:
                raise KeyringFailed("no thread for the keyring") from refused
            _state["jobs"] = jobs
        jobs.put(job)
    if not _answered(job, seconds, ends_at_close):
        with _lock:
            if not job.done.is_set():
                job.abandoned = True
                if job.started and _state["running"] is job:
                    _state["stuck"] = job
                    _settled.clear()
                raise KeyringUnanswered(f"the keyring did not answer in {seconds:g} s")
    error = job.error
    if isinstance(error, Exception) and not isinstance(error, KeyringFailed):
        raise KeyringFailed(
            type(error).__name__,
            locked=_says_locked(error),
            missing=_says_missing(error),
        ) from error
    if error is not None:
        raise error
    return job.value


def _answered(job: _Job, seconds: float, ends_at_close: bool) -> bool:
    """Wait up to ``seconds`` for the end of ``job``: whether it ended."""
    now = time.monotonic()
    deadline = now + seconds
    while not job.done.wait(max(0.0, min(_STEP_S, deadline - now))):
        now = time.monotonic()
        if ends_at_close and _closing.is_set():
            ends_at_close = False
            deadline = min(deadline, now + _state["wait"])
        if now >= deadline:
            return False
    return True


def _serve(jobs: queue.SimpleQueue) -> None:
    while True:
        job = jobs.get()
        with _lock:
            if job.abandoned:
                continue  # its caller stopped waiting before it started
            job.started = True
            _state["running"] = job
        try:
            job.value = job.fn()
        except BaseException as error:  # handed to the caller as it is
            job.error = error
        with _lock:
            job.done.set()
            late = job.abandoned
            if _state["running"] is job:
                _state["running"] = None
        if late:
            job.value = None
            if job.error is None and job.undo is not None:
                try:
                    job.undo()
                except Exception as error:
                    logger.debug(
                        "Taking back a late keyring write failed (%s)",
                        type(error).__name__,
                    )
            with _lock:
                if _state["stuck"] is job:
                    _state["stuck"] = None
                    _settled.set()
        if _state["jobs"] is not jobs:
            return  # reset() gave the next calls a new thread


def get_password(
    service: str, key: str, *, wait: float | None = None, prompt: bool = True
) -> str | None:
    """The stored secret, or None. With ``prompt=False`` a keyring that
    would ask the user first raises KeyringUnanswered without reading. A
    Secret Service that holds no collection yet is not read: reading it
    would ask the user to create one."""
    asks = prompt

    def read() -> str | None:
        nonlocal asks
        import keyring

        store = _first_store()
        if store == "missing":
            found = (other.get_password(service, key) for other in _backends()[1:])
            return next((secret for secret in found if secret is not None), None)
        if not prompt and _would_ask(store):
            raise KeyringUnanswered("the keyring would ask first")
        asks = prompt or store == "unsure"
        secret = keyring.get_password(service, key)
        if store != "ready":
            _state["refused"] = False
        return secret

    try:
        return call(read, wait=wait, ends_at_close=True)
    except KeyringFailed as error:
        if prompt or (asks and error.locked):
            _state["refused"] = True
        raise


def refused() -> bool:
    """Whether the user refused, or did not answer, the last question a call
    could open. Work the user did not start then uses ``prompt=False``. It
    ends when a keyring that asks is read, not when an open one is."""
    return _state["refused"]


def _would_ask(store: str) -> bool:
    return store in ("locked", "missing") or (store == "unsure" and refused())


def set_password(
    service: str,
    key: str,
    value: str,
    *,
    wait: float | None = None,
    prompt: bool = True,
) -> Any:
    """Store a secret and return what the keyring gives back for it (a
    backend that discards secrets does not raise). A write that lands after
    its caller stopped waiting is deleted again. With ``prompt=False`` a
    keyring that would ask the user first raises KeyringUnanswered. An empty
    value takes the secret away: a Secret Service that holds no collection
    has none and is not asked to create one for it, and neither is a keyring
    beside it that holds no secret (libsecret uses the same service)."""

    def write() -> Any:
        import keyring

        store = _first_store()
        if store == "missing" and not value:
            for other in _backends()[1:]:
                if other.get_password(service, key):
                    other.set_password(service, key, value)
            return value
        if not prompt and _would_ask(store):
            raise KeyringUnanswered("the keyring would ask first")
        keyring.set_password(service, key, value)
        return keyring.get_password(service, key)

    def take_back() -> None:
        import keyring

        keyring.delete_password(service, key)

    try:
        return call(write, wait=wait, undo=take_back)
    except KeyringFailed as error:
        if prompt and error.locked:
            _state["refused"] = True
        raise


def delete_password(
    service: str, key: str, *, wait: float | None = None, prompt: bool = True
) -> None:
    """Remove a stored secret (KeyringFailed when there is none). With
    ``prompt=False`` a keyring that would ask the user first raises
    KeyringUnanswered. A Secret Service without a collection is not asked."""

    def delete() -> None:
        import keyring

        store = _first_store()
        if store == "missing":
            for other in _backends()[1:]:
                other.delete_password(service, key)
            return
        if not prompt and _would_ask(store):
            raise KeyringUnanswered("the keyring would ask first")
        keyring.delete_password(service, key)

    try:
        call(delete, wait=wait)
    except KeyringFailed as error:
        if prompt and error.locked:
            _state["refused"] = True
        raise


def _says_locked(error: BaseException) -> bool:
    """Whether ``error`` is the keyring refusing because it is locked
    (the user dismissed its unlock prompt, or access was denied). A
    dismissed prompt to open or create a store (KeePassXC with no database
    open) arrives as the cause of an InitError."""
    try:
        from keyring.errors import KeyringLocked
    except ImportError:
        return False
    return (
        isinstance(error, KeyringLocked)
        or type(error.__cause__).__name__ == "PromptDismissedException"
    )


def _says_missing(error: BaseException) -> bool:
    """Whether ``error`` says that there is no keyring, not that it failed."""
    if isinstance(error, ImportError):
        return True
    try:
        from keyring.errors import NoKeyringError
    except ImportError:
        return False
    return isinstance(error, NoKeyringError)


def _backends() -> list[Any]:
    """The keyring in use; of a chain, the keyrings it asks in turn."""
    import keyring
    from keyring.backends.chainer import ChainerBackend

    backend = keyring.get_keyring()
    return list(backend.backends) if isinstance(backend, ChainerBackend) else [backend]


def _first_store() -> str:
    """:func:`_store_of` the keyring that is asked first."""
    backends = _backends()
    return _store_of(backends[0]) if backends else "ready"


def _store_of(backend: Any) -> str:
    """The state of a Secret Service's collection. "missing": the service
    holds none but the session's own, so nothing can be saved. "locked":
    reading it would open a prompt, also when the collection is gone but
    a password may be in another one or in a closed database (KeePassXC
    lists nothing then). "unsure" for a keyring that asks by itself and
    cannot tell beforehand (Keychain, KWallet, libsecret). "ready"
    otherwise, also when the service cannot be asked: the read stays
    bounded."""
    kind = type(backend)
    if kind.__module__.startswith(_ASK_UNTOLD):
        return "unsure"
    if f"{kind.__module__}.{kind.__qualname__}" != _SECRET_SERVICE:
        return "ready"
    try:
        import secretstorage
        from secretstorage.exceptions import ItemNotFoundException
    except ImportError:
        return "ready"
    try:
        connection = secretstorage.dbus_init()
    except Exception:
        return "ready"
    unsure = "ready"
    try:
        path = getattr(backend, "preferred_collection", None)
        try:
            collection = (
                secretstorage.Collection(connection, path)
                if path
                else secretstorage.Collection(connection)
            )
            return "locked" if collection.is_locked() else "ready"
        except ItemNotFoundException:
            unsure = "locked"
            found = secretstorage.get_all_collections(connection)
            paths = [each.collection_path for each in found]
            return "missing" if paths == [_SESSION_COLLECTION] else "locked"
    except Exception:
        return unsure
    finally:
        connection.close()
