"""The keyring gateway: a keyring that does not answer (a locked Secret
Service collection whose prompt nobody answers) costs a caller at most the
wait, once; a read that must not prompt never reaches a locked collection."""

from __future__ import annotations

import sys
import threading
import time
import types
from functools import partial

import keyring
import pytest
from keyring.backend import KeyringBackend, SchemeSelectable
from keyring.errors import (
    KeyringError,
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


def _keepassxc_without_a_database(text):
    error = InitError(text)
    error.__cause__ = type("PromptDismissedException", (Exception,), {})("Prompt dismissed.")
    return error


@pytest.mark.parametrize("error, locked, missing", [
    (KeyringLocked("pw in the text"), True, False),  # a dismissed unlock prompt
    (NoKeyringError("pw in the text"), False, True),
    (ImportError("pw in the text"), False, True),
    (InitError("pw in the text"), False, False),
    (_keepassxc_without_a_database("pw in the text"), True, False),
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


def _outcome_of(call, *args):
    """Run ``call`` on a thread; a list that gets its result or its error."""
    got = []

    def run():
        try:
            got.append(call("memanga", "app_password", *args, wait=30))
        except keyring_access.KeyringFailed as error:
            got.append(error)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return got, thread


def test_a_read_that_waits_ends_soon_once_the_app_closes(gated):
    keyring_access.set_default_wait(0.1)
    got, thread = _outcome_of(keyring_access.get_password)
    assert gated.entered.wait(5)
    keyring_access.stop_waiting()
    thread.join(5)
    assert [type(answer) for answer in got] == [keyring_access.KeyringUnanswered]
    keyring_access.reset()
    got, thread = _outcome_of(keyring_access.get_password)
    thread.join(0.6)
    assert not got, "the next run waits its full time again"


def test_a_read_that_starts_while_the_app_closes_waits_the_default_time(gated):
    keyring_access.set_default_wait(0.1)
    keyring_access.stop_waiting()
    got, thread = _outcome_of(keyring_access.get_password)
    thread.join(5)
    assert [type(answer) for answer in got] == [keyring_access.KeyringUnanswered]


def test_a_read_answered_while_the_app_closes_is_used(gated):
    gated.gated = False
    gated.values[("memanga", "app_password")] = "pw"
    keyring_access.stop_waiting()
    assert keyring_access.get_password("memanga", "app_password", wait=30) == "pw"


def test_a_write_keeps_its_time_while_the_app_closes(gated):
    keyring_access.set_default_wait(0.1)
    got, thread = _outcome_of(keyring_access.set_password, "pw")
    assert gated.entered.wait(5)
    keyring_access.stop_waiting()
    thread.join(0.8)
    assert not got
    gated.release.set()
    thread.join(5)
    assert got == ["pw"]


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
    other = _Copies()
    _secret_service(monkeypatch, missing=True, chained=[other])
    keyring_access.delete_password("memanga", "app_password", wait=30)
    assert other.held is None


@pytest.mark.parametrize("prompt", [True, False])
@pytest.mark.parametrize("held, left", [("old", None), (None, None), ("", "")])
def test_an_empty_value_asks_for_no_collection(monkeypatch, prompt, held, left):
    asked, other = [], _Copies(held)
    _secret_service(monkeypatch, missing=True, chained=[other])
    monkeypatch.setattr(keyring, "set_password", lambda *args: asked.append(args))
    assert keyring_access.set_password("memanga", "app_password", "", wait=30, prompt=prompt) == ""
    assert (asked, other.held) == ([], left)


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
    entries = ["open", "locked"]
    _secret_service(monkeypatch, missing=True, collections=collections, preferred=preferred, entries=entries)
    changes = []
    monkeypatch.setattr(keyring, "set_password", lambda *args: changes.append("set"))
    monkeypatch.setattr(keyring, "delete_password", lambda *args: changes.append("delete"))
    with pytest.raises(keyring_access.KeyringUnanswered):
        keyring_access.get_password("memanga", "app_password", wait=30, prompt=prompt)
    for change in (lambda: keyring_access.set_password("memanga", "app_password", "", wait=30, prompt=prompt),
                   lambda: keyring_access.delete_password("memanga", "app_password", wait=30, prompt=prompt)):
        with pytest.raises(keyring_access.KeyringUnanswered):
            change()
        assert entries == ["locked"], "an open collection is cleared, a locked one is told"
    entries.clear()
    change()
    assert keyring_access.get_password("memanga", "app_password", wait=30, prompt=prompt) is None
    assert (library_reads, changes) == ([], [])


@pytest.mark.parametrize("entries, answer", [(["open"], None), (["locked"], None), ([], "old")])
def test_an_older_copy_never_stands_in_for_a_password_that_cannot_be_read(monkeypatch, entries, answer):
    second = _Copies("old")
    _secret_service(monkeypatch, missing=True, collections=(SESSION, LOGIN), chained=[second], entries=entries)
    if answer:
        assert keyring_access.get_password("memanga", "app_password", wait=30, prompt=False) == answer
        return
    with pytest.raises(keyring_access.KeyringNotAsked):
        keyring_access.get_password("memanga", "app_password", wait=30, prompt=False)
    assert second.reads == 0


def test_a_default_that_comes_back_while_it_is_cleared_is_cleared_too(monkeypatch):
    """GNOME sets the default collection again as soon as it is asked for one."""
    entries, states = ["open"], iter(["other"])
    _secret_service(monkeypatch, collections=(SESSION, LOGIN), entries=entries)
    monkeypatch.setattr(keyring_access, "_store_of", lambda _backend: next(states, "ready"))
    keyring_access.set_password("memanga", "app_password", "", wait=30)
    assert entries == []


def test_a_later_keyring_that_was_refused_is_not_asked_again(monkeypatch):
    wallet = _Wallet()
    _secret_service(monkeypatch, chained=[wallet])
    monkeypatch.setattr(keyring_access, "_store_of",
                        lambda backend: "unsure" if backend is wallet else "missing")
    with pytest.raises(keyring_access.KeyringFailed):
        keyring_access.delete_password("memanga", "k", wait=30)
    for name in ("get_password", "delete_password"):
        with pytest.raises(keyring_access.KeyringUnanswered):
            getattr(keyring_access, name)("memanga", "k", wait=30, prompt=False)
    assert wallet.windows == 1


class _Copies:
    """A keyring after the first, holding a copy of the secret."""

    def __init__(self, held="old"):
        self.held, self.reads = held, 0

    def get_password(self, *_key):
        self.reads += 1
        return self.held

    def delete_password(self, *_key):
        self.held = None


@pytest.mark.parametrize("change", [
    lambda: keyring_access.set_password("memanga", "app_password", "", wait=30),
    lambda: keyring_access.delete_password("memanga", "app_password", wait=30)], ids=["clear", "delete"])
def test_a_cleared_secret_leaves_no_copy_in_the_next_keyring(monkeypatch, change):
    other = _Copies()
    _secret_service(monkeypatch, chained=[other])
    for name, answer in (("set_password", None), ("get_password", ""), ("delete_password", None)):
        monkeypatch.setattr(keyring, name, lambda *args, answer=answer: answer)
    change()
    assert other.held is None


def test_a_next_keyring_that_may_ask_is_left_alone(monkeypatch):
    """A saved or cleared password never opens the window of another store."""
    asks_kind = type("Keyring", (_Copies,), {"__module__": "keyring.backends.libsecret"})
    asks = asks_kind()
    _secret_service(monkeypatch, chained=[asks])
    saved = {}
    monkeypatch.setattr(keyring, "set_password", lambda _s, key, value: saved.update({key: value}))
    monkeypatch.setattr(keyring, "get_password", lambda _s, key: saved.get(key))
    monkeypatch.setattr(keyring, "delete_password", lambda _s, key: saved.pop(key))
    for value in ("new", ""):
        assert keyring_access.set_password("memanga", "k", value, wait=30) == value
    keyring_access.delete_password("memanga", "k", wait=30)
    assert (saved, asks.reads) == ({}, 0)


def test_a_copy_beside_a_next_keyring_that_cannot_be_read_is_still_cleared(monkeypatch):
    """The unreadable one is passed over; a store without its default is
    cleared where it is open."""
    def refuse(*_key):
        raise KeyringError("no")

    entries, last = ["open", "locked"], _Copies()
    unreadable, gone = _Copies(), type("Gone", (_Copies, SchemeSelectable), {})()
    monkeypatch.setattr(unreadable, "get_password", refuse)
    _secret_service(monkeypatch, chained=[unreadable, gone, last], entries=entries)
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "other" if backend is gone else "ready")
    for name, answer in (("set_password", None), ("get_password", "")):
        monkeypatch.setattr(keyring, name, lambda *args, answer=answer: answer)
    for name in ("set_password", "delete_password"):
        with pytest.raises(keyring_access.KeyringUnanswered, match="still holds"):
            getattr(keyring_access, name)("memanga", "app_password", *([""] if name[0] == "s" else []), wait=30)
    assert (entries, gone.reads, last.held) == (["locked"], 0, None)


def test_a_secret_only_the_next_keyring_holds_is_deleted(monkeypatch):
    def missing(*_key):
        raise PasswordDeleteError("not found")

    other = _Copies()
    _secret_service(monkeypatch, chained=[other])
    monkeypatch.setattr(keyring, "delete_password", missing)
    keyring_access.delete_password("memanga", "k", wait=30)
    assert other.held is None
    with pytest.raises(keyring_access.KeyringFailed):
        keyring_access.delete_password("memanga", "k", wait=30)


def _chain(monkeypatch, *backends):
    from keyring.backends import chainer

    chain = type("Chain", (), {"backends": list(backends)})()
    monkeypatch.setattr(chainer, "ChainerBackend", type(chain))
    monkeypatch.setattr(keyring, "get_keyring", lambda: chain)
    for name in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, name, getattr(backends[0], name))


def test_a_refused_keyring_does_not_silence_another(monkeypatch):
    """A tracker without a refresh token: its None goes on to the next one."""
    first, second = _Wallet(), type("Keyring", (_Copies,), {"__module__": "keyring.backends.libsecret"})(None)
    _chain(monkeypatch, first, second)
    with pytest.raises(keyring_access.KeyringFailed):
        keyring_access.get_password("memanga", "k", wait=30)
    first.opens = True
    assert keyring_access.refused()
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "ready" if backend is first else "unsure")
    assert keyring_access.get_password("memanga", "refresh", wait=30, prompt=False) is None
    assert second.reads == 1


