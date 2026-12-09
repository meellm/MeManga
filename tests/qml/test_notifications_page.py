"""The Notifications page (S26: NT01, NT02, NT03) at 1100 x 750, light,
over the real view-model with a fake state: the history look, the buttons
that apply, the filter, the visit's tint, long messages, "Details" with
the mouse and the keyboard, the Tab order, and the bell and Back."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from .test_library_shelf import _activate, _click, _key, _scene
from .test_settings_general import _settled

NOW = datetime(2026, 12, 9, 15, 0)
BUCKETS = {"new": {"check"}, "downloads": {"download", "kindle"},
           "system": {"error", "warn", "system"}}
LONG = " ".join(["The source answered with an error page instead of the chapter list."] * 8)


class Store:
    def full_details(self, entry):
        return entry.get("details", "") or "", True


class State:
    """The notification calls of ``State`` over a list kept oldest first."""

    def __init__(self):
        self.log = []
        self.notifications = Store()

    def add(self, kind, message, when, read=False, **extra):
        self.log.append({"type": kind, "message": message, "timestamp": when.isoformat(),
                         "read": read, **extra})

    def get_notifications(self, limit=20):
        return [dict(e) for e in reversed(self.log[-limit:])]

    def filter_notifications(self, kind, limit=100):
        entries = self.get_notifications(limit)
        if kind == "all":
            return entries
        return [e for e in entries if e.get("type") in BUCKETS.get(kind, set())]

    def mark_notifications_read(self):
        for entry in self.log:
            entry["read"] = True

    def clear_notifications(self):
        self.log.clear()

    def flush(self):
        pass


@pytest.fixture
def noting(quick_services):
    """The view-model over a fake controller with the services' nav,
    dialogs and error details, installed before the page is built; the
    light theme."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core.notifier import Notifier
    from memanga.gui.quick.viewmodels.notifications import NotificationsViewModel

    events = EventBus()
    state = State()
    toasts = []
    controller = SimpleNamespace(state=state, events=events,
                                 toast=lambda text, kind="info": toasts.append((text, kind)))
    controller.notifier = Notifier(lambda: state, events)
    quick_services.notifications.close()
    vm = NotificationsViewModel(controller, quick_services.nav, quick_services.dialogs,
                                quick_services.error_details, clock=lambda: NOW)
    quick_services.notifications = vm
    quick_services.appearance.setTheme("light")
    made = SimpleNamespace(vm=vm, state=state, toasts=toasts)
    yield made
    vm.close()


def _three(state):
    state.add("error", "Check failed: Blue Lock - timed out", NOW - timedelta(minutes=55),
              details="Traceback (most recent call last):\n  TimeoutError: timed out after 30 s")
    state.add("download", "Blue Lock chapter 12 saved", NOW - timedelta(minutes=10), read=True)
    state.add("check", "Found 2 new chapter(s)", NOW - timedelta(days=1), read=True)
    # Newest first: download (Today), error (Today), check (Yesterday).
    state.log.sort(key=lambda e: e["timestamp"])


def _open(qtbot, quick_window, find):
    quick_window.services.nav.go("notifications")
    page = find(quick_window.window, "page_notifications")
    header = find(page, "notificationsHeader")
    qtbot.waitUntil(lambda: header.property("width") > 0, timeout=2000)
    return page


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _visible(named_items, item, name):
    shown = [i for i in named_items(item, name) if i.property("visible")]
    return sorted(shown, key=lambda i: _scene(i).y())


def _rows(qtbot, named_items, page, count):
    qtbot.waitUntil(lambda: len(_visible(named_items, page, "notificationRow")) == count,
                    timeout=2000)
    return _visible(named_items, page, "notificationRow")


def _one(named_items, item, name):
    (found,) = _visible(named_items, item, name)
    return found


