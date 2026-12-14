"""The tracker request router (S34): each request's results go to the
bound method that follows it, in order; results nobody follows are taken
and dropped; receivers are held weakly and a failing one is logged by
request number and kind only."""

from __future__ import annotations

import gc
import logging

import pytest

from memanga.gui.quick.core.tracker_requests import TrackerRequests
from memanga.gui.tracker_service import Result

SECRET = "pasted-token-7f3a"


class Mailbox:
    """``take`` pops a request's results; every take is recorded."""

    def __init__(self):
        self.mail = {}
        self.taken = []

    def post(self, rid, step, **data):
        self.mail.setdefault(rid, []).append(Result(rid, "connect", step, data=data))

    def take(self, rid):
        self.taken.append(rid)
        return self.mail.pop(rid, [])


class Receiver:
    def __init__(self, router=None, drop_after=None, fail_on=None):
        self.got = []
        self.router = router
        self.drop_after = drop_after
        self.fail_on = fail_on

    def on_result(self, result):
        self.got.append(result.step)
        if result.step == self.fail_on:
            raise ValueError(SECRET)
        if result.step == self.drop_after:
            self.router.drop(result.request)


@pytest.fixture
def box():
    return Mailbox()


def test_only_a_bound_method_can_follow(box):
    router = TrackerRequests(box)
    with pytest.raises(TypeError):
        router.follow(1, lambda result: None)
    with pytest.raises(TypeError):
        router.follow(1, print)
    assert router.follows(1) is False


def test_results_reach_the_receiver_in_order(box):
    router, receiver = TrackerRequests(box), Receiver()
    router.follow(4, receiver.on_result)
    assert router.follows(4) is True
    box.post(4, "started")
    box.post(4, "checking")
    router.on_request({"request": 4})
    assert receiver.got == ["started", "checking"]
    assert box.mail == {}


def test_results_nobody_follows_are_taken_and_dropped(box):
    router = TrackerRequests(box)
    box.post(9, "started")
    router.on_request({"request": 9})
    assert box.taken == [9]
    assert box.mail == {}


def test_a_dropped_request_gets_nothing_more(box):
    router, receiver = TrackerRequests(box), Receiver()
    router.follow(2, receiver.on_result)
    router.drop(2)
    router.drop("2")  # not a number: ignored
    box.post(2, "connected")
    router.on_request({"request": 2})
    assert receiver.got == []
    assert router.follows(2) is False


def test_a_receiver_that_stops_while_handling_gets_no_more(box):
    router = TrackerRequests(box)
    receiver = Receiver(router, drop_after="connected")
    router.follow(3, receiver.on_result)
    box.post(3, "connected")
    box.post(3, "late")
    router.on_request({"request": 3})
    assert receiver.got == ["connected"]
    assert box.mail == {}


def test_receivers_are_held_weakly(box):
    router, receiver = TrackerRequests(box), Receiver()
    router.follow(5, receiver.on_result)
    del receiver
    gc.collect()
    assert router.follows(5) is False
    box.post(5, "started")
    router.on_request({"request": 5})
    assert box.mail == {}


def test_a_failing_receiver_is_logged_without_its_text(box, caplog):
    router = TrackerRequests(box)
    receiver = Receiver(fail_on="checking")
    router.follow(6, receiver.on_result)
    box.post(6, "checking", text=SECRET)
    box.post(6, "connected")
    with caplog.at_level(logging.DEBUG):
        router.on_request({"request": 6})
    assert receiver.got == ["checking", "connected"]
    assert "request 6 (connect)" in caplog.text
    assert "ValueError" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize("data", [None, "6", {}, {"request": "6"}, {"request": True}])
def test_malformed_updates_are_ignored(box, data):
    router = TrackerRequests(box)
    router.on_request(data)
    assert box.taken == []


def test_without_a_service_it_says_so_once(caplog):
    router, receiver = TrackerRequests(None), Receiver()
    router.follow(1, receiver.on_result)
    with caplog.at_level(logging.DEBUG, logger="memanga.gui.quick"):
        router.on_request({"request": 1})
        router.on_request({"request": 2})
        router.on_request({"request": "3"})  # malformed: not counted
    assert receiver.got == []
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert [r.getMessage() for r in errors] == [
        "Tracker results cannot be delivered: no service (request 1)"]
    assert router.follows(1) is True  # still followed, for a service given later


def test_a_service_given_later_is_used(box):
    router, receiver = TrackerRequests(None), Receiver()
    router.follow(4, receiver.on_result)
    box.post(4, "checking")
    router.use(box)
    box.post(4, "connected")
    router.on_request({"request": 4})
    assert receiver.got == ["checking", "connected"]
    assert box.taken == [4]
    router.use(None)
    box.post(4, "late")
    router.on_request({"request": 4})
    assert receiver.got == ["checking", "connected"] and box.taken == [4]


def test_close_forgets_every_receiver(box):
    router, receiver = TrackerRequests(box), Receiver()
    router.follow(7, receiver.on_result)
    router.close()
    assert router.follows(7) is False


def test_the_controller_routes_the_request_event(controller, event_bus):
    from memanga.gui import tracker_service as TS

    router, receiver = controller.tracker_requests, Receiver()
    assert isinstance(router, TrackerRequests)
    router.follow(1, receiver.on_result)
    controller.trackers.mail[1] = [Result(1, "connect", "started")]
    event_bus.publish(TS.EVENT_REQUEST, {"request": 1})
    event_bus.poll()
    assert receiver.got == ["started"]


def test_a_service_set_on_the_controller_later_gets_its_results_delivered(
        qapp, config, state, event_bus):
    # As the launcher does: the controller first, its tracker service next.
    from memanga.gui import tracker_service as TS
    from memanga.gui.quick.core.controller import AppController

    from .conftest import FakeNetwork, FakeToasts, FakeTrackers, FakeWorker

    made = AppController(config=config, state=state, events=event_bus,
                         worker=FakeWorker(), network=FakeNetwork(), trackers=None,
                         toasts=FakeToasts())
    try:
        router, receiver = made.tracker_requests, Receiver()
        assert made.trackers is None
        service = FakeTrackers()
        made.trackers = service
        assert made.trackers is service and made.tracker_requests is router
        router.follow(3, receiver.on_result)
        service.mail[3] = [Result(3, "link", "saving"), Result(3, "link", "linked")]
        event_bus.publish(TS.EVENT_REQUEST, {"request": 3})
        event_bus.poll()
        assert receiver.got == ["saving", "linked"]
        assert service.mail == {}
    finally:
        made.shutdown()
