"""The undo offer (S23, ``seams/undo.py``): one offer at a time, carried
by its toast; the action restores and never commits, the toast leaving or
a newer offer or ``flush`` commits once, and failures are handled."""

from __future__ import annotations

import logging

import pytest

from memanga.gui.quick.core.toasts import Toasts
from memanga.gui.quick.seams.undo import Undo

from .conftest import FakeToasts


@pytest.fixture
def fake():
    return FakeToasts()


def _offer(undo, log, name="A", restore_result=""):
    undo.offer(f"Removed '{name}'.", "success",
               restore=lambda: log.append(("restore", name)) or restore_result,
               commit=lambda: log.append(("commit", name)))


def test_the_offer_shows_its_toast(fake):
    undo = Undo(fake)
    _offer(undo, [])
    assert fake.shown == [("Removed 'A'.", "success")]
    assert fake.actions[0][0] == "Undo"
    assert undo.pending() is True
    assert (Undo.available, Undo.reason) == (True, "")


def test_the_action_restores_and_never_commits(fake):
    undo, log = Undo(fake), []
    _offer(undo, log)
    fake.act()
    assert log == [("restore", "A")]
    assert undo.pending() is False
    undo.flush()
    assert log == [("restore", "A")]


def test_the_toast_leaving_commits_once(fake):
    undo, log = Undo(fake), []
    _offer(undo, log)
    fake.leave()
    assert log == [("commit", "A")]
    undo.flush()
    assert log == [("commit", "A")]


def test_a_second_offer_commits_the_first_and_keeps_its_own(fake):
    undo, log = Undo(fake), []
    _offer(undo, log, "A")
    first_close = fake.on_closes[0]
    first_action = fake.actions[0][1]
    _offer(undo, log, "B")
    assert log == [("commit", "A")]
    first_close()  # the first toast's late close
    first_action()  # and its stale action
    assert undo.pending() is True and log == [("commit", "A")]
    fake.act(1)
    assert log == [("commit", "A"), ("restore", "B")]


def test_flush_commits_now(fake):
    undo, log = Undo(fake), []
    _offer(undo, log)
    undo.flush()
    assert log == [("commit", "A")]
    fake.leave()  # the toast leaving later changes nothing
    assert log == [("commit", "A")]


def test_nothing_pending_after_either_end(fake):
    undo = Undo(fake)
    _offer(undo, [])
    fake.act()
    assert undo.pending() is False
    _offer(undo, [])
    fake.leave()
    assert undo.pending() is False


def test_a_failing_restore_says_so(fake, caplog):
    caplog.set_level(logging.ERROR, logger="memanga.gui.quick")
    undo, committed = Undo(fake), []

    def broken():
        raise OSError("disk full")

    undo.offer("Removed 'A'.", "success", restore=broken, commit=lambda: committed.append(1))
    fake.act()
    assert fake.shown[-1] == ("That could not be undone: disk full", "error")
    assert committed == []
    assert any(r.getMessage() == "Undo failed" for r in caplog.records)


def test_a_failing_commit_is_only_logged(fake, caplog):
    caplog.set_level(logging.ERROR, logger="memanga.gui.quick")
    undo = Undo(fake)

    def broken():
        raise OSError("disk full")

    undo.offer("Removed 'A'.", "success", restore=lambda: "", commit=broken)
    fake.leave()
    assert fake.shown == [("Removed 'A'.", "success")]
    assert any("undo offer" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("result, toast", [
    ("Back again.", ("Back again.", "info")),
    (("Restored 'A'.", "success"), ("Restored 'A'.", "success")),
    ("", None),
])
def test_restore_text_becomes_a_toast(fake, result, toast):
    undo = Undo(fake)
    _offer(undo, [], restore_result=result)
    fake.act()
    assert fake.shown[1:] == ([toast] if toast else [])


def test_without_toasts_it_commits_at_once():
    undo, log = Undo(None), []
    _offer(undo, log)
    assert log == [("commit", "A")] and undo.pending() is False


def test_with_the_real_toasts(qapp_session):
    toasts = Toasts(clock=lambda: 100.0)
    undo, log = Undo(toasts), []
    try:
        _offer(undo, log)
        assert (toasts.text, toasts.actionLabel) == ("Removed 'A'.", "Undo")
        toasts.triggerAction()
        assert log == [("restore", "A")]
        _offer(undo, log, "B")
        toasts.expire()
        assert log == [("restore", "A"), ("commit", "B")]
    finally:
        toasts.timer.stop()
        toasts.deleteLater()
