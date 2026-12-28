"""Fixtures for the tests that load QML in a Qt Quick engine.

These tests run only with MEMANGA_QML_TESTS=1 (CI sets it); elsewhere they
are collected and skipped. Qt is imported inside the fixtures, never at
module level.

Never call ``QTest.qWait``: wait with ``qtbot.waitUntil`` or ``qtbot.wait``,
which run a real event loop. Read enum-typed QML properties (such as
``Image.status``) through a QML probe, not from Python: PySide cannot
convert every enum on every platform.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent


def pytest_collection_modifyitems(config, items):
    enabled = os.environ.get("MEMANGA_QML_TESTS") == "1"
    skip = pytest.mark.skip(reason="QML engine tests run when MEMANGA_QML_TESTS=1")
    for item in items:
        if not Path(item.path).resolve().is_relative_to(HERE):
            continue
        item.add_marker(pytest.mark.qml)
        if not enabled:
            item.add_marker(skip)


class _NoTrash:
    """A trash that takes nothing: engine tests never reach the real one."""

    @staticmethod
    def trash_name():
        return "Trash"

    @staticmethod
    def move_to_trash(path):
        raise OSError("no trash in tests")


@pytest.fixture
def quick_services(qapp, tmp_path):
    """Services with settings in a temporary INI file, installed for the
    test."""
    from PySide6.QtCore import QSettings

    from memanga.gui.quick import runtime
    from memanga.gui.quick.core.appearance import Appearance
    from memanga.gui.quick.core.covers import Covers
    from memanga.gui.quick.core.dialogs import Dialogs
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.core.toasts import Toasts
    from memanga.gui.quick.platform.chrome import WindowChrome
    from memanga.gui.quick.viewmodels.add_manga import AddMangaViewModel
    from memanga.gui.quick.viewmodels.browser_install import BrowserInstallViewModel
    from memanga.gui.quick.viewmodels.detail import DetailViewModel
    from memanga.gui.quick.viewmodels.downloads import DownloadsViewModel
    from memanga.gui.quick.viewmodels.edit_series import EditSeriesViewModel
    from memanga.gui.quick.viewmodels.error_details import ErrorDetailsViewModel
    from memanga.gui.quick.viewmodels.first_run import FirstRunViewModel
    from memanga.gui.quick.viewmodels.library import LibraryViewModel
    from memanga.gui.quick.viewmodels.notifications import NotificationsViewModel
    from memanga.gui.quick.viewmodels.reader import ReaderViewModel
    from quick_fakes import FakeScraperUpdates
    from memanga.gui.quick.viewmodels.remove import RemoveSeriesViewModel
    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel
    from memanga.gui.quick.viewmodels.search import SearchViewModel
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel
    from memanga.gui.quick.viewmodels.shell import ShellViewModel
    from memanga.gui.quick.viewmodels.sources import SourcesViewModel
    from memanga.gui.quick.viewmodels.tracker_import import TrackerImportViewModel
    from memanga.gui.quick.viewmodels.trackers import TrackersViewModel

    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    nav = Nav()
    dialogs = Dialogs()
    error_details = ErrorDetailsViewModel(dialogs)
    services = runtime.Services(
        config=None,
        state=None,
        settings=settings,
        appearance=Appearance(settings, motion=False),
        chrome=WindowChrome(),
        toasts=Toasts(),
        dialogs=dialogs,
        nav=nav,
        version="9.9.9",
        shell=ShellViewModel(None),
        covers=Covers(),
        library=LibraryViewModel(None, nav),
        detail=DetailViewModel(None, nav),
        reader=ReaderViewModel(None, nav),
        search=SearchViewModel(None, nav),
        downloads=DownloadsViewModel(None),
        sources=SourcesViewModel(None, nav),
        scraper_updates=ScraperUpdatesViewModel(None, FakeScraperUpdates(), dialogs),
        add_manga=AddMangaViewModel(None, nav, dialogs),
        edit_series=EditSeriesViewModel(None, nav, dialogs),
        remove_series=RemoveSeriesViewModel(None, nav, dialogs, trash=_NoTrash()),
        notifications=NotificationsViewModel(None, nav, dialogs, error_details),
        error_details=error_details,
        browser_install=BrowserInstallViewModel(None, dialogs),
        settings_page=SettingsViewModel(None, nav, dialogs),
        tracker_accounts=TrackersViewModel(None, dialogs),
    )
    services.tracker_import = TrackerImportViewModel(
        None, dialogs, services.tracker_accounts, services.edit_series.finder, services.seams)
    services.first_run = FirstRunViewModel(None, dialogs, services.browser_install)
    runtime.uninstall()
    runtime.install(services)
    yield services
    services.library.close()
    services.detail.close()
    services.reader.close()
    services.search.close()
    services.downloads.close()
    services.scraper_updates.close()
    services.sources.close()
    services.add_manga.close()
    services.edit_series.close()
    services.remove_series.close()
    services.notifications.close()
    services.error_details.close()
    services.first_run.close()
    services.browser_install.close()
    services.tracker_import.close()
    services.tracker_accounts.close()
    services.settings_page.close()
    runtime.uninstall()


def _dispose(engine):
    from PySide6.QtCore import QCoreApplication, QEvent

    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


@pytest.fixture
def dispose_engine():
    """Deletes the engines a test hands to it, after the test."""
    engines = []
    yield engines.append
    for engine in engines:
        _dispose(engine)


@pytest.fixture
def quick_window(quick_services, dispose_engine):
    """Main.qml loaded in a fresh engine (the App singleton binds to the
    services of its engine). It is deleted before the engines handed to
    ``dispose_engine``: Qt 6.8 crashes when the engine that loaded the same
    QML files last goes first."""
    from memanga.gui.quick import launch

    launch.load_fonts()
    engine, warnings = launch.build_engine()
    roots = engine.rootObjects()
    assert len(roots) == 1, warnings
    window = roots[0]
    quick_services.chrome.attach(window)
    yield SimpleNamespace(window=window, engine=engine, warnings=warnings,
                          services=quick_services)
    window.close()
    _dispose(engine)


@pytest.fixture
def second_engine(qtbot, quick_window, dispose_engine):
    """Loads Main.qml in one more engine, which stays alive. Qt keeps one type
    per QML file for the process, so from then on a cast to such a type
    (``item as SourceTile``) gives null in the first window. The first window ends up active again,
    with the focus where it was."""
    from memanga.gui.quick import launch

    def load():
        engine, _warnings = launch.build_engine()
        other = engine.rootObjects()[0]
        dispose_engine(engine)
        qtbot.waitUntil(other.isActive, timeout=2000)
        other.hide()
        quick_window.window.requestActivate()
        qtbot.waitUntil(quick_window.window.isActive, timeout=2000)
    return load


def _find(window, name):
    # PySide makes the result a Python child of `window`'s wrapper and marks
    # it deleted when that wrapper is freed: call this on a wrapper that
    # outlives the result (the window, an item kept in a variable), never on
    # a temporary such as `loader.property("item")`.
    # A Repeater's or a list's delegates have no QObject parent, so
    # findChild misses them: the visual tree has them.
    from PySide6.QtCore import QObject
    from PySide6.QtQuick import QQuickItem, QQuickWindow

    found = window.findChild(QObject, name)
    if found is None and (isinstance(window, (QQuickItem, QQuickWindow))
                          or window.property("contentItem") is not None):
        found = next((c for c in visual_descendants(window) if c.objectName() == name), None)
    assert found is not None, f"no object named {name!r}"
    return found


def wait_for_reader_strip(qtbot, page):
    """Wait until the strip of the reader ``page`` has started, when the
    page shows one. The strip starts on a later turn of the event loop
    (``Qt.callLater`` in ReaderStrip.qml): leaving the reader, or opening
    another chapter, before that runs its start on a strip that is going
    away, and the engine reports it. A page without a strip (no pages, or
    a chapter that could not be opened) has nothing to wait for."""
    loader = _find(page, "readerStripLoader")

    def started():
        if not loader.property("active"):
            return True
        item = loader.property("item")
        return item is not None and item.property("ready") is True

    qtbot.waitUntil(started, timeout=2000)


def _load_snippet(engine, source: str, keep: list):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QWindow
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    from memanga.gui.quick import launch

    component = QQmlComponent(engine)
    component.setData(source.encode("utf-8"),
                      QUrl.fromLocalFile(str(launch.qml_dir() / "Snippet.qml")))
    obj = component.create()
    assert obj is not None, [e.toString() for e in component.errors()]
    if isinstance(obj, QWindow):
        # A window cannot be the engine's child. Without a parent the
        # engine's garbage collector may delete it at any time: the test
        # owns it instead (the snippet fixture deletes it). PySide ties the
        # window's wrapper to the component's and marks it deleted when
        # that one is freed: `keep` holds the component until then.
        QQmlEngine.setObjectOwnership(obj, QQmlEngine.ObjectOwnership.CppOwnership)
        keep.append(component)
    else:
        obj.setParent(engine)  # deleted with the engine
    return obj


@pytest.fixture
def find():
    """find(window, name): the object called ``name`` under ``window``."""
    return _find


@pytest.fixture
def snippet():
    """snippet(engine, source): a QML object created from ``source``. A
    window is closed and deleted after the test; ask for this fixture after
    the engine's so that this happens before the engine goes."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtGui import QWindow

    windows = []
    components = []

    def load(engine, source: str):
        obj = _load_snippet(engine, source, components)
        if isinstance(obj, QWindow):
            windows.append(obj)
        return obj

    yield load
    for window in windows:
        window.close()
        window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()
    components.clear()