# 25
def test_the_page_follows_the_history_look(qtbot, noting, quick_window, find, named_items,
                                           assert_quiet):
    _three(noting.state)
    page = _open(qtbot, quick_window, find)
    rows = _rows(qtbot, named_items, page, 3)
    back, header = find(page, "backButton"), find(page, "notificationsHeader")
    filt = find(page, "notificationsFilter")
    status = find(page, "notificationsStatus")
    mark = find(page, "notificationsMarkRead")

    def placed():
        days = _visible(named_items, page, "notificationDay")
        rs = _visible(named_items, page, "notificationRow")
        # The header's buttons show and its column puts the status line
        # under the heading once it is laid out.
        if (len(days) != 2 or len(rs) != 3 or not mark.property("visible")
                or status.property("y") <= 0):
            return False
        bx, by, _bw, bh = _box(back)
        _hx, hy, _hw, hh = _box(header)
        _fx, fy, _fw, fh = _box(filt)
        d0, d1 = _box(days[0]), _box(days[1])
        r0, r1, r2 = (_box(r) for r in rs)
        return all(abs(a - b) <= 1 for a, b in (
            (hy, by + bh + 14), (fy, hy + hh + 26), (d0[1], fy + fh + 18),
            (r0[1], d0[1] + d0[3] + 6), (r1[1], r0[1] + r0[3] + 3),
            (d1[1], r1[1] + r1[3] + 18), (r2[1], d1[1] + d1[3] + 6)))

    qtbot.waitUntil(placed, timeout=2000)
    assert _box(back)[0] == pytest.approx(90, abs=1)
    assert _box(back)[1] == pytest.approx(54 + 14 + 22, abs=1)
    hx, _hy, hw, _hh = _box(header)
    assert (hx, hw) == pytest.approx((90, 920), abs=1)
    heading = find(page, "notificationsHeading")
    assert heading.property("text") == "Notifications"
    assert heading.property("font").pixelSize() == 60
    sx, sy, _sw, sh = _box(status)
    assert (sx, sy) == pytest.approx((90, _box(header)[1] + 60 + 8), abs=1)
    assert status.property("text") == "1 unread · 3 notifications"
    ax, ay, aw, ah = _box(find(page, "notificationsActions"))
    assert ax + aw == pytest.approx(1010, abs=1)
    assert ay + ah == pytest.approx(sy + sh, abs=1)
    clear = find(page, "notificationsClear")
    assert _scene(clear).x() - (_scene(mark).x() + mark.property("width")) == pytest.approx(
        10, abs=1)
    assert _box(filt)[0] == pytest.approx(90, abs=1)
    day = _visible(named_items, page, "notificationDay")[0]
    assert _one(named_items, day, "notificationDayText").property("text") == "Today"
    line = _one(named_items, day, "notificationDayLine")
    assert _box(line)[0] + line.property("width") == pytest.approx(1010, abs=1)
    x, y, width, height = _box(rows[0])
    assert (x, width, height) == pytest.approx((90, 920, 62), abs=1)
    assert _box(_one(named_items, rows[0], "notificationMark")) == pytest.approx(
        (102, y + 12, 30, 30), abs=1)
    assert _box(_one(named_items, rows[0], "notificationText"))[0] == pytest.approx(146, abs=1)
    tx, _ty, tw, _th = _box(_one(named_items, rows[0], "notificationTime"))
    assert (tx + tw, tw) == pytest.approx((998, 44), abs=1)
    assert _one(named_items, rows[0], "notificationTime").property("text") == "14:50"
    assert _one(named_items, rows[0], "notificationTitle").property("text") == (
        "Download finished")
    assert_quiet(quick_window)


# 26
def test_buttons_are_present_only_when_they_apply(qtbot, noting, quick_window, find,
                                                  named_items, assert_quiet):
    page = _open(qtbot, quick_window, find)
    mark, clear = find(page, "notificationsMarkRead"), find(page, "notificationsClear")
    assert (mark.property("visible"), clear.property("visible")) == (False, False)
    assert find(page, "notificationsStatus").property("text") == "Nothing yet"
    empty = find(page, "notificationsEmpty")
    assert empty.property("visible") is True
    assert empty.property("text") == (
        "All caught up. New chapters and download events appear here.")
    quick_window.services.nav.go("library")
    _three(noting.state)
    _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: mark.property("visible") and clear.property("visible"),
                    timeout=2000)
    assert mark.property("enabled") is True and clear.property("enabled") is True
    header = find(page, "notificationsHeader")
    # The buttons' row places them on its next polish: a click before
    # that lands where they are not.
    _settled(qtbot, header)
    _activate(qtbot, quick_window)
    _click(quick_window, mark)
    qtbot.waitUntil(lambda: not mark.property("visible"), timeout=2000)
    assert clear.property("visible") is True
    _settled(qtbot, header)
    _click(quick_window, clear)
    dialogs = quick_window.services.dialogs
    assert (dialogs.kind, dialogs.confirmTitle) == ("confirm", "Clear all notifications?")
    dialogs.accept(dialogs.serial)
    qtbot.waitUntil(lambda: not clear.property("visible"), timeout=2000)
    assert noting.toasts == [("All notifications cleared.", "info")]
    assert_quiet(quick_window)


# 27
def test_the_filter_changes_the_rows(qtbot, noting, quick_window, find, named_items,
                                     assert_quiet):
    _three(noting.state)
    page = _open(qtbot, quick_window, find)
    _rows(qtbot, named_items, page, 3)
    noting.vm.setFilter("system")
    (row,) = _rows(qtbot, named_items, page, 1)
    assert _one(named_items, row, "notificationTitle").property("text") == "Error"
    noting.vm.setFilter("new")
    (row,) = _rows(qtbot, named_items, page, 1)
    assert _one(named_items, row, "notificationTitle").property("text") == "New chapters"
    noting.state.log = [e for e in noting.state.log if e["type"] != "check"]
    noting.vm.setFilter("downloads")
    noting.vm.setFilter("new")
    _rows(qtbot, named_items, page, 0)
    assert find(page, "notificationsEmpty").property("text") == "Nothing in this group."
    assert_quiet(quick_window)


