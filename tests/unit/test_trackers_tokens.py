"""Tracker token storage and refresh.

Only an in-memory keyring is used: a guard fails any test that would
reach the system keyring. Token values are sentinels, never real
credentials.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import threading

import pytest

from memanga.trackers import tokens
from memanga.trackers.model import AuthRequired, Permanent, Transient
from memanga.trackers.tokens import (FILE, KEYRING, KEYRING_SERVICE, Grant,
                                     RefreshingTokens, Tokens, TokenStore,
                                     TokenStoreError, key_name,
                                     plaintext_token_notice)

MAL = "mal"
ANILIST = "anilist"
CID_A = "a" * 32
CID_B = "b" * 32
OLD = Tokens("old-access-sentinel-1111", "old-refresh-sentinel-2222")
NEW = Tokens("new-access-sentinel-3333", "new-refresh-sentinel-4444")
SECRETS = (OLD.access, OLD.refresh, NEW.access, NEW.refresh)

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")


class _SystemKeyringUsed(BaseException):
    """BaseException, so no ``except Exception`` in the code hides it."""


_real_system_keyring = tokens._system_keyring


@pytest.fixture(autouse=True)
def _no_system_keyring(monkeypatch):
    def refuse():
        raise _SystemKeyringUsed("the system keyring was used")
    monkeypatch.setattr(tokens, "_system_keyring", refuse)


class MemoryKeyring:
    """keyring-like store in a dict, with switches for broken backends."""

    def __init__(self, *, discard=False, fail_set=None, fail_get=False, log=None):
        self.values = {}
        self.discard = discard
        self.fail_set = fail_set  # None, "all", or a key suffix
        self.fail_get = fail_get
        self.log = log if log is not None else []

    def get_password(self, service, key):
        self.log.append(("get", service, key))
        if self.fail_get:
            raise RuntimeError(f"backend detail {OLD.access}")
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.log.append(("set", service, key))
        if self.fail_set == "all" or (self.fail_set and key.endswith(self.fail_set)):
            raise RuntimeError(f"backend detail {value}")
        if not self.discard:
            self.values[(service, key)] = value

    def delete_password(self, service, key):
        self.log.append(("delete", service, key))
        if (service, key) not in self.values:
            raise RuntimeError("not there")
        del self.values[(service, key)]

    def keys(self):
        return [key for op, _service, key in self.log]


def make_store(directory, **keyring_options):
    directory.mkdir(parents=True, exist_ok=True)
    keyring = keyring_options.pop("keyring", None) or MemoryKeyring(**keyring_options)
    return TokenStore(directory, keyring=keyring), keyring


def assert_secret_free(text):
    for secret in SECRETS:
        assert secret not in text


# ── Values and names ────────────────────────────────────────────────────

def test_reprs_hide_every_token(tmp_path):
    store, _ = make_store(tmp_path)
    refreshing = RefreshingTokens(store, MAL, CID_A, lambda t, b: Grant(NEW))
    for value in (OLD, NEW, Grant(NEW, 60), store, refreshing):
        assert_secret_free(repr(value))
        assert_secret_free(str(value))


@pytest.mark.parametrize("bad", ["", "two words", "x" * 9000, None, 5])
def test_malformed_tokens_are_refused_without_echo(bad):
    with pytest.raises(ValueError) as info:
        Tokens(bad)
    assert "two words" not in str(info.value)


@pytest.mark.parametrize("connection", ["", "A" * 32, "a" * 31, "../" + "a" * 29, None])
def test_connection_id_must_be_a_store_minted_id(tmp_path, connection):
    store, keyring = make_store(tmp_path)
    with pytest.raises(ValueError):
        store.save(MAL, connection, OLD)
    assert keyring.log == []


def test_keys_name_the_provider_and_connection(tmp_path):
    store, keyring = make_store(tmp_path)
    assert store.save(MAL, CID_A, OLD) == KEYRING
    assert store.load(MAL, CID_A) == OLD
    assert keyring.log
    for _op, service, key in keyring.log:
        assert service == KEYRING_SERVICE
        assert key in (key_name(MAL, CID_A, "access"), key_name(MAL, CID_A, "refresh"))
    assert key_name(MAL, CID_A, "access") == f"tracker:mal:{CID_A}:access"


def test_old_unnamespaced_keys_are_never_read(tmp_path):
    store, keyring = make_store(tmp_path)
    keyring.values[(KEYRING_SERVICE, "tracker:mal:access")] = OLD.access
    keyring.values[(KEYRING_SERVICE, "tracker:mal:refresh")] = OLD.refresh
    assert store.load(MAL, CID_A) is None
    assert all(CID_A in key for key in keyring.keys())


def test_anilist_tokens_have_no_refresh_key(tmp_path):
    store, keyring = make_store(tmp_path)
    assert store.save(ANILIST, CID_A, Tokens(OLD.access)) == KEYRING
    assert store.load(ANILIST, CID_A) == Tokens(OLD.access)
    store.delete(ANILIST, CID_A)
    assert set(keyring.keys()) == {key_name(ANILIST, CID_A, "access")}


# ── Two config folders, one keyring ─────────────────────────────────────

def test_two_config_folders_keep_independent_tokens(tmp_path):
    shared = MemoryKeyring()
    store_a, _ = make_store(tmp_path / "a", keyring=shared)
    store_b, _ = make_store(tmp_path / "b", keyring=shared)
    store_a.save(MAL, CID_A, OLD)
    before = {k: v for k, v in shared.values.items() if CID_A in k[1]}
    shared.log.clear()

    store_b.save(MAL, CID_B, NEW)
    store_b.save(MAL, CID_B, Tokens("rotated-access-5555", "rotated-refresh-6666"))
    store_b.delete(MAL, CID_B)

    assert all(CID_B in key for key in shared.keys())
    assert {k: v for k, v in shared.values.items() if CID_A in k[1]} == before
    assert store_a.load(MAL, CID_A) == OLD
    assert store_b.load(MAL, CID_B) is None


def test_a_file_record_of_another_connection_reads_as_no_token(tmp_path):
    store, _ = make_store(tmp_path, discard=True)
    assert store.save(MAL, CID_A, OLD) == FILE
    assert store.load(MAL, CID_B) is None
    assert store.load(ANILIST, CID_A) is None


def test_delete_keeps_other_connections_in_the_file(tmp_path):
    store, _ = make_store(tmp_path, discard=True)
    store.save(MAL, CID_A, OLD)
    store.save(ANILIST, CID_B, Tokens(NEW.access))
    store.delete(MAL, CID_A)
    assert store.load(MAL, CID_A) is None
    assert store.load(ANILIST, CID_B) == Tokens(NEW.access)
    # A connection id under another provider is not deleted either.
    store.delete(MAL, CID_B)
    assert store.load(ANILIST, CID_B) == Tokens(NEW.access)
    store.delete(ANILIST, CID_B)
    assert not store.path.exists()


# ── Keyring fallback ────────────────────────────────────────────────────

@posix_only
@pytest.mark.parametrize("broken", [{"discard": True}, {"fail_set": "all"},
                                    {"fail_set": "access"}])
def test_unusable_keyring_falls_back_to_an_owner_only_file(tmp_path, broken, caplog):
    store, keyring = make_store(tmp_path, **broken)
    with caplog.at_level(logging.DEBUG, logger="memanga.trackers.tokens"):
        assert store.save(MAL, CID_A, OLD) == FILE
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    data = json.loads(store.path.read_text())
    assert data["version"] == 1
    assert data["connections"][CID_A]["provider"] == MAL
    # Nothing of this connection is left in the keyring.
    assert not [k for k in keyring.values if CID_A in k[1]]
    assert store.load(MAL, CID_A) == OLD
    assert store.location(MAL, CID_A) == FILE
    notice = plaintext_token_notice(store.path)
    assert str(store.path) in notice
    assert_secret_free(notice)
    assert_secret_free(caplog.text)
    assert not list(tmp_path.glob("*.tmp")) and not list(tmp_path.glob("*.bak"))


def test_a_connection_in_the_file_stays_in_the_file(tmp_path):
    store, keyring = make_store(tmp_path, discard=True)
    store.save(MAL, CID_A, OLD)
    keyring.discard = False
    keyring.log.clear()
    assert store.save(MAL, CID_A, NEW) == FILE
    assert store.load(MAL, CID_A) == NEW
    assert not [op for op, _s, _k in keyring.log if op == "set"]


@posix_only
def test_a_token_file_readable_by_others_is_made_private(tmp_path):
    store, _ = make_store(tmp_path, discard=True)
    store.save(MAL, CID_A, OLD)
    os.chmod(store.path, 0o644)
    assert store.load(MAL, CID_A) == OLD
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600


@pytest.mark.parametrize("content", [b"not json", b"[]", b'{"version": 9, "connections": {}}',
                                     b'{"version": 1, "connections": {"x": 1}}'])
def test_a_damaged_token_file_is_ignored(tmp_path, content):
    store, _ = make_store(tmp_path)
    store.path.write_bytes(content)
    assert store.load(MAL, CID_A) is None


def test_keyring_read_failure_is_a_secret_free_error(tmp_path):
    store, _ = make_store(tmp_path, fail_get=True)
    with pytest.raises(TokenStoreError) as info:
        store.load(MAL, CID_A)
    assert_secret_free(str(info.value))
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_failed_file_write_keeps_the_previous_file(tmp_path, monkeypatch):
    store, _ = make_store(tmp_path, discard=True)
    store.save(MAL, CID_A, OLD)
    before = store.path.read_bytes()
    mode = os.stat(store.path).st_mode

    def no_replace(*args, **kwargs):
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", no_replace)
        with pytest.raises(TokenStoreError) as info:
            store.save(MAL, CID_A, NEW)
    assert_secret_free(str(info.value))
    assert store.path.read_bytes() == before
    assert os.stat(store.path).st_mode == mode
    assert sorted(p.name for p in tmp_path.iterdir()) == [tokens.TOKEN_FILE_NAME]


def _no_file(monkeypatch):
    def no_file(*args, **kwargs):
        raise OSError(13, "Permission denied")
    monkeypatch.setattr(tokens, "atomic_write_text", no_file)


def _keyring_pair(keyring, connection_id=CID_A):
    return tuple(keyring.values.get((KEYRING_SERVICE, key_name(MAL, connection_id, kind)))
                 for kind in ("access", "refresh"))


def test_failed_access_write_keeps_the_verified_new_refresh_token(tmp_path, monkeypatch):
    store, keyring = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    keyring.fail_set = "access"  # refresh written and read back, then access fails
    _no_file(monkeypatch)
    with pytest.raises(TokenStoreError) as info:
        store.save(MAL, CID_A, NEW)
    assert_secret_free(str(info.value))
    # The new refresh token is not replaced by the previous one.
    assert _keyring_pair(keyring) == (OLD.access, NEW.refresh)
    assert store.load(MAL, CID_A) == Tokens(OLD.access, NEW.refresh)
    assert not store.path.exists()


def test_failed_refresh_write_keeps_the_previous_pair(tmp_path, monkeypatch):
    store, keyring = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    before = dict(keyring.values)
    keyring.fail_set = "refresh"
    _no_file(monkeypatch)
    with pytest.raises(TokenStoreError):
        store.save(MAL, CID_A, NEW)
    assert keyring.values == before
    assert store.load(MAL, CID_A) == OLD


def test_a_failed_write_whose_previous_value_is_unknown_is_left_alone(tmp_path, monkeypatch):
    class UnreadableFirst(MemoryKeyring):
        """The first read (of the previous values) fails."""

        def __init__(self):
            super().__init__()
            self.reads = 0

        def get_password(self, service, key):
            self.reads += 1
            if self.reads == 1:
                raise RuntimeError("locked")
            return super().get_password(service, key)

    keyring = UnreadableFirst()
    keyring.values = {(KEYRING_SERVICE, key_name(MAL, CID_A, "access")): OLD.access,
                      (KEYRING_SERVICE, key_name(MAL, CID_A, "refresh")): OLD.refresh}
    keyring.fail_set = "access"
    store, _ = make_store(tmp_path, keyring=keyring)
    _no_file(monkeypatch)
    with pytest.raises(TokenStoreError):
        store.save(MAL, CID_A, NEW)
    assert _keyring_pair(keyring) == (OLD.access, NEW.refresh)
    assert not [op for op, _s, _k in keyring.log if op == "delete"]


def test_failed_access_write_with_a_working_file_stores_the_new_pair_there(tmp_path):
    store, keyring = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    keyring.fail_set = "access"
    assert store.save(MAL, CID_A, NEW) == FILE
    assert store.load(MAL, CID_A) == NEW
    assert store.location(MAL, CID_A) == FILE
    assert _keyring_pair(keyring) == (None, None)


def test_two_connections_saving_to_one_folder_at_once_keep_both_records(tmp_path):
    rounds = 20
    mal_store, _ = make_store(tmp_path, discard=True)
    anilist_store, _ = make_store(tmp_path, discard=True)
    mal_tokens = [Tokens(f"mal-access-{i}", f"mal-refresh-{i}") for i in range(rounds)]
    anilist_tokens = [Tokens(f"anilist-access-{i}") for i in range(rounds)]
    start = threading.Barrier(2)
    errors = []

    def run(store, provider, connection_id, values):
        try:
            start.wait(5)
            for value in values:
                assert store.save(provider, connection_id, value) == FILE
        except BaseException as e:  # reported below
            errors.append(e)

    threads = [
        threading.Thread(target=run, args=(mal_store, MAL, CID_A, mal_tokens)),
        threading.Thread(target=run, args=(anilist_store, ANILIST, CID_B, anilist_tokens)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []
    fresh, _ = make_store(tmp_path, discard=True)
    assert fresh.load(MAL, CID_A) == mal_tokens[-1]
    assert fresh.load(ANILIST, CID_B) == anilist_tokens[-1]
    data = json.loads(fresh.path.read_text())
    assert sorted(data["connections"]) == [CID_A, CID_B]
    assert sorted(p.name for p in tmp_path.iterdir()) == [tokens.TOKEN_FILE_NAME]


# ── Refresh ─────────────────────────────────────────────────────────────

class Refresher:
    def __init__(self, *results, log=None):
        self.results = list(results)
        self.calls = []
        self.log = log

    def __call__(self, refresh_token, budget):
        self.calls.append(refresh_token)
        if self.log is not None:
            self.log.append(("refresh",))
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


def refreshing(store, refresh, **kwargs):
    kwargs.setdefault("clock", lambda: 10_000.0)
    return RefreshingTokens(store, MAL, CID_A, refresh, **kwargs)


def test_token_not_yet_due_is_used_as_stored(tmp_path):
    store, _ = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    refresh = Refresher()
    t = refreshing(store, refresh, expires_at=10_000.0 + 61)
    assert t.access_token() == OLD.access
    assert refresh.calls == []


def test_unknown_expiry_never_refreshes_on_time(tmp_path):
    store, _ = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    refresh = Refresher()
    assert refreshing(store, refresh).access_token() == OLD.access
    assert refresh.calls == []


def test_due_token_is_refreshed_and_stored_before_it_is_returned(tmp_path):
    log = []
    store, keyring = make_store(tmp_path, log=log)
    store.save(MAL, CID_A, OLD)
    log.clear()
    seen = []
    refresh = Refresher(Grant(NEW, 3600), log=log)
    t = refreshing(store, refresh, expires_at=10_000.0 + 59,
                   on_refresh=lambda expires_at, where: seen.append((expires_at, where)))
    assert t.access_token() == NEW.access
    assert refresh.calls == [OLD.refresh]
    sets = [e[2] for e in log if e[0] == "set"]
    assert sets == [key_name(MAL, CID_A, "refresh"), key_name(MAL, CID_A, "access")]
    assert log.index(("refresh",)) < log.index(("set", KEYRING_SERVICE, sets[0]))
    assert store.load(MAL, CID_A) == NEW
    assert seen == [(10_000.0 + 3600, KEYRING)]
    assert t.expires_at == 10_000.0 + 3600
    # Not due any more: no second refresh.
    assert t.access_token() == NEW.access
    assert refresh.calls == [OLD.refresh]


@pytest.mark.parametrize("cleared", [True, False])
def test_a_refresh_that_moves_to_the_file_remembers_what_it_left(tmp_path, cleared):
    store, keyring = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    keyring.fail_set = "all"

    def refresh(_token, _budget):
        keyring.fail_get = not cleared
        return Grant(NEW, 3600)
    assert refreshing(store, refresh, expires_at=1.0).access_token() == NEW.access
    assert store.location(MAL, CID_A) == tokens.FILE
    keyring.fail_get = True
    assert store.delete(MAL, CID_A, recorded=tokens.FILE) is cleared


def test_grant_without_refresh_token_keeps_the_current_one(tmp_path):
    store, _ = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    t = refreshing(store, Refresher(Grant(Tokens(NEW.access))))
    assert t.refresh_after_rejection(OLD.access) == NEW.access
    assert store.load(MAL, CID_A) == Tokens(NEW.access, OLD.refresh)


def test_rejection_of_an_already_replaced_token_does_not_refresh(tmp_path):
    store, _ = make_store(tmp_path)
    store.save(MAL, CID_A, NEW)
    refresh = Refresher()
    assert refreshing(store, refresh).refresh_after_rejection(OLD.access) == NEW.access
    assert refresh.calls == []


@pytest.mark.parametrize("failure", [
    AuthRequired("rejected", provider=MAL),
    Permanent("invalid_request", provider=MAL),
    Transient("offline", provider=MAL),
])
def test_failed_refresh_leaves_the_stored_tokens_unchanged(tmp_path, failure):
    store, keyring = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    before = dict(keyring.values)
    t = refreshing(store, Refresher(failure), expires_at=1.0)
    with pytest.raises(type(failure)):
        t.access_token()
    assert keyring.values == before
    assert t.expires_at == 1.0


def test_new_tokens_that_cannot_be_stored_are_not_used(tmp_path, monkeypatch):
    store, keyring = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    before = dict(keyring.values)
    keyring.fail_set = "all"

    def no_file(*args, **kwargs):
        raise OSError(13, "Permission denied")
    monkeypatch.setattr(tokens, "atomic_write_text", no_file)
    t = refreshing(store, Refresher(Grant(NEW, 3600)))
    with pytest.raises(TokenStoreError) as info:
        t.refresh_after_rejection(OLD.access)
    assert_secret_free(str(info.value))
    assert keyring.values == before
    assert t.expires_at is None


def test_missing_tokens_mean_connect_again(tmp_path):
    store, _ = make_store(tmp_path)
    refresh = Refresher()
    with pytest.raises(AuthRequired):
        refreshing(store, refresh).access_token()
    with pytest.raises(AuthRequired):
        refreshing(store, refresh).refresh_after_rejection(OLD.access)
    assert refresh.calls == []


def test_tokens_without_refresh_token_cannot_be_refreshed(tmp_path):
    store, _ = make_store(tmp_path)
    store.save(MAL, CID_A, Tokens(OLD.access))
    refresh = Refresher()
    with pytest.raises(AuthRequired):
        refreshing(store, refresh).refresh_after_rejection(OLD.access)
    assert refresh.calls == []


@pytest.mark.parametrize("trigger", ["expiry", "rejection"])
def test_concurrent_callers_make_one_refresh(tmp_path, trigger):
    store, _ = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    entered, release = threading.Event(), threading.Event()
    calls = []

    def refresh(refresh_token, budget):
        calls.append(refresh_token)
        entered.set()
        assert release.wait(5)
        return Grant(NEW, 3600)

    expires_at = 1.0 if trigger == "expiry" else None
    first = refreshing(store, refresh, expires_at=expires_at)
    second = refreshing(store, refresh)

    def use(t):
        if trigger == "expiry":
            return t.access_token()
        return t.refresh_after_rejection(OLD.access)

    results = {}
    one = threading.Thread(target=lambda: results.__setitem__(1, use(first)))
    two = threading.Thread(target=lambda: results.__setitem__(2, use(second)))
    one.start()
    assert entered.wait(5)
    two.start()
    release.set()
    one.join(5)
    two.join(5)
    assert calls == [OLD.refresh]
    assert results == {1: NEW.access, 2: NEW.access}


def test_other_config_folders_do_not_share_refresh_state(tmp_path):
    shared = MemoryKeyring()
    store_a, _ = make_store(tmp_path / "a", keyring=shared)
    store_b, _ = make_store(tmp_path / "b", keyring=shared)
    store_a.save(MAL, CID_A, OLD)
    store_b.save(MAL, CID_B, OLD)
    before_a = {k: v for k, v in shared.values.items() if CID_A in k[1]}
    t_b = RefreshingTokens(store_b, MAL, CID_B, Refresher(Grant(NEW, 3600)),
                           expires_at=1.0, clock=lambda: 10_000.0)
    assert t_b.access_token() == NEW.access
    assert {k: v for k, v in shared.values.items() if CID_A in k[1]} == before_a
    t_a = RefreshingTokens(store_a, MAL, CID_A, Refresher(), clock=lambda: 10_000.0)
    assert t_a.expires_at is None
    assert t_a.access_token() == OLD.access


# ── Pruning and the read-only probe (connect / disconnect / status) ─────

CID_C = "c" * 32


def test_prune_removes_only_that_providers_other_records(tmp_path):
    store, _ = make_store(tmp_path, discard=True)
    store.save(MAL, CID_A, OLD)
    store.save(MAL, CID_B, NEW)
    store.save(ANILIST, CID_C, Tokens("anilist-access-sentinel-9999"))
    assert store.prune(MAL, keep=CID_B) == 1
    assert store.load(MAL, CID_A) is None
    assert store.load(MAL, CID_B) == NEW
    assert store.load(ANILIST, CID_C) is not None
    assert store.prune(MAL, keep=CID_B) == 0
    assert store.prune(MAL) == 1
    assert store.load(ANILIST, CID_C) is not None
    assert store.prune(ANILIST) == 1
    assert not store.path.exists()


def test_prune_without_a_file_writes_nothing(tmp_path):
    store, keyring = make_store(tmp_path)
    store.save(MAL, CID_A, OLD)
    assert store.prune(MAL) == 0
    assert not store.path.exists()
    assert store.load(MAL, CID_A) == OLD  # keyring entries are not listed


def test_prune_never_touches_another_config_folder(tmp_path):
    store_a, _ = make_store(tmp_path / "a", discard=True)
    store_b, _ = make_store(tmp_path / "b", discard=True)
    store_a.save(MAL, CID_A, OLD)
    store_b.save(MAL, CID_B, NEW)
    before = store_a.path.read_bytes()
    store_b.prune(MAL)
    assert store_a.path.read_bytes() == before


@posix_only
def test_location_never_changes_the_token_file(tmp_path):
    store, keyring = make_store(tmp_path, discard=True)
    store.save(MAL, CID_A, OLD)
    os.chmod(store.path, 0o644)
    before = (store.path.read_bytes(), os.stat(store.path).st_mtime_ns)
    keyring.log.clear()
    assert store.location(MAL, CID_A) == FILE
    assert store.location(MAL, CID_B) is None
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o644
    assert (store.path.read_bytes(), os.stat(store.path).st_mtime_ns) == before
    assert {op for op, _service, _key in keyring.log} <= {"get"}


def test_location_of_an_unreadable_keyring_is_an_error(tmp_path):
    store, _ = make_store(tmp_path, fail_get=True)
    with pytest.raises(TokenStoreError) as info:
        store.location(MAL, CID_A)
    assert_secret_free(str(info.value))


NOT_A_SIGN_IN_FILE = b'{"other": "settings"}'


@pytest.mark.parametrize("content", [None, NOT_A_SIGN_IN_FILE])
@pytest.mark.parametrize("read", ["location", "load"])
def test_an_unreadable_keyring_holds_nothing_for_a_sign_in_recorded_in_the_file(
        tmp_path, content, read):
    store, _ = make_store(tmp_path, fail_get=True)
    if content is not None:
        store.path.write_bytes(content)
    call = getattr(store, read)
    assert call(MAL, CID_A, recorded=FILE) is None
    for recorded in (None, KEYRING):
        with pytest.raises(TokenStoreError):
            call(MAL, CID_A, recorded=recorded)
    with pytest.raises(TokenStoreError):
        call(MAL, CID_A)
    if content is not None:
        assert store.path.read_bytes() == content


def test_a_sign_in_recorded_in_the_file_is_still_read_from_it(tmp_path):
    store, keyring = make_store(tmp_path, discard=True)
    store.save(MAL, CID_A, OLD)
    keyring.fail_get = True
    assert store.location(MAL, CID_A, recorded=FILE) == FILE
    assert store.load(MAL, CID_A, recorded=FILE) == OLD


def test_an_unreadable_sign_in_file_stays_an_error(tmp_path, monkeypatch):
    store, _ = make_store(tmp_path, fail_get=True)
    store.path.write_bytes(NOT_A_SIGN_IN_FILE)

    def refused(*args, **kwargs):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(tokens.os, "open", refused)
    for read in (store.location, store.load):
        with pytest.raises(TokenStoreError, match="sign-in file"):
            read(MAL, CID_A, recorded=FILE)


def test_connection_id_check_is_public():
    assert tokens.valid_connection_id(CID_A)
    for bad in ("A" * 32, "a" * 31, None, 7, "planted"):
        assert not tokens.valid_connection_id(bad)


class RefusingDesktop:
    """The keyring gateway over a password store whose window the user
    always closes. ``store`` is "locked" or "missing"."""

    def __init__(self, store):
        self.store, self.windows, self.waits = store, 0, set()

    def _open(self, wait, prompt):
        self.waits.add(wait)
        if prompt:
            self.windows += 1
        raise tokens.keyring_access.KeyringFailed("refused", locked=self.store == "locked")

    def get_password(self, service, key, *, wait=None, prompt=True):
        return None if self.store == "missing" else self._open(wait, prompt)

    def set_password(self, service, key, value, *, wait=None, prompt=True):
        self._open(wait, prompt)

    def delete_password(self, service, key, *, wait=None, prompt=True):
        return None if self.store == "missing" else self._open(wait, prompt)


@pytest.fixture(params=["locked", "missing"])
def desktop(request, monkeypatch):
    desktop = RefusingDesktop(request.param)
    monkeypatch.setattr(tokens, "_system_keyring", _real_system_keyring)
    for name in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(tokens.keyring_access, name, getattr(desktop, name))
    return desktop


@pytest.mark.parametrize("new", [NEW, Tokens(NEW.access)], ids=["both", "access only"])
def test_a_refused_window_is_the_only_one_of_a_sign_in(tmp_path, desktop, new):
    store = TokenStore(tmp_path)
    assert store.save(MAL, CID_B, new) == FILE
    store.delete(MAL, CID_A)
    assert desktop.windows == 1
    assert desktop.waits == {tokens.keyring_access.WAIT_S}
    assert store.load(MAL, CID_B) == new


def test_looking_where_a_sign_in_is_opens_no_window(tmp_path, desktop):
    store = TokenStore(tmp_path)
    if desktop.store == "missing":
        assert store.location(MAL, CID_A, recorded=KEYRING) is None
        assert store.load(MAL, CID_A) is None
        assert desktop.windows == 0
        return
    for look, windows in ((store.location, 0), (store.load, 1), (store.load, 1)):
        with pytest.raises(TokenStoreError):
            look(MAL, CID_A)
        assert desktop.windows == windows


def test_removing_a_sign_in_asks_only_when_the_keyring_may_hold_it(tmp_path, desktop):
    TokenStore(tmp_path).save(MAL, CID_A, OLD)
    desktop.windows = 0
    TokenStore(tmp_path).delete(MAL, CID_A)
    assert desktop.windows == 0
    TokenStore(tmp_path).delete(MAL, CID_A)
    assert desktop.windows == (1 if desktop.store == "locked" else 0)


def test_the_system_keyring_keeps_and_removes_a_sign_in(tmp_path, monkeypatch, memory_keyring):
    monkeypatch.setattr(tokens, "_system_keyring", _real_system_keyring)
    assert TokenStore(tmp_path).save(MAL, CID_A, OLD) == KEYRING
    assert set(memory_keyring.values.values()) == {OLD.access, OLD.refresh}
    assert TokenStore(tmp_path).location(MAL, CID_A) == KEYRING
    assert TokenStore(tmp_path).load(MAL, CID_A) == OLD
    TokenStore(tmp_path).delete(MAL, CID_A)
    assert memory_keyring.values == {}
