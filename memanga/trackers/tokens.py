"""Tracker sign-in tokens: where they are kept, and refreshing them.

Tokens are kept in the system keyring (service ``memanga``), one entry
per value, under keys named by the connection they belong to::

    tracker:<provider>:<connection_id>:access
    tracker:<provider>:<connection_id>:refresh

``connection_id`` is the random id of the connection recorded in the
config folder's state (see :mod:`memanga.state_stores.trackers`). Two
config folders of one user, a scratch folder included, therefore never
read, replace or delete each other's tokens: only the keys of the
connection asked for are touched, and there is no fallback to any other
key.

Every keyring write is read back. When the keyring fails, or does not
give back what was written (a backend that discards secrets), the tokens
go to ``tracker_tokens.json`` in the config folder instead. That file is
readable by the owner only, replaced atomically, never backed up, and
holds each connection's tokens under its ``connection_id``. A connection
whose tokens are in the file keeps using the file.

Tokens are never written to config.yaml, state.json, their backups,
exports or logs, and never appear in an error message or a repr. Where a
connection's tokens are and when its access token expires are not
secrets; the caller records them in state.
"""

from __future__ import annotations

import hmac
import json
import logging
import math
import os
import re
import stat
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from .. import keyring_access
from ..output import register_secret
from ..persist import atomic_write_text
from .model import (
    ANILIST,
    MAL,
    PROVIDER_LABELS,
    AuthRequired,
    Transient,
    check_provider,
)

logger = logging.getLogger(__name__)

KEYRING_SERVICE = "memanga"
TOKEN_FILE_NAME = "tracker_tokens.json"
TOKEN_FILE_VERSION = 1

# Where a connection's tokens are kept.
KEYRING = "keyring"
FILE = "file"

ACCESS = "access"
REFRESH = "refresh"
GIVEN_BY = {ANILIST: (ACCESS,), MAL: (ACCESS, REFRESH)}
LEFT_IN_KEYRING = "left_in_keyring"

MAX_TOKEN_LENGTH = 8192
# A token file larger than this is not one MeManga wrote.
_MAX_FILE_BYTES = 256 * 1024
# A connection id is 128 random bits as hex (TrackerStore).
_CONNECTION_ID = re.compile(r"[0-9a-f]{32}")
# RFC 6750 b64token: what a bearer or refresh token is made of.
_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]+=*")

# Seconds before the stated expiry at which an access token is refreshed.
REFRESH_MARGIN = 60.0


class TokenStoreError(Transient):
    """Tokens could not be read or saved. The message never holds a
    token or a backend's own error text."""


class KeyringUnread(TokenStoreError):
    """The system keyring did not give the tokens: it is locked, its
    window was refused, or it did not answer."""


def valid_token(value: Any) -> bool:
    """Whether ``value`` has the shape of an access or refresh token."""
    return (
        isinstance(value, str)
        and 0 < len(value) <= MAX_TOKEN_LENGTH
        and _TOKEN.fullmatch(value) is not None
    )


@dataclass(frozen=True, repr=False)
class Tokens:
    """The tokens of one connection. ``refresh`` is None for a provider
    without refresh tokens (AniList). The repr never shows them."""

    access: str
    refresh: Optional[str] = None

    def __post_init__(self):
        if not valid_token(self.access):
            raise ValueError("not an access token")
        if self.refresh is not None and not valid_token(self.refresh):
            raise ValueError("not a refresh token")

    def __repr__(self) -> str:
        refresh = "None" if self.refresh is None else "'<hidden>'"
        return f"Tokens(access='<hidden>', refresh={refresh})"


def key_name(provider: str, connection_id: str, kind: str) -> str:
    """The keyring key of one token of a connection."""
    check_provider(provider)
    _check_connection(connection_id)
    if kind not in (ACCESS, REFRESH):
        raise ValueError("kind must be access or refresh")
    return f"tracker:{provider}:{connection_id}:{kind}"


def valid_connection_id(value: Any) -> bool:
    """Whether ``value`` is a connection id as TrackerStore makes them."""
    return isinstance(value, str) and _CONNECTION_ID.fullmatch(value) is not None


