"""What the window frame shows: the check status beside the tabs, the
Downloads badge, the unread mark on the bell and the offline state."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core.guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

SEP = " · "
ELLIPSIS = "…"
OFF_CAUGHT_UP = f"Caught up{SEP}auto-check off"
OFF_FAILED = f"Check failed{SEP}auto-check off"
OFFLINE = f"Offline{SEP}checks paused"
CHECKING = f"Checking for new chapters{ELLIPSIS}"
OFFLINE_TOAST = "You're offline. Connect to check for new chapters."
# Why a check or download action is off while offline (its accessible
# description; the banner above the page says the same).
OFFLINE_NOTE = "You're offline. Checks and downloads are paused."
EMPTY_TOAST = "Add a manga first. There is nothing to check yet."
BADGE_EVENTS = ("download_queued", "download_started", "download_complete", "download_error",
                "download_cancelled", "downloads_admitted", "source_hold", "source_resumed")


def badge_text(count: int) -> str:
    """"" for none, the count up to 99, then "99+"."""
    if count <= 0:
        return ""
    return "99+" if count > 99 else str(count)


def bell_label(unread: int) -> str:
    return "Notifications" if unread <= 0 else f"Notifications, {unread} unread"


@QmlElement
@QmlUncreatable("ShellViewModel is provided by App")
class ShellViewModel(QObject):
    """The frame's status values. Reads the controller's config and state at
    each recompute (they can be replaced) and never caches them."""

    changed = Signal()

    def __init__(self, controller: Any = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._subscriptions: list[tuple[str, Callable]] = []
        self._offline = False
        self._settings_dirty = False
        self._values = (OFF_CAUGHT_UP, "accent", False, False, "", 0, bell_label(0))
        if controller is None:
            return
        network = controller.network
        self._offline = network is not None and not network.is_online
        self._subscribe("network_offline", self._on_offline)
        self._subscribe("network_online", self._on_online)
        self._subscribe("notification_added", self._on_bus)
        for event in BADGE_EVENTS:
            self._subscribe(event, self._on_bus)
        self._auto_changed = self.refresh
        controller.auto_check.changed.connect(self._auto_changed)
        self._values = self._compute()

    # ── what QML reads ──────────────────────────────────────────────

    def _get_status_text(self) -> str:
        return self._values[0]

    def _get_status_tone(self) -> str:
        return self._values[1]

    def _get_checking(self) -> bool:
        return self._values[2]

    def _get_offline(self) -> bool:
        return self._values[3]

    def _get_offline_note(self) -> str:
        return OFFLINE_NOTE if self._values[3] else ""

    def _get_downloads_badge(self) -> str:
        return self._values[4]

    def _get_unread(self) -> int:
        return self._values[5]

    def _get_bell_label(self) -> str:
        return self._values[6]

    statusText = Property(str, _get_status_text, notify=changed)
    statusTone = Property(str, _get_status_tone, notify=changed)
    checking = Property(bool, _get_checking, notify=changed)
    offline = Property(bool, _get_offline, notify=changed)
    offlineNote = Property(str, _get_offline_note, notify=changed)
    downloadsBadge = Property(str, _get_downloads_badge, notify=changed)
    unread = Property(int, _get_unread, notify=changed)
    bellLabel = Property(str, _get_bell_label, notify=changed)

    def _get_settings_dirty(self) -> bool:
        return self._settings_dirty

    # The settings draft has unsaved changes (the dot on "Settings").
    settingsDirty = Property(bool, _get_settings_dirty, notify=changed)

    def set_settings_dirty(self, dirty: bool) -> None:
        """Follow the settings draft (connected to its ``dirtyChanged``)."""
        dirty = bool(dirty)
        if dirty != self._settings_dirty:
            self._settings_dirty = dirty
            self.changed.emit()

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def checkNow(self) -> None:
        """Check the library now (the status line, F5, Ctrl+R)."""
        controller = self._controller
        if controller is None:
            return
        result = controller.auto_check.check_now()
        if result == "offline":
            controller.toast(OFFLINE_TOAST, "warning")
        elif result == "empty":
            controller.toast(EMPTY_TOAST, "info")

    def refresh(self) -> None:
        """Recompute; ``changed`` only when a value changed."""
        if self._controller is None:
            return
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def reload(self) -> None:
        """The library was replaced in place: the status line and the
        badges again."""
        if self._subscriptions:
            self.refresh()

    def close(self) -> None:
        """Stop following the bus and the automatic check."""
        controller = self._controller
        if controller is None:
            return
        for event, handler in self._subscriptions:
            controller.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        try:
            controller.auto_check.changed.disconnect(self._auto_changed)
        except (RuntimeError, TypeError):
            pass  # already disconnected

    # ── internals ───────────────────────────────────────────────────

    def _subscribe(self, event: str, handler: Callable) -> None:
        self._subscriptions.append((event, handler))
        self._controller.events.subscribe(event, handler)

    def _on_offline(self, _data=None) -> None:
        self._offline = True
        self.refresh()

    def _on_online(self, _data=None) -> None:
        self._offline = False
        self.refresh()

    def _on_bus(self, _data=None) -> None:
        self.refresh()

    def _compute(self) -> tuple:
        controller = self._controller
        auto = controller.auto_check
        checking = auto.checking()
        failed = auto.last_failed()
        current, total = auto.progress()
        if self._offline:
            text = OFFLINE
        elif checking:
            text = f"Checking {current} of {total}{ELLIPSIS}" if total > 0 else CHECKING
        else:
            due = auto.next_due() if auto.enabled() else None
            if due is None:
                text = OFF_FAILED if failed else OFF_CAUGHT_UP
            else:
                when = due.strftime("%H:%M")
                text = (f"Check failed{SEP}next check {when}" if failed
                        else f"Caught up{SEP}next check {when}")
        tone = "amber" if self._offline or checking or failed else "accent"
        counts = controller.worker.download_counts() if controller.worker is not None else {}
        badge = badge_text(int(counts.get("running", 0)) + int(counts.get("waiting", 0)))
        unread = int(controller.state.get_unread_count())
        return (text, tone, checking, self._offline, badge, unread, bell_label(unread))
