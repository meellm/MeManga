"""The Notifications page view-model (``App.notifications``, S26: NT01,
NT02, NT03) over a fake state, the real event bus and notifier, a fake
dialog stack and fake timers: the visit's tint and the bell, the coalesced
refresh, filters, texts, "Mark all read", "Clear all" and the details.
Ports ``pages/test_pages.py::TestNotificationsPage``.

Every view-model here runs on FakeTimer: the test fires its timers, no
test waits on real time, and every view-model is closed."""

from __future__ import annotations

import copy
import weakref
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal

from .conftest import FakeNav

NOW = datetime(2026, 12, 9, 15, 0)
BUCKETS = {"new": {"check"}, "downloads": {"download", "kindle"},
           "system": {"error", "warn", "system"}}


class FakeTimer(QObject):
    """A QTimer stand-in of the view-model (its child, as the real one):
    ``fire()`` sends ``timeout`` as the real timer would."""

    timeout = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ms = 0
        self._single = False
        self._active = False
        self.starts = 0

    def setSingleShot(self, single):
        self._single = bool(single)

    def setInterval(self, ms):
        self._ms = int(ms)

    def interval(self):
        return self._ms

    def start(self):
        self._active = True
        self.starts += 1

    def stop(self):
        self._active = False

    def isActive(self):
        return self._active

    def fire(self):
        assert self._active, "the timer is not running"
        if self._single:
            self._active = False
        self.timeout.emit()


class Store:
    """``state.notifications``: the full text behind a long error."""

    def __init__(self):
        self.files = {}

    def full_details(self, entry):
        details = entry.get("details", "") or ""
        total = entry.get("details_chars")
        if not isinstance(total, int) or total <= len(details):
            return details, True
        text = self.files.get(entry.get("details_file"))
        if text:
            return text, len(text) >= total
        return details, False


class State:
    """The notification calls of ``State`` over a list kept oldest first."""

    def __init__(self, entries=()):
        self.log = [dict(e) for e in entries]
        self.notifications = Store()
        self.flushes = 0
        self.fail_flush = False
        self.fail_clear = False
        self.calls = []

    def add(self, kind, message, when, read=False, **extra):
        self.log.append({"type": kind, "message": message, "timestamp": when.isoformat(),
                         "read": read, **extra})

    def get_notifications(self, limit=20):
        return copy.deepcopy(list(reversed(self.log[-limit:])))

    def filter_notifications(self, kind, limit=100):
        self.calls.append(("filter", kind))
        entries = self.get_notifications(limit)
        if kind == "all":
            return entries
        return [e for e in entries if e.get("type") in BUCKETS.get(kind, set())]

    def mark_notifications_read(self):
        self.calls.append(("mark",))
        for entry in self.log:
            entry["read"] = True

    def clear_notifications(self):
        if self.fail_clear:
            raise OSError("disk full")
        self.log.clear()

    def flush(self):
        if self.fail_flush:
            raise OSError("read-only file system")
        self.flushes += 1

    def unread(self):
        return sum(1 for e in self.log if not e["read"])


class Dialogs:
    def __init__(self):
        self.asked = []

    def confirm(self, title, message, confirm_label, **kw):
        self.asked.append(SimpleNamespace(title=title, message=message, label=confirm_label,
                                          **kw))
        return len(self.asked)


class Details:
    def __init__(self):
        self.shown = []

    def show(self, details, summary="", **kw):
        self.shown.append((details, summary, kw))


def _state():
    state = State()
    state.add("check", "Found 2 new chapter(s)", NOW - timedelta(days=1), read=True)
    state.add("download", "Blue Lock chapter 12 saved", NOW - timedelta(hours=3))
    state.add("error", "Check failed: Blue Lock - timed out", NOW - timedelta(hours=1),
              details="Traceback: timed out after 30 s")
    return state