@pytest.mark.parametrize("change", [
    lambda: keyring_access.get_password("memanga", "app_password", wait=30, prompt=False),
    lambda: keyring_access.set_password("memanga", "app_password", "", wait=30),
    lambda: keyring_access.delete_password("memanga", "app_password", wait=30)], ids=["read", "clear", "delete"])
def test_a_locked_second_store_is_no_refusal_of_an_open_wallet(monkeypatch, change):
    """Tracker sign-ins in the wallet stay readable for automatic syncs."""
    wallet = _Wallet(opens=True)
    _secret_service(monkeypatch, locked=True, entries=["locked"])
    _chain(monkeypatch, wallet, keyring.get_keyring())
    wallet.values[("memanga", "app_password")] = None
    with pytest.raises(keyring_access.KeyringUnanswered):
        change()
    assert not keyring_access.refused()
    assert keyring_access.get_password("memanga", "k", wait=30, prompt=False) == "kept"


@pytest.mark.parametrize("prompt", [True, False])
def test_a_locked_second_store_that_holds_nothing_is_not_asked(monkeypatch, prompt):
    """An AniList sign-in has no refresh token: looking for one goes on to the next store."""
    wallet = _Wallet(opens=True)
    _secret_service(monkeypatch, locked=True, collections=(LOGIN,))
    _chain(monkeypatch, wallet, keyring.get_keyring())
    assert keyring_access.get_password("memanga", "app_password", wait=30, prompt=prompt) is None