ENUM_PROBE = """import QtQml
QtObject {
    property QtObject target: null
    property string name: ""
    readonly property int value: target && name ? target[name] : -1
}
"""


@pytest.fixture
def enum_value(quick_window, snippet):
    """enum_value(item, name): the enum-typed property ``name`` of ``item``
    as an int, read in QML (PySide cannot convert every enum, such as
    ``Text.textFormat`` or ``TextInput.echoMode``)."""
    def read(item, name):
        probe = snippet(quick_window.engine, ENUM_PROBE)
        probe.setProperty("target", item)
        probe.setProperty("name", name)
        return probe.property("value")
    return read


TONE_PROBE = """import QtQuick
QtObject {
    property QtObject target: null
    property string tone: ""
    readonly property color value: target && target.pal && tone ? target.pal[tone]
                                                                 : "transparent"
}
"""


@pytest.fixture
def tone_color(quick_window, snippet):
    """tone_color(item, tone): the colour ``tone`` of ``item``'s palette,
    read in QML (PySide has no converter for the QML-defined ``Scheme``,
    so ``item.property("pal")`` cannot be read)."""
    def read(item, tone):
        probe = snippet(quick_window.engine, TONE_PROBE)
        probe.setProperty("target", item)
        probe.setProperty("tone", tone)
        return probe.property("value")
    return read


