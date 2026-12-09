"""The toast queue: what is shown, for how long, and in which order. A fake
clock stands in for time and the timer is inspected, never waited for."""

from __future__ import annotations

import logging

import pytest

from memanga.gui.quick.core import toasts as toasts_module
from memanga.gui.quick.core.toasts import Toasts


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def advance(self, ms):
        self.now += ms / 1000.0


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def toasts(qapp_session, clock):
    queue = Toasts(clock=clock)
    yield queue
    queue.timer.stop()
    queue.deleteLater()


def _state(queue):
    return (queue.text, queue.kind, queue.visible)


def test_first_toast_shows_at_once(toasts):
    changes = []
    toasts.changed.connect(lambda: changes.append(1))
    toasts.show("Saved")
    assert _state(toasts) == ("Saved", "info", True)
    assert toasts.serial == 1
    assert toasts.actionLabel == ""
    assert toasts.durationMs == toasts_module.BASE_MS
    assert toasts.timer.isActive() and toasts.timer.interval() == toasts_module.BASE_MS
    assert changes == [1]


def test_text_is_tidied_and_bounded(toasts):
    toasts.show("  Library \n updated\t now ")
    assert toasts.text == "Library updated now"
    toasts.dismiss()
    toasts.show("x" * 500)
    assert len(toasts.text) == toasts_module.MAX_CHARS
    assert toasts.text == "x" * (toasts_module.MAX_CHARS - 1) + "…"


def test_empty_text_is_ignored(toasts):
    changes = []
    toasts.changed.connect(lambda: changes.append(1))
    for empty in ("", "   \n\t", None):
        toasts.show(empty)
    assert not toasts.visible and toasts.serial == 0 and changes == []
    assert not toasts.timer.isActive()


def test_unknown_kind_is_info(toasts):
    toasts.show("One", kind="shout")
    assert toasts.kind == "info"
    toasts.dismiss()
    toasts.show("Two", kind="warn")  # the widget interface's spelling
    assert toasts.kind == "warning"
    toasts.dismiss()
    toasts.error("Three")
    assert toasts.kind == "error"


@pytest.mark.parametrize("length, kind, action, expected", [
    (10, "info", False, 2400),
    (10, "error", False, 5200),
    (10, "info", True, 5200),
    (140, "info", False, 2400 + 6000),
    (400, "info", False, 12000),  # text capped at 200 characters, then the cap
])
def test_duration_base_long_and_reading_time(toasts, length, kind, action, expected):
    toasts.show("a" * length, kind, action_label="Undo" if action else "",
                action=(lambda: None) if action else None)
    assert toasts.durationMs == expected
    assert toasts.timer.interval() == expected


def test_second_toast_waits_then_shows_on_expire(toasts):
    toasts.show("First")
    toasts.success("Second")
    assert toasts.text == "First"
    toasts.expire()
    assert _state(toasts) == ("Second", "success", True)
    assert toasts.serial == 2


def test_duplicate_of_current_or_last_waiting_is_dropped(toasts):
    toasts.show("Same")
    toasts.show("Same")
    toasts.show("Other")
    toasts.show("Other")
    toasts.expire()
    assert toasts.text == "Other"
    toasts.expire()
    assert not toasts.visible
    assert toasts.serial == 2


def _shown_in_order(queue):
    texts = []
    while queue.visible:
        texts.append(queue.text)
        queue.expire()
    return texts


def test_waiting_list_is_bounded_and_keeps_errors(toasts):
    toasts.show("now")
    toasts.error("e1")
    for text in ("i1", "i2", "i3", "i4"):
        toasts.info(text)
    assert _shown_in_order(toasts) == ["now", "e1", "i3", "i4"]

    toasts.show("now")
    for text in ("e1", "e2", "e3"):
        toasts.error(text)
    toasts.info("late")
    assert _shown_in_order(toasts) == ["now", "e1", "e2", "e3"]

    toasts.show("now")
    for text in ("e1", "e2", "e3", "e4"):
        toasts.error(text)
    assert _shown_in_order(toasts) == ["now", "e2", "e3", "e4"]


def test_expire_with_nothing_waiting_hides(toasts):
    toasts.show("Bye")
    toasts.expire()
    assert not toasts.visible
    assert not toasts.timer.isActive()


def test_serial_grows_per_shown_toast(toasts):
    serials = []
    for text in ("a", "b", "c"):
        toasts.show(text)
        serials.append(toasts.serial)
        toasts.dismiss()
    assert serials == [1, 2, 3]
    assert toasts.serial == 3


def test_action_runs_once_then_dismisses(toasts):
    calls = []
    toasts.show("Removed", action_label="Undo", action=lambda: calls.append(1))
    assert toasts.actionLabel == "Undo"
    toasts.triggerAction()
    toasts.triggerAction()
    assert calls == [1]
    assert not toasts.visible


def test_action_is_dropped_when_its_toast_leaves(toasts):
    calls = []
    toasts.show("Removed", action_label="Undo", action=lambda: calls.append(1))
    toasts.expire()
    toasts.triggerAction()
    toasts.show("Next")
    toasts.triggerAction()
    assert calls == []


