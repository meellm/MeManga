"""The library and an open series page after a Sync now that raised the
progress here: the real tracker service with the providers faked at the
requests boundary, and its own events handed to the real view models."""

from __future__ import annotations

import pytest

from memanga.gui import tracker_service as ts
from memanga.gui.quick.core.controller import AppController
from memanga.gui.quick.core.nav import Nav
from memanga.gui.quick.viewmodels.detail import DetailViewModel
from memanga.gui.quick.viewmodels.library import LibraryViewModel
from memanga.trackers.model import ANILIST

from .. import test_tracker_sync_requests as sync_requests
from .conftest import FakeNetwork, FakeToasts, FakeWorker

TITLE = "Read There"
_guards = sync_requests._guards
home = sync_requests.home


@pytest.fixture
def app(qapp, home):
    h = home(sync_requests.series(TITLE, {ANILIST: 30001}))
    h.state.set_available_chapters(TITLE, [{"number": str(n)} for n in range(1, 21)])
    h.state.save()
    h.fake.add(ANILIST, 30001, "CURRENT", 12)
    calls = []
    worker = FakeWorker(calls)
    controller = AppController(config=h.config, state=h.state, events=h.bus, worker=worker,
                               network=FakeNetwork(calls), trackers=h.svc, toasts=FakeToasts())
    controller.worker = worker
    yield h, controller
    controller.shutdown()


def _sync(h):
    """Sync now, applied; then its events reach whoever listens."""
    rid, _data = h.read()
    assert h.svc.sync_apply(rid, True, True, []) is True
    assert h.until(rid, ts.STEP_DONE)[-1].step == ts.STEP_DONE
    requests_made = len(h.fake.calls)
    for event in h.pump():
        h.bus.publish(*event)
    h.bus.poll()
    return requests_made


def test_the_shelf_shows_what_a_sync_raised(app):
    h, controller = app
    nav = Nav()
    vm = LibraryViewModel(controller, nav)
    assert dict(zip(vm.model.ROLES, vm.model.rows()[0]))["readText"] == "0/20 read"
    nav.go("settings")

    requests_made = _sync(h)
    nav.go("library")

    assert dict(zip(vm.model.ROLES, vm.model.rows()[0]))["readText"] == "12/20 read"
    assert vm.property("hero")["line"] == "12 chapters read"
    assert len(h.fake.calls) == requests_made
    assert controller.worker.checks == [] and controller.worker.downloads == []
    vm.close()


def test_an_open_series_page_follows_a_sync(app):
    h, controller = app
    nav = Nav()
    vm = DetailViewModel(controller, nav)
    nav.openDetail(TITLE)
    chapters = vm.chapters
    assert not vm._refresh_timer.isActive() and not chapters._refresh_timer.isActive()
    assert (vm.property("progress")["read"], chapters.property("unreadText")) == (0, "20 unread")

    requests_made = _sync(h)
    assert vm._refresh_timer.isActive() and chapters._refresh_timer.isActive()
    vm._on_refresh_timeout()
    chapters._on_refresh_timeout()

    assert vm.property("progress")["a11y"] == "12 of 20 chapters read, 60 percent"
    assert chapters.property("unreadText") == "8 unread"
    assert chapters.model.byKey("12")["mark"] == "read"
    assert len(h.fake.calls) == requests_made
    assert controller.worker.checks == [] and controller.worker.downloads == []
    vm.close()
