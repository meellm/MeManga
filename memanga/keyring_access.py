"""The system keyring, with a bound on how long a caller waits for it.

A keyring call can wait for a person: on Linux the Secret Service opens a
prompt to unlock the default collection (or to create one when there is
none) and waits for its answer without a time limit; Keychain on macOS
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
from typing import Any, Callable

logger = logging.getLogger(__name__)

WAIT_S = 120.0
THREAD_NAME = "memanga-keyring"
_SECRET_SERVICE = "keyring.backends.SecretService.Keyring"
_MAY_ASK = (
    "keyring.backends.macOS.Keyring",
    "keyring.backends.kwallet.DBusKeyring",
    "keyring.backends.kwallet.DBusKeyringKWallet4",
    "keyring.backends.libsecret.Keyring",
)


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
_state: dict[str, Any] = {"wait": WAIT_S, "jobs": None, "stuck": None, "running": None}
_settled = threading.Event()  # set while no call is unanswered
_settled.set()


def set_default_wait(seconds: float) -> None:
    """How long a call without its own ``wait`` waits for an answer."""
    _state["wait"] = float(seconds)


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
        _settled.set()
        running = _state["running"]
        if running is not None:
            running.abandoned = True
            _state["jobs"] = _state["running"] = None


def call(
    fn: Callable[[], Any],
    *,
    wait: float | None = None,
    undo: Callable[[], Any] | None = None,
) -> Any:
    """``fn()`` on the keyring thread: its value, or KeyringFailed from
    its exception. Raises KeyringUnanswered after ``wait`` seconds, or at once
    while an earlier call is unanswered. ``undo`` runs on that thread if
    ``fn`` ends without an exception after its caller stopped waiting."""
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
    if not job.done.wait(seconds):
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
    would ask the user first raises KeyringUnanswered without reading."""

    def read() -> str | None:
        import keyring

        if not prompt and _would_prompt():
            raise KeyringUnanswered("the keyring is locked")
        return keyring.get_password(service, key)

    return call(read, wait=wait)


def set_password(
    service: str, key: str, value: str, *, wait: float | None = None
) -> Any:
    """Store a secret and return what the keyring gives back for it (a
    backend that discards secrets does not raise). A write that lands after
    its caller stopped waiting is deleted again."""

    def write() -> Any:
        import keyring

        keyring.set_password(service, key, value)
        return keyring.get_password(service, key)

    def take_back() -> None:
        import keyring

        keyring.delete_password(service, key)

    return call(write, wait=wait, undo=take_back)


def delete_password(service: str, key: str, *, wait: float | None = None) -> None:
    """Remove a stored secret (KeyringFailed when there is none)."""

    def delete() -> None:
        import keyring

        keyring.delete_password(service, key)

    call(delete, wait=wait)


def _says_locked(error: BaseException) -> bool:
    """Whether ``error`` is the keyring refusing because it is locked
    (the user dismissed its unlock prompt, or access was denied)."""
    try:
        from keyring.errors import KeyringLocked
    except ImportError:
        return False
    return isinstance(error, KeyringLocked)


def _says_missing(error: BaseException) -> bool:
    """Whether ``error`` says that there is no keyring, not that it failed."""
    if isinstance(error, ImportError):
        return True
    try:
        from keyring.errors import NoKeyringError
    except ImportError:
        return False
    return isinstance(error, NoKeyringError)


def may_ask() -> bool:
    """Whether a read could open a dialog that ``prompt=False`` does not
    prevent: Keychain and KWallet do not tell beforehand."""
    return _name(_first_backend()) in _MAY_ASK


def _name(backend: Any) -> str:
    return f"{type(backend).__module__}.{type(backend).__qualname__}"


def _first_backend() -> Any:
    """The keyring that is asked first, or None for an empty chain."""
    import keyring
    from keyring.backends.chainer import ChainerBackend

    backend = keyring.get_keyring()
    if isinstance(backend, ChainerBackend):
        return next(iter(backend.backends), None)
    return backend


def _would_prompt() -> bool:
    """Whether reading would open a Secret Service prompt: its collection
    is locked or missing. Only that backend is checked (first in a chain);
    a check that fails says no, and the read stays bounded."""
    backend = _first_backend()
    if _name(backend) != _SECRET_SERVICE:
        return False
    try:
        import secretstorage
        from secretstorage.exceptions import ItemNotFoundException
    except ImportError:
        return False
    try:
        connection = secretstorage.dbus_init()
    except Exception:
        return False
    try:
        path = getattr(backend, "preferred_collection", None)
        collection = (
            secretstorage.Collection(connection, path)
            if path
            else secretstorage.Collection(connection)
        )
        return bool(collection.is_locked())
    except ItemNotFoundException:
        return True
    except Exception:
        return False
    finally:
        connection.close()
