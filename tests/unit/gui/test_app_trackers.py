"""The record of the drains the tracker service is asked for."""

from __future__ import annotations

import weakref

import pytest

from memanga.gui import tracker_service


@pytest.fixture
def drains(monkeypatch):
    """Every drain asked for, kept per service from its construction on.
    Per service, because a service an earlier test made can still ask
    here. Services are held weakly."""
    asked = weakref.WeakKeyDictionary()
    monkeypatch.setattr(
        tracker_service.TrackerService, "request_drain",
        lambda self, reason: asked.setdefault(self, []).append(reason) or True)
    return asked


def test_drains_are_recorded_per_service(drains):
    make = tracker_service.TrackerService.__new__
    mine, other = (make(tracker_service.TrackerService) for _ in range(2))
    assert mine.request_drain("startup") is True  # before anyone reads the list
    other.request_drain("startup")                # another window's service
    asked = drains.setdefault(mine, [])
    assert asked == ["startup"]
    other.request_drain("check")
    mine.request_drain("check")
    assert asked == ["startup", "check"]
    gone = weakref.ref(other)
    del other
    assert gone() is None and list(drains) == [mine]