def _check_connection(connection_id: Any) -> str:
    if not valid_connection_id(connection_id):
        raise ValueError("not a connection id")
    return connection_id


def plaintext_token_notice(path: Path) -> str:
    """What to tell the user after :meth:`TokenStore.save` returned
    ``FILE``."""
    return (
        "No usable system keyring, so the tracker sign-in was saved in "
        f"{path}, readable only by you. Keep that file private; it is "
        "not part of MeManga's backups."
    )


def left_in_keyring_notice(provider: str, connection_id: str) -> str:
    """What to tell the user after :meth:`TokenStore.delete` returned
    False. The start of the connection id names the entries: the id is
    forgotten with the connection."""
    entries = f"tracker:{provider}:{_check_connection(connection_id)[:8]}"
    return (
        f"The old {PROVIDER_LABELS[provider]} sign-in may still be in the system "
        "keyring, which could not be opened. MeManga no longer uses it. To delete "
        f'it, unlock the keyring and delete the "{KEYRING_SERVICE}" entries for '
        f"{entries}."
    )


class _Unkept(Exception):
    """The keyring did not give back what was written."""


_file_locks: Dict[str, threading.RLock] = {}
_file_locks_guard = threading.Lock()


def _file_lock(path: Path) -> threading.RLock:
    key = os.path.normcase(os.path.abspath(path))
    with _file_locks_guard:
        if key not in _file_locks:
            _file_locks[key] = threading.RLock()
        return _file_locks[key]


class _SystemKeyring:
    """The system keyring through :mod:`memanga.keyring_access`. It asks the
    user (to unlock or create the password store) until one call fails; the
    calls after it that would ask fail at once, so a refused window is not
    followed by the next, nor a deletion by a question about a locked copy."""

    def __init__(self) -> None:
        self.asks = True

    def _call(self, fn: Callable[..., Any], *args: str) -> Any:
        try:
            return fn(*args, wait=keyring_access.WAIT_S, prompt=self.asks)
        except keyring_access.KeyringNotAsked:
            raise
        except keyring_access.KeyringFailed:
            self.asks = False
            raise

    def get_password(self, service: str, key: str) -> Optional[str]:
        return self._call(keyring_access.get_password, service, key)

    def set_password(self, service: str, key: str, value: str) -> None:
        self._call(keyring_access.set_password, service, key, value)

    def delete_password(self, service: str, key: str) -> None:
        try:
            self._call(keyring_access.delete_password, service, key)
        except keyring_access.KeyringNotAsked:
            self.asks = False
            raise


def _system_keyring() -> Any:
    return _SystemKeyring()