def test_failing_action_is_logged_not_raised(toasts, caplog):
    def fail():
        raise RuntimeError("no")

    toasts.show("Removed", action_label="Undo", action=fail)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        toasts.triggerAction()
    assert any(r.exc_info and r.exc_info[0] is RuntimeError for r in caplog.records)
    assert not toasts.visible


def test_held_toast_does_not_expire_until_released(toasts, clock):
    toasts.show("Hold me")
    clock.advance(1000)
    toasts.setHeld(True)
    assert not toasts.timer.isActive()
    clock.advance(60_000)
    assert toasts.visible
    toasts.setHeld(False)
    assert toasts.timer.isActive()
    assert toasts.timer.interval() == toasts_module.BASE_MS - 1000


def test_toast_shown_while_held_waits_for_the_release(toasts, clock):
    toasts.show("First")
    toasts.show("Second")
    toasts.setHeld(True)
    toasts.dismiss()
    assert toasts.text == "Second" and not toasts.timer.isActive()
    toasts.setHeld(False)
    assert toasts.timer.interval() == toasts_module.BASE_MS


def test_waiting_toast_shortens_the_current_one(toasts, clock):
    toasts.show("First")
    clock.advance(500)
    toasts.show("Second")
    assert toasts.timer.interval() == toasts_module.MIN_SHOWN_MS - 500
    toasts.expire()
    clock.advance(2000)
    toasts.show("Third")
    assert toasts.timer.interval() == 0
    assert toasts.text == "Second"


# ── on_close (S23: the undo offer ends with its toast) ─────────────

def _closes():
    seen = []
    return seen, (lambda: seen.append(1))


def test_on_close_runs_once_when_the_toast_times_out(toasts):
    seen, on_close = _closes()
    toasts.show("Removed 'A'.", "success", "Undo", lambda: None, on_close=on_close)
    assert seen == []
    toasts.expire()
    assert seen == [1]
    toasts.expire()
    assert seen == [1]


def test_on_close_runs_once_when_the_toast_is_dismissed(toasts):
    seen, on_close = _closes()
    toasts.show("Removed 'A'.", "success", "Undo", lambda: None, on_close=on_close)
    toasts.dismiss()
    toasts.dismiss()
    assert seen == [1]


def test_on_close_runs_once_when_the_toast_is_replaced(toasts):
    seen, on_close = _closes()
    toasts.show("Removed 'A'.", "success", "Undo", lambda: None, on_close=on_close)
    toasts.show("Something else")
    assert seen == []  # still on screen, cut short
    toasts.expire()
    assert toasts.text == "Something else" and seen == [1]


def test_on_close_runs_when_the_toast_is_dropped_unshown(toasts):
    seen, on_close = _closes()
    toasts.show("First")
    toasts.show("First", on_close=on_close)  # the same text: dropped
    assert seen == [1]
    dropped, on_dropped = _closes()
    toasts.show("Second", on_close=on_dropped)
    for text in ("Third", "Fourth", "Fifth"):
        toasts.show(text)
    assert dropped == [1]  # the oldest waiting toast went
    empty, on_empty = _closes()
    toasts.show("   ", on_close=on_empty)
    assert empty == [1]


def test_on_close_runs_when_the_service_closes(toasts):
    shown, on_shown = _closes()
    waiting, on_waiting = _closes()
    toasts.show("Shown", on_close=on_shown)
    toasts.show("Waiting", on_close=on_waiting)
    toasts.close()
    assert (shown, waiting) == ([1], [1])
    assert toasts.visible is False


def test_on_close_does_not_run_after_the_action(toasts):
    seen, on_close = _closes()
    ran = []
    toasts.show("Removed 'A'.", "success", "Undo", lambda: ran.append(1), on_close=on_close)
    toasts.triggerAction()
    assert ran == [1] and seen == []
    toasts.close()
    assert seen == []


def test_a_failing_on_close_is_logged(toasts, caplog):
    def broken():
        raise RuntimeError("boom")

    caplog.set_level(logging.ERROR, logger="memanga.gui.quick")
    toasts.show("A", on_close=broken)
    toasts.expire()
    assert toasts.visible is False
    assert any("broken" in r.getMessage() or "Unhandled" in r.getMessage()
               for r in caplog.records)


# S27: the settings' long save and reset toasts.
def test_a_given_duration_replaces_the_computed_one(toasts):
    toasts.show("Settings saved. The folder was created.", "warning", duration=10_000)
    assert toasts.durationMs == 10_000
    assert toasts.timer.interval() == 10_000


def test_the_controller_passes_a_duration_on(controller):
    shown = []

    class Recorder:
        def show(self, text, kind="info", **kw):
            shown.append((text, kind, kw))

    controller.toasts = Recorder()
    controller.toast("Settings saved.", "warning", duration=10_000)
    controller.toast("Saved")
    assert shown == [("Settings saved.", "warning", {"duration": 10_000}),
                     ("Saved", "info", {})]