@pytest.fixture
def made(qapp):
    """The view-model over a fake controller, not yet shown; ``show()``
    opens the page, ``leave()`` leaves it, ``send()`` delivers the bus."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core.notifier import Notifier
    from memanga.gui.quick.viewmodels.notifications import NotificationsViewModel

    events = EventBus()
    state = _state()
    toasts = []
    published = []
    events.subscribe("notification_added", lambda data: published.append(data))
    controller = SimpleNamespace(state=state, events=events, toast=lambda text, kind="info":
                                 toasts.append((text, kind)))
    controller.notifier = Notifier(lambda: controller.state, events)
    nav = FakeNav()
    dialogs = Dialogs()
    details = Details()
    clock = SimpleNamespace(now=NOW)
    vm = NotificationsViewModel(controller, nav, dialogs, details, timers=FakeTimer,
                                clock=lambda: clock.now)

    def show():
        nav.page = "notifications"
        nav.hooks["notifications"][0]({"mangaKey": "", "chapter": "", "settingsTab": ""})

    def send():
        events.poll()

    found = SimpleNamespace(vm=vm, state=state, events=events, nav=nav, dialogs=dialogs,
                            details=details, toasts=toasts, published=published, show=show,
                            leave=nav.leave, send=send, clock=clock)
    yield found
    vm.close()


def _rows(vm):
    return [vm.rows.get(i) for i in range(vm.rows.count)]


# 7
def test_opening_marks_read_and_tells_the_bell_but_keeps_the_tint(made):
    made.show()
    assert made.state.unread() == 0
    made.send()
    assert made.published == [{}]
    assert [r["unread"] for r in _rows(made.vm)] == [True, True, False]
    assert made.vm.unreadShown == 2
    assert made.vm.canMarkRead is True


# 8
def test_leaving_drops_the_tint(made):
    made.show()
    made.leave()
    assert [r["unread"] for r in _rows(made.vm)] == [False, False, False]
    assert made.vm.unreadShown == 0
    made.show()
    assert [r["unread"] for r in _rows(made.vm)] == [False, False, False]


# 9
def test_a_notification_arriving_while_shown_is_tinted_and_stays_unread(made):
    made.show()
    made.send()
    made.vm._refresh_timer.fire()
    made.state.add("kindle", "Sent Blue Lock 12", NOW)
    made.vm._controller.notifier.changed()
    made.send()
    made.vm._refresh_timer.fire()
    rows = _rows(made.vm)
    assert (rows[0]["titleText"], rows[0]["unread"]) == ("Sent to Kindle", True)
    assert made.state.unread() == 1
    assert made.vm.unreadShown == 3


# 10
def test_many_events_cost_one_refresh(made):
    made.show()
    timer = made.vm._refresh_timer
    starts = timer.starts
    for _ in range(5):
        made.vm._controller.notifier.changed()
    made.send()
    assert timer.starts == starts + 1
    assert timer.interval() == 100
    timer.fire()
    assert not timer.isActive()


def test_events_do_nothing_while_the_page_is_not_current(made):
    made.vm._controller.notifier.changed()
    made.send()
    assert not made.vm._refresh_timer.isActive()
    assert made.vm.rows.count == 0


# 11
def test_filters_use_the_store_buckets(made):
    made.show()
    keys = {r["titleText"]: r["rowKey"] for r in _rows(made.vm)}
    made.vm.setFilter("system")
    assert ("filter", "system") in made.state.calls
    assert [(r["titleText"], r["rowKey"]) for r in _rows(made.vm)] == [
        ("Error", keys["Error"])]
    made.vm.setFilter("downloads")
    assert [r["titleText"] for r in _rows(made.vm)] == ["Download finished"]
    made.vm.setFilter("new")
    assert [r["titleText"] for r in _rows(made.vm)] == ["New chapters"]
    assert made.vm.filter == "new"
    assert [f["label"] for f in made.vm.filters] == ["All", "New chapters", "Downloads",
                                                     "System"]


def test_unknown_filter_is_ignored(made):
    made.show()
    made.vm.setFilter("nonsense")
    assert made.vm.filter == "all"
    assert made.vm.rows.count == 3
    calls = list(made.state.calls)
    made.vm.setFilter("all")
    assert made.state.calls == calls


# 12
def test_status_texts(made):
    from memanga.gui.quick.viewmodels.notifications import status_text

    assert status_text(0, 0) == "Nothing yet"
    assert status_text(1, 0) == "1 notification"
    assert status_text(27, 0) == "27 notifications"
    assert status_text(27, 3) == "3 unread · 27 notifications"
    made.show()
    assert made.vm.statusText == "2 unread · 3 notifications"
    made.vm.markAllRead()
    assert made.vm.statusText == "3 notifications"


# 13
def test_empty_texts(made):
    made.state.log.clear()
    made.show()
    assert made.vm.emptyText == "All caught up. New chapters and download events appear here."
    assert (made.vm.canClear, made.vm.canMarkRead) == (False, False)
    made.state.add("check", "Found 1 new chapter(s)", NOW)
    made.vm._controller.notifier.changed()
    made.send()
    made.vm._refresh_timer.fire()
    assert made.vm.emptyText == ""
    made.vm.setFilter("system")
    assert made.vm.emptyText == "Nothing in this group."


# 14
def test_mark_all_read_flushes_clears_the_tint_and_announces(made):
    made.show()
    made.send()
    said = []
    made.vm.announced.connect(said.append)
    made.vm.markAllRead()
    assert made.state.flushes == 1
    assert made.vm.unreadShown == 0
    assert not any(r["unread"] for r in _rows(made.vm))
    made.send()
    assert made.published == [{}, {}]
    assert said == ["All notifications marked as read"]


def test_a_failing_flush_is_logged_only(made, caplog):
    made.show()
    made.state.fail_flush = True
    made.vm.markAllRead()
    assert made.vm.unreadShown == 0
    assert made.toasts == []
    assert "could not be saved" in caplog.text


# 15
def test_clear_all_asks_first(made):
    made.show()
    made.vm.clearAll()
    (asked,) = made.dialogs.asked
    assert (asked.title, asked.message, asked.label, asked.danger) == (
        "Clear all notifications?", "This removes every notification from the history.",
        "Clear all", True)
    assert made.vm.total == 3
    asked.on_confirm()
    assert made.state.log == []
    assert (made.vm.total, made.vm.canClear, made.vm.unreadShown) == (0, False, 0)
    assert made.toasts == [("All notifications cleared.", "info")]


def test_a_rejected_clear_changes_nothing(made):
    made.show()
    made.vm.clearAll()
    assert getattr(made.dialogs.asked[0], "on_cancel", None) is None
    assert len(made.state.log) == 3
    assert made.vm.total == 3
    assert made.toasts == []


# 16
def test_a_failing_clear_says_so(made):
    made.show()
    made.state.fail_clear = True
    made.vm.clearAll()
    made.dialogs.asked[0].on_confirm()
    assert made.toasts == [("The notifications could not be cleared: disk full", "error")]
    assert made.vm.total == 3


# 17
def test_show_details_reads_the_full_text(made):
    made.state.add("error", "Check failed: Akira - refused", NOW,
                   details="first part", details_chars=40, details_file="a.txt")
    made.state.add("error", "Check failed: Dune - refused", NOW,
                   details="only part", details_chars=90_000, details_file="gone.txt")
    made.state.notifications.files["a.txt"] = "first part and the rest of it, whole...."
    made.show()
    rows = {r["message"]: r["rowKey"] for r in _rows(made.vm)}
    made.vm.showDetails(rows["Check failed: Blue Lock - timed out"])
    made.vm.showDetails(rows["Check failed: Akira - refused"])
    made.vm.showDetails(rows["Check failed: Dune - refused"])
    assert made.details.shown == [
        ("Traceback: timed out after 30 s", "Check failed: Blue Lock - timed out",
         {"title": "Error details", "complete": True, "total_chars": None}),
        ("first part and the rest of it, whole....", "Check failed: Akira - refused",
         {"title": "Error details", "complete": True, "total_chars": 40}),
        ("only part", "Check failed: Dune - refused",
         {"title": "Error details", "complete": False, "total_chars": 90_000}),
    ]


def test_details_are_titled_by_kind_and_a_row_without_details_has_no_link(made):
    made.state.add("system", "Moved T Chapter 3 to the Trash after reading.", NOW)
    made.state.add("download", "Akira chapter 2 saved", NOW, details="Saved as CBZ, 41 pages")
    made.show()
    rows = {r["message"]: r for r in _rows(made.vm)}
    assert rows["Moved T Chapter 3 to the Trash after reading."]["hasDetails"] is False
    assert rows["Akira chapter 2 saved"]["hasDetails"] is True
    made.vm.showDetails(rows["Akira chapter 2 saved"]["rowKey"])
    made.vm.showDetails(rows["Check failed: Blue Lock - timed out"]["rowKey"])
    assert [kw["title"] for _text, _summary, kw in made.details.shown] == [
        "Details", "Error details"]


# 18
def test_show_details_of_an_unknown_row_does_nothing(made):
    made.show()
    made.vm.showDetails("2026-01-01T00:00:00|7")
    made.vm.showDetails("")
    assert made.details.shown == []


# 19
def test_the_day_texts_move_at_midnight(made):
    made.show()
    assert [r["dayText"] for r in _rows(made.vm)] == ["Today", "Today", "Yesterday"]
    timer = made.vm._minute_timer
    assert timer.isActive() and timer.interval() == 60_000
    timer.fire()
    assert [r["dayText"] for r in _rows(made.vm)] == ["Today", "Today", "Yesterday"]
    made.clock.now = NOW + timedelta(days=1)
    timer.fire()
    assert [r["dayText"] for r in _rows(made.vm)] == ["Yesterday", "Yesterday", "Tue 8 Dec"]
    made.leave()
    assert not timer.isActive()


# 20
def test_a_closed_view_model_goes_with_its_last_reference(qapp):
    """No reference cycle keeps it: it is deleted when the owner drops it,
    not later by the cycle collector inside some other object's event."""
    import gc

    from memanga.gui.events import EventBus
    from memanga.gui.quick.core.dialogs import Dialogs as RealDialogs
    from memanga.gui.quick.core.notifier import Notifier
    from memanga.gui.quick.viewmodels.notifications import EVENT, NotificationsViewModel

    events = EventBus()
    state = _state()
    controller = SimpleNamespace(state=state, events=events,
                                 toast=lambda text, kind="info": None,
                                 notifier=Notifier(lambda: state, events))
    nav = FakeNav()
    nav.page = "notifications"
    dialogs = RealDialogs()
    subscribers = list(events._subscribers.get(EVENT, []))
    gc.disable()
    try:
        vm = NotificationsViewModel(controller, nav, dialogs, Details(), timers=FakeTimer,
                                    clock=lambda: NOW)
        vm.setFilter("system")
        vm.clearAll()  # the question stays open on the dialog stack
        controller.notifier.changed()
        events.poll()
        vm.close()
        # The bus removes by identity: the subscription is really gone.
        assert events._subscribers.get(EVENT, []) == subscribers
        gone = weakref.ref(vm)
        del vm
        assert gone() is None
        assert nav.hooks["notifications"] == (None, None)
    finally:
        gc.enable()
        dialogs.close_all()


def test_without_a_controller_the_page_is_empty(qapp):
    from memanga.gui.quick.viewmodels.notifications import NotificationsViewModel

    nav = FakeNav()
    nav.page = "notifications"
    vm = NotificationsViewModel(None, nav, None, None, timers=FakeTimer, clock=lambda: NOW)
    try:
        assert (vm.total, vm.statusText, vm.canClear, vm.canMarkRead) == (
            0, "Nothing yet", False, False)
        vm.markAllRead()
        vm.clearAll()
        vm.showDetails("x")
        assert vm.rows.count == 0
    finally:
        vm.close()
