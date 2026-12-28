"""Tracker connections: verify, plan and commit a connect, disconnect, and
the read-only status.

Requests are faked at the requests boundary, tokens live in an in-memory
keyring (a guard fails any use of the system keyring), and every value
is a sentinel. The failure tests inject an error at each step of a
connect and check that the previous sign-in stays usable.
"""

from __future__ import annotations

import base64
import io
import json
import os
import stat

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga.config import Config
from memanga.state import State
from memanga.trackers import accounts, tokens
from memanga.trackers.accounts import (NEW, SAME, SWITCH, ConnectConflict,
                                       DisconnectFailed)
from memanga.trackers.http import RateLimiter, Transport
from memanga.trackers.model import Account, AuthRequired, RemoteEntry, snapshot_record
from memanga.trackers.tokens import FILE, KEYRING, Tokens, TokenStore, TokenStoreError

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")


def _b64(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


def jwt(payload, signature="sig-sentinel-0001"):
    return f"{_b64({'alg': 'RS256'})}.{_b64(payload)}.{signature}"


OLD = Tokens(jwt({"sub": "1", "exp": 1_900_000_000}, "old-sig-sentinel"))
NEW_TOKENS = Tokens(jwt({"sub": "999", "aud": "other", "exp": 1_950_000_000},
                        "new-sig-sentinel"))
MAL_OLD = Tokens("mal-old-access-sentinel", "mal-old-refresh-sentinel")
MAL_NEW = Tokens("mal-new-access-sentinel", "mal-new-refresh-sentinel")
SECRETS = (OLD.access, NEW_TOKENS.access, MAL_OLD.access, MAL_OLD.refresh,
           MAL_NEW.access, MAL_NEW.refresh)


class _SystemKeyringUsed(BaseException):
    pass


@pytest.fixture(autouse=True)
def _no_system_keyring(monkeypatch):
    def refuse():
        raise _SystemKeyringUsed("the system keyring was used")
    monkeypatch.setattr(tokens, "_system_keyring", refuse)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(self, *args, **kwargs):
        raise AssertionError("a request was sent")
    monkeypatch.setattr(requests.Session, "request", refuse)


class MemoryKeyring:
    def __init__(self, log=None):
        self.values = {}
        self.log = log if log is not None else []
        self.fail_set = False
        self.fail_get = False
        self.stuck = set()  # keys whose delete does nothing

    def get_password(self, service, key):
        self.log.append(("get", key))
        if self.fail_get:
            raise RuntimeError("backend detail")
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.log.append(("set", key))
        if self.fail_set:
            raise RuntimeError("backend detail")
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        self.log.append(("delete", key))
        if key in self.stuck:
            raise RuntimeError("cannot delete")
        if (service, key) not in self.values:
            raise RuntimeError("not there")
        del self.values[(service, key)]

    def writes(self):
        return [entry for entry in self.log if entry[0] != "get"]


def reply(payload, status=200):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict({"Content-Type": "application/json"})
    resp.raw = io.BytesIO(json.dumps(payload).encode())
    return resp


class FakeSession:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.replies.pop(0)


def transport(provider, *replies):
    session = FakeSession(*replies)
    return Transport(provider, session=session, limiter=RateLimiter()), session


def viewer(user_id=77, name="reader"):
    return reply({"data": {"Viewer": {"id": user_id, "name": name}}})


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "cfg"
    root.mkdir()
    keyring = MemoryKeyring()
    return root, State(config_dir=root), TokenStore(root, keyring=keyring), keyring


def connect(state, store, provider, account, toks, expires_at=None):
    verified = accounts.Verified(provider, account, toks, expires_at)
    plan = accounts.plan_connect(state, provider, account)
    return accounts.commit_connect(state.config_dir, state, provider, verified, plan,
                                   token_store=store), plan


def files(root):
    return {p.name: p.read_bytes() for p in sorted(root.iterdir()) if p.is_file()}


def add_snapshot(state, title, provider="anilist", media_id=101):
    entry = RemoteEntry(provider=provider, media_id=media_id, status="CURRENT")
    assert state.trackers.set_snapshot(title, provider, snapshot_record(entry, "2026-11-29T10:00:00"))
    state.flush()


# ── verify ──────────────────────────────────────────────────────────────

def test_anilist_account_comes_from_viewer_whatever_the_claims():
    t, session = transport("anilist", viewer(77, "reader"))
    verified = accounts.verify("anilist", NEW_TOKENS, transport=t)
    assert verified.account == Account(77, "reader")
    assert verified.expires_at == 1_950_000_000
    assert len(session.calls) == 1
    assert session.calls[0]["headers"]["Authorization"] == f"Bearer {NEW_TOKENS.access}"
    assert NEW_TOKENS.access not in repr(verified)


def test_anilist_token_without_exp_has_unknown_expiry():
    t, _ = transport("anilist", viewer())
    assert accounts.verify("anilist", Tokens(jwt({"sub": 77})), transport=t).expires_at is None


def test_rejected_anilist_token_is_auth_required_without_echo():
    t, _ = transport("anilist", reply(
        {"data": None, "errors": [{"message": "Invalid token", "status": 400}]}, 400))
    with pytest.raises(AuthRequired) as caught:
        accounts.verify("anilist", NEW_TOKENS, transport=t)
    assert "rejected" in str(caught.value)
    assert NEW_TOKENS.access not in str(caught.value)


def test_mal_verification_never_refreshes():
    t, session = transport("mal", reply({"error": "invalid_token"}, 401))
    with pytest.raises(AuthRequired, match="rejected this sign-in"):
        accounts.verify("mal", MAL_NEW, expires_at=2_000_000_000, transport=t)
    assert len(session.calls) == 1


def test_mal_verification_keeps_the_given_expiry():
    t, _ = transport("mal", reply({"id": 7, "name": "reader", "location": "x"}))
    verified = accounts.verify("mal", MAL_NEW, expires_at=2_000_000_000.7, transport=t)
    assert verified.account == Account(7, "reader")
    assert verified.expires_at == 2_000_000_000


# ── plan ────────────────────────────────────────────────────────────────

def test_plan_kinds(folder):
    root, state, store, _ = folder
    assert accounts.plan_connect(state, "anilist", Account(1, "a")).kind == NEW
    connect(state, store, "anilist", Account(1, "a"), OLD)
    add_snapshot(state, "Title")
    assert accounts.plan_connect(state, "anilist", Account(1, "renamed")).kind == SAME
    plan = accounts.plan_connect(state, "anilist", Account(2, "b"))
    assert (plan.kind, plan.old_name, plan.new_name, plan.snapshots) == (SWITCH, "a", "b", 1)
    assert "connection_id" not in repr(plan)


# ── commit: new, same, switch ───────────────────────────────────────────

def test_first_connect_stores_tokens_under_the_recorded_connection(folder):
    root, state, store, keyring = folder
    result, plan = connect(state, store, "anilist", Account(1, "a"), OLD, 1_900_000_000)
    assert (result.kind, result.token_store, result.warnings) == (NEW, KEYRING, ())
    block = state.trackers.get_account("anilist")
    assert block["auth_state"] == "ok" and block["token_store"] == KEYRING
    assert block["expires_at"] == 1_900_000_000
    assert store.load("anilist", block["connection_id"]) == OLD
    # Saved before the block existed: the first write is the token.
    assert keyring.writes()[0][0] == "set"
    on_disk = (root / "state.json").read_text()
    for secret in SECRETS:
        assert secret not in on_disk


def test_first_connect_prunes_a_record_left_by_an_unfinished_connect(folder):
    root, state, store, keyring = folder
    keyring.fail_set = True
    store.save("anilist", "e" * 32, OLD)  # an orphan in the token file
    keyring.fail_set = False
    result, _ = connect(state, store, "anilist", Account(1, "a"), NEW_TOKENS)
    assert result.token_store == KEYRING  # the file is sticky only per connection
    block = state.trackers.get_account("anilist")
    assert store.load("anilist", "e" * 32) is None
    assert not store.path.exists()
    assert store.load("anilist", block["connection_id"]) == NEW_TOKENS


def test_same_account_replaces_tokens_in_place(folder):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    add_snapshot(state, "Title")
    before = state.trackers.get_account("anilist")
    state.trackers.update_account("anilist", auth_state="reauth_required")
    state.flush()
    keyring.log.clear()
    result, plan = connect(state, store, "anilist", Account(1, "renamed"), NEW_TOKENS)
    assert plan.kind == SAME and result.kind == SAME
    after = state.trackers.get_account("anilist")
    assert after["connection_id"] == before["connection_id"]
    assert after["connected_at"] == before["connected_at"]
    assert after["auth_state"] == "ok" and after["account"]["name"] == "renamed"
    assert state.trackers.get_snapshot("Title", "anilist") is not None
    assert store.load("anilist", before["connection_id"]) == NEW_TOKENS
    assert not [op for op in keyring.log if op[0] == "delete" and op[1].endswith(":access")]


def test_switch_stores_new_tokens_before_removing_the_old_ones(folder):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    add_snapshot(state, "Title")
    old = state.trackers.get_account("anilist")["connection_id"]
    keyring.log.clear()
    result, plan = connect(state, store, "anilist", Account(2, "b"), NEW_TOKENS)
    assert result.kind == SWITCH and result.warnings == ()
    new = state.trackers.get_account("anilist")["connection_id"]
    assert new != old
    assert store.load("anilist", new) == NEW_TOKENS
    assert store.load("anilist", old) is None
    assert state.trackers.get_snapshot("Title", "anilist") is None
    writes = keyring.writes()
    first_old_delete = next(i for i, op in enumerate(writes)
                            if op[0] == "delete" and old in op[1])
    last_new_set = max(i for i, op in enumerate(writes) if op[0] == "set" and new in op[1])
    assert last_new_set < first_old_delete


@pytest.mark.parametrize("opens", [True, False])
def test_switch_warns_of_an_old_sign_in_an_unreadable_keyring_may_keep(folder, monkeypatch,
                                                                       opens):
    _root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    old = state.trackers.get_account("anilist")["connection_id"]
    real = keyring.get_password

    def get(service, key):
        if old in key and not opens:
            raise RuntimeError("closed again")
        return real(service, key)
    monkeypatch.setattr(keyring, "get_password", get)
    result, _plan = connect(state, store, "anilist", Account(2, "b"), NEW_TOKENS)
    assert result.kind == SWITCH
    assert result.warnings == (() if opens else
                               (tokens.left_in_keyring_notice("anilist", old),))


def _previous_is_intact(state, store, block, toks, snapshot_title=None):
    assert state.trackers.get_account("anilist") == block
    assert store.load("anilist", block["connection_id"]) == toks
    reloaded = State(config_dir=state.config_dir)
    assert reloaded.trackers.get_account("anilist") == block
    if snapshot_title:
        assert state.trackers.get_snapshot(snapshot_title, "anilist") is not None


def _break_token_saving(keyring, monkeypatch):
    keyring.fail_set = True

    def no_file(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(tokens, "atomic_write_text", no_file)


@pytest.mark.parametrize("kind", [NEW, SWITCH, SAME])
def test_token_save_failure_keeps_the_previous_sign_in(folder, monkeypatch, kind):
    root, state, store, keyring = folder
    block = None
    if kind != NEW:
        connect(state, store, "anilist", Account(1, "a"), OLD)
        add_snapshot(state, "Title")
        block = state.trackers.get_account("anilist")
    before = files(root)
    _break_token_saving(keyring, monkeypatch)
    keyring.log.clear()
    account = Account(1, "a") if kind == SAME else Account(2, "b")
    with pytest.raises(TokenStoreError):
        connect(state, store, "anilist", account, NEW_TOKENS)
    assert files(root) == before
    if block is None:
        assert state.trackers.get_account("anilist") is None
    else:
        keyring.fail_set = False
        _previous_is_intact(state, store, block, OLD, "Title")
        assert not [op for op in keyring.log
                    if op[0] == "delete" and block["connection_id"] in op[1]
                    and op[1].endswith(":access")]


@pytest.mark.parametrize("kind", [NEW, SWITCH])
def test_state_save_failure_restores_the_previous_connection(folder, monkeypatch, kind):
    root, state, store, keyring = folder
    block = None
    if kind == SWITCH:
        connect(state, store, "anilist", Account(1, "a"), OLD)
        add_snapshot(state, "Title")
        block = state.trackers.get_account("anilist")
    before = files(root)

    def broken_save():
        raise OSError("disk full")
    state.save = broken_save
    try:
        with pytest.raises(OSError):
            connect(state, store, "anilist", Account(2, "b"), NEW_TOKENS)
    finally:
        del state.save
    assert files(root) == before
    stored = {key for (_service, key) in keyring.values}
    if block is None:
        assert state.trackers.get_account("anilist") is None
        assert stored == set()
    else:
        assert all(block["connection_id"] in key for key in stored)
        _previous_is_intact(state, store, block, OLD, "Title")


def test_same_account_block_update_failure_keeps_a_usable_sign_in(folder, monkeypatch):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    block = state.trackers.get_account("anilist")

    def broken_save():
        raise OSError("disk full")
    monkeypatch.setattr(state, "save", broken_save)
    with pytest.raises(OSError):
        connect(state, store, "anilist", Account(1, "a"), NEW_TOKENS)
    assert state.trackers.get_account("anilist") == block
    assert store.load("anilist", block["connection_id"]) == NEW_TOKENS


def test_old_tokens_that_cannot_be_removed_are_a_warning(folder):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    old = state.trackers.get_account("anilist")["connection_id"]
    keyring.stuck.add(f"tracker:anilist:{old}:access")
    result, _ = connect(state, store, "anilist", Account(2, "b"), NEW_TOKENS)
    assert result.kind == SWITCH
    assert result.warnings and "previous AniList sign-in" in result.warnings[0]
    assert state.trackers.get_account("anilist")["account"]["id"] == 2


def test_a_connection_changed_after_planning_is_not_overwritten(folder):
    root, state, store, keyring = folder
    plan = accounts.plan_connect(state, "anilist", Account(1, "a"))
    connect(state, store, "anilist", Account(5, "elsewhere"), OLD)
    keyring.log.clear()
    verified = accounts.Verified("anilist", Account(1, "a"), NEW_TOKENS)
    with pytest.raises(ConnectConflict):
        accounts.commit_connect(root, state, "anilist", verified, plan, token_store=store)
    assert keyring.writes() == []
    assert state.trackers.get_account("anilist")["account"]["id"] == 5


def test_mal_connect_keeps_the_refresh_token_and_access_expiry(folder):
    root, state, store, _ = folder
    connect(state, store, "mal", Account(7, "reader"), MAL_NEW, 2_000_000_000)
    block = state.trackers.get_account("mal")
    assert store.load("mal", block["connection_id"]) == MAL_NEW
    assert block["expires_at"] == 2_000_000_000


# ── disconnect ──────────────────────────────────────────────────────────

def _bound_config(root):
    config = Config(root)
    config.set("manga", [
        {"title": "A", "trackers": {"anilist": {"id": 1}, "mal": {"id": 2}}},
        {"title": "B", "trackers": {"anilist": {"id": 3}}},
        {"title": "C"},
    ])
    config.save()
    return config


def test_disconnect_removes_tokens_then_state_then_links(folder, monkeypatch):
    root, state, store, keyring = folder
    config = _bound_config(root)
    connect(state, store, "anilist", Account(1, "a"), OLD)
    connect(state, store, "mal", Account(7, "m"), MAL_OLD)
    add_snapshot(state, "A")
    cid = state.trackers.get_account("anilist")["connection_id"]
    events = keyring.log
    events.clear()
    real_state_save, real_config_save = state.save, config.save
    monkeypatch.setattr(state, "save", lambda: (events.append(("state-save",)), real_state_save()))
    monkeypatch.setattr(config, "save", lambda: (events.append(("config-save",)), real_config_save()))

    result = accounts.disconnect(config, state, "anilist", forget_links=True, token_store=store)

    assert result == accounts.DisconnectResult(True, 1, 2, True)
    names = [e[0] for e in events]
    first_delete = next(i for i, e in enumerate(events) if e[0] == "delete" and cid in e[1])
    assert first_delete < names.index("state-save") < names.index("config-save")
    assert names.count("config-save") == 1
    assert store.load("anilist", cid) is None
    mal = state.trackers.get_account("mal")
    assert store.load("mal", mal["connection_id"]) == MAL_OLD
    assert Config(root).get("manga")[0]["trackers"] == {"mal": {"id": 2}}
    assert "trackers" not in Config(root).get("manga")[1]


def test_disconnect_keeps_links_by_default(folder):
    root, state, store, _ = folder
    config = _bound_config(root)
    connect(state, store, "anilist", Account(1, "a"), OLD)
    before = (root / "config.yaml").read_bytes()
    result = accounts.disconnect(config, state, "anilist", token_store=store)
    assert (result.links, result.links_removed) == (2, False)
    assert (root / "config.yaml").read_bytes() == before


def test_disconnect_that_cannot_remove_tokens_changes_nothing_else(folder):
    root, state, store, keyring = folder
    config = _bound_config(root)
    connect(state, store, "anilist", Account(1, "a"), OLD)
    add_snapshot(state, "A")
    cid = state.trackers.get_account("anilist")["connection_id"]
    keyring.stuck.add(f"tracker:anilist:{cid}:access")
    before = files(root)
    with pytest.raises(DisconnectFailed, match="Nothing else was changed"):
        accounts.disconnect(config, state, "anilist", forget_links=True, token_store=store)
    assert files(root) == before
    assert state.trackers.get_account("anilist")["connection_id"] == cid


@pytest.mark.parametrize("fails", ["read", "backend"])
def test_disconnect_warns_of_a_sign_in_an_unreadable_keyring_may_keep(folder, monkeypatch,
                                                                      fails):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    cid = state.trackers.get_account("anilist")["connection_id"]
    keyring.stuck.add(f"tracker:anilist:{cid}:access")
    if fails == "read":
        keyring.fail_get = True
    else:
        monkeypatch.setattr(store, "_backend", lambda asks=True: 1 / 0)
    result = accounts.disconnect(Config(root), state, "anilist", token_store=store)
    assert result.connected and result.warnings == (
        "The old AniList sign-in may still be in the system keyring, which could not be "
        "opened. MeManga no longer uses it. To delete it, unlock the keyring and delete "
        f'the "memanga" entries for tracker:anilist:{cid[:8]}.',)
    assert cid not in result.warnings[0]
    assert State(config_dir=root).trackers.get_account("anilist") is None
    again = accounts.disconnect(Config(root), state, "anilist", token_store=store)
    assert (again.connected, again.warnings) == (False, ())


def test_disconnect_does_not_warn_of_a_sign_in_kept_in_the_file(folder):
    root, state, store, keyring = folder
    keyring.fail_set = keyring.fail_get = True
    connect(state, store, "anilist", Account(1, "a"), OLD)
    assert state.trackers.get_account("anilist")["token_store"] == FILE
    assert accounts.disconnect(Config(root), state, "anilist",
                               token_store=store).warnings == ()


def test_disconnect_warns_when_only_the_second_read_fails(folder, monkeypatch):
    root, state, store, keyring = folder
    connect(state, store, "mal", Account(7, "m"), MAL_OLD)
    real = keyring.get_password

    def get(service, key):
        if key.endswith(":refresh"):
            raise RuntimeError("closed again")
        return real(service, key)
    monkeypatch.setattr(keyring, "get_password", get)
    [warning] = accounts.disconnect(Config(root), state, "mal", token_store=store).warnings
    assert warning.startswith("The old MyAnimeList sign-in may still be")


def test_a_lost_token_file_is_no_reason_to_warn(folder):
    root, state, store, keyring = folder
    keyring.fail_set = keyring.fail_get = True
    connect(state, store, "anilist", Account(1, "a"), OLD)
    store.path.unlink()
    assert accounts.disconnect(Config(root), state, "anilist",
                               token_store=store).warnings == ()


def _closed(monkeypatch, keyring):
    """The keyring refuses everything until the returned function opens it."""
    def refuse(*_args):
        raise RuntimeError("closed")
    shut = monkeypatch.context()
    patch = shut.__enter__()
    for name in ("get_password", "set_password", "delete_password"):
        patch.setattr(keyring, name, refuse)
    return lambda: shut.__exit__(None, None, None)


@pytest.mark.parametrize("then", ["closed", "open", "switched"])
def test_a_sign_in_left_by_a_reconnect_is_not_forgotten(folder, monkeypatch, then):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    cid = state.trackers.get_account("anilist")["connection_id"]
    reopen = _closed(monkeypatch, keyring)
    for _already_in_file in (False, True):
        result, _plan = connect(state, store, "anilist", Account(1, "a"), NEW_TOKENS)
        assert (result.kind, result.token_store) == (SAME, FILE)
    assert store.load("anilist", cid) == NEW_TOKENS
    assert keyring.values
    if then == "switched":
        result, _plan = connect(state, store, "anilist", Account(2, "b"), NEW_TOKENS)
        assert result.warnings == (tokens.left_in_keyring_notice("anilist", cid),)
        reopen()
        return
    if then == "open":
        reopen()
    result = accounts.disconnect(Config(root), state, "anilist", token_store=store)
    if then == "open":
        assert result.warnings == () and keyring.values == {}
    else:
        assert result.warnings == (tokens.left_in_keyring_notice("anilist", cid),)
        reopen()


def test_a_reconnect_that_clears_the_old_entries_leaves_nothing_to_tell(folder, monkeypatch):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    keyring.fail_set = True
    result, _plan = connect(state, store, "anilist", Account(1, "a"), NEW_TOKENS)
    assert result.token_store == FILE and keyring.values == {}
    _closed(monkeypatch, keyring)
    assert accounts.disconnect(Config(root), state, "anilist",
                               token_store=store).warnings == ()


def test_old_entries_a_reconnect_could_not_delete_are_told_later(folder, monkeypatch):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    cid = state.trackers.get_account("anilist")["connection_id"]
    keyring.fail_set = True
    keyring.stuck.add(f"tracker:anilist:{cid}:access")
    connect(state, store, "anilist", Account(1, "a"), NEW_TOKENS)
    _closed(monkeypatch, keyring)
    assert accounts.disconnect(Config(root), state, "anilist", token_store=store).warnings == (
        tokens.left_in_keyring_notice("anilist", cid),)


def test_old_entries_that_cannot_be_deleted_do_not_stop_a_reconnect(folder):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    cid = state.trackers.get_account("anilist")["connection_id"]
    keyring.fail_set = True
    keyring.stuck.add(f"tracker:anilist:{cid}:access")
    result, _plan = connect(state, store, "anilist", Account(1, "a"), NEW_TOKENS)
    assert (result.kind, result.token_store) == (SAME, FILE)
    with pytest.raises(DisconnectFailed):
        accounts.disconnect(Config(root), state, "anilist", token_store=store)
    keyring.stuck.clear()
    assert accounts.disconnect(Config(root), state, "anilist",
                               token_store=store).warnings == ()
    assert keyring.values == {}


def test_disconnect_in_one_folder_leaves_the_other_folder_signed_in(tmp_path):
    shared = MemoryKeyring()
    folders = []
    for name in ("a", "b"):
        root = tmp_path / name
        root.mkdir()
        state = State(config_dir=root)
        store = TokenStore(root, keyring=shared)
        connect(state, store, "anilist", Account(1, "same-user"), OLD)
        folders.append((root, state, store))
    (root_b, state_b, store_b) = folders[1]
    accounts.disconnect(Config(root_b), state_b, "anilist", token_store=store_b)
    root_a, state_a, store_a = folders[0]
    block = state_a.trackers.get_account("anilist")
    assert store_a.load("anilist", block["connection_id"]) == OLD
    assert accounts.status(Config(root_a), state_a, store_a)[0].auth_state == "ok"


def test_disconnect_without_a_connection_can_still_forget_links(folder):
    root, state, store, _ = folder
    config = _bound_config(root)
    result = accounts.disconnect(config, state, "anilist", forget_links=True, token_store=store)
    assert result == accounts.DisconnectResult(False, 0, 2, True)
    assert accounts.bound_titles(Config(root), "anilist") == []


# ── status ──────────────────────────────────────────────────────────────

@posix_only
def test_status_reads_only(folder, monkeypatch):
    root, state, store, keyring = folder
    keyring.fail_set = True
    connect(state, store, "anilist", Account(1, "a"), OLD, 1_900_000_000)  # file store
    keyring.fail_set = False
    state.flush()
    os.chmod(store.path, 0o644)
    path = root / "state.json"
    before = (path.read_bytes(), path.stat().st_mtime_ns, files(root))
    keyring.log.clear()

    fresh = State(config_dir=root, recover=False)
    rows = accounts.status(Config(root), fresh, TokenStore(root, keyring=keyring),
                           now=1_900_000_000 - 20 * 86400)

    assert (path.read_bytes(), path.stat().st_mtime_ns, files(root)) == before
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o644  # reported, not changed
    assert {op for op, _ in keyring.log} <= {"get"}
    anilist, mal = rows
    assert (anilist.connected, anilist.auth_state, anilist.token_store) == (True, "ok", FILE)
    assert (anilist.expires_at, anilist.days_left, anilist.needs_attention) == (
        1_900_000_000, 20, False)
    assert not mal.connected and mal.auth_state is None
    for secret in SECRETS:
        assert secret not in repr(rows)


def test_a_connection_without_its_token_is_reported_not_repaired(folder):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    keyring.values.clear()
    state.flush()
    before = files(root)
    row = accounts.status(Config(root), state, store)[0]
    assert (row.auth_state, row.reason, row.token_store) == (
        "reauth_required", "sign-in not found", None)
    assert row.needs_attention
    assert files(root) == before
    assert state.trackers.get_account("anilist")["auth_state"] == "ok"


def test_an_unreadable_token_store_is_unknown(folder):
    root, state, store, keyring = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    keyring.fail_get = True
    assert state.trackers.get_account("anilist")["token_store"] == KEYRING
    row = accounts.status(Config(root), state, store)[0]
    assert (row.auth_state, row.reason) == ("unknown", "token store unavailable")


@pytest.mark.parametrize("content", [None, b'{"other": "settings"}'])
def test_a_lost_sign_in_file_is_not_found_while_the_keyring_fails(folder, content):
    root, state, store, keyring = folder
    keyring.fail_set = True
    connect(state, store, "anilist", Account(1, "a"), OLD)  # file store
    assert state.trackers.get_account("anilist")["token_store"] == FILE
    if content is None:
        store.path.unlink()
    else:
        store.path.write_bytes(content)
    keyring.fail_get = True
    state.flush()
    before = files(root)
    row = accounts.status(Config(root), state, store)[0]
    assert (row.auth_state, row.reason, row.token_store) == (
        "reauth_required", "sign-in not found", None)
    assert files(root) == before


def test_status_rows_for_mal_and_an_expiring_anilist_sign_in(folder):
    root, state, store, _ = folder
    _bound_config(root)
    connect(state, store, "anilist", Account(1, "a"), OLD, 1_900_000_000)
    connect(state, store, "mal", Account(7, "m"), MAL_OLD, 1_800_000_000)
    anilist, mal = accounts.status(Config(root), state, store, now=1_900_000_000 - 3 * 86400)
    assert anilist.days_left == 3 and anilist.needs_attention
    assert (anilist.bound, mal.bound) == (2, 1)
    assert mal.expires_at is None and mal.access_expires_at == 1_800_000_000
    assert mal.days_left is None and not mal.needs_attention
    assert not anilist.client_id_set


# ── Queued updates on disconnect and account change ───────────

MARK = {"since": "2026-11-29T03:10:00+00:00", "state": "pending", "attempts": 0}


def test_disconnect_reports_and_drops_the_queued_updates(folder):
    root, state, store, _ = folder
    config = _bound_config(root)
    connect(state, store, "anilist", Account(1, "a"), OLD)
    add_snapshot(state, "A")
    state.trackers.set_pending("A", "anilist", 101, MARK)
    state.trackers.set_pending("B", "anilist", 102, MARK)  # no snapshot yet
    state.flush()
    result = accounts.disconnect(config, state, "anilist", token_store=store)
    assert (result.snapshots, result.pending) == (2, 2)
    assert state.trackers.pending_pairs("anilist") == []
    assert "tracker_sync" not in State(config_dir=root)._data["manga"]["B"]


def test_an_account_switch_names_and_drops_the_queued_updates(folder):
    root, state, store, _ = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    add_snapshot(state, "A")
    state.trackers.set_pending("A", "anilist", 101, MARK)
    state.flush()
    plan = accounts.plan_connect(state, "anilist", Account(2, "b"))
    assert (plan.kind, plan.snapshots, plan.pending) == (SWITCH, 1, 1)
    connect(state, store, "anilist", Account(2, "b"), NEW_TOKENS)
    assert state.trackers.pending_pairs("anilist") == []
    same = accounts.plan_connect(state, "anilist", Account(2, "b"))
    assert same.pending == 0


def test_an_account_switch_counts_a_series_with_only_a_queued_update(folder):
    root, state, store, _ = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    add_snapshot(state, "A")
    state.trackers.set_pending("B", "anilist", 102, MARK)  # no snapshot yet
    plan = accounts.plan_connect(state, "anilist", Account(2, "b"))
    assert (plan.kind, plan.snapshots, plan.pending) == (SWITCH, 2, 1)
    assert state.trackers.disconnect("anilist") == plan.snapshots


def test_mark_reauth_required_only_touches_the_same_connection(folder):
    root, state, store, _ = folder
    connect(state, store, "anilist", Account(1, "a"), OLD)
    cid = state.trackers.get_account("anilist")["connection_id"]
    assert accounts.mark_reauth_required(state, "anilist", "f" * 32) is False
    assert state.trackers.get_account("anilist")["auth_state"] == "ok"
    assert accounts.mark_reauth_required(state, "anilist", cid, save=False) is True
    assert state._dirty is True
    assert State(config_dir=root).trackers.get_account("anilist")["auth_state"] == "ok"
    assert accounts.mark_reauth_required(state, "anilist", cid) is True
    reloaded = State(config_dir=root).trackers.get_account("anilist")
    assert reloaded["auth_state"] == "reauth_required"