class TokenStore:
    """The tokens of the connections of one config folder.

    ``keyring`` is an object with ``get_password``, ``set_password`` and
    ``delete_password`` (service, key); by default the system keyring,
    which asks the user at most until its first failure and not at all
    for :meth:`location`. With ``automatic`` (work the user did not start)
    it does not ask either once the user refused, whoever asked then, until
    a later question is answered. Every method touches only the connection it is given.
    Thread-safe within the process; the config folder lock keeps other
    processes from writing at the same time.
    """

    def __init__(
        self, config_dir: Any, *, keyring: Any = None, automatic: bool = False
    ):
        self.config_dir = Path(config_dir)
        self.path = self.config_dir / TOKEN_FILE_NAME
        self._keyring = keyring
        self._automatic = automatic
        self._lock = _file_lock(self.path)

    def __repr__(self) -> str:
        return "TokenStore()"

    @property
    def key(self) -> str:
        """Identifies the config folder, for sharing refresh state."""
        return os.path.normcase(os.path.abspath(self.config_dir))

    def _backend(self, *, asks: bool = True) -> Any:
        if self._keyring is not None:
            return self._keyring
        backend = _system_keyring()
        if asks:
            self._keyring = backend
        if not asks or (self._automatic and keyring_access.refused()):
            backend.asks = False
        return backend

    # ── Reading ────────────────────────────────────────────────────────

    def load(
        self, provider: str, connection_id: str, *, recorded: Optional[str] = None
    ) -> Optional[Tokens]:
        """The tokens of the connection, or None when none are stored.

        The token file wins over the keyring. Raises
        :class:`TokenStoreError` when the keyring or the file cannot be
        read. ``recorded`` is where the account block says the tokens
        were stored (see :meth:`location`).
        """
        check_provider(provider)
        _check_connection(connection_id)
        with self._lock:
            data = self._read_file()
            if data is not None:
                found = _record_tokens(data, provider, connection_id)
                if found is not None:
                    _register(found)
                    return found
            found = self._keyring_load_unless_file(provider, connection_id, recorded)
            if found is not None:
                _register(found)
            return found

    def location(
        self, provider: str, connection_id: str, *, recorded: Optional[str] = None
    ) -> Optional[str]:
        """``FILE`` or ``KEYRING`` for where the connection's tokens are,
        or None when none are stored.

        Read-only: unlike :meth:`load` it never changes the token file,
        not even a mode that is too open (that is only reported in the
        log), so a read-only command can call it without the config
        folder lock, and it never makes the system ask the user for the
        password store. Raises :class:`TokenStoreError` when the keyring or
        the file cannot be read.

        ``recorded`` is where the account block says the tokens were
        stored (``token_store``). When it is ``FILE`` and the file holds
        no record of the connection (no file, or one that is not a
        sign-in file), a keyring that cannot be read counts as holding
        nothing: :meth:`save` puts tokens in the file only when the
        keyring did not take them, and then removes the keyring entries,
        so the sign-in is lost rather than unreadable.
        """
        check_provider(provider)
        _check_connection(connection_id)
        with self._lock:
            data = self._read_file(repair=False)
            if data is not None and _record_tokens(data, provider, connection_id):
                return FILE
            if (
                self._keyring_load_unless_file(
                    provider, connection_id, recorded, asks=False
                )
                is not None
            ):
                return KEYRING
            return None

    def _keyring_load_unless_file(
        self,
        provider: str,
        connection_id: str,
        recorded: Optional[str],
        *,
        asks: bool = True,
    ) -> Optional[Tokens]:
        """:meth:`_keyring_load`, or None when the keyring cannot be read
        and ``recorded`` is ``FILE`` (see :meth:`location`)."""
        try:
            return self._keyring_load(provider, connection_id, asks=asks)
        except TokenStoreError:
            if recorded == FILE:
                return None
            raise

    def _keyring_load(
        self, provider: str, connection_id: str, *, asks: bool
    ) -> Optional[Tokens]:
        """The tokens ``provider`` gives out and no other: looking for one
        that cannot be there goes on to the next keyring, which may ask."""
        label = PROVIDER_LABELS[provider]
        try:
            backend = self._backend(asks=asks)
            found = {
                kind: backend.get_password(
                    KEYRING_SERVICE, key_name(provider, connection_id, kind)
                )
                for kind in GIVEN_BY[provider]
            }
        except Exception as e:
            # The type only: a backend's message is not worth the risk.
            failure = type(e).__name__
        else:
            failure = None
        if failure is not None:
            logger.debug("Keyring read failed (%s)", failure)
            raise KeyringUnread(
                f"could not read the {label} sign-in from the system keyring",
                provider=provider,
            )
        access, refresh = found[ACCESS], found.get(REFRESH)
        if not valid_token(access):
            return None
        return Tokens(access, refresh if valid_token(refresh) else None)

    def _read_file(self, *, repair: bool = True) -> Optional[Dict[str, Any]]:
        """The token file's connections as ``{"connections": {...}}``,
        keeping only well-formed records, or None when there is no usable
        file. Raises TokenStoreError when it exists but cannot be read.
        A file readable by others is made private only with ``repair``."""
        try:
            before = os.lstat(self.path)
        except FileNotFoundError:
            return None
        except OSError:
            raise TokenStoreError("could not read the tracker sign-in file") from None
        if not stat.S_ISREG(before.st_mode):
            logger.warning("Ignoring %s: not a regular file", self.path)
            return None
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.path, flags)
        except FileNotFoundError:
            return None
        except OSError:
            raise TokenStoreError("could not read the tracker sign-in file") from None
        try:
            with os.fdopen(fd, "rb") as f:
                raw = f.read(_MAX_FILE_BYTES + 1)
        except OSError:
            raise TokenStoreError("could not read the tracker sign-in file") from None
        if os.name != "nt" and stat.S_IMODE(before.st_mode) & 0o077:
            if repair:
                try:
                    os.chmod(self.path, 0o600)
                except OSError:
                    pass
                logger.warning("%s was readable by others; made it private", self.path)
            else:
                logger.warning("%s is readable by others", self.path)
        data = None
        if len(raw) <= _MAX_FILE_BYTES:
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError):
                data = None
        if (
            not isinstance(data, dict)
            or data.get("version") != TOKEN_FILE_VERSION
            or not isinstance(data.get("connections"), dict)
        ):
            logger.warning("Ignoring %s: not a tracker sign-in file", self.path)
            return None
        connections = {
            cid: record
            for cid, record in data["connections"].items()
            if _valid_record(cid, record)
        }
        return {"connections": connections}

    # ── Writing ────────────────────────────────────────────────────────

    def save(
        self,
        provider: str,
        connection_id: str,
        tokens: Tokens,
        *,
        recorded: Optional[str] = None,
    ) -> str:
        """Store the connection's tokens, replacing its previous ones, and
        return ``KEYRING`` or ``FILE``.

        ``FILE`` means the keyring was not usable; tell the user with
        :func:`plaintext_token_notice`. Raises :class:`TokenStoreError`
        when the tokens could not be stored anywhere. Part of the new
        tokens may then be stored: a keyring key that was written and
        read back is kept (after a refresh the previous refresh token
        may no longer be accepted), so the stored sign-in may no longer
        work and connecting again may be needed.

        ``recorded`` is where the previous tokens were stored. When that
        is ``KEYRING``, the new ones went to the file and the old entries
        could not be removed, the file remembers it for :meth:`delete`.
        """
        check_provider(provider)
        _check_connection(connection_id)
        if not isinstance(tokens, Tokens):
            raise ValueError("tokens must be Tokens")
        _register(tokens)
        with self._lock:
            data = self._read_file()
            in_file = data is not None and connection_id in data["connections"]
            if not in_file and self._keyring_save(provider, connection_id, tokens):
                return KEYRING
            left = recorded == KEYRING
            if data is not None and in_file:
                left = LEFT_IN_KEYRING in data["connections"][connection_id]
            self._write_record(data, provider, connection_id, tokens, left)
            if not in_file:
                # The file wins on reading; the keyring entries only
                # stay usable if the file is lost.
                try:
                    gone = self._keyring_delete(provider, connection_id, verify=left)
                except TokenStoreError:
                    gone = False
                if left and gone:
                    self._write_record(data, provider, connection_id, tokens, False)
            return FILE

    def _keyring_save(self, provider: str, connection_id: str, tokens: Tokens) -> bool:
        """Write the tokens to the keyring, refresh first, and read each
        one back. Returns False when the keyring failed or did not keep a
        value.

        On a failure only the key whose own write failed is put back,
        and only when its previous value could be read; otherwise it is
        not touched. A key written and read back in this call stays: it
        may be the only refresh token the provider still accepts."""
        try:
            backend = self._backend()
        except Exception as e:
            logger.debug("Keyring unavailable (%s)", type(e).__name__)
            return False
        keys = {
            kind: key_name(provider, connection_id, kind) for kind in GIVEN_BY[provider]
        }
        previous: Optional[Dict[str, Optional[str]]]
        try:
            previous = {
                kind: backend.get_password(KEYRING_SERVICE, key)
                for kind, key in keys.items()
            }
        except Exception:
            previous = None
        failing: Optional[str] = None
        try:
            # Refresh first: a write that stops half way leaves the new
            # refresh token with the old access token, which still works
            # (the next refresh uses the new one), never the reverse.
            for kind, value in ((REFRESH, tokens.refresh), (ACCESS, tokens.access)):
                if kind not in keys:
                    continue
                failing = kind
                key = keys[kind]
                if value is None:
                    if previous is None or previous[kind] is not None:
                        _delete_quietly(backend, key)
                        if backend.get_password(KEYRING_SERVICE, key) is not None:
                            raise _Unkept()
                else:
                    backend.set_password(KEYRING_SERVICE, key, value)
                    # A backend that discards secrets does not raise; read
                    # it back.
                    kept = backend.get_password(KEYRING_SERVICE, key)
                    if not isinstance(kept, str) or not hmac.compare_digest(
                        kept.encode(), value.encode()
                    ):
                        raise _Unkept()
                failing = None
        except Exception as e:
            logger.debug(
                "Keyring did not keep the tracker sign-in (%s); using the file",
                type(e).__name__,
            )
            if failing is not None and previous is not None:
                old = previous[failing]
                try:
                    if old is None:
                        _delete_quietly(backend, keys[failing])
                    else:
                        backend.set_password(KEYRING_SERVICE, keys[failing], old)
                except Exception:
                    pass
            return False
        return True

    def _write_record(
        self,
        data: Optional[Dict[str, Any]],
        provider: str,
        connection_id: str,
        tokens: Tokens,
        left: bool,
    ) -> None:
        connections = dict(data["connections"]) if data is not None else {}
        record: Dict[str, Any] = {"provider": provider, ACCESS: tokens.access}
        if tokens.refresh is not None:
            record[REFRESH] = tokens.refresh
        if left:
            record[LEFT_IN_KEYRING] = True
        connections[connection_id] = record
        self._write_file(connections, provider)

    def _write_file(self, connections: Dict[str, Any], provider: str) -> None:
        """Replace the token file atomically (no backup copy), or remove
        it when no connection is left. The new file is created readable
        by the owner only."""
        label = PROVIDER_LABELS[provider]
        try:
            if not connections:
                try:
                    os.unlink(self.path)
                except FileNotFoundError:
                    pass
                return
            payload = {"version": TOKEN_FILE_VERSION, "connections": connections}
            # The temp file is made with mode 0600 from the start and replaces
            # the old file, so the tokens are never readable by others.
            atomic_write_text(self.path, json.dumps(payload, indent=2) + "\n")
        except OSError:
            raise TokenStoreError(
                f"could not save the {label} sign-in", provider=provider
            ) from None

    # ── Removing ───────────────────────────────────────────────────────

    def delete(
        self, provider: str, connection_id: str, *, recorded: Optional[str] = None
    ) -> bool:
        """Remove the connection's tokens from the file and the keyring.
        Other connections are not touched. Raises TokenStoreError when a
        token is still readable afterwards. Returns False when one may
        still be in the keyring: ``recorded`` (see :meth:`location`) or the
        file (see :meth:`save`) says it was put there, and the keyring
        could not be read afterwards; tell the user with
        :func:`left_in_keyring_notice`."""
        check_provider(provider)
        _check_connection(connection_id)
        with self._lock:
            data = self._read_file()
            in_file = data is not None and connection_id in data["connections"]
            expected = recorded == KEYRING and not in_file
            if data is not None and in_file:
                connections = dict(data["connections"])
                expected = LEFT_IN_KEYRING in connections[connection_id]
                if connections[connection_id].get("provider") == provider:
                    del connections[connection_id]
                    self._write_file(connections, provider)
            gone = self._keyring_delete(
                provider, connection_id, verify=True, asks=expected or not in_file
            )
            return gone or not expected

    def prune(self, provider: str, keep: Optional[str] = None) -> int:
        """Remove the provider's records in the token file under any
        connection other than ``keep`` (all of them when ``keep`` is
        None), and return how many were removed.

        Covers a connect that stopped after saving new tokens but before
        recording their connection, and tokens left by an earlier
        connection. The file belongs to this config folder, so another
        installation is never touched. Keyring entries cannot be listed
        portably and are not pruned. Raises TokenStoreError when the file
        cannot be read or written.
        """
        check_provider(provider)
        if keep is not None:
            _check_connection(keep)
        with self._lock:
            data = self._read_file()
            if data is None:
                return 0
            connections = dict(data["connections"])
            stale = [
                cid
                for cid, record in connections.items()
                if record.get("provider") == provider and cid != keep
            ]
            if not stale:
                return 0
            for cid in stale:
                del connections[cid]
            self._write_file(connections, provider)
            return len(stale)

    def _keyring_delete(
        self, provider: str, connection_id: str, *, verify: bool, asks: bool = True
    ) -> bool:
        """Remove both entries. With ``verify`` each is read back: raises
        TokenStoreError when one is still there, and returns whether every
        read worked."""
        try:
            backend = self._backend(asks=asks)
        except Exception:
            return False
        gone = True
        for kind in GIVEN_BY[provider]:
            key = key_name(provider, connection_id, kind)
            _delete_quietly(backend, key)
            if not verify:
                continue
            try:
                left = backend.get_password(KEYRING_SERVICE, key)
            except Exception as e:
                logger.debug("Keyring read-back failed (%s)", type(e).__name__)
                gone = False
                continue
            if left is not None:
                raise TokenStoreError(
                    f"could not remove the {PROVIDER_LABELS[provider]} sign-in "
                    "from the system keyring",
                    provider=provider,
                )
        return gone


