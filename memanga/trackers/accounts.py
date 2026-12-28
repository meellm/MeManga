"""Tracker connections of one config folder: connect, disconnect, status.

Shared by the CLI and the desktop app; nothing here prints or prompts.
A front end gets tokens from the provider (see
:mod:`memanga.trackers.auth`), then:

1. :func:`verify` asks the provider who the tokens belong to. One
   request, nothing written.
2. :func:`plan_connect` compares that account with the connected one:
   ``new``, ``same`` or ``switch``. Nothing written.
3. The front end asks before a ``switch``.
4. :func:`commit_connect` stores the tokens and the account.

Until step 4 nothing in the config folder or the keyring changes, so a
sign-in that is cancelled, refused or fails leaves the previous
connection exactly as usable as before. Step 4 stores the new tokens
under a new connection id first, then records the connection, and only
then removes the previous tokens; a failure part way never leaves a
connection marked ``ok`` without its tokens. :func:`disconnect` removes
tokens first, then the connection, then (when asked) the series links.

The caller holds the config folder lock for :func:`commit_connect` and
:func:`disconnect`. :func:`status` reads only: no lock, no request, no
refresh and no write, not even to repair what it finds.
"""

from __future__ import annotations

import logging
import math
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import auth
from .model import (
    ANILIST,
    DEFAULT_MAL_REDIRECT_URI,
    MAL,
    PROVIDER_LABELS,
    PROVIDERS,
    Account,
    AuthRequired,
    TrackerError,
    check_provider,
    manga_bindings,
    remove_binding,
)
from .tokens import (
    TOKEN_FILE_NAME,
    left_in_keyring_notice,
    Tokens,
    TokenStore,
    TokenStoreError,
    valid_connection_id,
)

logger = logging.getLogger(__name__)

# Client IDs shipped with MeManga, used when the config sets none. Empty:
# every user registers a client of their own.
BUILT_IN_CLIENT_IDS = {ANILIST: "", MAL: ""}

# An AniList sign-in this close to its expiry is reported.
EXPIRY_WARNING_DAYS = 14

# auth_state values.
OK = "ok"
REAUTH_REQUIRED = "reauth_required"
UNKNOWN = "unknown"
# Why a connection needs attention, when it is local.
NOT_FOUND = "sign-in not found"
STORE_UNAVAILABLE = "token store unavailable"
CHECK_STORE = (
    "make sure that the system keyring is unlocked and that "
    f"{TOKEN_FILE_NAME}, if there is one, can be read"
)

# What a connect does to the current connection.
NEW = "new"
SAME = "same"
SWITCH = "switch"


class ConnectConflict(TrackerError):
    """The connection changed between planning and storing a connect."""


class DisconnectFailed(TrackerError):
    """The stored sign-in could not be removed; nothing else changed."""


# ── Settings ────────────────────────────────────────────────────────────


def client_id_for(config: Any, provider: str) -> str:
    """The client ID to use: ``trackers.<provider>.client_id``, else the
    built-in one (empty unless MeManga ships one)."""
    check_provider(provider)
    value = config.get(f"trackers.{provider}.client_id", "")
    if isinstance(value, str) and value:
        return value
    return BUILT_IN_CLIENT_IDS[provider]


def mal_redirect_uri(config: Any) -> str:
    """``trackers.mal.redirect_uri``, else the default to register."""
    value = config.get("trackers.mal.redirect_uri", "")
    return value if isinstance(value, str) and value else DEFAULT_MAL_REDIRECT_URI


def bound_titles(config: Any, provider: str) -> List[str]:
    """Titles of the series linked to ``provider``."""
    check_provider(provider)
    titles = []
    for entry in config.get("manga", []) or []:
        if isinstance(entry, dict) and provider in manga_bindings(entry):
            title = entry.get("title")
            if isinstance(title, str):
                titles.append(title)
    return titles


# ── Connect ─────────────────────────────────────────────────────────────


@dataclass(frozen=True, repr=False)
class Verified:
    """Tokens the provider accepted, and whose they are. ``expires_at``
    is when the access token expires (Unix seconds), when known."""

    provider: str
    account: Account
    tokens: Tokens
    expires_at: Optional[int] = None

    def __repr__(self) -> str:
        return f"Verified({self.provider!r})"


class _FixedTokens:
    """The access token being checked, never refreshed."""

    def __init__(self, access: str):
        self._access = access

    def __repr__(self) -> str:
        return "_FixedTokens()"

    def access_token(self, *, budget: Any = None) -> str:
        return self._access

    def refresh_after_rejection(self, rejected: str, *, budget: Any = None) -> str:
        raise AuthRequired(
            "MyAnimeList rejected this sign-in. Start again.", provider=MAL
        )


