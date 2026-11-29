"""Tracker state: connected accounts and per-series remote snapshots.

Layout in state.json::

    "trackers": {"anilist": {"account": {"id": 1, "name": "..."},
                             "connection_id": "...", "connected_at": "...",
                             ...}}
    "manga": {"Title": {"tracker_sync": {"anilist": {"media_id": 1,
                                                     "remote_status": "...",
                                                     "connection_id": "...",
                                                     ...}}}}

The account block is top-level, so it is never part of an export (which
holds only ``manga``). A snapshot records what the provider's list said
about a series; it lives under the series so rename and remove carry or
drop it. Snapshots name their connection by an opaque random
``connection_id``, never by the account id, so an export made by any
version holds no account identifier. Tokens are never stored here.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional, Tuple, TypeGuard

from ..trackers.model import (
    SNAPSHOT_FIELDS,
    check_provider,
    entry_from_record,
    remote_id,
)
from ._base import StateDomain, snapshot

ACCOUNTS_KEY = "trackers"
SNAPSHOTS_KEY = "tracker_sync"

# Account block fields owned by connect_account; update_account leaves
# them alone.
_IDENTITY_FIELDS = frozenset({"account", "connection_id", "connected_at"})
# 128 random bits as hex, as made here (and expected by the token store).
_CONNECTION_ID = re.compile(r"[0-9a-f]{32}")


class TrackerStore(StateDomain):
    """Connected tracker accounts and what each bound series looked like
    on the provider's list when it was last fetched."""

    __slots__ = ()

    # ── Accounts ───────────────────────────────────────────────────────

    def get_account(self, provider: str) -> Optional[Dict[str, Any]]:
        """The account block of ``provider``, or None when not connected."""
        check_provider(provider)
        with self._backend._locked() as data:
            block = _accounts(data).get(provider)
            return snapshot(block) if _is_account(block) else None

    def connect_account(
        self,
        provider: str,
        account_id: int,
        name: str,
        *,
        connection_id: Optional[str] = None,
        **details: Any,
    ) -> bool:
        """Record the account ``provider`` is now connected to, and save.

        The same account keeps its connection, so its snapshots stay
        valid. Another account (or the first one, or a block whose
        ``connection_id`` is not one made here) gets a new
        ``connection_id``, and the provider's snapshots, which describe
        the previous account's list, are dropped. Returns True in that
        case. ``details`` are extra non-secret fields of the block.

        ``connection_id`` is the id to give a new connection, so that its
        tokens can be stored before the block that names them; it is not
        used when the account stays the same. When the save raises, the
        previous block and snapshots are put back in memory and the error
        is raised.
        """
        check_provider(provider)
        if remote_id(account_id) is None:
            raise ValueError("account id must be a positive whole number")
        if not isinstance(name, str):
            raise ValueError("account name must be text")
        if _IDENTITY_FIELDS & set(details):
            raise ValueError("account identity fields are set by connect_account")
        if connection_id is not None and not _valid_id(connection_id):
            raise ValueError("not a connection id")
        with self._backend._locked() as data:
            had_accounts = ACCOUNTS_KEY in data
            previous = snapshot(data.get(ACCOUNTS_KEY))
            dropped: List[Tuple[Dict[str, Any], Any]] = []
            try:
                accounts = data.get(ACCOUNTS_KEY)
                if not isinstance(accounts, dict):
                    accounts = data[ACCOUNTS_KEY] = {}
                old = accounts.get(provider)
                block: Dict[str, Any]
                if (
                    _is_account(old)
                    and old["account"].get("id") == account_id
                    and _valid_id(old["connection_id"])
                ):
                    same = True
                    block = old
                else:
                    same = False
                    block = {
                        "connection_id": connection_id or secrets.token_hex(16),
                        "connected_at": datetime.now().isoformat(),
                    }
                    _drop_snapshots(data, provider, dropped)
                block["account"] = {"id": account_id, "name": name}
                block.update(snapshot(details))
                accounts[provider] = block
                self._backend.save()
            except BaseException:
                if had_accounts:
                    data[ACCOUNTS_KEY] = previous
                else:
                    data.pop(ACCOUNTS_KEY, None)
                for entry, record in dropped:
                    records = entry.get(SNAPSHOTS_KEY)
                    if not isinstance(records, dict):
                        records = entry[SNAPSHOTS_KEY] = {}
                    records[provider] = record
                raise
            return not same

    def update_account(self, provider: str, **fields: Any) -> bool:
        """Set non-identity fields of the account block (for example
        ``auth_state``). Returns False when ``provider`` is not connected.
        A field set to None is removed. Marks the state dirty."""
        check_provider(provider)
        if _IDENTITY_FIELDS & set(fields):
            raise ValueError("account identity fields are set by connect_account")
        with self._backend._locked() as data:
            block = _accounts(data).get(provider)
            if not _is_account(block):
                return False
            for key, value in fields.items():
                if value is None:
                    block.pop(key, None)
                else:
                    block[key] = snapshot(value)
            self._backend._mark_dirty()
            return True

    def disconnect(self, provider: str) -> int:
        """Forget the account of ``provider`` and every snapshot of it,
        and save. Series links in the config are not touched. Returns the
        number of snapshots dropped."""
        check_provider(provider)
        with self._backend._locked() as data:
            accounts = _accounts(data)
            had_account = accounts.pop(provider, None) is not None
            if isinstance(data.get(ACCOUNTS_KEY), dict) and not accounts:
                del data[ACCOUNTS_KEY]
            dropped = _drop_snapshots(data, provider)
            if had_account or dropped:
                self._backend.save()
            return dropped

    # ── Snapshots ──────────────────────────────────────────────────────

    def get_snapshot(self, manga_title: str, provider: str) -> Optional[Dict[str, Any]]:
        """The snapshot of a series on ``provider``, or None.

        Only a snapshot of the current connection counts: one made for
        another account, or before a reconnect to another account, or
        one that is malformed, reads as missing.
        """
        check_provider(provider)
        with self._backend._locked() as data:
            record = _snapshots(data, manga_title).get(provider)
            if not _is_current(data, provider, record):
                return None
            return snapshot(record)

    def set_snapshot(
        self, manga_title: str, provider: str, record: Mapping[str, Any]
    ) -> bool:
        """Store what the provider's list says about a series.

        ``record`` is a :func:`memanga.trackers.model.snapshot_record`.
        It is stamped with the current connection; returns False (and
        stores nothing) when ``provider`` is not connected. Other fields
        already kept for the same entry, such as a pending update, stay.
        Marks the state dirty.
        """
        check_provider(provider)
        if (
            not isinstance(record, Mapping)
            or entry_from_record(provider, record) is None
        ):
            raise ValueError("not a tracker snapshot")
        with self._backend._locked() as data:
            block = _accounts(data).get(provider)
            if not _is_account(block):
                return False
            connection = block["connection_id"]
            self._backend._ensure_manga_entry(manga_title)
            entry = data["manga"][manga_title]
            records = entry.get(SNAPSHOTS_KEY)
            if not isinstance(records, dict):
                records = entry[SNAPSHOTS_KEY] = {}
            old = records.get(provider)
            kept: Dict[str, Any] = {}
            if _is_current(data, provider, old) and old.get("media_id") == record.get(
                "media_id"
            ):
                kept = {k: v for k, v in old.items() if k not in SNAPSHOT_FIELDS}
            new = {**kept, **{k: snapshot(record.get(k)) for k in SNAPSHOT_FIELDS}}
            new["connection_id"] = connection
            records[provider] = new
            self._backend._mark_dirty()
            return True

    def clear_snapshot(self, manga_title: str, provider: str) -> bool:
        """Drop the snapshot of a series on ``provider`` (for example after
        unlinking it). Returns whether one was there. Marks the state
        dirty."""
        check_provider(provider)
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title)
            records = entry.get(SNAPSHOTS_KEY) if isinstance(entry, dict) else None
            if not isinstance(records, dict) or provider not in records:
                return False
            del records[provider]
            if not records:
                del entry[SNAPSHOTS_KEY]
            self._backend._mark_dirty()
            return True

    def titles_with_snapshots(self, provider: str) -> List[str]:
        """Titles holding a current snapshot on ``provider``."""
        check_provider(provider)
        with self._backend._locked() as data:
            return [
                title
                for title in data.get("manga", {})
                if _is_current(data, provider, _snapshots(data, title).get(provider))
            ]


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) and _CONNECTION_ID.fullmatch(value) is not None


