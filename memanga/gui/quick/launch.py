"""Starts the Qt Quick interface: registers the fonts, builds the services,
loads the QML and runs the event loop.

The widget interface stays the default; :func:`memanga.gui.launch_gui` calls
:func:`run` only when ``MEMANGA_UI=qml``.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QUrl
from PySide6.QtGui import QFontDatabase
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow

from ..events import EventBus
from ..network_status import NetworkMonitor, configured_endpoints, invalid_hosts
from ..tracker_service import TrackerService
from ..workers import BackgroundWorker
from . import runtime
from .core.appearance import Appearance
from .core.controller import AppController
from .core.covers import Covers
from .core.dialogs import Dialogs
from .core.nav import Nav
from .core.source_defaults import (recurate_fixed_sources,
                                   seed_default_sources_if_first_launch)
from .core.toasts import Toasts
from .platform.chrome import WindowChrome
from .providers.icon import IconProvider
from .providers.shadow import ShadowProvider
from .viewmodels.detail import DetailViewModel
from .viewmodels.library import LibraryViewModel
from .viewmodels.reader import ReaderViewModel
from .viewmodels.shell import ShellViewModel

logger = logging.getLogger("memanga.gui.quick")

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


def build_services(config, state, settings=None, *, backend: bool = False) -> runtime.Services:
    """The services of one run of the interface. ``backend`` adds the
    background side (:func:`build_backend`); without it those fields stay
    None (QML-only tests)."""
    from ... import __version__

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
        chrome=WindowChrome(),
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
    services.shell = ShellViewModel(services.controller)
    services.library = LibraryViewModel(services.controller, services.nav)
    services.detail = DetailViewModel(services.controller, services.nav,
                                      dialogs=services.dialogs)
    services.reader = ReaderViewModel(services.controller, services.nav)
    return services


def build_engine() -> tuple[QQmlApplicationEngine, list[str]]:
    """A QML engine with Main.qml loaded, and the warnings it reported.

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
    engine.load(QUrl.fromLocalFile(str(folder / "Main.qml")))
    return engine, warnings


def _dispose(engine: QQmlApplicationEngine) -> None:
    # The engine goes before the services its QML objects point at.
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def run(qapp, config, state, explicit_config_dir=None) -> int | None:
    """Run the Qt Quick interface until its window closes.

    Returns the event loop's exit code, or None when the QML could not be
    loaded (the caller then starts the widget interface).
    ``explicit_config_dir`` is accepted for the later settings pages.
    """
    # Before any window: sharp text at small sizes on low-dpi screens.
    QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)
    load_fonts()
    services = build_services(config, state, backend=True)
    runtime.install(services)
    engine, warnings = build_engine()
    roots = engine.rootObjects()
    if not roots:
        logger.error("The Qt Quick interface did not load:\n%s", "\n".join(warnings))
        # No thread outlives the fallback to the widget interface.
        services.shell.close()
        services.library.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()
        _dispose(engine)
        del engine
        runtime.uninstall()
        return None
    services.chrome.attach(roots[0])
    del roots
    services.controller.start()
    try:
        code = qapp.exec()
    finally:
        # The background side ends first, while the QML it feeds still
        # exists. The frame stops following it first.
        services.shell.close()
        services.library.close()
        services.detail.close()
        services.reader.close()
        services.controller.shutdown()
        _dispose(engine)
        del engine
        runtime.uninstall()
    return code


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


def verify() -> int:
    """Start-up self-test of the Qt Quick interface in this build
    (``--verify-qml``): the QML files, the fonts, the Qt modules and the
    image providers are present and load. Returns 0 (pass) or 1 (fail)
    and never raises. Uses throw-away settings; the user's settings are
    neither read nor written."""
    import tempfile
    import traceback

    from PySide6.QtQml import QQmlComponent
    from PySide6.QtWidgets import QApplication

    def fail(reason: str) -> int:
        _say(f"FAIL: {reason}")
        return 1

    temp = tempfile.TemporaryDirectory(prefix="memanga-verify-", ignore_cleanup_errors=True)
    # Put back afterwards: the setting is process-wide.
    render_type = QQuickWindow.textRenderType()
    services = None
    installed = False
    settings = None
    engine = None
    try:
        folder = qml_dir()
        _say(f"platform={sys.platform} frozen={getattr(sys, 'frozen', False)}")
        _say(f"qml_dir={folder}")
        _say(f"fonts_dir={fonts_dir()}")
        if not (folder / "Main.qml").is_file():
            return fail("the QML files are not in this build")
        if (sys.platform.startswith("linux") and not os.environ.get("DISPLAY")
                and not os.environ.get("WAYLAND_DISPLAY")):
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        # Kept in a variable: the application must outlive the check.
        app = QApplication.instance() or QApplication([sys.argv[0] if sys.argv else "memanga"])
        _say(f"application={type(app).__name__} platform_name={QApplication.platformName()}")
        QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)

        failed_fonts = load_fonts()
        if failed_fonts:
            return fail(f"fonts missing or rejected: {', '.join(failed_fonts)}")
        families = set(QFontDatabase.families())
        missing = [family for family in FONT_FAMILIES if family not in families]
        if missing:
            return fail(f"font families not registered: {', '.join(missing)}")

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

        engine, warnings = build_engine()
        roots = engine.rootObjects()
        if len(roots) != 1 or warnings:
            for text in warnings:
                _say(f"warning: {text}")
            return fail(f"Main.qml did not load cleanly ({len(roots)} root objects, "
                        f"{len(warnings)} warnings)")
        del roots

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

        from .providers import icon_render, shadow_maths

        shadow = shadow_maths.cached("24/2/0/0F3C3214/100")
        if shadow.width() * shadow.height() <= 1:
            return fail("the shadow images do not render")
        icon = icon_render.cached("check/000000/16")
        if (icon.width(), icon.height()) != (16, 16):
            return fail("the icons do not render (SVG files or Qt SVG missing)")

        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        count = sum(1 for _ in folder.rglob("*.qml"))
        _say(f"PASS: QML interface loaded ({len(FONT_FILES)} fonts, {count} QML files)")
        return 0
    except Exception:
        _say(f"FAIL:\n{traceback.format_exc()}")
        return 1
    finally:
        _verify_cleanup(services, installed, engine)
        if settings is not None:
            settings.sync()
        # The settings object goes before its folder.
        services = settings = None
        temp.cleanup()
        QQuickWindow.setTextRenderType(render_type)


def _verify_cleanup(services, installed: bool, engine) -> None:
    """Undo what :func:`verify` set up, in the order :func:`run` uses. Each
    step runs even when an earlier one failed; failures are printed."""
    import traceback

    def step(action) -> None:
        try:
            action()
        except Exception:
            _say(f"clean-up failed:\n{traceback.format_exc()}")

    def close_windows() -> None:
        for root in engine.rootObjects():
            root.close()

    if services is not None:
        step(services.shell.close)
        step(services.library.close)
        step(services.detail.close)
        step(services.reader.close)
    if engine is not None:
        step(close_windows)
        step(lambda: _dispose(engine))
    if installed:
        runtime.uninstall()