def verify(
    provider: str,
    tokens: Tokens,
    *,
    expires_at: Optional[float] = None,
    transport: Any = None,
    budget: Any = None,
) -> Verified:
    """Ask the provider whose ``tokens`` these are. One request; the
    tokens are used in memory only and nothing is stored or refreshed.

    The account's id and name come from the provider's answer alone.
    AniList's expiry is read from the token (display only); MyAnimeList's
    is ``expires_at``, from the token answer. Raises AuthRequired when
    the provider rejects the tokens, or another TrackerError.
    """
    check_provider(provider)
    if not isinstance(tokens, Tokens):
        raise ValueError("tokens must be Tokens")
    if provider == ANILIST:
        from .anilist import AniListClient

        try:
            account = AniListClient(tokens.access, transport=transport).viewer(
                budget=budget
            )
        except AuthRequired:
            raise AuthRequired(
                "AniList rejected this token. Get a new one and try again.",
                provider=ANILIST,
            ) from None
        subject = auth.token_subject(tokens.access)
        if subject is not None and subject != str(account.id):
            logger.debug("The AniList token names another account than Viewer")
        return Verified(
            ANILIST, account, tokens, auth.anilist_token_expiry(tokens.access)
        )
    from .mal import MalClient

    account = MalClient(_FixedTokens(tokens.access), transport=transport).user(
        budget=budget
    )
    return Verified(MAL, account, tokens, _unix(expires_at))


@dataclass(frozen=True)
class ConnectPlan:
    """What :func:`commit_connect` will do: ``kind`` is ``new``, ``same``
    or ``switch``. For a switch, ``old_name`` is the connected account's
    name, ``snapshots`` the series whose sync details are rebuilt and
    ``pending`` the queued updates that are dropped."""

    provider: str
    kind: str
    new_name: str
    old_name: Optional[str] = None
    snapshots: int = 0
    pending: int = 0
    _block: Optional[Dict[str, Any]] = field(default=None, repr=False, compare=False)


def plan_connect(state: Any, provider: str, account: Account) -> ConnectPlan:
    """Compare ``account`` with the connected one. Reads only."""
    check_provider(provider)
    block = state.trackers.get_account(provider)
    if block is None or not valid_connection_id(block.get("connection_id")):
        # No connection, or one whose tokens could never have been
        # stored: nothing usable to keep or to ask about.
        return ConnectPlan(provider, NEW, account.name, _block=block)
    if block["account"].get("id") == account.id:
        return ConnectPlan(provider, SAME, account.name, _block=block)
    old_name = block["account"].get("name")
    return ConnectPlan(
        provider,
        SWITCH,
        account.name,
        old_name if isinstance(old_name, str) else None,
        state.trackers.count_snapshots(provider),
        state.trackers.count_pending(provider),
        _block=block,
    )


@dataclass(frozen=True)
class ConnectResult:
    """``kind`` as planned; ``token_store`` is ``keyring`` or ``file``
    (``token_file`` is then where); ``warnings`` are things that did not
    stop the connect."""

    kind: str
    token_store: str
    token_file: Path
    warnings: Tuple[str, ...] = ()