# 28
def test_an_unread_row_is_tinted(qtbot, noting, quick_window, find, named_items,
                                 assert_quiet):
    from PySide6.QtGui import QColor

    _three(noting.state)
    page = _open(qtbot, quick_window, find)
    rows = _rows(qtbot, named_items, page, 3)
    colours = [r.property("color").name(QColor.NameFormat.HexArgb).lower() for r in rows]
    assert colours[0] == "#00000000" and colours[2] == "#00000000"
    assert colours[1] == "#ffeae5d6"  # the light palette's sunk
    assert rows[1].property("unread") is True
    mark = _one(named_items, rows[1], "notificationMark")
    assert mark.property("color").name(QColor.NameFormat.HexArgb).lower() == "#1aa23f35"
    assert_quiet(quick_window)


def test_a_long_message_stops_at_three_lines(qtbot, noting, quick_window, find, named_items,
                                             enum_value, assert_quiet):
    noting.state.add("warn", LONG, NOW - timedelta(minutes=1))
    page = _open(qtbot, quick_window, find)
    (row,) = _rows(qtbot, named_items, page, 1)
    message = _one(named_items, row, "notificationMessage")
    qtbot.waitUntil(lambda: message.property("lineCount") == 3, timeout=2000)
    assert message.property("truncated") is True
    assert enum_value(message, "textFormat") == 0  # Text.PlainText
    text = _one(named_items, row, "notificationText")
    # The row's column takes the three lines' height on its next polish.
    qtbot.waitUntil(lambda: abs(row.property("height") - text.property("height") - 24) <= 1,
                    timeout=2000)
    assert row.property("height") == pytest.approx(text.property("height") + 24, abs=1)
    assert row.property("height") > 62
    assert _one(named_items, row, "notificationMarkText").property("text") == "!"
    assert_quiet(quick_window)


# 29
def test_details_opens_the_dialog(qtbot, noting, quick_window, find, named_items,
                                  assert_quiet):
    from PySide6.QtCore import Qt

    _three(noting.state)
    page = _open(qtbot, quick_window, find)
    rows = _rows(qtbot, named_items, page, 3)
    links = _visible(named_items, page, "notificationDetails")
    assert len(links) == 1
    link = links[0]
    assert _scene(link).y() > _scene(rows[1]).y()
    dialogs = quick_window.services.dialogs
    _activate(qtbot, quick_window)
    _click(quick_window, link)
    qtbot.waitUntil(lambda: dialogs.kind == "errorDetails", timeout=2000)
    dialog = find(quick_window.window, "errorDetailsDialog")
    qtbot.waitUntil(lambda: dialog.property("opened") is True, timeout=2000)
    assert "TimeoutError" in quick_window.services.error_details.text
    _key(quick_window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: dialogs.depth == 0, timeout=2000)
    link.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: dialogs.kind == "errorDetails", timeout=2000)
    dialogs.close_all()
    assert_quiet(quick_window)


# 30
def test_tab_order(qtbot, noting, quick_window, find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _three(noting.state)
    noting.state.add("error", "Check failed: Akira - refused", NOW - timedelta(days=1, hours=1),
                     details="ConnectionRefusedError: [Errno 111] Connection refused")
    noting.state.log.sort(key=lambda e: e["timestamp"])
    page = _open(qtbot, quick_window, find)
    _rows(qtbot, named_items, page, 4)
    _activate(qtbot, quick_window)
    back = find(page, "backButton")
    qtbot.waitUntil(lambda: quick_window.window.activeFocusItem() is not None, timeout=2000)
    back.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = []
    for _ in range(5):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(quick_window.window.activeFocusItem().objectName())
    assert seen == ["notificationsMarkRead", "notificationsClear", "segment",
                    "notificationDetails", "notificationDetails"]
    assert_quiet(quick_window)


def test_the_tab_walk_closes(qtbot, noting, quick_window, find, named_items, tab_walk,
                             assert_quiet):
    _three(noting.state)
    page = _open(qtbot, quick_window, find)
    _rows(qtbot, named_items, page, 3)
    _activate(qtbot, quick_window)
    names = tab_walk(quick_window, find(page, "backButton"))
    assert names[:4] == ["backButton", "notificationsMarkRead", "notificationsClear",
                         "segment"]
    assert_quiet(quick_window)


# 31
def test_the_bell_opens_the_page_and_back_returns(qtbot, noting, quick_window, find,
                                                  assert_quiet):
    nav = quick_window.services.nav
    nav.go("downloads")
    _activate(qtbot, quick_window)
    _click(quick_window, find(quick_window.window, "bellButton"))
    qtbot.waitUntil(lambda: nav.page == "notifications", timeout=2000)
    page = find(quick_window.window, "page_notifications")
    back = find(page, "backButton")
    qtbot.waitUntil(lambda: back.property("width") > 0, timeout=2000)
    _click(quick_window, back)
    qtbot.waitUntil(lambda: nav.page == "downloads", timeout=2000)
    assert_quiet(quick_window)
