"""The keyring gateway: a keyring that does not answer (a locked Secret
Service collection whose prompt nobody answers) costs a caller at most the
wait, once; a read that must not prompt never reaches a locked collection."""

from __future__ import annotations

import sys
import threading
import time
import types

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import (
    InitError,
    KeyringLocked,
    NoKeyringError,
    PasswordDeleteError,
    PasswordSetError,
)

from memanga import keyring_access

WAIT_S = 0.5  # a bound, not a sleep: only an unanswered call waits it out

SESSION = "/org/freedesktop/secrets/collection/session"
LOGIN = "/org/freedesktop/secrets/collection/login"


class GatedKeyring(KeyringBackend):
    """Each call is recorded in ``calls``; while ``gated``, get and set wait
    for ``release`` (``entered`` tells the test one is waiting)."""

    priority = 1

    def __init__(self):
        super().__init__()
        self.values = {}
        self.calls = []
        self.gated = True
        self.entered = threading.Event()
        self.release = threading.Event()
        self.deleted = threading.Event()
        self.error = None

    def _gate(self, name):
        self.calls.append(name)
        if self.error is not None:
            raise self.error
        if self.gated:
            self.entered.set()
            self.release.wait()

    def get_password(self, service, username):
        self._gate("get")
        return self.values.get((service, username))

    def set_password(self, service, username, password):
        self._gate("set")
        self.values[(service, username)] = password

    def delete_password(self, service, username):
        self.calls.append("delete")
        self.values.pop((service, username), None)
        self.deleted.set()


@pytest.fixture
def gated():
    keyring_access.call(lambda: None, wait=30)  # the keyring thread is up and idle
    backend = GatedKeyring()
    keyring.set_keyring(backend)  # the conftest fixture puts its own back
    yield backend
    backend.release.set()


def test_an_unanswered_call_ends_with_the_wait(gated):
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.get_password("memanga", "app_password", wait=WAIT_S)
    assert gated.entered.is_set()
    assert gated.calls == ["get"]


def test_while_a_call_is_unanswered_the_next_fails_at_once(gated):
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.get_password("memanga", "app_password", wait=WAIT_S)
    assert gated.entered.is_set()
    started = time.monotonic()
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.get_password("memanga", "app_password", wait=30)
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.set_password("memanga", "app_password", "pw", wait=30)
    assert time.monotonic() - started < 5  # neither queued behind the first
    assert gated.calls == ["get"]
    assert keyring_access.settled(0) is False


def test_calls_work_again_once_the_keyring_answers(gated):
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.get_password("memanga", "app_password", wait=WAIT_S)
    gated.release.set()
    assert keyring_access.settled(30)
    gated.gated = False
    gated.values[("memanga", "app_password")] = "kept"
    assert keyring_access.get_password("memanga", "app_password", wait=30) == "kept"


def test_a_write_that_lands_late_is_taken_back(gated):
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.set_password("memanga", "app_password", "late-pw", wait=WAIT_S)
    gated.release.set()
    assert gated.deleted.wait(30)
    assert keyring_access.settled(30)
    assert gated.values == {}
    assert gated.calls == ["set", "get", "delete"]


def test_a_write_in_time_is_read_back_and_kept(gated):
    gated.gated = False
    assert keyring_access.set_password("memanga", "app_password", "pw", wait=30) == "pw"
    assert gated.values == {("memanga", "app_password"): "pw"}
    keyring_access.delete_password("memanga", "app_password", wait=30)
    assert gated.values == {}


class BackendsOwnError(Exception):
    """Like pywin32's or D-Bus's: no type of the keyring package."""


@pytest.mark.parametrize("error, locked, missing", [
    (KeyringLocked("pw in the text"), True, False),  # a dismissed unlock prompt
    (NoKeyringError("pw in the text"), False, True),
    (ImportError("pw in the text"), False, True),
    (InitError("pw in the text"), False, False),
    (RuntimeError("pw in the text"), False, False),
    (BackendsOwnError("pw in the text"), False, False),
])
def test_every_keyring_error_becomes_one_type_without_its_text(gated, error, locked, missing):
    gated.gated = False
    gated.error = error
    with pytest.raises(keyring_access.KeyringFailed) as raised:
        keyring_access.get_password("memanga", "app_password", wait=30)
    assert raised.value.__cause__ is error
    assert raised.value.locked is locked
    assert raised.value.missing is missing
    assert str(raised.value) == type(error).__name__
    # An error is an answer: the next call goes through.
    gated.error = None
    assert keyring_access.get_password("memanga", "app_password", wait=30) is None