def _delete_quietly(backend: Any, key: str) -> None:
    try:
        backend.delete_password(KEYRING_SERVICE, key)
    except Exception:
        # Not there (PasswordDeleteError) or not deletable; callers
        # that care read the key back.
        pass


def _valid_record(connection_id: Any, record: Any) -> bool:
    return (
        isinstance(connection_id, str)
        and _CONNECTION_ID.fullmatch(connection_id) is not None
        and isinstance(record, dict)
        and record.get("provider") in PROVIDER_LABELS
        and valid_token(record.get(ACCESS))
        and (record.get(REFRESH) is None or valid_token(record.get(REFRESH)))
    )


def _record_tokens(
    data: Dict[str, Any], provider: str, connection_id: str
) -> Optional[Tokens]:
    record = data["connections"].get(connection_id)
    if record is None or record.get("provider") != provider:
        return None
    return Tokens(record[ACCESS], record.get(REFRESH))


def _register(tokens: Tokens) -> None:
    register_secret(tokens.access)
    if tokens.refresh is not None:
        register_secret(tokens.refresh)


# ── Refreshing ──────────────────────────────────────────────────────────


@dataclass(frozen=True, repr=False)
class Grant:
    """A token endpoint's answer: new tokens, and the access token's
    lifetime in seconds when the provider said it. A grant without a
    refresh token keeps the current one."""

    tokens: Tokens
    expires_in: Optional[int] = None

    def __repr__(self) -> str:
        return f"Grant({self.tokens!r}, expires_in={self.expires_in!r})"


