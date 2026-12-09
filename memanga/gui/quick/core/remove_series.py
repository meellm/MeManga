"""Removing a series from the library: its downloads are cancelled, the
library is written without it, and by choice its history is deleted and
its download folder moved to the system trash.

The rule is the widget removal's (``components/remove_manga_modal.py``):
read progress and download history are kept unless asked. Files are
never deleted: the only file operation is ``trash.move_to_trash`` on the
series' own managed folder, and a trash that refuses keeps the files
without undoing the removal. The trash module is passed in. No Qt.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import summarize_error

logger = logging.getLogger("memanga.gui.quick")

GONE = "This series is no longer in your library."
KEPT, MOVED, REFUSED = "kept", "moved", "refused"


@dataclass(frozen=True)
class Removal:
    """What a removal did; ``entry`` and ``index`` put the series back."""

    title: str
    entry: dict
    index: int
    purged: bool
    files: str  # "kept", "moved" or "refused"
    cancelled: int


def downloaded_count(controller: Any, title: str) -> int:
    """How many chapters of ``title`` are recorded as downloaded."""
    return len(controller.state.get_downloaded_chapters(title) or [])


def files_folder(controller: Any, title: str) -> Path | None:
    """The series' managed download folder; None when it is absent or
    not safe to move."""
    from ....downloader import UnsafeDownloadPathError, find_manga_downloads

    try:
        return find_manga_downloads(controller.config.download_dir, title)
    except (UnsafeDownloadPathError, OSError) as error:
        logger.info("The download folder of %r is left alone: %s", title, error)
        return None


def cancel_downloads(controller: Any, title: str) -> int:
    """Cancel the queued and running chapters of ``title``; how many."""
    worker = getattr(controller, "worker", None)
    if worker is None:
        return 0
    tasks = getattr(worker, "active_tasks", None)
    if callable(tasks):
        tasks = tasks()
    prefix = f"{title}:"
    pending = [key for key in dict(tasks or {})
               if str(key).startswith(prefix) and worker.is_pending(key)]
    for key in pending:
        worker.cancel_download(key)
    return len(pending)


def _forget(controller: Any, title: str) -> None:
    state = controller.state
    state.remove_manga(title)
    state.remove_download_history(title)


def _move_files(controller: Any, title: str, purge: bool, trash: Any) -> str:
    folder = files_folder(controller, title)
    if folder is None:
        return KEPT
    try:
        trash.move_to_trash(folder)
    except OSError as error:
        logger.warning("The files of %r stay: %s", title, error)
        return REFUSED
    if not purge:
        # The copies are gone: the records would claim them.
        state = controller.state
        for chapter in list(state.get_downloaded_chapters(title) or []):
            state.remove_downloaded_chapter(title, chapter)
    return MOVED


def remove(controller: Any, title: str, *, purge: bool, delete_files: bool,
           trash: Any) -> tuple[Removal | None, str]:
    """Remove the series ``title``: ``(removal, "")``, or ``(None,
    problem)`` with the library unchanged."""
    config = controller.config
    old = config.get("manga", []) or []
    index = next((i for i, m in enumerate(old)
                  if isinstance(m, dict) and m.get("title") == title), None)
    if index is None:
        return None, GONE
    entry = old[index]
    cancelled = cancel_downloads(controller, title)
    try:
        config.set("manga", [*old[:index], *old[index + 1:]])
        config.save()
    except Exception as error:
        logger.warning("Could not remove %r from the library", title, exc_info=error)
        config.set("manga", old)
        return None, f"Could not save your library: {summarize_error(error)}"
    if purge:
        try:
            _forget(controller, title)
        except Exception:
            logger.exception("Could not delete the history of %r", title)
    files = KEPT
    if delete_files:
        try:
            files = _move_files(controller, title, purge, trash)
        except Exception:
            logger.exception("Could not move the files of %r", title)
    controller.events.publish("library_updated", {"title": title, "action": "remove"})
    return Removal(title, dict(entry), index, bool(purge), files, cancelled), ""


def removed_text(removal: Removal, trash_name: str) -> tuple[str, str]:
    """The toast after ``removal``: ``(text, kind)``."""
    title = removal.title
    if removal.files == MOVED:
        if removal.purged:
            return (f"Removed '{title}', its history and its files "
                    f"(now in the {trash_name}).", "success")
        return (f"Removed '{title}'. Its files are in the {trash_name}; "
                "its history was kept.", "success")
    if removal.files == REFUSED:
        first = (f"Removed '{title}' and the history saved under that title."
                 if removal.purged else f"Removed '{title}'. Its history was kept.")
        return (f"{first} Its files could not be moved to the {trash_name} and stay "
                "in your download folder.", "warning")
    if removal.purged:
        return (f"Removed '{title}' and the history saved under that title. "
                "Files were kept.", "success")
    return f"Removed '{title}'. Its history and files were kept.", "success"
