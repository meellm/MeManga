"""Making the backup source the primary one ("Make primary" on the series
page).

Primary and backup are only positions in the entry's ``sources`` list
(``downloader/sources.py``): the swap exchanges its first two usable items
as they are stored and leaves everything else as it was. Downloaded, read
and partial records, progress and history are keyed by title and chapter
and stay. The pending-backup records describe a wait under the old roles,
so they are cleared: a chapter only on the new backup waits again. No
check is started. No Qt.
"""

from __future__ import annotations

from typing import Any

from ..core.entries import write_entry

NO_BACKUP = "This series has no backup source to swap."
NOT_CHANGED = "The sources were not changed ({name})."
NOW_PRIMARY = "{host} is now the primary source"


def _usable(item: Any) -> bool:
    """Whether a stored ``sources`` item is read as a source."""
    if isinstance(item, dict):
        return bool(item.get("url", ""))
    return isinstance(item, str) and bool(item)


def _url(item: Any) -> str:
    return str(item.get("url", "")) if isinstance(item, dict) else str(item)


def usable_positions(manga: dict) -> list[int]:
    """The positions of the usable items of the entry's ``sources``."""
    sources = manga.get("sources") if isinstance(manga, dict) else None
    if not isinstance(sources, list):
        return []
    return [i for i, item in enumerate(sources) if _usable(item)]


class PrimarySwap:
    """Swaps the primary and the backup source of a library series."""

    available = True
    reason = ""

    def __init__(self, controller: Any) -> None:
        self._controller = controller

    def can_swap(self, manga: dict | None) -> bool:
        """Two usable sources whose addresses are both good."""
        from ....downloader.sources import source_url_issue

        if not isinstance(manga, dict):
            return False
        positions = usable_positions(manga)[:2]
        if len(positions) < 2:
            return False
        sources = manga["sources"]
        return all(source_url_issue(_url(sources[i])) is None for i in positions)

    def swap(self, title: str) -> tuple[bool, str]:
        """Swap the two sources of ``title``: (done, the toast's text)."""
        controller = self._controller
        manga = self._entry(title)
        if manga is None or not self.can_swap(manga):
            return False, NO_BACKUP
        first, second = usable_positions(manga)[:2]
        sources = list(manga["sources"])
        sources[first], sources[second] = sources[second], sources[first]
        error = write_entry(controller.config, title, {"sources": sources})
        if error is not None:
            return False, NOT_CHANGED.format(name=type(error).__name__)
        controller.state.clear_all_pending_backups(title)
        controller.events.publish("library_updated", {"title": title, "action": "edit"})
        return True, NOW_PRIMARY.format(host=self._host(sources[first]))

    def _entry(self, title: str) -> dict | None:
        manga_list = self._controller.config.get("manga", []) or []
        return next((m for m in manga_list
                     if isinstance(m, dict) and m.get("title") == title), None)

    @staticmethod
    def _host(item: Any) -> str:
        from ....downloader.sources import source_host

        if isinstance(item, dict) and item.get("source"):
            return str(item["source"])
        url = _url(item)
        return source_host(url) or url
