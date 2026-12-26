"""The background side of a run as the launcher builds it."""

from __future__ import annotations

import pytest

from memanga.gui.quick import launch
from memanga.gui.quick.core.toasts import Toasts

from .conftest import email_on

FIELDS = ("events", "worker", "network", "trackers", "tasks", "controller")


@pytest.fixture
def no_threads(monkeypatch):
    """Nothing here may start a thread."""
    from memanga.gui.network_status import NetworkMonitor
    from memanga.gui.tracker_service import TrackerService

    def refuse(*_args, **_kwargs):
        pytest.fail("build_backend starts nothing")

    monkeypatch.setattr(NetworkMonitor, "start", refuse)
    monkeypatch.setattr(TrackerService, "request_drain", refuse)


def test_build_backend_wiring(qapp, config, state, no_threads):
    config.set("gui.max_concurrent_downloads", 4)
    toasts = Toasts()
    controller = launch.build_backend(config, state, toasts)
    try:
        assert controller.worker.network is controller.network
        assert controller.worker.max_concurrent_downloads == 4
        assert controller.toasts is toasts
        assert controller.tasks is not None
        assert controller.pump.running() is False
        assert controller.network._thread is None
        assert controller.trackers._thread is None
    finally:
        controller.shutdown()


def test_the_request_router_uses_the_service(qapp, config, state, no_threads):
    controller = launch.build_backend(config, state, Toasts())
    try:
        assert controller.trackers is not None
        assert controller.tracker_requests._service is controller.trackers
    finally:
        controller.shutdown()


def test_tracker_service_follows_the_controller(qapp, config, state, no_threads,
                                                isolated_home):
    from memanga.config import Config
    from memanga.state import State

    controller = launch.build_backend(config, state, Toasts())
    try:
        trackers = controller.trackers
        assert trackers._get_config() is config
        assert trackers._get_state() is state
        assert trackers._network() is controller.network
        controller.config = Config(config_dir=isolated_home / "other")
        controller.state = State(config_dir=isolated_home / "other")
        assert trackers._get_config() is controller.config
        assert trackers._get_state() is controller.state
    finally:
        controller.config, controller.state = config, state
        controller.shutdown()


@pytest.mark.parametrize("hosts, endpoints", [
    (["192.0.2.1:80"], (("192.0.2.1", 80),)),
    (["https://router.test"], ()),
])
def test_the_monitor_gets_the_configured_hosts_only(qapp, config, state, no_threads,
                                                    hosts, endpoints):
    config.set("gui.network_check_hosts", hosts)
    controller = launch.build_backend(config, state, Toasts())
    try:
        assert controller.network._endpoints == endpoints
    finally:
        controller.shutdown()


def test_a_bad_check_host_is_logged(qapp, config, state, no_threads, caplog):
    config.set("gui.network_check_hosts", ["example.com:443", "not a host"])
    with caplog.at_level("WARNING", logger="memanga.gui.quick"):
        controller = launch.build_backend(config, state, Toasts())
    controller.shutdown()
    assert any("gui.network_check_hosts" in r.getMessage() for r in caplog.records)


def test_build_services_without_backend_leaves_the_fields_empty(qapp, config, state,
                                                                 qsettings):
    services = launch.build_services(config, state, qsettings)
    assert all(getattr(services, name) is None for name in FIELDS)


def test_build_services_with_backend_fills_them(qapp, config, state, qsettings, no_threads):
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert all(getattr(services, name) is not None for name in FIELDS)
        controller = services.controller
        assert services.tasks is controller.tasks
        assert services.events is controller.events
        assert services.worker is controller.worker
        assert services.network is controller.network
        assert services.trackers is controller.trackers
        assert controller.toasts is services.toasts
    finally:
        services.controller.shutdown()


def test_build_services_gives_a_shell_view_model_without_a_backend(qapp, config, state,
                                                                    qsettings):
    from memanga.gui.quick.viewmodels.shell import ShellViewModel

    services = launch.build_services(config, state, qsettings)
    assert isinstance(services.shell, ShellViewModel)
    assert services.shell.property("statusText") == "Caught up · auto-check off"


def test_build_services_gives_a_shell_view_model_on_the_backend(qapp, config, state,
                                                                 qsettings, no_threads):
    from memanga.gui.quick.viewmodels.shell import ShellViewModel

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert isinstance(services.shell, ShellViewModel)
        assert services.shell._controller is services.controller
    finally:
        services.shell.close()
        services.library.close()
        services.detail.close()
        services.controller.shutdown()


