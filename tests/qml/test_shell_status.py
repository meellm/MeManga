"""The check status beside the tabs, the Downloads badge, the unread dot on
the bell and the offline strip."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

HEADER = "import QtQuick\nimport MeManga.Shell\nimport MeManga.Theme\n"

# Dark theme tokens (the default in tests).
INK, INK3, AMBER, ACCENT, SUNK, BG = (
    "#f1ecdf", "#a59e8b", "#e0ad68", "#a3c985", "#1c1915", "#15130f")

INDICATOR = HEADER + """StatusIndicator {
    property int clicks: 0
    pal: Theme.palette
    text: "Caught up \\u00b7 next check 18:00"
    onClicked: clicks++
}
"""


def _hex(color):
    return color.name().lower()


def _accessible(item):
    for child in item.children():
        if child.metaObject().className().startswith("QQuickAccessibleAttached"):
            return child
    raise AssertionError("no Accessible attached object")


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _scene_x(item):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(0, 0)).x()


def _scene_y(item):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(0, 0)).y()


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _key(quick_window, key, modifier=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key, modifier or Qt.KeyboardModifier.NoModifier)


def _click(quick_window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _resize(qtbot, quick_window, width, height=750):
    window = quick_window.window
    window.resize(width, height)
    # The window's own width follows resize() at once; its items follow
    # when the platform delivers the resize.
    qtbot.waitUntil(lambda: window.contentItem().width() == pytest.approx(width), timeout=2000)


# ── a view model over small fakes ───────────────────────────────────

@pytest.fixture
def fake_shell(quick_services):
    """A ShellViewModel over a fake controller, installed before the
    window loads (list it before ``quick_window``)."""
    from PySide6.QtCore import QObject, Signal

    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.shell import ShellViewModel

    class AutoCheck(QObject):
        changed = Signal()

        def __init__(self):
            super().__init__()
            self.calls = 0
            self.due = datetime(2026, 12, 8, 18, 0)

        def checking(self):
            return False

        def progress(self):
            return (0, 0)

        def last_failed(self):
            return False

        def enabled(self):
            return True

        def next_due(self):
            return self.due

        def check_now(self):
            self.calls += 1
            return "started"

    class Config:
        def get(self, key, default=None):
            return default

    class State:
        unread = 0

        def get_unread_count(self):
            return self.unread

    class Worker:
        counts = {"running": 0, "waiting": 0}

        def download_counts(self):
            return dict(self.counts)

    toasts = []
    controller = SimpleNamespace(
        config=Config(), state=State(), events=EventBus(), worker=Worker(),
        network=SimpleNamespace(is_online=True), auto_check=AutoCheck(), closing=False,
        is_closing=lambda: False, toast=lambda text, kind="info": toasts.append((text, kind)))
    shell = ShellViewModel(controller)
    quick_services.shell = shell
    yield SimpleNamespace(shell=shell, controller=controller, toasts=toasts)
    shell.close()


def _bus(fake):
    fake.controller.events.poll()


# ── the indicator alone ─────────────────────────────────────────────

def test_indicator_dot_gap_font_and_colours(quick_window, make_item, named_items,
                                            assert_quiet):
    indicator = make_item(INDICATOR)
    dot = _one(named_items, indicator, "statusDot")
    label = _one(named_items, indicator, "statusLabel")
    assert (dot.property("width"), dot.property("height")) == (7, 7)
    gap = label.property("x") - (dot.property("x") + dot.property("width"))
    assert gap == pytest.approx(7, abs=0.51)
    assert label.property("font").pixelSize() == 12
    assert _hex(label.property("color")) == INK3
    assert _hex(dot.property("color")) == ACCENT
    assert indicator.property("implicitHeight") == 28
    indicator.setProperty("tone", "amber")
    assert _hex(dot.property("color")) == AMBER
    assert_quiet(quick_window)


def test_indicator_elides_when_narrow(quick_window, make_item, named_items, assert_quiet):
    indicator = make_item(INDICATOR)
    indicator.setProperty("width", 60)
    label = _one(named_items, indicator, "statusLabel")
    assert label.property("width") <= 60 - 14 + 1e-6
    assert label.property("truncated") is True
    assert_quiet(quick_window)


def test_indicator_click_and_return_and_names(qtbot, quick_window, make_item,
                                              assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    indicator = make_item(INDICATOR)
    _click(quick_window, indicator)
    assert indicator.property("clicks") == 1
    indicator.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Return)
    assert indicator.property("clicks") == 2
    accessible = _accessible(indicator)
    assert accessible.property("name") == "Caught up · next check 18:00"
    assert accessible.property("description") == "Check for new chapters now"
    assert_quiet(quick_window)


# ── the indicator in the title bar ──────────────────────────────────

def test_status_sits_22_before_the_bell(fake_shell, quick_window, find, assert_quiet):
    window = quick_window.window
    indicator = find(window, "statusIndicator")
    bell = find(window, "bellButton")
    right = _scene_x(indicator) + indicator.property("width")
    assert right == pytest.approx(_scene_x(bell) - 22, abs=0.51)
    assert indicator.property("text") == fake_shell.shell.property("statusText")
    assert indicator.property("text") == "Caught up · next check 18:00"
    assert_quiet(quick_window)


def test_status_never_overlaps_the_tabs_at_the_minimum_width(qtbot, fake_shell, quick_window,
                                                             find, assert_quiet):
    _resize(qtbot, quick_window, 900, 600)
    window = quick_window.window
    indicator = find(window, "statusIndicator")
    tabs = find(window, "tabBar")
    if indicator.property("visible"):
        assert _scene_x(indicator) >= _scene_x(tabs) + tabs.property("width") + 22 - 1e-6
        assert indicator.property("width") <= indicator.property("implicitWidth") + 1e-6
    assert_quiet(quick_window)


def test_click_f5_and_ctrl_r_check_now(qtbot, fake_shell, quick_window, find, assert_quiet):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt

    auto = fake_shell.controller.auto_check
    _activate(qtbot, quick_window)
    _click(quick_window, find(quick_window.window, "statusIndicator"))
    assert auto.calls == 1
    _key(quick_window, Qt.Key.Key_F5)
    assert auto.calls == 2
    _key(quick_window, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier)
    assert auto.calls == 3

    dialogs = quick_window.services.dialogs
    dialogs.confirm("Remove series?", "Downloaded chapters stay on disk.", "Remove")
    _key(quick_window, Qt.Key.Key_F5)
    assert auto.calls == 3
    dialogs.close_all()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()
    assert_quiet(quick_window)


# ── badges ──────────────────────────────────────────────────────────

def _downloads_tab(quick_window, find, named_items):
    bar = find(quick_window.window, "tabBar")
    (tab,) = [t for t in named_items(bar, "tab") if t.property("page") == "downloads"]
    return tab


def test_downloads_badge_and_its_name(fake_shell, quick_window, find, named_items,
                                      assert_quiet):
    tab = _downloads_tab(quick_window, find, named_items)
    text = _one(named_items, tab, "badgeText")
    assert text.parentItem().property("visible") is False
    assert _accessible(tab).property("name") == "Downloads"

    fake_shell.controller.worker.counts = {"running": 3, "waiting": 4}
    fake_shell.shell.refresh()
    assert text.property("text") == "7"
    assert text.parentItem().property("visible") is True
    assert _accessible(tab).property("name") == "Downloads, 7 in progress"

    fake_shell.controller.worker.counts = {"running": 0, "waiting": 0}
    fake_shell.shell.refresh()
    assert text.parentItem().property("visible") is False
    assert_quiet(quick_window)


def test_bell_dot_only_with_unread(fake_shell, quick_window, find, named_items,
                                   assert_quiet):
    bell = find(quick_window.window, "bellButton")
    ring = _one(named_items, bell, "bellDot")
    fill = _one(named_items, ring, "bellDotFill")
    assert ring.property("visible") is False
    assert _accessible(bell).property("name") == "Notifications"

    fake_shell.controller.state.unread = 2
    fake_shell.shell.refresh()
    assert ring.property("visible") is True
    assert [ring.property(k) for k in ("x", "y", "width", "height")] == [16, 2, 12, 12]
    assert _hex(ring.property("color")) == BG
    assert (fill.property("width"), fill.property("height")) == (8, 8)
    assert fill.property("x") == pytest.approx(2)
    assert _hex(fill.property("color")) == ACCENT
    assert _accessible(bell).property("name") == "Notifications, 2 unread"
    assert_quiet(quick_window)


# ── the offline strip ───────────────────────────────────────────────

def _banner_parts(quick_window, find, named_items):
    banner = find(quick_window.window, "offlineBanner")
    box = _one(named_items, banner, "offlineBox")
    return banner, box


def test_offline_strip(fake_shell, quick_window, find, named_items, assert_quiet):
    window = quick_window.window
    banner, box = _banner_parts(quick_window, find, named_items)
    page_host = find(window, "pageHost")
    assert banner.property("visible") is False
    assert banner.property("height") == 0
    assert page_host.property("y") == pytest.approx(banner.property("y"))

    fake_shell.controller.events.publish("network_offline", {})
    _bus(fake_shell)
    assert banner.property("visible") is True
    assert box.property("y") == 14
    assert box.property("height") == pytest.approx(40, abs=1.0)
    assert box.property("radius") == 14
    assert _hex(box.property("color")) == SUNK
    assert box.property("x") == pytest.approx(33)
    assert box.property("width") == pytest.approx(1034)
    assert banner.property("height") == pytest.approx(14 + box.property("height") + 2)
    assert page_host.property("y") == pytest.approx(banner.property("y")
                                                    + banner.property("height"))
    dot = _one(named_items, box, "offlineDot")
    headline = _one(named_items, box, "offlineHeadline")
    assert (dot.property("width"), _hex(dot.property("color"))) == (7, AMBER)
    assert _scene_x(headline) - _scene_x(box) == pytest.approx(18 + 7 + 12, abs=0.51)
    assert headline.property("text") == "You're offline."
    detail = _one(named_items, box, "offlineDetail")
    assert detail.property("text") == ("Checks and downloads are paused. "
                                       "Chapters on this device still open.")
    assert _accessible(box).property("name") == (
        "You're offline. Checks and downloads are paused. Chapters on this device still open.")

    fake_shell.controller.events.publish("network_online", {})
    _bus(fake_shell)
    assert banner.property("visible") is False
    assert banner.property("height") == 0
    assert_quiet(quick_window)


def test_offline_strip_is_hidden_on_the_reader(fake_shell, quick_window, find, named_items,
                                               assert_quiet):
    banner, _box = _banner_parts(quick_window, find, named_items)
    fake_shell.controller.events.publish("network_offline", {})
    _bus(fake_shell)
    quick_window.services.nav.openReader("M", "1")
    assert banner.property("visible") is False
    quick_window.services.nav.go("library")
    assert banner.property("visible") is True
    assert_quiet(quick_window)


def test_offline_strip_in_a_wide_window(qtbot, fake_shell, quick_window, find, named_items,
                                        assert_quiet):
    _resize(qtbot, quick_window, 1400)
    fake_shell.controller.events.publish("network_offline", {})
    _bus(fake_shell)
    _banner, box = _banner_parts(quick_window, find, named_items)
    assert box.property("x") == pytest.approx(60 + 36)
    assert box.property("width") == pytest.approx(1280 - 72)
    assert_quiet(quick_window)


# ── keyboard ────────────────────────────────────────────────────────

def test_tab_order_is_tabs_status_bell_add(qtbot, quick_window, find, named_items,
                                           assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    bar = find(quick_window.window, "tabBar")
    tabs = sorted(named_items(bar, "tab"), key=lambda t: t.property("x"))
    tabs[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    order = []
    for _ in range(3):
        _key(quick_window, Qt.Key.Key_Tab)
        order.append(quick_window.window.activeFocusItem().objectName())
    assert order == ["statusIndicator", "bellButton", "addButton"]
    for _ in range(3):
        _key(quick_window, Qt.Key.Key_Backtab)
    assert tabs[0].property("activeFocus") is True
    assert_quiet(quick_window)


def test_the_tab_walk_closes_through_the_title_bar(qtbot, quick_window, find, named_items,
                                                   tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    bar = find(quick_window.window, "tabBar")
    tabs = sorted(named_items(bar, "tab"), key=lambda t: t.property("x"))
    names = tab_walk(quick_window, tabs[0])
    assert names[:4] == ["tab", "statusIndicator", "bellButton", "addButton"]
    assert_quiet(quick_window)