def test_an_unanswered_keyring_may_hold_a_password():
    assert keyring_access.KeyringUnanswered("x").locked is True


def test_an_exit_on_the_keyring_thread_is_not_a_keyring_error(gated):
    gated.gated = False
    gated.error = SystemExit(3)
    with pytest.raises(SystemExit):
        keyring_access.get_password("memanga", "app_password", wait=30)


def test_a_thread_that_cannot_start_fails_this_call_only(gated, monkeypatch):
    gated.gated = False
    monkeypatch.setitem(keyring_access._state, "jobs", None)

    def refuse(self):
        raise RuntimeError("can't start new thread")
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", refuse)
        with pytest.raises(keyring_access.KeyringFailed) as raised:
            keyring_access.get_password("memanga", "app_password", wait=30)
        assert raised.value.locked is False
    assert keyring_access.set_password("memanga", "app_password", "pw", wait=5) == "pw"


def test_the_keyring_thread_never_holds_the_process(gated):
    gated.gated = False
    keyring_access.get_password("memanga", "app_password", wait=30)
    threads = [t for t in threading.enumerate() if t.name == keyring_access.THREAD_NAME]
    assert threads and all(t.daemon for t in threads)


def test_the_default_wait_is_set_and_reset(gated):
    keyring_access.set_default_wait(WAIT_S)
    with pytest.raises(keyring_access.KeyringUnanswered, match="0.5 s"):
        keyring_access.get_password("memanga", "app_password")
    keyring_access.reset()
    assert keyring_access.settled(0)
    assert keyring_access._state["wait"] == keyring_access.WAIT_S == 120.0


def test_a_read_that_must_not_prompt_stops_before_a_locked_keyring(gated, monkeypatch):
    gated.gated = False
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "locked")
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.get_password("memanga", "app_password", wait=30, prompt=False)
    assert gated.calls == []
    # Not stuck: it never waited.
    assert keyring_access.settled(0)
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "ready")
    gated.values[("memanga", "app_password")] = "kept"
    assert keyring_access.get_password("memanga", "app_password", wait=30,
                                       prompt=False) == "kept"


def test_a_read_that_may_prompt_reads_a_locked_keyring(gated, monkeypatch):
    gated.gated = False
    gated.values[("memanga", "app_password")] = "kept"
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "locked")
    assert keyring_access.get_password("memanga", "app_password", wait=30) == "kept"


def test_a_refused_question_is_remembered_until_one_is_answered(gated, monkeypatch):
    gated.gated = False
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "locked")

    def ask(prompt):
        keyring_access.get_password("memanga", "app_password", wait=30, prompt=prompt)
    with pytest.raises(keyring_access.KeyringUnanswered):
        ask(False)
    assert not keyring_access.refused(), "nobody was asked"
    read = keyring.get_password

    def dismissed(service, key):
        raise KeyringLocked("Failed to unlock the collection!")
    monkeypatch.setattr(keyring, "get_password", dismissed)
    with pytest.raises(keyring_access.KeyringFailed):
        ask(True)
    assert keyring_access.refused()
    with pytest.raises(keyring_access.KeyringUnanswered):
        ask(False)
    assert keyring_access.refused()
    monkeypatch.setattr(keyring, "get_password", read)
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "ready")
    ask(True)
    assert keyring_access.refused(), "an open store asked nothing"
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "locked")
    ask(True)
    assert not keyring_access.refused()


@pytest.mark.parametrize("name", ["set_password", "delete_password"])
@pytest.mark.parametrize(("error", "refused"), [
    (KeyringLocked("dismissed"), True), (PasswordDeleteError("no such password"), False)])
def test_a_refused_change_counts_and_a_missing_password_does_not(gated, monkeypatch, name,
                                                                 error, refused):
    def fail(*args):
        raise error
    monkeypatch.setattr(keyring, name, fail)
    args = ("memanga", "app_password") + (("new",) if name == "set_password" else ())
    with pytest.raises(keyring_access.KeyringFailed):
        getattr(keyring_access, name)(*args, wait=30, prompt=False)
    assert not keyring_access.refused()
    with pytest.raises(keyring_access.KeyringFailed):
        getattr(keyring_access, name)(*args, wait=30)
    assert keyring_access.refused() is refused