def test_build_backend_attaches_the_cover_cache_and_service(qapp, config, state, no_threads):
    from memanga.gui.cache import MIN_DISK_LIMIT_MB
    from memanga.gui.quick.core.covers import Covers

    config.set("gui.cover_cache_max_mb", MIN_DISK_LIMIT_MB + 5)
    controller = launch.build_backend(config, state, Toasts())
    try:
        cache = controller.cover_cache
        assert cache._disk_dir == config.config_dir / "covers"
        assert cache.disk_limit_bytes == (MIN_DISK_LIMIT_MB + 5) * 1024 * 1024
        assert isinstance(controller.covers, Covers)
        assert controller.covers._cache is cache
        assert controller.covers.parent() is controller
        assert ("cover_fetch_request", controller.covers.on_cover_fetch_request) in (
            controller._subscriptions)
        assert ("cover_loaded", controller.covers.on_cover_loaded) in controller._subscriptions
        assert ("cover_rendered", controller.covers.on_cover_rendered) in (
            controller._subscriptions)
        # Cover images are rendered to a per-run folder beside the cache's.
        assert controller.covers._render_dir == config.config_dir / "cover-renders"
        assert controller.covers._render_dir.is_dir()
    finally:
        controller.shutdown()


def test_build_services_gives_covers_without_a_cache_without_a_backend(qapp, config, state,
                                                                       qsettings):
    from memanga.gui.quick.core.covers import Covers

    services = launch.build_services(config, state, qsettings)
    assert isinstance(services.covers, Covers)
    assert services.cover_cache is None
    assert services.covers.key("https://covers.test/x.jpg") == ""


def test_build_services_passes_the_backend_covers(qapp, config, state, qsettings, no_threads):
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert services.cover_cache is services.controller.cover_cache
        assert services.covers is services.controller.covers
    finally:
        services.shell.close()
        services.library.close()
        services.detail.close()
        services.controller.shutdown()


def test_build_services_gives_a_library_view_model_without_a_backend(qapp, config, state,
                                                                      qsettings):
    from memanga.gui.quick.viewmodels.library import LibraryViewModel

    services = launch.build_services(config, state, qsettings)
    assert isinstance(services.library, LibraryViewModel)
    assert services.library._controller is None
    assert services.library._nav is services.nav
    assert services.library.property("total") == 0
    services.library.close()
    services.detail.close()


def test_build_services_gives_a_library_view_model_on_the_backend(qapp, config, state,
                                                                   qsettings, no_threads):
    from memanga.gui.quick.viewmodels.library import LibraryViewModel

    config.set("manga", [{"title": "Alpha", "status": "reading"}])
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert isinstance(services.library, LibraryViewModel)
        assert services.library._controller is services.controller
        assert services.library._nav is services.nav
        assert services.library.property("total") == 1
        assert services.library.model.rowCount() == 1
    finally:
        services.shell.close()
        services.library.close()
        services.detail.close()
        services.controller.shutdown()


