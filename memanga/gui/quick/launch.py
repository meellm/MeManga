"""Starts the Qt Quick interface: registers the fonts, builds the services,
loads the QML and runs the event loop.

:func:`memanga.gui.launch_gui` calls :func:`run` once the config folder is
locked and the config and state are loaded.
"""

from __future__ import annotations

import logging
import os
import sys
from functools import partial
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (QCoreApplication, QEvent, QObject, QSettings, Qt, QTimer, QtMsgType,
                            QUrl, Slot, qInstallMessageHandler)
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow

from ... import keyring_access
from ..events import EventBus
from ..network_status import NetworkMonitor, configured_endpoints, invalid_hosts
from ..tracker_service import TrackerService
from ..workers import BackgroundWorker
from . import runtime
from .core.appearance import Appearance
from .core.cache_paths import work_root
from .core.close import CloseFlow, last_save_text
from .core.controller import AppController
from .core.covers import Covers
from .core.daily_check import DailyCheck
from .core.dialogs import Dialogs
from .core.nav import Nav
from .core.source_defaults import (recurate_fixed_sources,
                                   seed_default_sources_if_first_launch)
from .core.toasts import Toasts
from .core.weak import WeakCall
from .platform import first_frame
from .platform.chrome import WindowChrome
from .platform.chrome_select import ChromeWatch, backend_problem, mark_started
from .platform.chrome_select import make as make_chrome
from .platform.color_scheme import SchemeSync
from .platform.menu_macos import menu_for
from .platform.quit_route import QuitRoute
from .platform.window_place import TITLE_BAR, PlaceKeeper, WindowPlace
from .providers.icon import IconProvider
from .providers.image_readers import warm_image_loader
from .providers.page import PageFillProvider, PageProvider
from .providers.shadow import ShadowProvider
from .seams import Seams
from .seams.add_by_name import SearchAddByName
from .seams.read_online import SourceReadOnline
from .seams.scraper_updates import ReleaseScraperUpdates
from .seams.tracker_matches import ServiceTrackerMatches
from .platform.pickers import NativePickers
from .viewmodels.add_manga import AddMangaViewModel
from .viewmodels.browser_install import BrowserInstallViewModel
from .viewmodels.detail import DetailViewModel
from .viewmodels.downloads import DownloadsViewModel
from .viewmodels.edit_series import EditSeriesViewModel
from .viewmodels.error_details import ErrorDetailsViewModel
from .viewmodels.first_run import FirstRunViewModel
from .viewmodels.library import LibraryViewModel
from .viewmodels.notifications import NotificationsViewModel
from .viewmodels.reader import ReaderViewModel
from .viewmodels.remove import RemoveSeriesViewModel
from .viewmodels.scraper_updates import ScraperUpdatesViewModel
from .viewmodels.search import SearchViewModel
from .viewmodels.settings import SettingsViewModel
from .viewmodels.shell import ShellViewModel
from .viewmodels.sources import SourcesViewModel
from .viewmodels.tracker_import import TrackerImportViewModel
from .viewmodels.trackers import TrackersViewModel

logger = logging.getLogger("memanga.gui.quick")
qt_logger = logging.getLogger("memanga.qt")

QT_LEVELS = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.ERROR,
}

FONT_FILES = (
    "Geist-Regular.ttf",
    "Geist-Medium.ttf",
    "Geist-SemiBold.ttf",
    "Geist-Bold.ttf",
    "GeistMono-Regular.ttf",
    "GeistMono-Medium.ttf",
    "InstrumentSerif-Regular.ttf",
)
FONT_FAMILIES = ("Geist", "Geist Mono", "Instrument Serif")

# How long the window waits for the system keyring: some reads run on the
# GUI thread, and a locked keyring may wait for a prompt nobody answers.
KEYRING_WAIT_S = 2.0

# Settings shared with the widget interface (theme key included).
SETTINGS_ORGANIZATION = "MeManga"
SETTINGS_APPLICATION = "desktop"


def qml_dir() -> Path:
    """The folder that holds Main.qml and the MeManga.* QML modules."""
    return Path(__file__).resolve().parent.parent / "qml"


def fonts_dir() -> Path:
    """The folder of the bundled font files."""
    return Path(__file__).resolve().parent.parent / "assets" / "fonts"


