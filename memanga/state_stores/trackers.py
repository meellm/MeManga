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

A record may also hold ``pending``: a mark that the series' progress is to
be sent to the tracker, with its retry bookkeeping and never a progress
value (the value sent is worked out when it is sent). A mark can exist
before any snapshot (a series not fetched yet), as a record holding only
``connection_id``, ``media_id`` and ``pending``. Stored errors are codes
from a closed set; no provider text is kept. The account block may hold
the provider's back-off (``backoff_until``, ``backoff_kind``,
``backoff_step``), set through :meth:`TrackerStore.update_account`, and
``not_on_list``: the linked series a whole read of the list did not find,
as ``{"media id": "time of the read"}``. A snapshot of the series, or
unlinking it, removes it there.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple, TypeGuard

from ..trackers.model import (
    SNAPSHOT_FIELDS,
    check_provider,
    entry_from_record,
    remote_id,
)
from ._base import StateDomain, snapshot

ACCOUNTS_KEY = "trackers"
SNAPSHOTS_KEY = "tracker_sync"
PENDING_KEY = "pending"
NOT_ON_LIST_KEY = "not_on_list"

# What a record is for the linked series (record_state).
RECORD_NONE = "none"
RECORD_SNAPSHOT = "snapshot"
RECORD_DAMAGED = "damaged"