@pytest.mark.parametrize("module", ["macOS", "kwallet", "libsecret"])
def test_a_keyring_that_asks_by_itself_is_left_alone_after_a_refusal(monkeypatch, module):
    backend = type("Keyring", (), {"__module__": f"keyring.backends.{module}"})()
    monkeypatch.setattr(keyring, "get_keyring", lambda: backend)
    answers, questions = ["kept", KeyringLocked("denied"), "kept", "kept"], []

    def get(service, key):
        questions.append(key)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(keyring, "get_password", get)
    for name in ("set_password", "delete_password"):
        monkeypatch.setattr(keyring, name, lambda *args, name=name: questions.append(name))

    def read(prompt):
        return keyring_access.get_password("memanga", "k", wait=30, prompt=prompt)
    assert read(False) == "kept"
    with pytest.raises(keyring_access.KeyringFailed):
        read(True)
    for silent in (lambda: read(False),
                   lambda: keyring_access.set_password("memanga", "k", "v", wait=30, prompt=False),
                   lambda: keyring_access.delete_password("memanga", "k", wait=30, prompt=False)):
        with pytest.raises(keyring_access.KeyringUnanswered):
            silent()
    assert questions == ["k", "k"]
    assert (read(True), read(False)) == ("kept", "kept")
    answers += [KeyringLocked("denied")]
    with pytest.raises(keyring_access.KeyringFailed):
        read(False)
    assert keyring_access.refused(), "it asked although it was only to look"


class _Wallet:
    """KWallet: any call opens the window while it is closed; only a read
    says that the user refused it."""

    def __init__(self, opens=False):
        self.opens, self.windows, self.values = opens, 0, {("memanga", "k"): "kept"}

    def _open(self, refusal):
        self.windows += 1
        if not self.opens:
            raise refusal

    def get_password(self, service, key):
        self._open(KeyringLocked("Failed to unlock the keyring!"))
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self._open(PasswordSetError("Cancelled by user"))
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        self._open(PasswordDeleteError("Cancelled by user"))
        del self.values[(service, key)]


_Wallet.__module__ = "keyring.backends.kwallet"


@pytest.mark.parametrize(("change", "left"), [
    (lambda: keyring_access.set_password("memanga", "k", "new", wait=30), {("memanga", "k"): "new"}),
    (lambda: keyring_access.delete_password("memanga", "k", wait=30), {})], ids=["set", "delete"])
def test_a_wallet_refused_for_a_change_is_not_asked_again(monkeypatch, change, left):
    wallet = _Wallet()
    monkeypatch.setattr(keyring, "get_keyring", lambda: wallet)
    for name in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, name, getattr(wallet, name))
    with pytest.raises(keyring_access.KeyringFailed) as failed:
        change()
    assert failed.value.locked
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.get_password("memanga", "k", wait=30, prompt=False)
    assert (wallet.windows, wallet.values) == (1, {("memanga", "k"): "kept"})
    wallet.opens = True
    change()
    assert wallet.values == left


@pytest.mark.parametrize("change", [
    lambda **ask: keyring_access.set_password("memanga", "app_password", "new", wait=30, **ask),
    lambda **ask: keyring_access.delete_password("memanga", "app_password", wait=30, **ask),
], ids=["set", "delete"])
def test_a_change_that_must_not_prompt_stops_before_a_locked_keyring(gated, monkeypatch, change):
    gated.gated = False
    gated.values[("memanga", "app_password")] = "kept"
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "locked")
    with pytest.raises(keyring_access.KeyringUnanswered):
        change(prompt=False)
    assert gated.values == {("memanga", "app_password"): "kept"}
    change()
    assert gated.values != {("memanga", "app_password"): "kept"}


def test_only_a_save_that_may_prompt_reaches_a_service_that_holds_nothing_yet(monkeypatch):
    _secret_service(monkeypatch, missing=True)
    calls = []
    monkeypatch.setattr(keyring, "set_password", lambda *args: calls.append("set"))
    monkeypatch.setattr(keyring, "get_password", lambda *args: "new")
    monkeypatch.setattr(keyring, "delete_password", lambda *args: calls.append("delete"))
    for prompt in (True, False):
        keyring_access.delete_password("memanga", "app_password", wait=30, prompt=prompt)
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.set_password("memanga", "app_password", "new", wait=30, prompt=False)
    assert calls == []
    keyring_access.set_password("memanga", "app_password", "new", wait=30)
    assert calls == ["set"]