def load_fonts() -> list[str]:
    """Register the bundled fonts with Qt. Returns the names of the files
    that are missing or that Qt rejected; never raises."""
    failed = []
    folder = fonts_dir()
    for name in FONT_FILES:
        path = folder / name
        font_id = QFontDatabase.addApplicationFont(str(path)) if path.is_file() else -1
        if font_id == -1:
            logger.warning("Could not load the font %s", path)
            failed.append(name)
    return failed


def build_backend(config, state, toasts) -> AppController:
    """The background side of a run, as the widget interface builds it:
    event bus, worker, network monitor, tracker service, cover cache and
    the controller that ties them together. Nothing is started here."""
    from ..cache import CoverCache

    # Before anything reads the source list: the one-time repair first,
    # then the first-launch seeding (the widget interface's order).
    recurate_fixed_sources(config)
    seed_default_sources_if_first_launch(config)
    events = EventBus()
    worker = BackgroundWorker(events)
    # The persisted concurrency setting applies from the start.
    worker.set_max_concurrent_downloads(config.get("gui.max_concurrent_downloads", 2))
    network = NetworkMonitor(events, endpoints=configured_endpoints(config))
    # The worker's entry points give up at once while offline.
    worker.network = network
    cover_cache = CoverCache(config.config_dir, events,
                             max_disk_mb=config.get("gui.cover_cache_max_mb"))
    bad_hosts = invalid_hosts(config)
    if bad_hosts:
        logger.warning("gui.network_check_hosts: ignoring entries that "
                       "are not host:port: %r", bad_hosts)
    controller = AppController(config=config, state=state, events=events, worker=worker,
                               network=network, trackers=None, toasts=toasts)
    # The service reads the controller's objects at each job, so replaced
    # config and state objects are the ones it uses.
    controller.trackers = TrackerService(
        events, lambda: controller.config, lambda: controller.state,
        network=lambda: controller.network)
    controller.cover_cache = cover_cache
    # Cover images are rendered to files of a per-run folder.
    controller.attach_covers(Covers(controller, cover_cache, parent=controller,
                                    render_dir=config.config_dir / "cover-renders"))
    return controller


def start_work_folder(services: runtime.Services, cache: Path | None = None) -> bool:
    """Chapter downloads of this run fetch their pages into the library's
    work folder in the cache (``work/<namespace>``); the folders an earlier,
    killed run left there are removed first, in the background. Called
    before the controller starts, so before any download is queued. False
    without a worker or when the job was refused."""
    worker = services.worker
    if worker is None:
        return False
    return worker.use_work_root(work_root(services.controller, cache)) is not None