# Mark states and the stored error codes (a closed set).
MARK_PENDING = "pending"
MARK_RETRYING = "retrying"
MARK_NEEDS_ATTENTION = "needs_attention"
MARK_FAILED = "failed"
MARK_STATES = (MARK_PENDING, MARK_RETRYING, MARK_NEEDS_ATTENTION, MARK_FAILED)
MARK_ERRORS = ("unreachable", "refused", "out_of_range", "not_on_list")
# Keys a record may hold without being a snapshot.
_MARK_ONLY_KEYS = frozenset({"connection_id", "media_id", PENDING_KEY})
_PENDING_KEYS = frozenset(
    {"since", "state", "attempts", "next_attempt_at", "last_error"}
)
# Retry counts above this are not counts MeManga made.
_MAX_ATTEMPTS = 1000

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
            # Sync bookkeeping (a pending mark) stays with the same
            # connection and series, whether or not the old record was a
            # valid snapshot (a mark set before any fetch, or a damaged one).
            if (
                isinstance(old, dict)
                and old.get("connection_id") == connection
                and old.get("media_id") == record.get("media_id")
            ):
                kept = {k: v for k, v in old.items() if k not in SNAPSHOT_FIELDS}
            new = {**kept, **{k: snapshot(record.get(k)) for k in SNAPSHOT_FIELDS}}
            new["connection_id"] = connection
            records[provider] = new
            _forget_absence(block, new["media_id"])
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

    def count_snapshots(self, provider: str) -> int:
        """How many series hold any record on ``provider``: the number a
        disconnect or an account switch drops. Unlike
        :meth:`titles_with_snapshots` it also counts a record of another
        connection, a damaged one and one with only a pending mark."""
        check_provider(provider)
        with self._backend._locked() as data:
            return sum(
                1
                for entry in data.get("manga", {}).values()
                if isinstance(entry, dict)
                and isinstance(entry.get(SNAPSHOTS_KEY), dict)
                and provider in entry[SNAPSHOTS_KEY]
            )

    def set_not_on_list(
        self, provider: str, missing: Iterable[int], keep: Iterable[int], when: str
    ) -> bool:
        """Note that a whole read of the list at ``when`` (an ISO time with
        a zone) did not hold the series ``missing``. What was noted for a
        series not in ``keep`` is dropped. Returns whether that changed
        anything, and then marks the state dirty; an account that is not
        connected stores nothing."""
        check_provider(provider)
        if _iso(when) is None:
            raise ValueError("when must be an ISO time with a zone")
        with self._backend._locked() as data:
            block = _accounts(data).get(provider)
            if not _is_account(block):
                return False
            kept = {str(media_id) for media_id in keep}
            noted = {k: v for k, v in _absences(block).items() if k in kept}
            noted.update((str(media_id), when) for media_id in missing)
            if noted == block.get(NOT_ON_LIST_KEY, {}):
                return False
            if noted:
                block[NOT_ON_LIST_KEY] = noted
            else:
                block.pop(NOT_ON_LIST_KEY, None)
            self._backend._mark_dirty()
            return True

    def not_on_list_at(self, provider: str, media_id: int) -> Optional[str]:
        """When a read of the list last did not find the series, as an ISO
        time, or None. Anything malformed reads as missing."""
        check_provider(provider)
        with self._backend._locked() as data:
            block = _accounts(data).get(provider)
            if not _is_account(block):
                return None
            return _iso(_absences(block).get(str(media_id)))

    def clear_not_on_list(self, provider: str, media_id: int) -> None:
        """Forget that the series was not on the list (for example after
        unlinking it). Marks the state dirty."""
        check_provider(provider)
        with self._backend._locked() as data:
            block = _accounts(data).get(provider)
            if _is_account(block) and _forget_absence(block, media_id):
                self._backend._mark_dirty()

    # ── Pending marks ──────────────────────────────────────────────────

    def record_state(self, manga_title: str, provider: str, media_id: int) -> str:
        """What the stored record of a series on ``provider`` is for the
        linked ``media_id``:

        - ``none``: no record, a record of another connection or another
          series, or a mark with no snapshot;
        - ``snapshot``: a valid snapshot of this connection and series;
        - ``damaged``: a record of this connection and series whose
          snapshot fields do not validate.
        """
        check_provider(provider)
        with self._backend._locked() as data:
            record = _snapshots(data, manga_title).get(provider)
            if not _is_mine(data, provider, record, media_id):
                return RECORD_NONE
            assert isinstance(record, dict)
            if set(record) <= _MARK_ONLY_KEYS:
                return RECORD_NONE
            if entry_from_record(provider, record) is None:
                return RECORD_DAMAGED
            return RECORD_SNAPSHOT

    def get_pending(
        self, manga_title: str, provider: str, media_id: int
    ) -> Optional[Dict[str, Any]]:
        """The pending mark of a series on ``provider`` for the linked
        ``media_id``, or None. A mark that does not validate reads as a
        plain ``pending`` mark with no attempts: a mark only ever causes a
        flush, and a flush checks everything itself."""
        check_provider(provider)
        with self._backend._locked() as data:
            record = _snapshots(data, manga_title).get(provider)
            if not _is_mine(data, provider, record, media_id):
                return None
            assert isinstance(record, dict)
            if PENDING_KEY not in record:
                return None
            return _read_pending(record[PENDING_KEY])

    def set_pending(
        self, manga_title: str, provider: str, media_id: int, mark: Mapping[str, Any]
    ) -> bool:
        """Store the pending mark of a series on ``provider``. A record of
        another connection or series is replaced by a mark-only record.
        Returns False (and stores nothing) when ``provider`` is not
        connected. Marks the state dirty."""
        check_provider(provider)
        if remote_id(media_id) is None:
            raise ValueError("media id must be a positive whole number")
        value = _checked_pending(mark)
        with self._backend._locked() as data:
            block = _accounts(data).get(provider)
            if not _is_account(block):
                return False
            self._backend._ensure_manga_entry(manga_title)
            entry = data["manga"][manga_title]
            records = entry.get(SNAPSHOTS_KEY)
            if not isinstance(records, dict):
                records = entry[SNAPSHOTS_KEY] = {}
            record = records.get(provider)
            if not _is_mine(data, provider, record, media_id):
                record = records[provider] = {
                    "connection_id": block["connection_id"],
                    "media_id": media_id,
                }
            assert isinstance(record, dict)
            record[PENDING_KEY] = value
            self._backend._mark_dirty()
            return True

    def clear_pending(self, manga_title: str, provider: str) -> bool:
        """Remove the pending mark of a series on ``provider``. A record
        left with no snapshot fields goes too. Returns whether a mark was
        there. Marks the state dirty."""
        check_provider(provider)
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title)
            records = entry.get(SNAPSHOTS_KEY) if isinstance(entry, dict) else None
            record = records.get(provider) if isinstance(records, dict) else None
            if not isinstance(record, dict) or PENDING_KEY not in record:
                return False
            assert isinstance(records, dict) and isinstance(entry, dict)
            del record[PENDING_KEY]
            if set(record) <= _MARK_ONLY_KEYS:
                del records[provider]
                if not records:
                    del entry[SNAPSHOTS_KEY]
            self._backend._mark_dirty()
            return True

    def pending_pairs(self, provider: str) -> List[Tuple[str, int]]:
        """``(title, media_id)`` of every series with a pending mark on
        ``provider`` for the current connection, oldest mark first."""
        check_provider(provider)
        with self._backend._locked() as data:
            block = _accounts(data).get(provider)
            if not _is_account(block):
                return []
            found: List[Tuple[str, str, int]] = []
            for title in data.get("manga", {}):
                record = _snapshots(data, title).get(provider)
                media_id = (
                    remote_id(record.get("media_id"))
                    if isinstance(record, dict)
                    else None
                )
                if (
                    isinstance(record, dict)
                    and PENDING_KEY in record
                    and media_id is not None
                    and record.get("connection_id") == block["connection_id"]
                ):
                    since = _read_pending(record[PENDING_KEY]).get("since") or ""
                    found.append((since, title, media_id))
            found.sort(key=lambda item: (item[0], item[1]))
            return [(title, media_id) for _since, title, media_id in found]

    def count_pending(self, provider: str) -> int:
        """How many series have a pending mark on ``provider``."""
        return len(self.pending_pairs(provider))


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