@pytest.fixture
def reveal(qtbot, quick_window):
    """reveal(item): scrolls the page scroller that holds ``item`` the
    least distance that shows it with a 12 px margin (the scroller's own
    rule for a control reached with Tab) and waits until it is in view.
    A click lands only on what the window shows. Measured on the laid-out
    window, as a click measures it: rows just shown or changed move the
    item, and the scroller's end, only on their next polish. A bar laid
    over the scroller's bottom (``bottomInset``: the settings page's
    pinned save bar while there are unsaved changes) takes the clicks
    there, so the view ends above it, as in the scroller's own rule.

    The window is the test's own: ``item.window()`` would make the
    window's wrapper a child of the item's (the bindings' return value
    rule), and freeing the item's wrapper would then invalidate it while
    the window still exists."""
    from PySide6.QtCore import QPointF

    def show(item):
        scroller = item.parentItem()
        while scroller is not None and scroller.objectName() != "pageScroller":
            scroller = scroller.parentItem()
        assert scroller is not None, "no page scroller holds " + item.objectName()
        window = quick_window.window

        def laid_out():
            # As test_library_shelf._laid_out: inner items first.
            for _ in range(2):
                for each in reversed([window.contentItem(), *visual_descendants(window)]):
                    each.ensurePolished()

        def span():
            # In the scroller's own coordinates: where the item shows now.
            top = item.mapToItem(scroller, QPointF(0, 0)).y()
            return top, top + item.height()

        def visible_height():
            # Read each time: the bar comes and goes as the page scrolls.
            return scroller.height() - (scroller.property("bottomInset") or 0.0)

        def shown():
            laid_out()
            top, bottom = span()
            height = visible_height()
            if top >= 0 and bottom <= height:
                return True
            offset = scroller.property("contentY")
            if top - 12 < 0:
                target = max(0.0, offset + top - 12)
            else:
                target = min(scroller.property("maxContentY"), offset + bottom + 12 - height)
            scroller.setProperty("contentY", target)
            laid_out()
            top, bottom = span()
            return top >= 0 and bottom <= visible_height()

        qtbot.waitUntil(shown, timeout=2000)
    return show