def _accounts(data: Dict[str, Any]) -> Dict[str, Any]:
    accounts = data.get(ACCOUNTS_KEY)
    return accounts if isinstance(accounts, dict) else {}


def _is_account(block: Any) -> TypeGuard[Dict[str, Any]]:
    return (
        isinstance(block, dict)
        and isinstance(block.get("account"), dict)
        and isinstance(block.get("connection_id"), str)
    )


def _snapshots(data: Dict[str, Any], manga_title: str) -> Dict[str, Any]:
    entry = data.get("manga", {}).get(manga_title)
    records = entry.get(SNAPSHOTS_KEY) if isinstance(entry, dict) else None
    return records if isinstance(records, dict) else {}


def _is_current(data: Dict[str, Any], provider: str, record: Any) -> bool:
    block = _accounts(data).get(provider)
    return (
        _is_account(block)
        and isinstance(record, dict)
        and record.get("connection_id") == block["connection_id"]
        and entry_from_record(provider, record) is not None
    )


def _drop_snapshots(
    data: Dict[str, Any],
    provider: str,
    removed: Optional[List[Tuple[Dict[str, Any], Any]]] = None,
) -> int:
    """Remove every snapshot of ``provider``. Caller holds the lock.
    ``removed`` collects ``(manga entry, record)`` to put them back."""
    dropped = 0
    for entry in data.get("manga", {}).values():
        records = entry.get(SNAPSHOTS_KEY) if isinstance(entry, dict) else None
        if isinstance(records, dict) and provider in records:
            if removed is not None:
                removed.append((entry, records[provider]))
            del records[provider]
            dropped += 1
            if not records:
                del entry[SNAPSHOTS_KEY]
    return dropped