def commit_connect(
    config_dir: Any,
    state: Any,
    provider: str,
    verified: Verified,
    plan: ConnectPlan,
    *,
    token_store: Optional[TokenStore] = None,
) -> ConnectResult:
    """Store ``verified`` as the provider's connection, as ``plan`` says.

    ``new`` / ``switch``: the tokens are saved under a new connection id,
    then the connection is recorded (the previous account's snapshots
    dropped) in one state save; only then are the previous tokens
    deleted and stale records pruned from the token file. A failure in
    the first two steps removes the new tokens again (best effort) and
    leaves the previous connection as it was. ``same``: the tokens
    replace the current ones under the same id (nothing is deleted
    first), then the block is updated; its id, time and snapshots stay.

    Raises ConnectConflict, without writing, when the connection is no
    longer the one ``plan`` saw; TokenStoreError when the tokens could
    not be stored; whatever the state save raises.
    """
    check_provider(provider)
    if verified.provider != provider or plan.provider != provider:
        raise ValueError("the sign-in is for another tracker")
    if plan.kind not in (NEW, SAME, SWITCH):
        raise ValueError("not a connect plan")
    label = PROVIDER_LABELS[provider]
    if state.trackers.get_account(provider) != plan._block:
        raise ConnectConflict(
            f"The {label} connection changed during the sign-in. Nothing was "
            "changed; start again.",
            provider=provider,
        )
    store = token_store if token_store is not None else TokenStore(config_dir)
    account = verified.account
    details = {"auth_state": OK, "expires_at": verified.expires_at}

    if plan.kind == SAME:
        assert plan._block is not None
        connection_id = plan._block["connection_id"]
        location = store.save(
            provider,
            connection_id,
            verified.tokens,
            recorded=plan._block.get("token_store"),
        )
        state.trackers.connect_account(
            provider, account.id, account.name, token_store=location, **details
        )
        return ConnectResult(SAME, location, store.path)

    connection_id = secrets.token_hex(16)
    try:
        location = store.save(provider, connection_id, verified.tokens)
    except BaseException:
        _forget(store, provider, connection_id)
        raise
    try:
        created = state.trackers.connect_account(
            provider,
            account.id,
            account.name,
            connection_id=connection_id,
            token_store=location,
            **details,
        )
    except BaseException:
        _forget(store, provider, connection_id)
        raise
    if not created:  # pragma: no cover - ruled out by the plan check
        raise ConnectConflict(
            f"The {label} connection changed during the sign-in.", provider=provider
        )
    warnings: List[str] = []
    if plan.kind == SWITCH and plan._block is not None:
        try:
            old = plan._block["connection_id"]
            if not store.delete(provider, old, recorded=plan._block.get("token_store")):
                warnings.append(left_in_keyring_notice(provider, old))
        except (TokenStoreError, ValueError):
            warnings.append(
                f"The previous {label} sign-in could not be removed from the keyring."
            )
    try:
        store.prune(provider, keep=connection_id)
    except TokenStoreError:
        warnings.append(
            f"An unused {label} sign-in could not be removed from {TOKEN_FILE_NAME}."
        )
    return ConnectResult(plan.kind, location, store.path, tuple(warnings))


def mark_reauth_required(
    state: Any, provider: str, connection_id: str, *, save: bool = True
) -> bool:
    """Record that the provider no longer accepts the sign-in of the
    connection ``connection_id``, when that is still the connection.
    Saves the state unless ``save`` is False (the caller saves). Returns
    whether it was recorded. A failed save is logged, not raised: the
    sign-in error is what the user needs to see."""
    check_provider(provider)
    block = state.trackers.get_account(provider)
    if block is None or block.get("connection_id") != connection_id:
        return False
    try:
        state.trackers.update_account(provider, auth_state=REAUTH_REQUIRED)
        if save:
            state.save()
    except Exception as e:
        logger.debug("Could not record the sign-in state (%s)", type(e).__name__)
        return False
    return True


def _forget(store: TokenStore, provider: str, connection_id: str) -> None:
    """Best effort: remove tokens saved for a connect that did not finish."""
    try:
        store.delete(provider, connection_id)
    except Exception as e:
        logger.debug("Could not remove an unfinished sign-in (%s)", type(e).__name__)


# ── Disconnect ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class DisconnectResult:
    """``connected``: there was a connection. ``snapshots``: series whose
    sync details were dropped; ``pending`` how many of them had a queued
    update. ``links``: series linked to the provider; ``links_removed``
    says whether they were unlinked. ``warnings``: what the user should
    know, such as a sign-in that may still be in the keyring."""

    connected: bool
    snapshots: int
    links: int
    links_removed: bool
    pending: int = 0
    warnings: Tuple[str, ...] = ()


def disconnect(
    config: Any,
    state: Any,
    provider: str,
    *,
    forget_links: bool = False,
    token_store: Optional[TokenStore] = None,
) -> DisconnectResult:
    """Forget the provider's connection in this config folder.

    In order: the tokens (keyring and token file, plus any stale token
    file records of the provider), then the account block and snapshots
    (one state save), then, with ``forget_links``, every series link to
    the provider (one config save). No request is made; access stays
    granted at the provider until the user revokes it there.

    Raises DisconnectFailed, having changed nothing else, when the tokens
    could not be removed; running it again finishes the job. A keyring
    that cannot be opened does not stop it: ``warnings`` then says that the
    sign-in may still be in there.
    """
    check_provider(provider)
    label = PROVIDER_LABELS[provider]
    store = token_store if token_store is not None else TokenStore(state.config_dir)
    block = state.trackers.get_account(provider)
    warnings: List[str] = []
    if block is not None:
        try:
            connection_id = block.get("connection_id")
            if valid_connection_id(connection_id) and not store.delete(
                provider, connection_id, recorded=block.get("token_store")
            ):
                warnings.append(left_in_keyring_notice(provider, connection_id))
            store.prune(provider)
        except TokenStoreError:
            raise DisconnectFailed(
                f"Could not remove the saved {label} sign-in. Nothing else was changed.",
                provider=provider,
            ) from None
    else:
        try:
            store.prune(provider)
        except TokenStoreError as e:
            logger.debug("Could not prune the token file (%s)", type(e).__name__)
    pending = state.trackers.count_pending(provider)
    snapshots = state.trackers.disconnect(provider)
    titles = bound_titles(config, provider)
    if forget_links and titles:

        def unlink(entry: Dict[str, Any]) -> bool:
            remove_binding(entry, provider)
            return False  # saved once below

        for title in titles:
            config.update_manga(title, unlink)
        config.save()
    return DisconnectResult(
        block is not None,
        snapshots,
        len(titles),
        forget_links,
        pending,
        tuple(warnings),
    )


