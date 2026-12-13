"""The window frame's view model: status line, tone, offline, Downloads
badge and the unread mark on the bell."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from memanga.gui.quick.viewmodels.shell import ShellViewModel

NOW = datetime(2026, 12, 8, 17, 0, 0)
LIBRARY = [{"title": "M", "status": "reading", "mode": "manual"}]


class Recorder:
    def __init__(self):
        self.count = 0

    def hit(self):
        self.count += 1


@pytest.fixture
def shell(controller):
    controller.auto_check._now = lambda: NOW
    made = ShellViewModel(controller)
    yield made
    made.close()


def _status(shell):
    return shell.property("statusText"), shell.property("statusTone")


# 1
def _offline(controller, shell):
    controller.events.publish("network_offline", {})
    controller.pump.tick()


def _checking_total(controller, shell):
    controller.auto_check.on_check_progress({"current": 3, "total": 12})


def _checking_plain(controller, shell):
    controller.config.set("manga", LIBRARY)
    controller.auto_check.check_now()


def _caught_up_with_time(controller, shell):
    controller.auto_check._arm(datetime(2026, 12, 8, 18, 0))


def _caught_up_off(controller, shell):
    controller.config.set("gui.auto_check", False)
    controller.auto_check.reschedule()


def _failed_with_time(controller, shell):
    controller.auto_check.on_check_complete({"results": [], "errors": ["offline"]})


def _failed_off(controller, shell):
    controller.config.set("gui.auto_check", False)
    controller.auto_check.on_check_complete({"results": [], "errors": ["offline"]})


@pytest.mark.parametrize("make, text, tone", [
    (_offline, "Offline · checks paused", "amber"),
    (_checking_total, "Checking 3 of 12…", "amber"),
    (_checking_plain, "Checking for new chapters…", "amber"),
    (_caught_up_with_time, "Caught up · next check 18:00", "accent"),
    (_caught_up_off, "Caught up · auto-check off", "accent"),
    (_failed_with_time, "Check failed · next check 17:05", "amber"),
    (_failed_off, "Check failed · auto-check off", "amber"),
])
def test_status_texts(controller, shell, make, text, tone):
    make(controller, shell)
    assert _status(shell) == (text, tone)


def test_offline_wins_over_checking(controller, shell):
    _checking_total(controller, shell)
    _offline(controller, shell)
    assert shell.property("statusText") == "Offline · checks paused"
    assert shell.property("checking") is True


def test_next_check_without_a_time_reads_as_off(controller, shell):
    controller.auto_check._next_due = None
    shell.refresh()
    assert shell.property("statusText") == "Caught up · auto-check off"


# 2
def test_offline_follows_the_bus(controller, shell, event_bus):
    assert shell.property("offline") is False
    assert shell.property("offlineNote") == ""
    event_bus.publish("network_offline", {})
    controller.pump.tick()
    assert shell.property("offline") is True
    # Why the check and download actions are off meanwhile.
    assert shell.property("offlineNote") == "You're offline. Checks and downloads are paused."
    event_bus.publish("network_online", {})
    controller.pump.tick()
    assert shell.property("offline") is False
    assert shell.property("offlineNote") == ""


def test_offline_starts_from_the_monitor(controller):
    controller.network.is_online = False
    made = ShellViewModel(controller)
    try:
        assert made.property("offline") is True
        assert made.property("statusText") == "Offline · checks paused"
    finally:
        made.close()


# 3
@pytest.mark.parametrize("running, waiting, badge", [(0, 0, ""), (3, 4, "7"), (1, 0, "1"),
                                                     (99, 0, "99"), (100, 50, "99+")])
def test_badge_text(controller, shell, running, waiting, badge):
    controller.worker.counts.update(running=running, waiting=waiting)
    shell.refresh()
    assert shell.property("downloadsBadge") == badge


@pytest.mark.parametrize("event", ["download_queued", "download_started", "download_complete",
                                   "download_error", "download_cancelled",
                                   "downloads_admitted", "source_hold", "source_resumed"])
def test_badge_is_recomputed_on_each_download_event(controller, shell, event_bus, event):
    controller.worker.counts.update(running=3, waiting=4)
    event_bus.publish(event, {"task_id": "M:1", "attempt": 1})
    controller.pump.tick()
    assert shell.property("downloadsBadge") == "7"


# 4
def test_unread_and_bell_label_follow_notifications(controller, shell, state, event_bus):
    assert (shell.property("unread"), shell.property("bellLabel")) == (0, "Notifications")
    state.add_notification("info", "one")
    state.add_notification("info", "two")
    event_bus.publish("notification_added", {})
    controller.pump.tick()
    assert (shell.property("unread"), shell.property("bellLabel")) == (
        2, "Notifications, 2 unread")
    state.mark_notifications_read()
    event_bus.publish("notification_added", {})
    controller.pump.tick()
    assert shell.property("unread") == 0


# 5
def test_changed_only_when_a_value_changed(controller, shell, event_bus):
    recorder = Recorder()
    shell.changed.connect(recorder.hit)
    controller.worker.counts.update(running=1)
    event_bus.publish("downloads_admitted", {})
    event_bus.publish("downloads_admitted", {})
    controller.pump.tick()
    assert recorder.count == 1


# 6
def test_check_now_offline_toasts_a_warning(controller, shell):
    controller.config.set("manga", LIBRARY)
    controller.network.is_online = False
    shell.checkNow()
    assert controller.toasts.shown == [
        ("You're offline. Connect to check for new chapters.", "warning")]
    assert controller.worker.checks == []


def test_check_now_with_an_empty_library_toasts_info(controller, shell):
    shell.checkNow()
    assert controller.toasts.shown == [
        ("Add a manga first. There is nothing to check yet.", "info")]


def test_check_now_starts_without_a_toast(controller, shell):
    controller.config.set("manga", LIBRARY)
    shell.checkNow()
    assert controller.toasts.shown == []
    assert len(controller.worker.checks) == 1
    assert shell.property("statusText") == "Checking for new chapters…"
    assert shell.property("checking") is True


# 7
def test_without_a_controller_the_values_are_static(qapp):
    made = ShellViewModel(None)
    assert made.property("statusText") == "Caught up · auto-check off"
    assert made.property("statusTone") == "accent"
    assert made.property("checking") is False
    assert made.property("offline") is False
    assert made.property("downloadsBadge") == ""
    assert made.property("unread") == 0
    assert made.property("bellLabel") == "Notifications"
    made.checkNow()
    made.refresh()
    made.close()


# 8
def test_close_stops_following_the_bus(controller, shell, event_bus):
    shell.close()
    event_bus.publish("network_offline", {})
    controller.pump.tick()
    assert shell.property("offline") is False
    controller.auto_check.on_check_progress({"current": 1, "total": 2})
    assert shell.property("checking") is False


# 9
def test_a_replaced_state_is_read_on_the_next_recompute(controller, shell, state,
                                                        isolated_home):
    from memanga.state import State

    other = State(config_dir=isolated_home / "other")
    other.add_notification("info", "in the new state")
    controller.state = other
    try:
        shell.refresh()
        assert shell.property("unread") == 1
    finally:
        controller.state = state


def test_status_follows_the_automatic_check(controller, shell):
    controller.config.set("manga", LIBRARY)
    controller.auto_check.on_check_progress({"current": 1, "total": 4})
    assert shell.property("statusText") == "Checking 1 of 4…"
    controller.auto_check.on_check_complete({"results": [], "errors": []})
    assert shell.property("statusText") == "Caught up · next check 18:00"
    assert shell.property("statusTone") == "accent"