@pytest.fixture
def assert_quiet():
    """assert_quiet(quick_window): the engine reported no warning."""
    def check(window):
        assert window.warnings == [], window.warnings
    return check


@pytest.fixture
def make_item(quick_window):
    """make(qml) -> QQuickItem: an item created from ``qml`` in the window's
    engine and shown in its content item. Items are destroyed after the
    test."""
    from PySide6.QtCore import QCoreApplication, QEvent, QUrl
    from PySide6.QtQml import QQmlComponent

    from memanga.gui.quick import launch

    created = []
    content = quick_window.window.contentItem()

    def make(qml: str):
        component = QQmlComponent(quick_window.engine)
        component.setData(qml.encode("utf-8"),
                          QUrl.fromLocalFile(str(launch.qml_dir() / "TestItem.qml")))
        item = component.create()
        assert item is not None, "\n".join(e.toString() for e in component.errors())
        item.setParent(content)
        item.setParentItem(content)
        created.append(item)
        return item

    yield make
    for item in created:
        item.setParentItem(None)
        item.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


# The C++ names of what a starting assistive tool switches on: Itanium
# (Linux, macOS) and MSVC x64 (Windows) manglings of
# QGuiApplicationPrivate::platform_integration,
# QPlatformIntegration::accessibility() const and
# QPlatformAccessibility::setActive(bool), all exported by QtGui.
_SWITCH_SYMBOLS = {
    "itanium": ("_ZN22QGuiApplicationPrivate20platform_integrationE",
                "_ZNK20QPlatformIntegration13accessibilityEv",
                "_ZN22QPlatformAccessibility9setActiveEb"),
    "msvc": ("?platform_integration@QGuiApplicationPrivate@@2PEAVQPlatformIntegration@@EA",
             "?accessibility@QPlatformIntegration@@UEBAPEAVQPlatformAccessibility@@XZ",
             "?setActive@QPlatformAccessibility@@QEAAX_N@Z"),
}