def _absences(block: Dict[str, Any]) -> Dict[str, Any]:
    noted = block.get(NOT_ON_LIST_KEY)
    return noted if isinstance(noted, dict) else {}


def _forget_absence(block: Dict[str, Any], media_id: Any) -> bool:
    """Remove what ``block`` notes about ``media_id``; whether it did."""
    noted = _absences(block)
    if noted.pop(str(media_id), None) is None:
        return False
    if not noted:
        del block[NOT_ON_LIST_KEY]
    return True


def _is_mine(data: Dict[str, Any], provider: str, record: Any, media_id: Any) -> bool:
    """Whether ``record`` belongs to the current connection and to the
    series ``media_id``."""
    block = _accounts(data).get(provider)
    return (
        _is_account(block)
        and isinstance(record, dict)
        and record.get("connection_id") == block["connection_id"]
        and remote_id(media_id) is not None
        and record.get("media_id") == media_id
    )


def _iso(value: Any) -> Optional[str]:
    """``value`` when it is an ISO time with a zone, else None."""
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return value if when.tzinfo is not None else None


def _pending_problem(value: Any) -> Optional[str]:
    if not isinstance(value, Mapping) or not set(value) <= _PENDING_KEYS:
        return "not a pending mark"
    if value.get("state") not in MARK_STATES:
        return "unknown mark state"
    attempts = value.get("attempts", 0)
    if (
        isinstance(attempts, bool)
        or not isinstance(attempts, int)
        or not 0 <= attempts <= _MAX_ATTEMPTS
    ):
        return "attempts must be a whole number of at least 0"
    for key in ("since", "next_attempt_at"):
        if value.get(key) is not None and _iso(value.get(key)) is None:
            return f"{key} must be an ISO time with a zone"
    error = value.get("last_error")
    if error is not None and error not in MARK_ERRORS:
        return "unknown error code"
    return None


def _checked_pending(value: Any) -> Dict[str, Any]:
    problem = _pending_problem(value)
    if problem is not None:
        raise ValueError(problem)
    mark = {"state": value["state"], "attempts": value.get("attempts", 0)}
    for key in ("since", "next_attempt_at", "last_error"):
        if value.get(key) is not None:
            mark[key] = value[key]
    return mark


def _read_pending(value: Any) -> Dict[str, Any]:
    if _pending_problem(value) is None:
        return _checked_pending(value)
    mark: Dict[str, Any] = {"state": MARK_PENDING, "attempts": 0}
    since = _iso(value.get("since")) if isinstance(value, Mapping) else None
    if since is not None:
        mark["since"] = since
    return mark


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