def build_services(config, state, settings=None, *, backend: bool = False,
                   explicit_config_dir=None, chrome: WindowChrome | None = None
                   ) -> runtime.Services:
    """The services of one run of the interface. ``backend`` adds the
    background side (:func:`build_backend`); without it those fields stay
    None (QML-only tests). ``explicit_config_dir`` (``--config-dir``) goes
    into a scheduled check's command. ``chrome``: the window chrome
    chosen for this run (the native one when not given)."""
    from ... import __version__

    # On this (the GUI) thread before any service starts a pool that
    # decodes or paints images (providers/image_readers.py).
    warm_image_loader()
    if settings is None:
        settings = QSettings(SETTINGS_ORGANIZATION, SETTINGS_APPLICATION)
    motion = os.environ.get("MEMANGA_REDUCED_MOTION") != "1"
    appearance = Appearance(settings, motion)
    toasts = Toasts()
    services = runtime.Services(
        config=config,
        state=state,
        settings=settings,
        appearance=appearance,
        chrome=chrome if chrome is not None else WindowChrome(),
        toasts=toasts,
        dialogs=Dialogs(),
        nav=Nav(),
        version=__version__,
    )
    if backend:
        controller = build_backend(config, state, toasts)
        services.events = controller.events
        services.worker = controller.worker
        services.network = controller.network
        services.trackers = controller.trackers
        services.tasks = controller.tasks
        services.controller = controller
        services.cover_cache = controller.cover_cache
        services.covers = controller.covers
    else:
        # No cache: every cover shows its placeholder.
        services.covers = Covers()
    # Without a backend the view model shows its static values.
    services.seams = Seams(add_by_name=SearchAddByName(services.controller),
                           read_online=SourceReadOnline(services.controller),
                           scraper_updates=ReleaseScraperUpdates(
                               services.controller, services.settings, opener=_open_url),
                           tracker_matches=ServiceTrackerMatches(services.controller))
    services.shell = ShellViewModel(services.controller)
    services.library = LibraryViewModel(services.controller, services.nav,
                                        read_online=services.seams.read_online)
    services.search = SearchViewModel(services.controller, services.nav, seams=services.seams,
                                      settings=services.settings)
    services.detail = DetailViewModel(services.controller, services.nav,
                                      dialogs=services.dialogs,
                                      read_online=services.seams.read_online)
    services.downloads = DownloadsViewModel(services.controller, dialogs=services.dialogs,
                                            nav=services.nav)
    services.sources = SourcesViewModel(services.controller, services.nav)
    services.scraper_updates = ScraperUpdatesViewModel(
        services.controller, services.seams.scraper_updates, services.dialogs, services.sources)
    services.add_manga = AddMangaViewModel(services.controller, services.nav,
                                           services.dialogs,
                                           by_name=services.seams.add_by_name)
    services.edit_series = EditSeriesViewModel(services.controller, services.nav,
                                               services.dialogs)
    services.remove_series = RemoveSeriesViewModel(services.controller, services.nav,
                                                   services.dialogs)
    # "Add" on a search result opens the dialog filled in.
    services.search.addRequested.connect(services.add_manga.openPrefilled)
    services.error_details = ErrorDetailsViewModel(services.dialogs)
    services.notifications = NotificationsViewModel(services.controller, services.nav,
                                                    services.dialogs, services.error_details)
    services.browser_install = BrowserInstallViewModel(services.controller, services.dialogs)
    # Attached to the window the chrome follows once it exists.
    services.pickers = NativePickers(services.chrome.window)
    # Quit in the browser question closes the window as its close button.
    services.first_run = FirstRunViewModel(
        services.controller, services.dialogs, services.browser_install, services.pickers,
        close_window=services.chrome.close)
    if services.controller is not None:
        # The in-app daily check starts what "Check now" starts.
        services.controller.daily_check = DailyCheck(
            services.controller, WeakCall(services.shell.checkNow), parent=services.controller)
    services.settings_page = SettingsViewModel(
        services.controller, services.nav, services.dialogs, pickers=services.pickers,
        appearance=services.appearance, app_settings=services.settings,
        general={"session": QGuiApplication.platformName()},
        advanced={"shell": services.shell, "scraper_updates": services.scraper_updates,
                  "daily_check": getattr(services.controller, "daily_check", None),
                  "explicit_config_dir": explicit_config_dir},
        data={"browser_install": services.browser_install,
              "read_online": services.seams.read_online})
    # The dot on the title bar's "Settings" tab.
    services.settings_page.dirtyChanged.connect(services.shell.set_settings_dirty)
    services.detail.set_kindle_tab(services.settings_page.kindle)
    services.tracker_accounts = TrackersViewModel(
        services.controller, services.dialogs, services.settings_page,
        matches=services.seams.tracker_matches)
    services.detail.set_tracker_links(services.tracker_accounts.links_flow())
    # Import from the trackers shares the edit dialog's source finder.
    # The import matches its rows on its own channel: a lookup in the add
    # dialog never ends the import's sweep, nor the other way round.
    services.tracker_import = TrackerImportViewModel(
        services.controller, services.dialogs, services.tracker_accounts,
        services.edit_series.finder, services.seams,
        by_name=SearchAddByName(services.controller, channel="import_match"))
    services.reader = ReaderViewModel(services.controller, services.nav,
                                      chrome=services.chrome,
                                      read_online=services.seams.read_online,
                                      appearance=services.appearance)
    if services.controller is not None:
        # Closing the window asks, saves and waits first (App.closeFlow);
        # after a question or a wait its last step closes it again.
        services.close_flow = CloseFlow(
            services.controller, services.dialogs,
            save_reading_position=services.reader.save_reading_position,
            close_window=services.chrome.close,
            stop_work=(services.seams.read_online.stop_all, keyring_access.stop_waiting),
            settings_draft_dirty=partial(getattr, services.settings_page, "dirty"),
            open_settings=partial(services.nav.openSettings, ""))
    register_reloads(services)
    return services


