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
from importlib import import_module
from typing import Any, Callable

logger = logging.getLogger(__name__)

WAIT_S = 120.0
_STEP_S = 0.25
THREAD_NAME = "memanga-keyring"
_SECRET_SERVICE = "keyring.backends.SecretService.Keyring"
_KWALLET = "keyring.backends.kwallet"
_ASK_UNTOLD = (
    "keyring.backends.macOS",
    _KWALLET,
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


class KeyringNotAsked(KeyringUnanswered):
    """A password may be saved, and nobody was asked for it: its store is
    gone, it is locked behind the one in use, or asking was not allowed.
    That is no refusal, so a later call may still ask."""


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
    "refused": set(),
    "asked": "",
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
        _state["refused"] = set()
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
    would ask the user first raises KeyringNotAsked without reading. A
    Secret Service that holds no collection yet is not read: reading it
    would ask the user to create one. One whose default collection is gone
    raises KeyringNotAsked if another still holds the secret, or with
    ``prompt=False`` if the next keyring cannot tell whether it would ask.
    A Secret Service after the keyring in use is read only if it holds the
    secret, and asked only if its entry is locked: KeePassXC locks each one
    of an open database."""
    asks = prompt

    def read() -> str | None:
        nonlocal asks
        import keyring

        backends, gone, in_use = _backends() or [keyring], False, False
        for backend in backends:
            store = _store_of(backend)
            if store == "missing":
                continue
            if store == "other":
                if _left_entries(backend, service, key) != (0, 0):
                    raise KeyringNotAsked("the default collection is gone")
                gone = True
                continue
            if in_use and _is_secret_service(backend):
                unlocked, left = _left_entries(backend, service, key)
                if unlocked + left == 0:
                    continue
                store = "ready" if unlocked else "locked"
            if not prompt and _would_ask(store, backend, gone=gone):
                raise KeyringNotAsked("the keyring would ask first")
            asks = prompt or store == "unsure"
            _state["asked"] = type(backend).__module__
            source = keyring if len(backends) == 1 else backend
            secret = source.get_password(service, key)
            if store != "ready":
                _state["refused"].discard(_state["asked"])
            if secret is not None:
                return secret
            in_use = True
        return None

    try:
        return call(read, wait=wait, ends_at_close=True)
    except KeyringNotAsked:
        raise
    except KeyringFailed as error:
        if prompt or (asks and error.locked):
            _state["refused"].add(_state["asked"])
        raise


def refused() -> bool:
    """Whether the user refused, or did not answer, the last question a call
    could open. Work the user did not start then uses ``prompt=False``. It
    ends when a keyring that asks is read, not when an open one is."""
    return bool(_state["refused"])


def _would_ask(store: str, backend: Any = None, *, gone: bool = False) -> bool:
    """Whether ``backend``, else the first keyring, would ask the user. One
    that cannot tell does so once its own question was refused, whatever
    another one was told, or behind one whose default store is ``gone``."""
    kind = _first_kind() if backend is None else type(backend).__module__
    return store in ("locked", "missing", "other") or (
        store == "unsure" and (gone or kind in _state["refused"])
    )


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
    keyring that would ask the user first raises KeyringNotAsked. An empty
    value takes the secret away: a Secret Service that holds no collection
    has none and is not asked to create one for it, and neither is a keyring
    beside it that holds no secret (libsecret uses the same service)."""

    def write() -> Any:
        import keyring

        store = _first_store()
        if not value and store in ("missing", "other"):
            _clear_rest(service, key, prompt, first=store)
            return value
        if not prompt and _would_ask(store):
            raise KeyringNotAsked("the keyring would ask first")
        _state["asked"] = _first_kind()
        _open_wallet(service, key)
        keyring.set_password(service, key, value)
        kept = keyring.get_password(service, key)
        if not value:
            _clear_rest(service, key, prompt)
        return kept

    def take_back() -> None:
        import keyring

        keyring.delete_password(service, key)

    try:
        return call(write, wait=wait, undo=take_back)
    except KeyringNotAsked:
        raise
    except KeyringFailed as error:
        if prompt and error.locked:
            _state["refused"].add(_state["asked"])
        raise


def delete_password(
    service: str, key: str, *, wait: float | None = None, prompt: bool = True
) -> None:
    """Remove a stored secret (KeyringFailed when there is none). With
    ``prompt=False`` a keyring that would ask the user first raises
    KeyringNotAsked. A Secret Service without a collection is not asked."""

    def delete() -> None:
        import keyring

        store = _first_store()
        if store in ("missing", "other"):
            _clear_rest(service, key, prompt, first=store)
            return
        if not prompt and _would_ask(store):
            raise KeyringNotAsked("the keyring would ask first")
        _state["asked"] = _first_kind()
        opened = _open_wallet(service, key)
        try:
            keyring.delete_password(service, key)
        except keyring.errors.PasswordDeleteError:
            if not (opened or store == "ready") or not _clear_rest(
                service, key, prompt
            ):
                raise
        else:
            _clear_rest(service, key, prompt)

    try:
        call(delete, wait=wait)
    except KeyringNotAsked:
        raise
    except KeyringFailed as error:
        if prompt and error.locked:
            _state["refused"].add(_state["asked"])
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


def _open_wallet(service: str, key: str) -> bool:
    """Read a KWallet before it is changed. Its change reports a refused
    window as any other failure, a read as a locked wallet; without that the
    next call would open the window again. Only the wallet is read: a chain
    would go on to keyrings that may ask. Whether there was one."""
    if _first_kind() != _KWALLET:
        return False
    _backends()[0].get_password(service, key)
    return True


def _clear_rest(
    service: str, key: str, prompt: bool, *, first: str | None = None
) -> bool:
    """Take the secret out of the keyrings after the first, or with
    ``first``, the state of one without a default store, out of that one too;
    whether one held it. The first keyring that has a store is the one in
    use and may ask the user. Those after it are cleared where nothing asks:
    one that cannot tell beforehand is left alone. KeyringNotAsked if a
    locked Secret Service still holds the secret."""
    from keyring.errors import KeyringError

    in_use, cleared, locked, gone = first is None, False, 0, first == "other"
    for backend in _backends()[1 if first is None else 0 :]:
        store, first = first or _store_of(backend), None
        if store == "other" or (
            in_use and store != "missing" and _is_secret_service(backend)
        ):
            unlocked, left = _left_entries(backend, service, key, delete=True)
            locked += left
            cleared = cleared or unlocked > 0
            in_use = in_use or unlocked + left > 0
        elif store == "ready" or (store != "missing" and not in_use):
            if not prompt and _would_ask(store, backend, gone=gone):
                raise KeyringNotAsked("the keyring would ask first")
            if not in_use:
                _state["asked"] = type(backend).__module__
            try:
                held = backend.get_password(service, key)
            except KeyringError as error:
                if not in_use:
                    raise
                logger.debug("The next keyring was not read (%s)", type(error).__name__)
                continue
            in_use = True
            if held:
                backend.delete_password(service, key)
                cleared = True
    if locked:
        raise KeyringNotAsked("a locked keyring still holds it")
    return cleared


def _left_entries(
    backend: Any, service: str, key: str, *, delete: bool = False
) -> tuple[int, int]:
    """How many entries for the secret the unlocked and the locked
    collections of a Secret Service hold; a locked one that does not tell
    counts as one. Looking asks the user nothing. ``delete`` removes the
    unlocked ones."""
    import secretstorage

    connection = secretstorage.dbus_init()
    try:
        names = backend.schemes[backend.scheme]
        entry_of = {names["service"]: service, names["username"]: key}
        collections = list(secretstorage.get_all_collections(connection))
        closed = [each for each in collections if each.is_locked()]
        silent = 0
        if not _tells_while_locked(connection):
            silent = len(closed) if collections else 1
            collections = [each for each in collections if each not in closed]
        entries = [
            entry for each in collections for entry in each.search_items(entry_of)
        ]
        unlocked = [entry for entry in entries if not entry.is_locked()]
        for entry in unlocked if delete else ():
            entry.delete()
        return len(unlocked), len(entries) - len(unlocked) + silent
    finally:
        connection.close()


def _tells_while_locked(connection: Any) -> bool:
    """Whether the Secret Service lists what a locked collection holds, as
    GNOME Keyring does. KeePassXC lists nothing, and no collection at all
    while its database is closed; searching it may open its window."""
    message_bus = import_module("jeepney").message_bus
    secrets, gnome = (
        connection.send_and_get_reply(message_bus.GetNameOwner(name)).body
        for name in ("org.freedesktop.secrets", "org.gnome.keyring")
    )
    return bool(secrets == gnome)


def _first_kind() -> str:
    backends = _backends()
    return type(backends[0]).__module__ if backends else ""


def _first_store() -> str:
    """:func:`_store_of` the keyring that is asked first."""
    backends = _backends()
    return _store_of(backends[0]) if backends else "ready"


def _is_secret_service(backend: Any) -> bool:
    kind = type(backend)
    return f"{kind.__module__}.{kind.__qualname__}" == _SECRET_SERVICE


def _store_of(backend: Any) -> str:
    """The state of a Secret Service's collection. "missing": the service
    holds none but the session's own, so nothing can be saved. "other":
    the default one is gone and another is left, which may hold a password
    this app cannot read; a read would ask to create a new, empty default.
    "locked": reading it would open a prompt, also when nothing is listed
    (the closed database of KeePassXC). "unsure" for a keyring that asks by
    itself and cannot tell beforehand (Keychain, KWallet, libsecret).
    "ready" otherwise, also when the service cannot be asked: the read
    stays bounded."""
    if type(backend).__module__.startswith(_ASK_UNTOLD):
        return "unsure"
    if not _is_secret_service(backend):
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
            if paths == [_SESSION_COLLECTION]:
                return "missing"
            return "other" if paths else "locked"
    except Exception:
        return unsure
    finally:
        connection.close()