class _Shared:
    """Refresh state of one connection, shared by every
    :class:`RefreshingTokens` for it in this process. Holds no token."""

    __slots__ = ("lock", "expires_at", "generation")

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.expires_at: Optional[float] = None
        # Counts the refreshes made in this process.
        self.generation = 0


_shared_states: Dict[Tuple[str, str, str], _Shared] = {}
_shared_states_guard = threading.Lock()


def _shared_state(store: TokenStore, provider: str, connection_id: str) -> _Shared:
    key = (store.key, provider, connection_id)
    with _shared_states_guard:
        if key not in _shared_states:
            _shared_states[key] = _Shared()
        return _shared_states[key]


class RefreshingTokens:
    """The access token of one connection, refreshed when it is due.

    ``refresh(refresh_token, budget)`` asks the provider for a
    :class:`Grant` and raises a TrackerError when it cannot. A refresh
    happens when ``expires_at`` (Unix seconds; None for unknown) is less
    than ``margin`` seconds away, or when the provider rejected the
    access token (:meth:`refresh_after_rejection`).

    All instances for the same config folder, provider and connection
    share one lock, so concurrent callers make one refresh and the others
    use its result. The new tokens are saved and read back before any
    caller gets them. A failed refresh request leaves the stored tokens
    as they were.

    When saving the new tokens fails, :class:`TokenStoreError` is raised
    and the new tokens are neither used nor kept in memory. The stored
    sign-in may then no longer be accepted (the provider may have
    retired the previous refresh token), so a later "connect again" is
    expected. ``expires_at`` is unchanged, so the next call tries one
    refresh with what is stored.

    ``on_refresh(expires_at, location)`` is called after each successful
    refresh, for the caller to record in state.
    """

    def __init__(
        self,
        store: TokenStore,
        provider: str,
        connection_id: str,
        refresh: Callable[[str, Any], Grant],
        *,
        expires_at: Optional[float] = None,
        on_refresh: Optional[Callable[[Optional[float], str], None]] = None,
        clock: Callable[[], float] = time.time,
        margin: float = REFRESH_MARGIN,
    ):
        check_provider(provider)
        _check_connection(connection_id)
        if not callable(refresh):
            raise ValueError("refresh must be callable")
        if expires_at is not None and not (
            isinstance(expires_at, (int, float))
            and not isinstance(expires_at, bool)
            and math.isfinite(expires_at)
        ):
            raise ValueError("expires_at must be a Unix time")
        if not (math.isfinite(margin) and margin >= 0):
            raise ValueError("margin must be a number of at least 0")
        self.provider = provider
        self.connection_id = connection_id
        self._store = store
        self._refresh_call = refresh
        self._on_refresh = on_refresh
        self._clock = clock
        self._margin = float(margin)
        self._label = PROVIDER_LABELS[provider]
        self._shared = _shared_state(store, provider, connection_id)
        with self._shared.lock:
            if self._shared.generation == 0 and expires_at is not None:
                self._shared.expires_at = float(expires_at)
        self._tokens: Optional[Tokens] = None
        self._generation = -1

    def __repr__(self) -> str:
        return f"RefreshingTokens({self.provider!r})"

    @property
    def expires_at(self) -> Optional[float]:
        """When the current access token expires, as far as known."""
        return self._shared.expires_at

    def access_token(self, *, budget: Any = None) -> str:
        """The access token to send, refreshed first when it is due."""
        if self._due():
            return self._refresh(budget, rejected=None)
        return self._current().access

    def refresh_after_rejection(self, rejected: str, *, budget: Any = None) -> str:
        """A new access token after the provider rejected ``rejected``.
        When another caller has already replaced it, that token is
        returned without another refresh."""
        if not isinstance(rejected, str):
            raise ValueError("rejected must be the access token that was sent")
        return self._refresh(budget, rejected=rejected)

    def _due(self) -> bool:
        expires_at = self._shared.expires_at
        return expires_at is not None and self._clock() >= expires_at - self._margin

    def _load(self) -> Tokens:
        found = self._store.load(self.provider, self.connection_id)
        if found is None:
            raise AuthRequired(
                f"the {self._label} sign-in is missing; connect again",
                provider=self.provider,
            )
        return found

    def _current(self) -> Tokens:
        generation = self._shared.generation
        if self._tokens is None or self._generation != generation:
            self._tokens = self._load()
            self._generation = generation
        return self._tokens

    def _refresh(self, budget: Any, *, rejected: Optional[str]) -> str:
        shared = self._shared
        with shared.lock:
            current = self._load()
            if rejected is not None:
                if not hmac.compare_digest(current.access.encode(), rejected.encode()):
                    # Already replaced by another caller.
                    self._tokens, self._generation = current, shared.generation
                    return current.access
            elif not self._due():
                self._tokens, self._generation = current, shared.generation
                return current.access
            if current.refresh is None:
                raise AuthRequired(
                    f"{self._label} no longer accepts the sign-in; connect again",
                    provider=self.provider,
                )
            grant = self._refresh_call(current.refresh, budget)
            if not isinstance(grant, Grant):
                raise TypeError("refresh must return a Grant")
            new = grant.tokens
            if new.refresh is None:
                new = Tokens(new.access, current.refresh)
            unsaved = TokenStoreError(
                f"could not save the new {self._label} sign-in; "
                "you may need to connect again",
                provider=self.provider,
            )
            try:
                location = self._store.save(
                    self.provider, self.connection_id, new, recorded=KEYRING
                )
                kept = self._store.load(self.provider, self.connection_id)
            except TokenStoreError:
                raise unsaved from None
            if kept != new:
                raise unsaved
            expires_at = (
                None if grant.expires_in is None else self._clock() + grant.expires_in
            )
            shared.expires_at = expires_at
            shared.generation += 1
            self._tokens, self._generation = new, shared.generation
            if self._on_refresh is not None:
                try:
                    self._on_refresh(expires_at, location)
                except Exception as e:
                    logger.warning(
                        "Recording the %s sign-in refresh failed (%s)",
                        self._label,
                        type(e).__name__,
                    )
            return new.access