def _gui_library():
    """(path, manglings) of the QtGui library this process loaded, or None."""
    import ctypes
    import sys

    import PySide6
    from PySide6.QtCore import QLibraryInfo

    if sys.platform.startswith("linux"):
        try:
            with open("/proc/self/maps", encoding="utf-8") as maps:
                for line in maps:
                    path = line.split(maxsplit=5)[-1].strip()
                    if Path(path).name.startswith("libQt6Gui.so"):
                        return path, "itanium"
        except OSError:
            return None
        return None
    if sys.platform == "darwin":
        for libs in (Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.LibrariesPath)),
                     Path(PySide6.__file__).resolve().parent / "Qt" / "lib"):
            path = libs / "QtGui.framework" / "Versions" / "A" / "QtGui"
            if path.exists():
                return str(path), "itanium"
        return None
    if sys.platform == "win32" and ctypes.sizeof(ctypes.c_void_p) == 8:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleFileNameW.restype = wintypes.DWORD
        kernel32.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR,
                                                wintypes.DWORD]
        module = kernel32.GetModuleHandleW("Qt6Gui.dll")
        if not module:
            return None
        buffer = ctypes.create_unicode_buffer(32768)
        if not kernel32.GetModuleFileNameW(module, buffer, len(buffer)):
            return None
        return buffer.value, "msvc"
    return None


def _accessibility_switch():
    """switch(on): what a starting or stopping assistive tool changes in Qt,
    or None where it cannot be reached. QAccessible.setActive only tells
    the observers: QAccessible.isActive stays false, and the controls then
    write no accessible state. Qt's own tests turn the platform's
    accessibility object on instead; this does the same through the
    exported C++ symbols of the QtGui library already loaded."""
    import ctypes

    found = _gui_library()
    if found is None:
        return None
    path, mangling = found
    integration_name, accessibility_name, set_active_name = _SWITCH_SYMBOLS[mangling]
    try:
        gui = ctypes.CDLL(path)
        integration = ctypes.c_void_p.in_dll(gui, integration_name).value
        accessibility = gui[accessibility_name]
        set_active = gui[set_active_name]
    except (OSError, AttributeError, ValueError):
        return None
    if not integration:
        return None
    # The offscreen platform keeps Qt's default accessibility object.
    accessibility.restype = ctypes.c_void_p
    accessibility.argtypes = [ctypes.c_void_p]
    platform = accessibility(integration)
    if not platform:
        return None
    set_active.restype = None
    set_active.argtypes = [ctypes.c_void_p, ctypes.c_bool]
    return lambda on: set_active(platform, on)


@pytest.fixture
def accessibility(quick_window):
    """start() -> bool: from now on Qt runs as with a screen reader started
    (the controls write their accessible state, text fields their
    placeholder as the description); False where that cannot be done.
    Qt is back to its former state after the test."""
    from PySide6.QtGui import QAccessible

    switch = _accessibility_switch()
    was_active = QAccessible.isActive()
    started = []

    def start():
        if switch is None:
            return False
        switch(True)
        assert QAccessible.isActive() is True
        started.append(True)
        return True

    yield SimpleNamespace(start=start, reachable=switch is not None)
    if started and not was_active:
        switch(False)


@pytest.fixture
def assistive_tool(accessibility):
    """start(): as ``accessibility.start``; the test is skipped where Qt's
    switch cannot be reached."""
    if not accessibility.reachable:
        pytest.skip("the platform's accessibility switch cannot be reached here")
    return accessibility.start


def reported_check(item):
    """(checkable, checked) as an assistive tool reads them from ``item``.
    While a tool runs: its Accessible object. Without one, Qt's buttons
    have not copied their state there yet (they do when a tool starts, in
    QQuickAbstractButton::accessibilityActiveChanged), so the button's own
    values, which are the ones copied. Start ``accessibility`` first where
    it can be reached."""
    from PySide6.QtGui import QAccessible

    if QAccessible.isActive():
        for child in item.children():
            if child.metaObject().className().startswith("QQuickAccessibleAttached"):
                return child.property("checkable"), child.property("checked")
        raise AssertionError("no Accessible attached object")
    return item.property("checkable"), item.property("checked")