def register_reloads(services: runtime.Services) -> None:
    """What reads the config and the state again after they were changed
    as a whole (``controller.reload``), in order: open dialogs and Undo
    offers end first; services with caches, then the settings, then the
    pages, then the title bar."""
    controller = services.controller
    if controller is None:
        return
    controller.reloader.before[:] = [services.dialogs.close_all, controller.undo.flush]
    owners = [(12, services.covers.reload), (14, controller.auto_check.reschedule),
              (20, services.settings_page.reload), (30, services.library.reload),
              (40, services.detail.reload), (45, services.reader.reload),
              (50, services.search.reload), (55, services.downloads.reload),
              (60, services.sources.reload), (60, services.scraper_updates.reload),
              (70, services.notifications.reload), (80, services.add_manga.reload),
              (90, services.shell.reload)]
    if controller.daily_check is not None:
        owners.append((14, controller.daily_check.reschedule))
    for order, method in owners:
        controller.on_reload(method, order)


def build_engine() -> tuple[QQmlApplicationEngine, list[str]]:
    """A QML engine with Main.qml loaded, and the warnings it reported.
    The system's quit goes through its window's close (``QuitRoute``).

    The services must be installed first (:func:`runtime.install`): the
    ``App`` singleton reads them when the QML creates it.
    """
    from . import facade  # noqa: F401  (registers the MeManga.Backend types)

    warnings: list[str] = []

    def collect(errors) -> None:
        for error in errors:
            text = str(error.toString())
            warnings.append(text)
            logger.warning("%s", text)

    engine = QQmlApplicationEngine()
    engine.warnings.connect(collect)
    folder = qml_dir()
    engine.addImportPath(str(folder))
    # The engine takes ownership of the providers.
    engine.addImageProvider("shadow", ShadowProvider())
    engine.addImageProvider("icon", IconProvider())
    engine.addImageProvider("page", PageProvider(_page_image))
    engine.addImageProvider("pagefill", PageFillProvider())
    engine.load(QUrl.fromLocalFile(str(folder / "Main.qml")))
    roots = engine.rootObjects()
    # Kept by the engine for its Python override; the window owns it, so
    # the filter goes with the window.
    engine.quit_route = QuitRoute(roots[0]) if roots else None
    return engine, warnings


def _open_url(url: str) -> bool:
    """Open ``url`` in the system's browser (the newer release's page)."""
    from PySide6.QtGui import QDesktopServices

    return bool(QDesktopServices.openUrl(QUrl(url)))


def _page_image(id: str):  # noqa: A002 (the provider's id)
    """A reader page tile for the ``page`` provider, from the reader of the
    services installed now (None without one)."""
    reader = runtime.services().reader
    return reader.page_image(id) if reader is not None else None


def _dispose(engine: QQmlApplicationEngine) -> None:
    # The engine goes before the services its QML objects point at.
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def close_services(services: runtime.Services, state_left_unsaved: bool = False) -> None:
    """The end of a run: every view-model stops (the frame first), then
    the controller's shutdown. ``state_left_unsaved``: the user closed
    although the state could not be saved, so the reader moves no chapter
    read to the trash."""
    if services.place_keeper is not None:
        services.place_keeper.flush()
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
    services.reader.close(state_left_unsaved=state_left_unsaved)
    services.notifications.close()
    services.error_details.close()
    services.first_run.close()
    services.browser_install.close()
    services.tracker_import.close()
    services.tracker_accounts.close()
    services.settings_page.close()
    services.controller.shutdown()


def wait_for_jobs(services: runtime.Services) -> None:
    """The last step of a run: the process may end soon after it."""
    if services.controller is not None:
        services.controller.wait_for_jobs()


def tell_last_save_failure(services: runtime.Services, warn=None) -> str:
    """When the save after the window closed failed, the widget's message
    in a message box (``warn(parent, title, text)``; QMessageBox.warning
    unless given). Returns what was said ("" when nothing failed)."""
    controller = services.controller
    if controller is None or not controller.last_save_failed:
        return ""
    from .. import trash

    flow = services.close_flow
    try:
        text = last_save_text(
            controller.state.state_path,
            left_unsaved=bool(flow and flow.state_left_unsaved),
            remove_after_read=bool(controller.config.reader_remove_after_read),
            trash_name=trash.trash_name(), late=len(controller.batches.saved_while_closing))
        if warn is None:
            from PySide6.QtWidgets import QMessageBox

            warn = QMessageBox.warning
        warn(None, "MeManga", text)
    except (ImportError, RuntimeError):
        logger.exception("The failed last save could not be told")
        return ""
    return text