def test_a_delete_reaches_the_rest_of_a_chain_when_the_first_has_no_collection(monkeypatch):
    gone = []
    other = types.SimpleNamespace(delete_password=lambda *args: gone.append(args))
    _secret_service(monkeypatch, missing=True, chained=[other])
    keyring_access.delete_password("memanga", "app_password", wait=30)
    assert gone == [("memanga", "app_password")]


@pytest.mark.parametrize("prompt", [True, False])
@pytest.mark.parametrize("held, written", [("old", [""]), (None, []), ("", [])])
def test_an_empty_value_asks_for_no_collection(monkeypatch, prompt, held, written):
    asked, changed = [], []

    class Other:
        def get_password(self, service, key):
            return held

        def set_password(self, service, key, value):
            changed.append(value)

    _secret_service(monkeypatch, missing=True, chained=[Other()])
    monkeypatch.setattr(keyring, "set_password", lambda *args: asked.append(args))
    assert keyring_access.set_password("memanga", "app_password", "", wait=30, prompt=prompt) == ""
    assert (asked, changed) == ([], written)


def test_an_empty_value_still_asks_a_locked_collection(monkeypatch):
    _secret_service(monkeypatch, locked=True)
    asked = []
    monkeypatch.setattr(keyring, "set_password", lambda *args: asked.append(args))
    monkeypatch.setattr(keyring, "get_password", lambda *args: "")
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.set_password("memanga", "app_password", "", wait=30, prompt=False)
    assert asked == []
    keyring_access.set_password("memanga", "app_password", "", wait=30)
    assert asked == [("memanga", "app_password", "")]


@pytest.fixture
def library_reads(monkeypatch):
    """The reads that reach the keyring library, which answers "asked"."""
    reads = []
    monkeypatch.setattr(keyring, "get_password",
                        lambda service, key: reads.append((service, key)) or "asked")
    return reads


@pytest.mark.parametrize("prompt", [True, False])
def test_a_service_that_holds_nothing_yet_is_not_read(monkeypatch, library_reads, prompt):
    _secret_service(monkeypatch, missing=True)
    assert keyring_access.get_password("memanga", "app_password", wait=30, prompt=prompt) is None
    assert library_reads == []


@pytest.mark.parametrize(("collections", "preferred"), [
    ((), None),
    (None, None),
], ids=["closed database", "listing fails"])
def test_a_password_that_may_be_elsewhere_is_unread_not_none(monkeypatch, library_reads,
                                                             collections, preferred):
    _secret_service(monkeypatch, missing=True, collections=collections, preferred=preferred)
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.get_password("memanga", "app_password", wait=30, prompt=False)
    assert library_reads == []
    assert keyring_access.get_password("memanga", "app_password", wait=30) == "asked"


@pytest.mark.parametrize("prompt", [True, False])
@pytest.mark.parametrize(("collections", "preferred"), [
    ((SESSION, LOGIN), None),
    ((LOGIN,), None),
    ((SESSION, LOGIN), "/org/freedesktop/secrets/collection/gone"),
], ids=["other collection", "no session", "preferred gone"])
def test_no_new_default_collection_is_asked_for_beside_another(monkeypatch, library_reads,
                                                               collections, preferred, prompt):
    _secret_service(monkeypatch, missing=True, collections=collections, preferred=preferred)
    changes = []
    monkeypatch.setattr(keyring, "set_password", lambda *args: changes.append("set"))
    monkeypatch.setattr(keyring, "delete_password", lambda *args: changes.append("delete"))
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.get_password("memanga", "app_password", wait=30, prompt=prompt)
    keyring_access.set_password("memanga", "app_password", "", wait=30, prompt=prompt)
    keyring_access.delete_password("memanga", "app_password", wait=30, prompt=prompt)
    assert (library_reads, changes) == ([], [])


@pytest.mark.parametrize("held, written", [("old", [""]), (None, []), ("", [])])
def test_an_empty_value_clears_the_copy_of_the_next_keyring(monkeypatch, held, written):
    first, second = [], []
    other = types.SimpleNamespace(get_password=lambda *args: held,
                                  set_password=lambda _s, _k, value: second.append(value))
    _secret_service(monkeypatch, chained=[other])
    monkeypatch.setattr(keyring, "set_password", lambda _s, _k, value: first.append(value))
    monkeypatch.setattr(keyring, "get_password", lambda *args: "")
    keyring_access.set_password("memanga", "app_password", "", wait=30)
    assert (first, second) == ([""], written)


