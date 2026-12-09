"""Removing a series from the library: its downloads are cancelled, the
library is written without it, and by choice its history is deleted and
its download folder moved to the system trash.

The rule is the widget removal's (``components/remove_manga_modal.py``):
read progress and download history are kept unless asked. Files are
never deleted: the only file operation is ``trash.move_to_trash`` on the
series' own managed folder, and a trash that refuses keeps the files
without undoing the removal. The trash module is passed in. No Qt.

With ``defer`` the series only leaves the library: the chosen deletions
wait in the :class:`Removal` until :func:`finish` (the undo offer ended),
and :func:`restore` puts the entry back until then.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .errors import summarize_error

logger = logging.getLogger("memanga.gui.quick")

GONE = "This series is no longer in your library."
KEPT, MOVED, REFUSED = "kept", "moved", "refused"


@dataclass(frozen=True)
class Removal:
    """What a removal did; ``entry`` and ``index`` put the series back.
    ``pending_purge`` and ``pending_files``: deletions waiting for
    :func:`finish`."""

    title: str
    entry: dict
    index: int
    purged: bool
    files: str  # "kept", "moved" or "refused"
    cancelled: int
    pending_purge: bool = False
    pending_files: bool = False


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
           trash: Any, defer: bool = False) -> tuple[Removal | None, str]:
    """Remove the series ``title``: ``(removal, "")``, or ``(None,
    problem)`` with the library unchanged. ``defer``: the history and the
    files wait for :func:`finish`."""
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
    if defer:
        controller.events.publish("library_updated", {"title": title, "action": "remove"})
        return Removal(title, dict(entry), index, False, KEPT, cancelled,
                       bool(purge), bool(delete_files)), ""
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


def _in_library(controller: Any, title: str) -> bool:
    """Whether a series titled ``title`` (any case) is in the library."""
    folded = title.casefold()
    return any(isinstance(m, dict) and str(m.get("title") or "").casefold() == folded
               for m in controller.config.get("manga", []) or [])


def finish(controller: Any, removal: Removal, trash: Any) -> Removal:
    """Carry out the deletions ``removal`` held back; the removal as done.
    Nothing when a series with that title is in the library again."""
    title = removal.title
    if _in_library(controller, title):
        return replace(removal, pending_purge=False, pending_files=False)
    purged, files = False, KEPT
    if removal.pending_purge:
        try:
            _forget(controller, title)
            purged = True
        except Exception:
            logger.exception("Could not delete the history of %r", title)
    if removal.pending_files:
        try:
            files = _move_files(controller, title, purged, trash)
        except Exception:
            logger.exception("Could not move the files of %r", title)
    return replace(removal, purged=purged, files=files, pending_purge=False,
                   pending_files=False)


def restore(controller: Any, removal: Removal) -> tuple[str, str]:
    """Put the removed series back at its place: the toast ``(text,
    kind)``. Nothing was deleted yet, so history, progress and files are
    as they were."""
    title = removal.title
    if _in_library(controller, title):
        return f"'{title}' is already in your library again.", "warning"
    config = controller.config
    old = list(config.get("manga", []) or [])
    index = min(removal.index, len(old))
    try:
        config.set("manga", [*old[:index], dict(removal.entry), *old[index:]])
        config.save()
    except Exception as error:
        logger.warning("Could not put %r back in the library", title, exc_info=error)
        config.set("manga", old)
        return f"Could not save your library: {summarize_error(error)}", "error"
    controller.events.publish("library_updated", {"title": title, "action": "add"})
    text = f"Restored '{title}'."
    if removal.cancelled > 0:
        text += " Its cancelled downloads were not restarted."
    return text, "success"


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