class DrawWatch(QObject):
    """Ends the run when its window cannot draw at all (Qt made no
    graphics context). With this connected, Qt reports it instead of
    stopping the process. The title bar's start marker is cleared (the
    failure is not the title bar's, so the next start does not blame it),
    and :func:`run` returns None: the user is told the window could not
    open."""

    def __init__(self, settings, quit: Callable[[int], None] = QCoreApplication.exit) -> None:
        super().__init__()
        self.failed = False
        self._settings = settings
        self._quit = quit

    def watch(self, window) -> None:
        # Queued: Qt may report from its render thread.
        window.sceneGraphError.connect(self.report, Qt.ConnectionType.QueuedConnection)

    @Slot(QQuickWindow.SceneGraphError, str)
    def report(self, error, message) -> None:
        if self.failed:
            return
        self.failed = True
        logger.error("The window cannot draw (%s): %s", getattr(error, "name", error), message)
        try:
            mark_started(self._settings)
        finally:
            self._quit(1)


def log_qt_message(kind, context, text) -> None:
    """Qt's message handler while the interface runs: what Qt and the QML
    report goes to the log (``memanga.qt``) instead of stderr alone, with
    the file and line when Qt names them and the text does not."""
    place = getattr(context, "file", None)
    where = f" ({place}:{context.line})" if place and str(place) not in str(text) else ""
    qt_logger.log(QT_LEVELS.get(kind, logging.WARNING), "%s%s", text, where)


def run(qapp, config, state, explicit_config_dir=None) -> int | None:
    """Run the Qt Quick interface until its window closes.

    Returns the event loop's exit code, or None when the QML could not be
    loaded (the caller then says the window could not open).
    ``explicit_config_dir`` (``--config-dir``) is kept for the scheduled
    check the Advanced settings install. Qt's messages go to the log until
    it returns. No job that may write is left then.
    """
    before = qInstallMessageHandler(log_qt_message)
    try:
        return _run(qapp, config, state, explicit_config_dir)
    finally:
        qInstallMessageHandler(before)


def _run(qapp, config, state, explicit_config_dir) -> int | None:
    # Before any window: sharp text at small sizes on low-dpi screens.
    QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)
    session = QGuiApplication.platformName()
    choose_renderer(session)
    load_fonts()
    settings = QSettings(SETTINGS_ORGANIZATION, SETTINGS_APPLICATION)
    # Decided once, before the window is made: its flags follow it. The
    # window system decides the default (MeManga's own title bar on X11).
    chrome = make_chrome(sys.platform, session, os.environ, config, settings)
    keyring_access.set_default_wait(KEYRING_WAIT_S)
    services = build_services(config, state, settings, backend=True,
                              explicit_config_dir=explicit_config_dir, chrome=chrome)
    # Before the window: the system draws its title bar in this scheme.
    SchemeSync(qapp, services.appearance)
    # The window is made with a system title bar unless it is frameless.
    services.window_place = WindowPlace(settings, title_bar=0 if chrome.frameless else TITLE_BAR)
    runtime.install(services)
    engine, warnings = build_engine()
    roots = engine.rootObjects()
    if not roots:
        logger.error("The Qt Quick interface did not load:\n%s", "\n".join(warnings))
        # No thread outlives the failed start.
        close_services(services)
        _dispose(engine)
        del engine
        runtime.uninstall()
        wait_for_jobs(services)
        return None
    # Windows: hidden by the compositor until its first frame, so the
    # empty window is never seen white; nothing elsewhere. The window
    # owns it.
    first_frame.cover(sys.platform, roots[0])
    # Before ``attach``: a backend whose install raises reports it there.
    services.chrome_watch = ChromeWatch(services.chrome, services.settings,
                                        services.toasts.warning, parent=services.chrome)
    # Before the loop shows the window: Qt makes its graphics context then.
    draw_watch = DrawWatch(services.settings)
    draw_watch.watch(roots[0])
    services.chrome.attach(roots[0])
    services.chrome_watch.watch_start(roots[0])
    # macOS: the app, File and Window menus; None elsewhere. Kept until
    # the loop returned.
    menu_bar = menu_for(sys.platform, nav=services.nav, dialogs=services.dialogs,
                        window=roots[0], close_flow=services.close_flow)
    # After ``attach``, which may change the window's client area.
    services.place_keeper = PlaceKeeper(settings, asked_rect=services.chrome.asked_rect)
    services.place_keeper.watch(roots[0])
    del roots
    start_work_folder(services)
    services.controller.start()
    # Once the loop runs, over the window it is about.
    QTimer.singleShot(0, services.first_run.start)
    try:
        code = qapp.exec()
    finally:
        # The chrome stops answering the window's messages first.
        services.chrome.release()
        if menu_bar is not None:
            # Deleted with the engine's posted deletions, before it.
            menu_bar.deleteLater()
        # The background side ends first, while the QML it feeds still
        # exists. The frame stops following it first.
        flow = services.close_flow
        close_services(services, state_left_unsaved=bool(flow and flow.state_left_unsaved))
        try:
            tell_last_save_failure(services)
        finally:
            _dispose(engine)
            del engine
            runtime.uninstall()
    wait_for_jobs(services)
    return None if draw_watch.failed else code