def test_build_services_gives_a_detail_view_model(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick.viewmodels.detail import DetailViewModel

    config.set("manga", [{"title": "Alpha", "status": "reading"}])
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert isinstance(services.detail, DetailViewModel)
        assert services.detail._controller is services.controller
        assert services.detail._nav is services.nav
        services.nav.openDetail("Alpha")
        assert services.detail.property("title") == "Alpha"
    finally:
        services.shell.close()
        services.library.close()
        services.detail.close()
        services.controller.shutdown()


def test_the_series_page_learns_of_a_missing_password_from_the_settings(
        qtbot, config, state, qsettings, no_threads):
    email_on(config).set("manga", [{"title": "Alpha", "send_to_kindle": True}])
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        services.nav.openDetail("Alpha")
        assert services.detail.property("kindle")["note"].startswith("Each download is emailed")

        def told():
            services.controller.events.poll()
            return "no usable app password" in services.detail.property("kindle")["note"]

        qtbot.waitUntil(told, timeout=10_000)
    finally:
        launch.close_services(services)


def test_build_services_gives_a_reader_view_model(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick.viewmodels.reader import ReaderViewModel

    config.set("manga", [{"title": "Alpha", "status": "reading"}])
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert isinstance(services.reader, ReaderViewModel)
        assert services.reader._controller is services.controller
        assert services.reader._nav is services.nav
        services.nav.openReader("Alpha", "1")
        assert services.reader.property("state") == "failed"
        assert services.reader.property("chapterText") == "Chapter 1"
        # A chapter that did not open is not recorded as the one being read.
        assert "last_chapter" not in state.get_reading_progress("Alpha")
    finally:
        services.shell.close()
        services.library.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()


# The Search page's view-model, made with the others and closed with
# them.
def test_build_services_gives_a_search_view_model(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick.viewmodels.search import SearchViewModel

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert isinstance(services.search, SearchViewModel)
        assert services.search._controller is services.controller
        assert services.search._nav is services.nav
        assert services.search.property("state") == "idle"
    finally:
        services.shell.close()
        services.library.close()
        services.search.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()
    assert services.search._subscriptions == []


# The Downloads page's view-model, made at start (its rows follow the
# worker before the page is opened) and closed with the others.
def test_build_services_gives_a_downloads_view_model(qapp, config, state, qsettings,
                                                     no_threads):
    from memanga.gui.quick.viewmodels.downloads import DownloadsViewModel

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        assert isinstance(services.downloads, DownloadsViewModel)
        assert services.downloads._controller is services.controller
        assert services.downloads._dialogs is services.dialogs
        assert services.downloads._subscriptions != []
        assert services.downloads.property("statusLine") == "No active downloads"
    finally:
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()
    assert services.downloads._subscriptions == []


# The "Add manga" view-model, made at start; "Add" on a search result
# opens its dialog filled in.
def test_the_search_signal_opens_the_dialog(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick.viewmodels.add_manga import AddMangaViewModel

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        add = services.add_manga
        assert isinstance(add, AddMangaViewModel)
        assert add._controller is services.controller
        assert add._dialogs is services.dialogs
        assert add.name._seam is services.seams.add_by_name
        services.search.addRequested.emit("One Piece",
                                          "https://mangapill.com/manga/2/one-piece",
                                          "mangapill.com")
        assert services.dialogs.kind == "add"
        assert add.property("title") == "One Piece"
        assert add.property("url") == "https://mangapill.com/manga/2/one-piece"
        assert add.property("canAdd") is True
    finally:
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.add_manga.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()


def test_finding_by_name_searches_for_real_on_two_channels(qapp, config, state, qsettings,
                                                           no_threads):
    # The add dialog and the import's matcher each sweep on their own
    # channel: one never ends the other's search.
    from memanga.gui.quick.seams.add_by_name import SearchAddByName

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        seam = services.seams.add_by_name
        assert isinstance(seam, SearchAddByName)
        assert (seam._controller, seam._channel) == (services.controller, "add_by_name")
        assert services.add_manga.name._seam is seam
        matcher = services.tracker_import._matcher._seam
        assert isinstance(matcher, SearchAddByName) and matcher is not seam
        assert (matcher._controller, matcher._channel) == (services.controller, "import_match")
    finally:
        launch.close_services(services)


# The completion pass: one online reading seam for the series page, its
# chapter list and the library's Continue.
def test_reading_online_is_shared(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick.seams.read_online import SourceReadOnline

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        seam = services.seams.read_online
        assert isinstance(seam, SourceReadOnline)
        assert seam._controller is services.controller
        assert services.detail._read_online is seam
        assert services.detail.chapters._read_online is seam
        assert services.library._read_online is seam
        assert services.reader.session.read_online is seam
    finally:
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.add_manga.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()


# The "Edit series" view-model, made at start with its finder.
def test_the_edit_dialog_is_made_at_start(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick.viewmodels.edit_series import EditSeriesViewModel

    config.set("manga", [{"title": "One Piece", "url": "https://mangapill.com/manga/2/one-piece",
                          "source": "mangapill.com"}])
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        edit = services.edit_series
        assert isinstance(edit, EditSeriesViewModel)
        assert edit._controller is services.controller
        assert edit._dialogs is services.dialogs
        assert edit.finder._dialogs is services.dialogs
        edit.open("One Piece")
        assert services.dialogs.kind == "edit"
        edit.find("primary")
        assert (services.dialogs.kind, services.dialogs.depth) == ("finder", 2)
    finally:
        services.dialogs.close_all()
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.add_manga.close()
        services.edit_series.close()
        services.remove_series.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()


# The "Remove series" view-model, made at start with the real trash.
def test_the_remove_dialog_is_made_at_start(qapp, config, state, qsettings, no_threads):
    from memanga.gui import trash
    from memanga.gui.quick.viewmodels.remove import RemoveSeriesViewModel

    config.set("manga", [{"title": "One Piece"}])
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        remove = services.remove_series
        assert isinstance(remove, RemoveSeriesViewModel)
        assert remove._controller is services.controller
        assert remove._dialogs is services.dialogs
        assert remove._trash is trash
        remove.open("One Piece")
        assert services.dialogs.kind == "remove"
    finally:
        services.dialogs.close_all()
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.add_manga.close()
        services.edit_series.close()
        services.remove_series.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()


def test_scraper_updates_are_made_at_start_on_the_releases(qapp, config, state, qsettings,
                                                           no_threads):
    from memanga.gui.quick.seams.scraper_updates import ReleaseScraperUpdates
    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        updates = services.scraper_updates
        assert isinstance(updates, ScraperUpdatesViewModel)
        seam = services.seams.scraper_updates
        assert isinstance(seam, ReleaseScraperUpdates)
        # The application settings remember it; the page opens in a browser.
        assert seam._settings is qsettings and seam._opener is launch._open_url
        assert updates._seam is services.seams.scraper_updates
        assert updates._dialogs is services.dialogs
        assert updates._sources is services.sources
        assert updates.canCheck is True
        # Nothing is asked at start: never checked.
        assert updates.statusText == "Never checked"
    finally:
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.scraper_updates.close()
        services.sources.close()
        services.add_manga.close()
        services.edit_series.close()
        services.remove_series.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()


def test_the_sources_page_is_made_at_start(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick.viewmodels.sources import SourcesViewModel

    config.set("manga", [{"title": "One Piece", "source": "mangadex.org"}])
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        sources = services.sources
        assert isinstance(sources, SourcesViewModel)
        assert sources._controller is services.controller
        assert sources._nav is services.nav
        services.nav.go("sources")
        assert sources.active.count == 1
        assert sources.active.get(0)["domain"] == "mangadex.org"
    finally:
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.scraper_updates.close()
        services.sources.close()
        services.add_manga.close()
        services.edit_series.close()
        services.remove_series.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()


# The Notifications page and the error details, made at start.
def test_the_notifications_page_is_made_at_start(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick.viewmodels.error_details import ErrorDetailsViewModel
    from memanga.gui.quick.viewmodels.notifications import NotificationsViewModel

    state.add_notification("error", "Check failed: One Piece - timed out",
                           details="Traceback: timed out after 30 s")
    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        page = services.notifications
        details = services.error_details
        assert isinstance(page, NotificationsViewModel)
        assert isinstance(details, ErrorDetailsViewModel)
        assert page._controller is services.controller
        assert page._dialogs is services.dialogs
        assert page._error_details is details
        assert details._dialogs is services.dialogs
        services.nav.go("notifications")
        assert (page.total, page.unreadShown) == (1, 1)
        assert state.get_unread_count() == 0
        page.showDetails(page.rows.get(0)["rowKey"])
        assert services.dialogs.kind == "errorDetails"
        assert details.text == "Traceback: timed out after 30 s"
    finally:
        services.dialogs.close_all()
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.scraper_updates.close()
        services.sources.close()
        services.add_manga.close()
        services.edit_series.close()
        services.remove_series.close()
        services.detail.close()
        services.reader.close()
        services.notifications.close()
        services.error_details.close()
        services.controller.shutdown()


# The settings draft, made at start; the shell follows it.
def test_the_settings_draft_is_made_at_start(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        draft = services.settings_page
        assert isinstance(draft, SettingsViewModel)
        assert draft._controller is services.controller
        assert draft._dialogs is services.dialogs
        assert services.settings is qsettings
        # The General tab is built, with the native pickers on the window.
        from memanga.gui.quick.platform.pickers import NativePickers

        assert isinstance(services.pickers, NativePickers)
        assert services.pickers._window_of == services.chrome.window
        assert draft.general._pickers is services.pickers
        assert [tab["value"] for tab in draft.tabs] == ["general", "reader", "kindle",
                                                        "trackers", "advanced", "about"]
        # The About tab shares the installer's probe.
        assert draft.about._browser is services.browser_install
        # The in-app daily check starts what "Check now" starts.
        from memanga.gui.quick.core.daily_check import DailyCheck

        assert isinstance(services.controller.daily_check, DailyCheck)
        assert draft.advanced._daily is services.controller.daily_check
        assert draft.advanced._shell is services.shell
        assert draft.advanced._scrapers is services.scraper_updates
        # The reader background is stored with the theme and followed by the reader.
        assert draft.reader._appearance is services.appearance
        assert services.reader._appearance is services.appearance
        draft.dirtyChanged.emit(True)
        assert services.shell.settingsDirty is True
        draft.dirtyChanged.emit(False)
        assert services.shell.settingsDirty is False
    finally:
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.scraper_updates.close()
        services.sources.close()
        services.add_manga.close()
        services.edit_series.close()
        services.remove_series.close()
        services.detail.close()
        services.reader.close()
        services.notifications.close()
        services.error_details.close()
        services.settings_page.close()
        services.controller.shutdown()


def test_every_service_that_reloads_is_registered(qapp, config, state, qsettings, no_threads):
    """Each view and cache with a ``reload`` reads again on
    ``controller.reload``; the config itself and the controller are what
    is reloaded, not readers of it."""
    from dataclasses import fields

    services = launch.build_services(config, state, qsettings, backend=True)
    controller = services.controller
    try:
        reloader = controller.reloader
        readers = [name for name in (f.name for f in fields(services))
                   if name not in ("config", "controller")
                   and callable(getattr(getattr(services, name), "reload", None))]
        assert sorted(readers) == sorted([
            "covers", "shell", "library", "detail", "reader", "search", "downloads",
            "sources", "scraper_updates", "add_manga", "notifications", "settings_page"])
        assert [name for name in readers if not reloader.holds(getattr(services, name))] == []
        assert reloader.holds(controller.auto_check)
        assert reloader.holds(controller.daily_check)
        assert reloader.before == [services.dialogs.close_all, controller.undo.flush]
        orders = {ref().__self__: order for order, _n, ref in reloader._entries}
        # The caches, then the settings, the pages, the title bar last.
        assert (orders[services.covers] < orders[services.settings_page]
                < orders[services.library] < orders[services.detail]
                < orders[services.reader] < orders[services.shell])
    finally:
        for name in ("shell", "library", "search", "downloads", "scraper_updates", "sources",
                     "add_manga", "edit_series", "remove_series", "detail", "reader",
                     "notifications", "error_details", "settings_page"):
            getattr(services, name).close()
        controller.shutdown()


def test_the_run_gives_downloads_the_library_s_work_folder(tmp_path):
    from types import SimpleNamespace

    from memanga.gui.quick.core.cache_paths import namespace

    class Worker:
        def __init__(self, answer):
            self.roots, self.answer = [], answer

        def use_work_root(self, root):
            self.roots.append(root)
            return self.answer

    controller = SimpleNamespace(config=SimpleNamespace(config_dir=tmp_path / "library"))
    worker = Worker(object())
    services = SimpleNamespace(worker=worker, controller=controller)
    assert launch.start_work_folder(services, cache=tmp_path / "cache") is True
    assert worker.roots == [tmp_path / "cache" / "work" / namespace(controller)]
    assert launch.start_work_folder(SimpleNamespace(worker=Worker(None),
                                                    controller=controller),
                                    cache=tmp_path / "cache") is False
    assert launch.start_work_folder(SimpleNamespace(worker=None, controller=None)) is False
    # Nothing is made here: the worker's job makes the folder.
    assert not (tmp_path / "cache").exists()


def test_the_run_starts_the_work_folder_before_the_controller():
    import inspect

    source = inspect.getsource(launch._run)
    assert source.index("start_work_folder(services)") \
        < source.index("services.controller.start()")


# The link dialog's entries come from the tracker service's search.
def test_the_tracker_search_is_the_service_one(qapp, config, state, qsettings, no_threads):
    from memanga.gui.quick import runtime
    from memanga.gui.quick.seams.tracker_matches import ServiceTrackerMatches

    services = launch.build_services(config, state, qsettings, backend=True)
    try:
        seam = services.seams.tracker_matches
        assert isinstance(seam, ServiceTrackerMatches)
        assert seam._controller is services.controller
        assert services.tracker_accounts.links_flow()._matches_seam is seam
        assert runtime.stub_seams(services) == []
    finally:
        services.tracker_accounts.close()
        services.shell.close()
        services.library.close()
        services.search.close()
        services.downloads.close()
        services.scraper_updates.close()
        services.sources.close()
        services.add_manga.close()
        services.edit_series.close()
        services.remove_series.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()