def test_the_next_keyring_of_a_chain_is_read_when_the_first_has_no_collection(monkeypatch):
    class Holds:
        def __init__(self, secret):
            self.secret = secret

        def get_password(self, service, key):
            return self.secret

    seen = _secret_service(monkeypatch, missing=True,
                           chained=[Holds(None), Holds("kept"), Holds("later")])
    assert keyring_access.get_password("memanga", "app_password", wait=30) == "kept"
    assert seen.closed == 1


def test_an_empty_chain_is_read_as_before(monkeypatch, library_reads):
    _secret_service(monkeypatch, chained="empty")
    assert keyring_access.get_password("memanga", "app_password", wait=30,
                                       prompt=False) == "asked"


# ── the Secret Service check, with stand-ins for secretstorage ─────────


class ItemNotFoundException(Exception):
    pass


def _secret_service(monkeypatch, *, locked=False, missing=False, no_bus=False, broken=False,
                    preferred=None, chained=None, collections=(SESSION,)):
    """Make the active backend look like keyring's Secret Service backend
    (or a chain starting with it) over a stand-in secretstorage."""
    seen = SimpleRecord()

    class Connection:
        def close(self):
            seen.closed += 1

    def dbus_init():
        if no_bus:
            raise OSError("no session bus")
        return Connection()

    class Collection:
        def __init__(self, connection, path="/org/freedesktop/secrets/aliases/default"):
            seen.paths.append(path)
            if missing:
                raise ItemNotFoundException("Item does not exist!")
            if broken:
                raise RuntimeError("the service went away")

        def is_locked(self):
            return locked

    def get_all_collections(connection):
        if collections is None:
            raise RuntimeError("the service went away")
        for path in collections:
            yield types.SimpleNamespace(collection_path=path)

    exceptions = types.ModuleType("secretstorage.exceptions")
    exceptions.ItemNotFoundException = ItemNotFoundException
    module = types.ModuleType("secretstorage")
    module.dbus_init, module.Collection, module.exceptions = dbus_init, Collection, exceptions
    module.get_all_collections = get_all_collections
    monkeypatch.setitem(sys.modules, "secretstorage", module)
    monkeypatch.setitem(sys.modules, "secretstorage.exceptions", exceptions)

    service = type("Keyring", (), {"__module__": "keyring.backends.SecretService",
                                   "__qualname__": "Keyring"})()
    if preferred:
        service.preferred_collection = preferred
    active = service
    if chained is not None:
        from keyring.backends import chainer

        class Chain:
            backends = [service, *chained] if chained != "empty" else []

        monkeypatch.setattr(chainer, "ChainerBackend", Chain)
        active = Chain()
    monkeypatch.setattr(keyring, "get_keyring", lambda: active)
    return seen


class SimpleRecord:
    def __init__(self):
        self.closed = 0
        self.paths = []


def _first_store():
    return keyring_access._store_of(keyring_access._backends()[0])


def test_an_unlocked_collection_needs_no_prompt(monkeypatch):
    seen = _secret_service(monkeypatch)
    assert _first_store() == "ready"
    assert (seen.paths, seen.closed) == (["/org/freedesktop/secrets/aliases/default"], 1)


@pytest.mark.parametrize("state", ["locked", "missing"])
def test_a_locked_and_a_missing_collection_are_told_apart(monkeypatch, state):
    seen = _secret_service(monkeypatch, **{state: True})
    assert _first_store() == state
    assert seen.closed == 1


@pytest.mark.parametrize("state", ["no_bus", "broken"])
def test_a_check_that_fails_lets_the_bounded_read_go_on(monkeypatch, state):
    _secret_service(monkeypatch, **{state: True})
    assert _first_store() == "ready"


def test_the_preferred_collection_is_the_one_checked(monkeypatch):
    seen = _secret_service(monkeypatch, locked=True, preferred="/org/freedesktop/secrets/c/x")
    assert _first_store() == "locked"
    assert seen.paths == ["/org/freedesktop/secrets/c/x"]


def test_a_chain_is_judged_by_its_first_backend(monkeypatch):
    _secret_service(monkeypatch, locked=True, chained=[object()])
    assert _first_store() == "locked"


def test_other_backends_are_not_checked(monkeypatch):
    # The in-memory keyring of the tests, then one without secretstorage.
    assert _first_store() == "ready"
    _secret_service(monkeypatch, locked=True)
    monkeypatch.setitem(sys.modules, "secretstorage", None)
    assert _first_store() == "ready"