# The modules the interface imports and a few controls that draw with the
# fonts, the shadow and icon images and the theme.
VERIFY_SOURCE = """import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Theme
import MeManga.Controls
import MeManga.Shell
import MeManga.Pages
import MeManga.Reader
import MeManga.Dialogs
Item {
    PillButton { text: "x" }
    Card { width: 200; height: 120 }
    Icon { name: "check" }
    TextField { label: "x" }
}
"""


def _say(text: str) -> None:
    print(f"[Verify] {text}", flush=True)


# Longest the self-test may take before it reports where it is stuck and
# ends (the CI steps that run it allow five minutes).
VERIFY_DEADLINE_S = 150.0
# Longest the self-test waits for the window's first frame; a window that
# is never exposed (the offscreen platform) draws none, which is no failure.
VERIFY_FRAME_WAIT_MS = 10_000
VERIFY_EXPOSE_WAIT_MS = 1_000


def _graphics_line(window=None) -> str:
    """The graphics backend asked for (and used, once ``window`` draws),
    with Qt's variables that choose it."""
    api = QQuickWindow.graphicsApi()
    used = ""
    if window is not None:
        interface = window.rendererInterface()
        if interface is not None:
            used = f" used={interface.graphicsApi().name}"
    env = " ".join(f"{name}={os.environ.get(name, '')}"
                   for name in ("QT_QPA_PLATFORM", "QT_QUICK_BACKEND", "QSG_RHI_BACKEND"))
    return f"graphics requested={api.name}{used} {env}"


def _choose_platform() -> None:
    """On an Intel Mac run the self-test on Qt's offscreen platform (see
    ``platform.graphics``), before the application exists. A platform
    chosen through QT_QPA_PLATFORM is kept."""
    from .platform.graphics import offscreen_reason

    if os.environ.get("QT_QPA_PLATFORM"):
        return
    reason = offscreen_reason()
    if reason is not None:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _say(f"{reason}: the self-test runs on the offscreen platform")


def choose_renderer(platform_name: str) -> str | None:
    """Before the first window: Qt Quick's software renderer where OpenGL
    cannot draw a window on the display Qt opened (``platform_name``; see
    ``platform.graphics``), so the user gets a window where Qt would stop
    the process. Returns why it was chosen, or None."""
    from PySide6.QtQuick import QSGRendererInterface

    from .platform.graphics import display_software_reason

    reason = display_software_reason(platform_name, os.environ)
    if reason is not None:
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
        logger.warning("OpenGL cannot draw a window here (%s); drawing with the "
                       "software renderer.", reason)
    return reason


def _choose_graphics() -> bool:
    """On an Intel Mac, or a Mac without a Metal device, draw the self-test
    with Qt Quick's software renderer (see ``platform.graphics``); elsewhere
    as :func:`choose_renderer` decides for the interface. A backend chosen
    through Qt's own variables is kept. Returns whether the renderer was
    set."""
    from PySide6.QtQuick import QSGRendererInterface

    from .platform.graphics import metal_device_available, software_reason

    if sys.platform != "darwin":
        reason = choose_renderer(QGuiApplication.platformName())
        if reason is not None:
            _say(f"{reason}: the self-test draws with the software renderer")
        return reason is not None
    if os.environ.get("QT_QUICK_BACKEND") or os.environ.get("QSG_RHI_BACKEND"):
        _say("graphics chosen by the environment")
        return False
    metal = metal_device_available()
    _say(f"metal_device={metal}")
    reason = software_reason(metal)
    if reason is None:
        return False
    QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
    _say(f"{reason}: the self-test draws with the software renderer")
    return True


