"""The Notifications page (``App.notifications``; the widget page's
``on_show``, ``_refresh``, ``_mark_all_read`` and ``_clear_all``): the
newest notifications by day under a filter, marking them read and clearing
them after a question, and the full error behind a row.

Opening the page marks the store read and keeps the rows that were unread
tinted for the visit. While the page is shown, a notification that arrives
is tinted and stays unread in the store; events while another page is
shown do nothing (opening the page reads the store again).

Lifetime: the timers are children of the view-model connected to its bound
methods; the bus and the dialog stack hold only weak calls back to it (the
bus removes a handler by identity, so the one weak call is kept and given
to unsubscribe); close() removes the bus subscription and the page hooks,
so nothing keeps it alive after close().
"""

from __future__ import annotations

import functools
import logging
from datetime import datetime
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core.errors import summarize_error
from ..core.guard import guarded
from ..core.weak import WeakCall
from ..models.notifications import ROLES, NotificationsModel
from . import notification_rows
from .error_details import title_for

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "notifications"
EVENT = "notification_added"
LIMIT = 100
REFRESH_MS = 100
MINUTE_MS = 60_000
FILTER_LABELS = {"all": "All", "new": "New chapters", "downloads": "Downloads",
                 "system": "System"}
NOTHING = "Nothing yet"
ALL_EMPTY = "All caught up. New chapters and download events appear here."
GROUP_EMPTY = "Nothing in this group."
MARKED = "All notifications marked as read"
CLEAR_TITLE = "Clear all notifications?"
CLEAR_MESSAGE = "This removes every notification from the history."
CLEAR_LABEL = "Clear all"
CLEARED = "All notifications cleared."
CLEAR_FAILED = "The notifications could not be cleared: {}"


def status_text(total: int, unread: int) -> str:
    """The line under the heading."""
    if total <= 0:
        return NOTHING
    count = "1 notification" if total == 1 else f"{total} notifications"
    return f"{unread} unread · {count}" if unread > 0 else count


def _identity(entry: dict) -> tuple:
    """What tells one stored notification from another."""
    return tuple(entry.get(name) for name in ("timestamp", "type", "message", "details_file"))


