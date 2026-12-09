"""After the config and the state were changed in place as a whole, each
view reads them again on ``controller.reload``: the shelf, an open
series, the reader, search marks, downloads, sources, the settings
draft, the title bar and the schedules; once each, and nothing after
close."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from memanga.gui.quick import launch
from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.core.nav import Nav
from memanga.gui.quick.core.reload import GONE_TEXT
from memanga.gui.quick.viewmodels.detail import DetailViewModel
from memanga.gui.quick.viewmodels.downloads import DownloadsViewModel
from memanga.gui.quick.viewmodels.library import LibraryViewModel
from memanga.gui.quick.viewmodels.reader import ReaderViewModel
from memanga.gui.quick.viewmodels.search import SearchViewModel
from memanga.gui.quick.viewmodels.shell import ShellViewModel

from .conftest import FakeNav
from .test_reader_vm import FakeSession

NOW = datetime(2026, 12, 9, 12, 0)
BERSERK = {"title": "Berserk", "status": "reading", "author": "Kentaro Miura",
           "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/title/1"}]}
CLAYMORE = {"title": "Claymore", "status": "plan",
            "sources": [{"source": "mangapill.com", "url": "https://mangapill.com/manga/2"}]}


def _library(controller, *manga):
    controller.config.set("manga", [dict(m) for m in manga])


def _publish(controller, name, **data):
    controller.events.publish(name, data)
    controller.events.poll()


@pytest.fixture
def no_threads(monkeypatch):
    """Nothing here may start a thread."""
    from memanga.gui.network_status import NetworkMonitor
    from memanga.gui.tracker_service import TrackerService

    def refuse(*_args, **_kwargs):
        pytest.fail("the services start nothing")

    monkeypatch.setattr(NetworkMonitor, "start", refuse)
    monkeypatch.setattr(TrackerService, "request_drain", refuse)


@pytest.fixture
def made(qapp, config, state, qsettings, no_threads, caplog):
    """Every service as the launcher builds it, with the reloads it
    registers; ``close()`` ends them once (the test may call it)."""
    _library(SimpleNamespace(config=config), BERSERK, CLAYMORE)
    services = launch.build_services(config, state, qsettings, backend=True)
    done = []

    def close_views():
        """The pages end; the controller stays."""
        if "views" in done:
            return
        done.append("views")
        for name in ("shell", "library", "search", "downloads", "scraper_updates",
                     "sources", "add_manga", "edit_series", "remove_series", "detail",
                     "reader", "notifications", "error_details", "settings_page"):
            getattr(services, name).close()

    def close():
        close_views()
        if "controller" not in done:
            done.append("controller")
            services.controller.shutdown()

    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        yield SimpleNamespace(services=services, controller=services.controller,
                              close_views=close_views, close=close)
    close()
    # Every refresher swallows its errors: none may have happened.
    assert [r.getMessage() for r in caplog.records
            if r.levelno >= logging.ERROR and "reload" in r.getMessage()] == []


def _count(owner, name, counts):
    """Counts the calls of ``owner.name`` in ``counts[label]``."""
    label = f"{type(owner).__name__}.{name}"
    counts[label] = 0
    original = getattr(owner, name)

    def counted(*args, **kwargs):
        counts[label] += 1
        return original(*args, **kwargs)

    setattr(owner, name, counted)


# 7
def test_the_library_shows_the_new_series_and_keeps_sort_and_filter(controller, qapp):
    _library(controller, {"title": "Delta", "status": "reading"},
             {"title": "alpha", "status": "plan"})
    nav = Nav()
    vm = LibraryViewModel(controller, nav)
    controller.on_reload(vm.reload, 30)
    try:
        vm.setStatusFilter("reading")
        rows = vm.model
        assert [rows.get(i)["title"] for i in range(rows.rowCount())] == ["Delta"]

        _library(controller, {"title": "Zulu", "status": "reading"},
                 {"title": "Bravo", "status": "reading"}, {"title": "Echo", "status": "plan"})
        assert controller.reload("import") == 1

        assert [rows.get(i)["title"] for i in range(rows.rowCount())] == ["Bravo", "Zulu"]
        assert vm.property("statusFilter") == "reading"
        assert vm.property("sortBy") == "title"
        assert vm.property("total") == 3
    finally:
        vm.close()
        nav.deleteLater()


@pytest.fixture
def detail(controller):
    _library(controller, BERSERK, CLAYMORE)
    nav = FakeNav()
    vm = DetailViewModel(controller, nav)
    controller.on_reload(vm.reload, 40)
    yield SimpleNamespace(vm=vm, nav=nav)
    vm.close()


# 8
def test_an_open_series_that_still_exists_is_refreshed(controller, detail):
    detail.nav.open("Berserk")
    assert detail.vm.property("author") == "Kentaro Miura"

    _library(controller, {**BERSERK, "author": "Studio Gaga"}, CLAYMORE)
    controller.reload("import")

    assert detail.vm.property("key") == "Berserk"
    assert detail.vm.property("author") == "Studio Gaga"
    assert detail.nav.calls == [] and controller.toasts.shown == []


# 9
def test_an_open_series_that_is_gone_goes_to_the_library_with_one_toast(controller, detail):
    detail.nav.open("Berserk")

    _library(controller, CLAYMORE)
    controller.reload("import")

    assert detail.nav.calls == [("go", "library")]
    assert controller.toasts.shown == [(GONE_TEXT, "info")]
    assert detail.vm.property("key") == ""
    # The reload's own event changes nothing more.
    controller.events.poll()
    assert detail.nav.calls == [("go", "library")]
    assert controller.toasts.shown == [(GONE_TEXT, "info")]


# 10
def test_a_series_page_that_is_not_current_forgets_a_gone_series_without_navigating(
        controller, detail):
    detail.nav.open("Berserk")
    detail.nav.leave()

    _library(controller, CLAYMORE)
    controller.reload("import")

    assert detail.nav.calls == [] and controller.toasts.shown == []
    assert detail.vm.property("key") == ""


@pytest.fixture
def reader(controller):
    _library(controller, BERSERK, CLAYMORE)
    nav = FakeNav()
    nav.page = "reader"
    session = FakeSession()
    vm = ReaderViewModel(controller, nav, session=session)
    controller.on_reload(vm.reload, 45)
    nav.hooks["reader"][0]({"mangaKey": "Berserk", "chapter": "12", "settingsTab": "general"})
    assert session.title == "Berserk"
    yield SimpleNamespace(vm=vm, nav=nav, session=session)
    vm.close()


# 11
def test_the_reader_leaves_a_gone_series(controller, reader):
    _library(controller, CLAYMORE)
    controller.reload("import")

    assert reader.nav.calls == [("go", "library")]
    assert controller.toasts.shown == [(GONE_TEXT, "info")]


def test_the_reader_stays_when_its_chapter_is_still_there(controller, reader):
    _library(controller, {**BERSERK, "status": "completed"})
    controller.reload("import")

    assert ("go", "library") not in reader.nav.calls
    assert controller.toasts.shown == []


# 12
def test_search_marks_follow_the_library(controller):
    _library(controller, {"title": "Kept", "sources": [
        {"source": "mangadex.org", "url": "https://mangadex.org/kept/"}]})
    vm = SearchViewModel(controller, FakeNav())
    controller.on_reload(vm.reload, 50)
    try:
        vm.search("one piece")
        seq = controller.worker.search_seq
        _publish(controller, "search_started", query="one piece", total_sources=1, seq=seq)
        for title in ("Kept", "New"):
            _publish(controller, "search_result", title=title, source="mangadex.org",
                     url=f"https://mangadex.org/{title.lower()}", cover_url="",
                     description="", seq=seq)
        assert [row[7] for row in vm.model.rows()] == [True, False]

        _library(controller, {"title": "New", "url": "https://mangadex.org/new/"})
        controller.reload("import")

        assert [row[7] for row in vm.model.rows()] == [False, True]
    finally:
        vm.close()


# 13
def test_history_and_downloads_are_rebuilt_and_running_rows_stay(controller):
    _library(controller, *({"title": t, "source": "x.test", "url": f"https://x.test/{t}"}
                           for t in ("Kept", "Gone")))
    controller.state.add_failed_chapter("Kept", "2", "x.test", "boom")
    controller.state.add_failed_chapter("Gone", "1", "x.test", "boom")
    nav = FakeNav()
    nav.page = "downloads"
    vm = DownloadsViewModel(controller, dialogs=Dialogs(), nav=nav)
    controller.on_reload(vm.reload, 55)
    try:
        controller.worker.active_tasks["Kept:3"] = threading.Event()
        controller.worker.counts["running"] = 1
        _publish(controller, "download_queued", task_id="Kept:3", title="Kept", chapter="3",
                 source="x.test")
        _publish(controller, "download_started", task_id="Kept:3", title="Kept", chapter="3")
        history = vm._history.rows

        def titles():
            return sorted(history.get(i)["title"] for i in range(history.count))

        assert titles() == ["Gone", "Kept"]

        _library(controller, {"title": "Kept", "source": "x.test", "url": "https://x.test/Kept"})
        controller.reload("import")

        assert titles() == ["Kept"]
        assert vm.rows.row_for("Kept:3") is not None
    finally:
        vm.close()


# 14
def test_sources_counts_follow_the_library(made):
    sources = made.services.sources
    model = sources.active

    def domains():
        return sorted(model.get(i)["domain"] for i in range(model.count))

    sources.reload()
    assert domains() == ["mangadex.org", "mangapill.com"]

    _library(made.controller, BERSERK)
    made.controller.reload("import")

    assert domains() == ["mangadex.org"]


# 15
def test_the_settings_draft_takes_new_values_and_keeps_unsaved_changes(made):
    page = made.services.settings_page
    config = made.controller.config
    page.set("click_zones", False)
    assert page.property("dirty") is True

    config.set("reader.click_zones", True)
    config.set("gui.reader_prefetch_next", True)
    made.controller.reload("import")

    assert page.saved()["prefetch_next"] is True
    assert page.draft()["prefetch_next"] is True
    assert page.draft()["click_zones"] is False
    assert page.property("dirty") is True


# 16
def test_the_shell_badges_follow(controller):
    vm = ShellViewModel(controller)
    controller.on_reload(vm.reload, 90)
    try:
        assert vm.property("downloadsBadge") == ""
        controller.worker.counts.update(running=2, waiting=1)

        controller.reload("import")

        assert vm.property("downloadsBadge") == "3"
    finally:
        vm.close()


# 17
def test_no_view_model_refreshes_twice_for_one_reload(made):
    services = made.services
    services.nav.openDetail("Berserk")
    services.nav.go("library")
    counts = {}
    for owner, name in ((services.library, "refresh"), (services.detail, "refresh"),
                        (services.detail._chapters, "refresh"),
                        (services.search, "_read_library"), (services.sources, "refresh"),
                        (services.downloads, "_refresh"),
                        (services.settings_page, "reload_from_config"),
                        (services.scraper_updates, "refresh")):
        _count(owner, name, counts)
    # The title bar also follows the automatic check, which the reload
    # reschedules: it may compute twice but announces a change once.
    shell_changes = []
    services.shell.changed.connect(lambda: shell_changes.append(1))
    worker = services.controller.worker
    counts_now = worker.download_counts()
    worker.download_counts = lambda: {**counts_now, "running": 1}

    made.controller.reload("import")
    services.events.poll()

    assert set(counts.values()) == {1}, counts
    assert len(shell_changes) == 1
    # The reload's own event starts no second, later refresh.
    assert not services.library._refresh_timer.isActive()
    assert not services.detail._refresh_timer.isActive()
    assert not services.detail._chapters._refresh_timer.isActive()
    assert not services.sources._refresh_timer.isActive()
    assert services.sources._stale is False


# 18
def test_reload_after_close_does_nothing(made):
    services = made.services
    counts = {}
    for owner, name in ((services.library, "refresh"), (services.detail, "refresh"),
                        (services.search, "_read_library"), (services.sources, "refresh"),
                        (services.downloads, "_refresh"),
                        (services.settings_page, "reload_from_config"),
                        (services.scraper_updates, "refresh"), (services.shell, "refresh"),
                        (services.notifications, "_read")):
        _count(owner, name, counts)
    made.close_views()

    made.controller.reload("import")

    assert set(counts.values()) == {0}, counts
    # Nothing at all once the controller closes.
    made.close()
    assert made.controller.reload("import") == 0


# 19
def test_auto_check_and_daily_check_read_their_settings_again(made):
    controller = made.controller
    config = controller.config
    auto = controller.auto_check
    auto._now = lambda: NOW
    controller.state.set("last_check", (NOW - timedelta(hours=1)).isoformat())
    config.set("gui.auto_check_interval", 6 * 3600)
    auto.reschedule()
    assert auto.next_due() == NOW + timedelta(hours=5)
    daily = controller.daily_check
    daily._supported = lambda: False
    daily._clock = lambda: NOW
    config.set("cron.enabled", True)
    config.set("cron.time", "18:00")
    daily.start()
    assert daily.next_due() == NOW.replace(hour=18)

    config.set("gui.auto_check_interval", 12 * 3600)
    config.set("cron.time", "13:30")
    controller.reload("import")

    assert auto.next_due() == NOW + timedelta(hours=11)
    assert daily.next_due() == NOW.replace(hour=13, minute=30)
    daily.stop()