def _wait_first_frame(window) -> str:
    """Run the event loop until the window's first frame: at most
    VERIFY_FRAME_WAIT_MS, and at most VERIFY_EXPOSE_WAIT_MS while the
    window is not exposed (nothing would be drawn). Says what happened."""
    from PySide6.QtCore import QElapsedTimer, QEventLoop, QTimer

    loop = QEventLoop()
    seen = []
    clock = QElapsedTimer()

    def swapped() -> None:
        seen.append(clock.elapsed())
        loop.quit()

    def check() -> None:
        elapsed = clock.elapsed()
        if (elapsed >= VERIFY_FRAME_WAIT_MS
                or (elapsed >= VERIFY_EXPOSE_WAIT_MS and not window.isExposed())):
            loop.quit()

    window.frameSwapped.connect(swapped, Qt.ConnectionType.QueuedConnection)
    timer = QTimer()
    timer.setInterval(50)
    timer.timeout.connect(check)
    clock.start()
    timer.start()
    loop.exec()
    timer.stop()
    try:
        window.frameSwapped.disconnect(swapped)
    except (RuntimeError, TypeError):
        pass
    if seen:
        return f"first frame after {seen[0]} ms"
    return (f"no frame after {clock.elapsed()} ms (exposed={window.isExposed()}); "
            "not a failure")


def verify(*, deadline_seconds: float = VERIFY_DEADLINE_S, exit_process=os._exit) -> int:
    """Start-up self-test of the Qt Quick interface in this build
    (``--verify-qml``): the QML files, this platform's window chrome
    backend, the fonts, the Qt modules and the image providers are
    present and load. Returns 0 (pass) or 1 (fail); an
    error is printed and ends the process with 1. Uses throw-away settings;
    the user's settings are neither read nor written.

    Each phase is printed as it starts. A run still going after
    ``deadline_seconds`` prints the phase it is stuck in and every
    thread's stack, and ends the process with exit code 1
    (:class:`core.deadline.Deadline`)."""
    import tempfile
    import traceback

    from PySide6.QtQml import QQmlComponent
    from PySide6.QtWidgets import QApplication

    from .core.deadline import Deadline

    def fail(reason: str) -> int:
        _say(f"FAIL: {reason}")
        return 1

    # faulthandler's timer is process-wide: armed in the built app only.
    deadline = Deadline(deadline_seconds, _say, exit=exit_process,
                        backstop=bool(getattr(sys, "frozen", False)))
    deadline.start()
    temp = tempfile.TemporaryDirectory(prefix="memanga-verify-", ignore_cleanup_errors=True)
    # Put back afterwards: these settings are process-wide.
    render_type = QQuickWindow.textRenderType()
    graphics_api = QQuickWindow.graphicsApi()
    # The software renderer is a scene graph backend, which setting the
    # graphics API back does not undo.
    scene_backend = QQuickWindow.sceneGraphBackend()
    graphics_set = False
    scene_info = os.environ.get("QSG_INFO")
    services = None
    installed = False
    settings = None
    engine = None
    probe = None
    try:
        folder = qml_dir()
        _say(f"platform={sys.platform} frozen={getattr(sys, 'frozen', False)}")
        _say(f"qml_dir={folder}")
        _say(f"fonts_dir={fonts_dir()}")
        if not (folder / "Main.qml").is_file():
            return fail("the QML files are not in this build")
        deadline.enter("window chrome backend")
        problem = backend_problem(sys.platform)
        if problem:
            return fail(f"window chrome backend missing: {problem}")
        if (sys.platform.startswith("linux") and not os.environ.get("DISPLAY")
                and not os.environ.get("WAYLAND_DISPLAY")):
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _choose_platform()
        # Qt logs the graphics backend it picks (on standard error).
        os.environ.setdefault("QSG_INFO", "1")
        deadline.enter("application")
        # Kept in a variable: the application must outlive the check.
        app = QApplication.instance() or QApplication([sys.argv[0] if sys.argv else "memanga"])
        _say(f"application={type(app).__name__} platform_name={QApplication.platformName()}")
        QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)

        deadline.enter("graphics")
        graphics_set = _choose_graphics()
        _say(_graphics_line())

        deadline.enter("fonts")
        failed_fonts = load_fonts()
        if failed_fonts:
            return fail(f"fonts missing or rejected: {', '.join(failed_fonts)}")
        families = set(QFontDatabase.families())
        missing = [family for family in FONT_FAMILIES if family not in families]
        if missing:
            return fail(f"font families not registered: {', '.join(missing)}")

        deadline.enter("services")
        try:
            runtime.services()
        except RuntimeError:
            pass
        else:
            return fail("the interface's services are already installed "
                        "(called inside a running interface)")
        settings = QSettings(str(Path(temp.name) / "settings.ini"), QSettings.Format.IniFormat)
        services = build_services(None, None, settings=settings)
        runtime.install(services)
        installed = True

        deadline.enter("engine")
        engine, warnings = build_engine()
        roots = engine.rootObjects()
        if len(roots) != 1 or warnings:
            for text in warnings:
                _say(f"warning: {text}")
            return fail(f"Main.qml did not load cleanly ({len(roots)} root objects, "
                        f"{len(warnings)} warnings)")
        window = roots[0]
        del roots

        deadline.enter("modules")
        seen = len(warnings)
        component = QQmlComponent(engine)
        component.setData(VERIFY_SOURCE.encode("utf-8"),
                          QUrl.fromLocalFile(str(folder / "VerifyQml.qml")))
        probe = component.create()
        if probe is not None:
            # Without a parent the engine's garbage collector may delete it;
            # with the engine as parent it goes when the engine does.
            probe.setParent(engine)
        errors = [str(error.toString()) for error in component.errors()]
        if probe is None or errors or len(warnings) > seen:
            for text in errors + warnings[seen:]:
                _say(f"warning: {text}")
            return fail("the QML modules did not load")

        deadline.enter("images")
        from .providers import icon_render, shadow_maths

        shadow = shadow_maths.cached("24/2/0/0F3C3214/100")
        if shadow.width() * shadow.height() <= 1:
            return fail("the shadow images do not render")
        icon = icon_render.cached("check/000000/16")
        if (icon.width(), icon.height()) != (16, 16):
            return fail("the icons do not render (SVG files or Qt SVG missing)")
        from .providers import page_maths

        fill = page_maths.band_tile("#DDD6C4", "#D6CEBB")
        if (fill.width(), fill.height()) != (page_maths.BAND_TILE, page_maths.BAND_TILE):
            return fail("the page stand-in images do not render")

        deadline.enter("first frame")
        _say(_wait_first_frame(window))
        _say(_graphics_line(window))
        del window
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        count = sum(1 for _ in folder.rglob("*.qml"))
        deadline.enter("clean-up")
        _say(f"PASS: QML interface loaded ({len(FONT_FILES)} fonts, {count} QML files)")
        return 0
    except Exception as error:
        _say(f"FAIL:\n{traceback.format_exc()}")
        raise SystemExit(1) from error
    finally:
        try:
            _verify_cleanup(services, installed, engine, probe)
        finally:
            probe = None
            if settings is not None:
                settings.sync()
            # The settings object goes before its folder.
            services = settings = None
            temp.cleanup()
            QQuickWindow.setTextRenderType(render_type)
            if graphics_set:
                QQuickWindow.setSceneGraphBackend(scene_backend)
                QQuickWindow.setGraphicsApi(graphics_api)
            if scene_info is None:
                os.environ.pop("QSG_INFO", None)
            deadline.stop()