# ── Status ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ProviderStatus:
    """One provider's connection as stored in this config folder.

    ``auth_state`` is computed: ``reauth_required`` when the sign-in is
    missing or the connection says so, ``unknown`` when the token store
    cannot be read, else ``ok``. ``token_store`` is where the tokens are
    found, not what the connection recorded. ``expires_at`` is the
    AniList sign-in's expiry; ``access_expires_at`` MyAnimeList's current
    access token's, which renews by itself. ``days_left`` is for
    ``expires_at``.
    """

    provider: str
    connected: bool
    client_id_set: bool
    bound: int
    account: Optional[str] = None
    auth_state: Optional[str] = None
    reason: Optional[str] = None
    token_store: Optional[str] = None
    expires_at: Optional[int] = None
    access_expires_at: Optional[int] = None
    days_left: Optional[int] = None

    @property
    def label(self) -> str:
        return PROVIDER_LABELS[self.provider]

    @property
    def needs_attention(self) -> bool:
        """Connected, but the user should connect again (soon)."""
        if not self.connected:
            return False
        if self.auth_state != OK:
            return True
        return self.days_left is not None and self.days_left < EXPIRY_WARNING_DAYS


def status(
    config: Any,
    state: Any,
    token_store: Optional[TokenStore] = None,
    *,
    now: Optional[float] = None,
) -> List[ProviderStatus]:
    """Every provider's connection, in provider order. Reads only: the
    state and :meth:`TokenStore.location`; no lock, request, refresh or
    write. A missing sign-in is reported, never repaired."""
    store = token_store if token_store is not None else TokenStore(state.config_dir)
    now = time.time() if now is None else now
    rows = []
    for provider in PROVIDERS:
        client_id_set = bool(client_id_for(config, provider))
        bound = len(bound_titles(config, provider))
        block = state.trackers.get_account(provider)
        if block is None:
            rows.append(ProviderStatus(provider, False, client_id_set, bound))
            continue
        name = block["account"].get("name")
        auth_state, reason, location = _auth_state(store, provider, block)
        expiry = _unix(block.get("expires_at"))
        expires_at = expiry if provider == ANILIST else None
        days_left = (
            None if expires_at is None else math.floor((expires_at - now) / 86400)
        )
        rows.append(
            ProviderStatus(
                provider,
                True,
                client_id_set,
                bound,
                account=name if isinstance(name, str) else None,
                auth_state=auth_state,
                reason=reason,
                token_store=location,
                expires_at=expires_at,
                access_expires_at=expiry if provider == MAL else None,
                days_left=days_left,
            )
        )
    return rows


def _auth_state(
    store: TokenStore, provider: str, block: Dict[str, Any]
) -> Tuple[str, Optional[str], Optional[str]]:
    connection_id = block.get("connection_id")
    if not valid_connection_id(connection_id):
        return REAUTH_REQUIRED, NOT_FOUND, None
    try:
        location = store.location(
            provider, connection_id, recorded=block.get("token_store")
        )
    except TokenStoreError:
        return UNKNOWN, STORE_UNAVAILABLE, None
    if location is None:
        return REAUTH_REQUIRED, NOT_FOUND, None
    if block.get("auth_state") == REAUTH_REQUIRED:
        return REAUTH_REQUIRED, None, location
    return OK, None, location


def _unix(value: Any) -> Optional[int]:
    """``value`` as whole Unix seconds, or None when it is not a time."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not 0 < value < 2**53:
        return None
    return int(value)


def iso_time(value: Optional[int]) -> Optional[str]:
    """Unix seconds as an ISO 8601 UTC time, for output."""
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None