@pytest.mark.parametrize("change", [
    lambda: keyring_access.get_password("memanga", "app_password", wait=30, prompt=False),
    lambda: keyring_access.delete_password("memanga", "app_password", wait=30)], ids=["read", "delete"])
@pytest.mark.parametrize("collections", [(LOGIN,), ()], ids=["locked", "closed"])
def test_a_locked_keepassxc_behind_an_open_wallet_may_hold_a_copy(monkeypatch, change, collections):
    wallet = _Wallet(opens=True)
    _secret_service(monkeypatch, locked=True, collections=collections, owners=("keepassxc", "nobody"))
    _chain(monkeypatch, wallet, keyring.get_keyring())
    wallet.values[("memanga", "app_password")] = None
    with pytest.raises(keyring_access.KeyringNotAsked):
        change()


def test_an_open_keepassxc_behind_an_open_wallet_is_not_asked_for_its_entry(monkeypatch):
    """Its database is open; each entry stays locked until its window is answered."""
    wallet, entries = _Wallet(opens=True), ["locked"]
    _secret_service(monkeypatch, collections=(LOGIN,), entries=entries, owners=("keepassxc", "nobody"))
    _chain(monkeypatch, wallet, keyring.get_keyring())
    monkeypatch.setattr(type(keyring_access._backends()[1]), "get_password", _asked, raising=False)
    with pytest.raises(keyring_access.KeyringNotAsked):
        keyring_access.get_password("memanga", "app_password", wait=30, prompt=False)
    wallet.values[("memanga", "app_password")] = "token"
    with pytest.raises(keyring_access.KeyringNotAsked):
        keyring_access.delete_password("memanga", "app_password", wait=30)
    assert entries == ["locked"]