def _run_all(steps: list[Callable[[], object]]) -> None:
    """Run every step in order, also after one that fails. Each failure is
    printed at once, since a later step may hang; the last one is raised."""
    import traceback

    if steps:
        try:
            steps[0]()
        except Exception:
            _say(f"clean-up failed:\n{traceback.format_exc()}")
            raise
        finally:
            _run_all(steps[1:])


def _verify_cleanup(services, installed: bool, engine, probe=None) -> None:
    """Undo what :func:`verify` set up, in the order :func:`run` uses. Each
    step runs even when an earlier one failed; the failures are printed and
    end the process with 1. The controls of ``probe`` go before the engine:
    deleted with it, they would outlive its Theme singleton and read a null
    palette."""
    def close_windows() -> None:
        for root in engine.rootObjects():
            root.close()

    def delete_probe() -> None:
        probe.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    steps: list[Callable[[], object]] = []
    if services is not None:
        steps += [part.close for part in (
            services.shell, services.library, services.search, services.downloads,
            services.scraper_updates, services.sources, services.add_manga, services.edit_series,
            services.remove_series, services.detail, services.reader, services.notifications,
            services.error_details, services.first_run, services.browser_install, services.settings_page)]
    if probe is not None:
        steps.append(delete_probe)
    if engine is not None:
        steps += [close_windows, partial(_dispose, engine)]
    if installed:
        steps.append(runtime.uninstall)
    try:
        _run_all(steps)
    except Exception as error:
        _say("FAIL: the clean-up failed")
        raise SystemExit(1) from error