def _logged(fn: Callable[[Any], None]) -> Callable[[Any], None]:
    """A timer's slot that never raises."""
    @functools.wraps(fn)
    def run(self: Any) -> None:
        try:
            fn(self)
        except Exception:
            logger.exception("The Notifications page could not refresh")
    return run


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "NotificationsViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("NotificationsViewModel is provided by App")
class NotificationsViewModel(QObject):
    """The page's values and its rows."""

    changed = Signal()
    # A short text for screen readers.
    announced = Signal(str)

    def __init__(self, controller: Any = None, nav: Any = None, dialogs: Any = None,
                 error_details: Any = None, *,
                 timers: Callable[[QObject], Any] | None = None,
                 clock: Callable[[], datetime] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._dialogs = dialogs
        self._error_details = error_details
        self._clock = clock if clock is not None else datetime.now
        self._model = NotificationsModel(self)
        self._filter = "all"
        # The store's newest entries and their keys; the filter's entries
        # with theirs; the keys tinted for this visit.
        self._entries: list[dict] = []
        self._keys: list[str] = []
        self._shown: list[tuple[dict, str]] = []
        self._tinted: set[str] = set()
        self._built_day = None
        self._values = self._compute()
        make = timers if timers is not None else QTimer
        self._refresh_timer = self._timer(make, REFRESH_MS, True, self._refresh_due)
        self._minute_timer = self._timer(make, MINUTE_MS, False, self._minute_due)
        # One object for subscribe and unsubscribe (the bus compares by
        # identity); weak, so the bus never keeps the view-model.
        self._bus_handler = WeakCall(self._on_added)
        self._subscribed = False
        if controller is not None:
            controller.events.subscribe(EVENT, self._bus_handler)
            self._subscribed = True
        if nav is not None:
            nav.register(PAGE, self.activate, self.deactivate)
            if getattr(nav, "page", "") == PAGE:
                self.activate()

    def _timer(self, make: Callable[[QObject], Any], ms: int, single: bool,
               slot: Callable[[], None]) -> Any:
        # A child of the view-model, connected to its bound method.
        timer = make(self)
        timer.setSingleShot(single)
        timer.setInterval(ms)
        timer.timeout.connect(slot)
        return timer

    @_logged
    def _refresh_due(self) -> None:
        self._refresh()

    @_logged
    def _minute_due(self) -> None:
        if self._clock().date() != self._built_day:
            self._build()

    # ── what QML reads ──────────────────────────────────────────────

    def _get_rows(self) -> NotificationsModel:
        return self._model

    rows = Property(NotificationsModel, _get_rows, constant=True)
    filter = Property(str, _value("filter"), notify=changed)
    filters = Property("QVariantList", _value("filters"), constant=True)
    total = Property(int, _value("total"), notify=changed)
    unreadShown = Property(int, _value("unreadShown"), notify=changed)
    statusText = Property(str, _value("statusText"), notify=changed)
    emptyText = Property(str, _value("emptyText"), notify=changed)
    canMarkRead = Property(bool, _value("canMarkRead"), notify=changed)
    canClear = Property(bool, _value("canClear"), notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setFilter(self, value: str) -> None:
        """Show one group; unknown values and the shown group do nothing."""
        value = str(value)
        if value not in notification_rows.FILTERS or value == self._filter:
            return
        self._filter = value
        if self._controller is not None:
            self._read()
        self._build()

    @Slot()
    @guarded
    def markAllRead(self) -> None:
        """Mark everything read now and drop the visit's tint."""
        controller = self._controller
        if controller is None:
            return
        state = controller.state
        state.mark_notifications_read()
        try:
            # On disk at once, so a quick restart does not show the dot.
            state.flush()
        except Exception:
            logger.exception("The read notifications could not be saved")
        self._tinted.clear()
        controller.notifier.changed()
        self._build()
        self.announced.emit(MARKED)

    @Slot()
    @guarded
    def clearAll(self) -> None:
        """Ask, then remove every notification."""
        if self._controller is None or not self._entries:
            return
        if self._dialogs is None:
            self._clear()
            return
        self._dialogs.confirm(CLEAR_TITLE, CLEAR_MESSAGE, CLEAR_LABEL, danger=True,
                              on_confirm=WeakCall(self._clear))

    @Slot(str)
    @guarded
    def showDetails(self, key: str) -> None:
        """Open the full details of row ``key``, titled by its kind."""
        key = str(key)
        if self._controller is None or self._error_details is None or key not in self._keys:
            return
        entry = self._entries[self._keys.index(key)]
        text, complete = self._controller.state.notifications.full_details(entry)
        self._error_details.show(text, summary=str(entry.get("message") or ""),
                                 title=title_for(entry.get("type")),
                                 complete=bool(complete),
                                 total_chars=entry.get("details_chars"))

    # ── the page and the bus ────────────────────────────────────────

    def activate(self, _params: Any = None) -> None:
        """The page is shown: read the store, tint what was unread, mark it
        read and tell the bell."""
        controller = self._controller
        self._refresh_timer.stop()
        if controller is not None:
            self._read()
            self._tinted = {key for entry, key in zip(self._entries, self._keys)
                            if not entry.get("read")}
            controller.state.mark_notifications_read()
            controller.notifier.changed()
        self._minute_timer.start()
        self._build()

    def deactivate(self) -> None:
        """The page is left: the tint goes, no timer runs."""
        self._refresh_timer.stop()
        self._minute_timer.stop()
        self._tinted.clear()
        self._build()

    def close(self) -> None:
        """Stop following the bus and the page; no timer fires after this."""
        self._refresh_timer.stop()
        self._minute_timer.stop()
        if self._subscribed:
            self._controller.events.unsubscribe(EVENT, self._bus_handler)
            self._subscribed = False
        if self._nav is not None:
            self._nav.register(PAGE, None, None)
            self._nav = None

    def _current(self) -> bool:
        return self._nav is not None and getattr(self._nav, "page", "") == PAGE

    def _on_added(self, _data: Any = None) -> None:
        if self._current() and not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def reload(self) -> None:
        """The library was replaced in place: the store read again while
        the page is shown (the visit's tint stays on what is still
        there); a later visit reads it anyway."""
        self._refresh()

    def _refresh(self) -> None:
        if self._controller is None or not self._current():
            return
        self._read()
        self._tinted.update(key for entry, key in zip(self._entries, self._keys)
                            if not entry.get("read"))
        self._build()

    def _clear(self) -> None:
        controller = self._controller
        try:
            controller.state.clear_notifications()
        except Exception as error:
            logger.exception("The notifications could not be cleared")
            controller.toast(CLEAR_FAILED.format(summarize_error(error)), "error")
            return
        self._tinted.clear()
        controller.notifier.changed()
        self._read()
        self._build()
        controller.toast(CLEARED, "info")

    # ── internals ───────────────────────────────────────────────────

    def _read(self) -> None:
        """The store's newest entries, then the filter's."""
        self._entries = list(self._controller.state.get_notifications(LIMIT))
        self._keys = notification_rows.keys_of(self._entries)
        self._read_shown()

    def _read_shown(self) -> None:
        if self._controller is None:
            self._shown = []
            return
        if self._filter == "all":
            self._shown = list(zip(self._entries, self._keys))
            return
        picked = self._controller.state.filter_notifications(self._filter, LIMIT)
        # Both lists are newest first: each picked entry is the next entry
        # of the whole list with the same identity (the read flag may have
        # changed in between), so it keeps that entry's key.
        whole = [_identity(entry) for entry in self._entries]
        shown, at = [], 0
        for i, entry in enumerate(picked):
            same = _identity(entry)
            found = next((j for j in range(at, len(whole)) if whole[j] == same), None)
            if found is None:
                shown.append((entry, f"{entry.get('timestamp', '')}|new{i}"))
                continue
            shown.append((entry, self._keys[found]))
            at = found + 1
        self._shown = shown

    def _build(self) -> None:
        now = self._clock()
        self._built_day = now.date()
        rows = notification_rows.build([entry for entry, _key in self._shown], self._tinted,
                                       now, keys=[key for _entry, key in self._shown])
        self._model.set_rows([tuple(row[role] for role in ROLES) for row in rows])
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _compute(self) -> dict:
        total = len(self._entries)
        unread = sum(1 for key in self._keys if key in self._tinted)
        empty = "" if self._shown else (ALL_EMPTY if self._filter == "all" else GROUP_EMPTY)
        return {
            "filter": self._filter,
            "filters": [{"value": value, "label": FILTER_LABELS[value]}
                        for value in notification_rows.FILTERS],
            "total": total,
            "unreadShown": unread,
            "statusText": status_text(total, unread),
            "emptyText": empty,
            "canMarkRead": unread > 0,
            "canClear": total > 0,
        }
