"""What follows adding a series to the library: the library event, then,
when online, its cover lookup and first check (as the widget dialog
did), and the toast with Open. No Qt.
"""

from __future__ import annotations

from typing import Any

from . import cover_lookup


def follow_up(controller: Any, entry: dict, title: str, url: str, host: str) -> bool:
    """Announce the new series and, when online, look up its cover and run
    its first check. True when online."""
    controller.events.publish("library_updated", {"title": title, "action": "add"})
    network = getattr(controller, "network", None)
    online = network is None or network.is_online
    if online:
        cover_lookup.look_up(controller, title, url, host)
        controller.worker.check_updates([entry], controller.state, controller.config,
                                        force=True)
    return online


def message(title: str, online: bool) -> tuple[str, str]:
    """The toast after adding ``title``: its text and kind."""
    if online:
        return f"Added {title} · checking for chapters", "success"
    return f"Added {title}. It will be checked when you're back online.", "info"


def toast(controller: Any, nav: Any, title: str, online: bool) -> None:
    """The toast after adding ``title``; its Open shows the series."""
    toasts = getattr(controller, "toasts", None)
    if toasts is None or controller.closing:
        return

    def open_series() -> None:
        if nav is not None:
            nav.openDetail(title)

    text, kind = message(title, online)
    toasts.show(text, kind, action_label="Open", action=open_series)