def visual_descendants(item):
    """Every item below ``item`` in the visual tree. A window's tree hangs
    from its content item. A popup is no item (older bindings hand it over
    as a plain QObject): its tree hangs from the item that holds its
    content."""
    from PySide6.QtQuick import QQuickItem, QQuickWindow

    if isinstance(item, QQuickWindow):
        item = item.contentItem()
    elif not isinstance(item, QQuickItem):
        item = item.property("contentItem").parentItem()
    for child in item.childItems():
        yield child
        yield from visual_descendants(child)


@pytest.fixture
def named_items():
    """named_items(item, name): visual descendants called ``name``
    (Repeater delegates are found too)."""
    def find_all(item, name):
        return [c for c in visual_descendants(item) if c.objectName() == name]
    return find_all


@pytest.fixture
def rail_tab(named_items):
    """rail_tab(page, value): the settings rail's tab ``value``. The rail
    makes its tabs with a Repeater, so ``find`` (QObject children) misses
    them; they are looked up in the visual tree."""
    def tab(page, value):
        (found,) = named_items(page, "settingsTab_" + value)
        return found
    return tab


def _same(one, other):
    from shiboken6 import Shiboken

    return Shiboken.getCppPointer(one)[0] == Shiboken.getCppPointer(other)[0]


def _stop_name(item):
    return item.objectName() or item.metaObject().className()


def _holder(item):
    """The item that holds ``item``'s visual tree (a popup's own item for a
    popup, as in :func:`visual_descendants`)."""
    from PySide6.QtQuick import QQuickItem

    if isinstance(item, QQuickItem):
        return item
    return item.property("contentItem").parentItem()


def _within(item, outer):
    outer = _holder(outer)
    while item is not None:
        if _same(item, outer):
            return True
        item = item.parentItem()
    return False


def _scroll_area(item):
    if item.inherits("QQuickScrollBar") or item.inherits("QQuickScrollView"):
        return True
    return item.inherits("QQuickFlickable") and not item.inherits("QQuickItemView")


@pytest.fixture
def tab_walk():
    """tab_walk(quick_window, start, inside=None) -> the object names of the
    Tab stops, from ``start`` round to the stop before it (a stop with no
    name gives its class name).

    Tab is pressed from ``start`` until focus is back on it, at most 200
    times. No stop is hidden, a scroll area or the window's own content
    item; with ``inside`` (an item or a dialog), every stop is in it.
    Shift+Tab from ``start`` lands on the last stop."""
    def walk(quick_window, start, inside=None):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        window = quick_window.window
        start.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        first = window.activeFocusItem()
        assert first is not None, "the start took no focus"
        stops = [first]
        for _ in range(200):
            QTest.keyClick(window, Qt.Key.Key_Tab)
            item = window.activeFocusItem()
            assert item is not None, [_stop_name(s) for s in stops]
            if _same(item, first):
                break
            stops.append(item)
        else:
            raise AssertionError("Tab never came back to the start: "
                                 f"{[_stop_name(s) for s in stops]}")
        names = [_stop_name(s) for s in stops]
        for item, name in zip(stops, names):
            assert item.isVisible(), f"{name} is hidden: {names}"
            assert not _scroll_area(item), f"{name} is a scroll area: {names}"
            assert not _same(item, window.contentItem()), f"the window took focus: {names}"
            assert inside is None or _within(item, inside), f"{name} is outside: {names}"
        QTest.keyClick(window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        back = window.activeFocusItem()
        assert back is not None and _same(back, stops[-1]), (
            f"Shift+Tab went to {back and _stop_name(back)}, not {names[-1]}")
        return names
    return walk


@pytest.fixture
def dialog_walk(qtbot, tab_walk):
    """dialog_walk(quick_window, dialog) -> ``tab_walk`` from the item the
    open dialog focused, with every stop inside the dialog."""
    def walk(quick_window, dialog):
        window = quick_window.window

        def focused_inside():
            item = window.activeFocusItem()
            return item is not None and _within(item, dialog)

        qtbot.waitUntil(focused_inside, timeout=2000)
        return tab_walk(quick_window, window.activeFocusItem(), inside=dialog)
    return walk