def test_an_open_second_store_is_read(monkeypatch):
    _secret_service(monkeypatch, collections=(LOGIN,), entries=["open"])
    _chain(monkeypatch, _Wallet(opens=True), keyring.get_keyring())
    monkeypatch.setattr(type(keyring_access._backends()[1]), "get_password", lambda *_key: "there", raising=False)
    assert keyring_access.get_password("memanga", "app_password", wait=30, prompt=False) == "there"


def test_only_the_open_part_of_keepassxc_is_searched(monkeypatch):
    entries = ["open"]
    _secret_service(monkeypatch, locked=True, collections=(SESSION, LOGIN), entries=entries,
                    owners=("keepassxc", "gnome"))
    wallet = _Wallet(opens=True)
    wallet.values[("memanga", "app_password")] = "token"
    _chain(monkeypatch, wallet, keyring.get_keyring())
    with pytest.raises(keyring_access.KeyringNotAsked):
        keyring_access.delete_password("memanga", "app_password", wait=30)
    assert entries == []


def test_a_sign_in_is_deleted_without_a_question_about_a_locked_copy(monkeypatch):
    from memanga.trackers.tokens import _SystemKeyring

    wallet = _Wallet(opens=True)
    _secret_service(monkeypatch, locked=True, entries=["locked"])
    _chain(monkeypatch, wallet, keyring.get_keyring())
    wallet.values[("memanga", "app_password")] = "token"
    backend = _SystemKeyring()
    for call in (backend.delete_password, backend.get_password):
        with pytest.raises(keyring_access.KeyringUnanswered):
            call("memanga", "app_password")
    assert (wallet.values, backend.asks) == ({("memanga", "k"): "kept"}, False)


def test_a_secret_only_behind_an_open_wallet_is_deleted(monkeypatch):
    wallet, second = _Wallet(opens=True), _Copies()
    wallet.values.clear()
    _chain(monkeypatch, wallet, second)
    monkeypatch.setattr(wallet, "delete_password", lambda *_key: _missing())
    monkeypatch.setattr(keyring, "delete_password", wallet.delete_password)
    keyring_access.delete_password("memanga", "k", wait=30)
    assert second.held is None


def test_a_delete_that_failed_in_the_first_keyring_leaves_the_next_one_alone(monkeypatch):
    first, second = _Copies(), _Copies()
    first.set_password = None
    _chain(monkeypatch, first, second)
    monkeypatch.setattr(keyring_access, "_store_of", lambda backend: "unsure" if backend is first else "ready")
    monkeypatch.setattr(keyring, "delete_password", lambda *_key: _missing())
    with pytest.raises(keyring_access.KeyringFailed):
        keyring_access.delete_password("memanga", "k", wait=30)
    assert second.held is not None


