"""Notifications from the Qt Quick interface's core: stored in the state's
notification list, announced on the event bus."""

from __future__ import annotations

from typing import Any, Callable

from .errors import notification_message


class Notifier:
    """Adds notifications to the current state (``state_of()``; the state
    object can be replaced) and publishes ``notification_added``."""

    def __init__(self, state_of: Callable[[], Any], events: Any) -> None:
        self._state_of = state_of
        self._events = events

    def add(self, ntype: str, message: str, details: str | None = None) -> None:
        """Store one notification; ``details`` only when given."""
        state = self._state_of()
        if details is None:
            state.add_notification(ntype, message)
        else:
            state.add_notification(ntype, message, details=details)
        self.changed()

    def error(self, prefix: str, error, ntype: str = "error") -> None:
        """A short ``"<prefix> - <summary>"`` message with the full error as
        its details."""
        self.add(ntype, notification_message(prefix, error), details=str(error or ""))

    def changed(self) -> None:
        """Tell the interface the notification list changed."""
        self._events.publish("notification_added", {})