def _asked(*_key):
    raise AssertionError("its window opened")


def _missing():
    raise PasswordDeleteError("Password not found")


@pytest.mark.parametrize("entries, asked", [(["open"], 0), ([], 1)])
def test_a_wallet_is_opened_only_when_it_is_the_keyring_in_use(monkeypatch, entries, asked):
    """With no default store: the store that held the secret is the one in use."""
    wallet = _Wallet(opens=True)
    _secret_service(monkeypatch, missing=True, collections=(SESSION, LOGIN), chained=[wallet], entries=entries)
    keyring_access.set_password("memanga", "app_password", "", wait=30)
    assert (entries, wallet.windows) == ([], asked)


@pytest.mark.parametrize("call, after", [
    (keyring_access.get_password, "kept"),
    (lambda *key, **how: keyring_access.set_password(*key, "", **how), None),
    (keyring_access.delete_password, None)], ids=["read", "clear", "delete"])
def test_a_wallet_behind_a_store_that_is_gone_is_opened_only_on_request(monkeypatch, call, after):
    wallet, key = _Wallet(opens=True), ("memanga", "app_password")
    wallet.values[key] = "kept"
    _secret_service(monkeypatch, missing=True, collections=(SESSION, LOGIN), chained=[wallet])
    with pytest.raises(keyring_access.KeyringNotAsked):
        call(*key, wait=30, prompt=False)
    assert (wallet.windows, keyring_access.refused()) == (0, False)
    call(*key, wait=30)
    assert wallet.values.get(key) == after


def test_a_store_that_is_gone_is_no_refusal(monkeypatch, library_reads):
    from memanga.trackers.tokens import _SystemKeyring

    _secret_service(monkeypatch, missing=True, collections=(SESSION, LOGIN), entries=["open"])
    backend = _SystemKeyring()
    with pytest.raises(keyring_access.KeyringNotAsked):
        backend.get_password("memanga", "app_password")
    assert (backend.asks, keyring_access.refused()) == (True, False)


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
                    preferred=None, chained=None, collections=(SESSION,), entries=(),
                    owners=("gnome", "gnome")):
    """Make the active backend look like keyring's Secret Service backend
    (or a chain starting with it) over a stand-in secretstorage. ``entries``
    holds "locked" or "open" for each entry its first collection has.
    ``owners``: the programs behind the Secret Service and GNOME Keyring."""
    seen = SimpleRecord()

    class Connection:
        def close(self):
            seen.closed += 1

        def send_and_get_reply(self, message):
            return types.SimpleNamespace(body=(message,))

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
            yield types.SimpleNamespace(collection_path=path, search_items=partial(search_items, path),
                                        is_locked=lambda path=path: locked and path != SESSION)

    def search_items(path, attributes):
        assert attributes == {"service": "memanga", "username": "app_password"}
        assert owners[0] == owners[1] or not locked or path == SESSION
        for entry in list(entries) if path == collections[0] else ():
            yield types.SimpleNamespace(is_locked=lambda entry=entry: entry == "locked",
                                        delete=lambda entry=entry: entries.remove(entry))

    exceptions = types.ModuleType("secretstorage.exceptions")
    exceptions.ItemNotFoundException = ItemNotFoundException
    module = types.ModuleType("secretstorage")
    module.dbus_init, module.Collection, module.exceptions = dbus_init, Collection, exceptions
    module.get_all_collections = get_all_collections
    jeepney = types.ModuleType("jeepney")
    jeepney.message_bus = types.SimpleNamespace(GetNameOwner=dict(zip(
        ("org.freedesktop.secrets", "org.gnome.keyring"), owners)).__getitem__)
    monkeypatch.setitem(sys.modules, "jeepney", jeepney)
    monkeypatch.setitem(sys.modules, "secretstorage", module)
    monkeypatch.setitem(sys.modules, "secretstorage.exceptions", exceptions)

    service = type("Keyring", (SchemeSelectable,), {"__module__": "keyring.backends.SecretService",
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
