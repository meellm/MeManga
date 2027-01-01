"""Editing a series: the draft an entry gives, why a new title cannot be
used, the entry an edit makes and its save, with the rename of the
series' state and download folder.

The entry shapes, the rename guards and the order of the save are the
widget edit form's (``pages/detail.py``, ``_save_edit``); a rename is also
refused while chapters of the series are queued or still running (a
cancelled one counts until it has stopped), which would split its files
between two folders. No Qt.
"""

from __future__ import annotations

import copy
import logging
from typing import Any

from ....chapters import chapter_value, format_chapter_value
from ....state import StateError
from . import add_series
from .errors import summarize_error
from .new_chapters import restate_chapter, stated_chapter

logger = logging.getLogger("memanga.gui.quick")

EMPTY_TITLE = "Title cannot be empty"
WAIT_FOR_DOWNLOADS = "Wait for this series' downloads to finish before renaming it."
GONE = "This series is no longer in your library."
STAYED_ONE = "Saved. 1 download stayed in the folder {}, because its new name is taken in {}."
STAYED = "Saved. {} downloads stayed in the folder {}, because their new names are taken in {}."
NOT_ALL_MOVED = "Saved, but not every download could be moved. Look in the folder {}."


def _address(source: Any) -> str:
    if isinstance(source, dict):
        return str(source.get("url") or "")
    return str(source or "")


def _delay(value: Any) -> int:
    try:
        days = int(value)
    except (TypeError, ValueError):
        return add_series.DEFAULT_DELAY
    return max(0, min(add_series.MAX_DELAY, days))


def draft_of(entry: dict) -> dict:
    """``{title, chapter, primary, backup_on, backup, delay}`` of ``entry``."""
    sources = entry.get("sources") or []
    if not isinstance(sources, list):
        sources = []
    primary = _address(sources[0]) if sources else str(entry.get("url") or "")
    backup = _address(sources[1]) if len(sources) > 1 else ""
    delay = entry.get("fallback_delay_days")
    stated = stated_chapter(entry)
    return {
        "title": str(entry.get("title") or ""),
        "chapter": "" if stated is None else format_chapter_value(stated),
        "primary": primary,
        "backup_on": len(sources) > 1,
        "backup": backup,
        "delay": add_series.DEFAULT_DELAY if delay is None else _delay(delay),
    }


def chapter_typed(draft: dict) -> float | None:
    """The number in the draft's chapter field; None when it is blank, 0
    or not a number (see :func:`chapter_unreadable`)."""
    return chapter_value(str(draft.get("chapter") or "").strip()) or None


def chapter_unreadable(draft: dict) -> bool:
    """Whether the chapter field holds something that is not a number."""
    text = str(draft.get("chapter") or "").strip()
    return bool(text) and chapter_value(text) is None


def _library(controller: Any) -> list:
    return [m for m in (controller.config.get("manga", []) or []) if isinstance(m, dict)]


def _work_pending(worker: Any, title: str) -> bool:
    """Whether the worker still has a chapter of ``title`` queued or
    running, a cancelled one that has not stopped included."""
    busy = getattr(worker, "has_unfinished_downloads", None)
    return bool(busy is not None and busy(title))


def title_problem(controller: Any, old_title: str, new_title: str) -> str:
    """Why the series ``old_title`` cannot be renamed to ``new_title``
    ("" when it can, or the title is unchanged)."""
    new = str(new_title or "").strip()
    if not new:
        return EMPTY_TITLE
    if new == old_title:
        return ""
    worker = getattr(controller, "worker", None)
    if worker is not None and _work_pending(worker, old_title):
        return WAIT_FOR_DOWNLOADS
    for entry in _library(controller):
        title = str(entry.get("title", ""))
        if title != old_title and title.lower() == new.lower():
            return f"'{new}' is already in your library"
    if controller.state.has_manga_history(new):
        return f"'{new}' still has history from an earlier manga"
    return add_series.title_problem(controller.config, new, "", ignore=old_title)


def apply_edit(entry: dict, draft: dict) -> dict:
    """The entry ``draft`` makes of ``entry`` (a new dict; ``entry`` is
    not changed)."""
    from ....downloader.sources import source_host

    edited = copy.deepcopy(entry)
    old_title = edited.get("title", "")
    title = str(draft.get("title") or "").strip()
    primary = str(draft.get("primary") or "").strip()
    backup = str(draft.get("backup") or "").strip() if draft.get("backup_on") else ""
    edited["title"] = title
    if primary:
        first = {"url": primary, "source": source_host(primary) or ""}
        if backup:
            edited.pop("source", None)
            edited.pop("url", None)
            edited["sources"] = [first, {"url": backup, "source": source_host(backup) or ""}]
        elif "sources" in edited:
            # An empty list gets its first source; a list has its first
            # replaced and is cut to it.
            edited["sources"] = [first]
        else:
            edited["source"] = first["source"]
            edited["url"] = primary
    if backup:
        edited["fallback_delay_days"] = _delay(draft.get("delay"))
    else:
        edited.pop("fallback_delay_days", None)
    if title != old_title and not edited.get("cover_url"):
        edited.pop("cover_lookup_failed", None)
    return edited


def rename_everywhere(controller: Any, old_title: str, new_title: str) -> str:
    """Move the series' state, then its downloaded files. Returns what to
    tell the user when files stayed behind; the rename is kept."""
    from ....downloader import _sanitize_filename, rename_manga_downloads

    controller.state.rename_manga(old_title, new_title)
    old_folder, new_folder = _sanitize_filename(old_title), _sanitize_filename(new_title)
    try:
        left = rename_manga_downloads(controller.config.download_dir, old_title, new_title)
    except Exception:
        logger.warning("Could not move the downloads of %r", old_title, exc_info=True)
        return NOT_ALL_MOVED.format(old_folder)
    if not left:
        return ""
    logger.warning("Not moved, because the new name is taken: %s", ", ".join(map(str, left)))
    if len(left) == 1:
        return STAYED_ONE.format(old_folder, new_folder)
    return STAYED.format(len(left), old_folder, new_folder)


def _put_back(config: Any, old: list) -> None:
    config.set("manga", old)
    try:
        config.save()
    except Exception:
        logger.warning("Could not save the library again", exc_info=True)


class NotSaved(Exception):
    """An edit that could not be finished; says why, for the dialog."""


def _move_state(controller: Any, entry: dict, edited: dict) -> str:
    """Bring the series' state and files in line with the ``edited`` entry:
    the chapter the user is on, then the title. Returns what to tell the
    user; :class:`NotSaved` leaves the state as it was."""
    state, old_title, new_title = controller.state, entry["title"], edited["title"]
    was, stated = stated_chapter(entry), stated_chapter(edited)
    put_chapter_back = None
    if stated != was:
        raised = was is not None and stated is not None and stated > was
        try:
            put_chapter_back = state.library.move_stated_chapter(old_title, stated, raised)
        except (StateError, OSError) as error:
            logger.warning("Could not change the chapter of %r", old_title, exc_info=error)
            raise NotSaved("The chapter you are on could not be changed: "
                           f"{summarize_error(error)}") from error
    if new_title == old_title:
        return ""
    try:
        return rename_everywhere(controller, old_title, new_title)
    except Exception as error:
        logger.warning("Could not rename %r", old_title, exc_info=error)
        if put_chapter_back is not None:
            try:
                put_chapter_back()
            except (StateError, OSError):
                logger.warning("Could not save the chapters of %r again", old_title,
                               exc_info=True)
        raise NotSaved(f"The series could not be renamed: {summarize_error(error)}") from error


def save(controller: Any, old_title: str, draft: dict) -> tuple[dict | None, str]:
    """Save ``draft`` over the series ``old_title``: ``(new entry, note)``,
    or ``(None, problem)`` with nothing changed. The note says which
    downloads a rename left behind, or is empty. A new primary address
    clears the series' pending-backup records."""
    from ... import tracker_texts
    from ....downloader.sources import manga_has_source
    from ...tracker_detail import is_auto, progress_facts

    config = controller.config
    state = controller.state
    old = config.get("manga", []) or []
    index = next((i for i, m in enumerate(old)
                  if isinstance(m, dict) and m.get("title") == old_title), None)
    if index is None:
        return None, GONE
    if str(draft.get("title") or "").strip() != old_title:
        worker = getattr(controller, "worker", None)
        if worker is not None and _work_pending(worker, old_title):
            return None, WAIT_FOR_DOWNLOADS
    entry = old[index]
    if (str(draft.get("primary") or "").strip() and not manga_has_source(entry)
            and is_auto(entry) and progress_facts(entry, state).baseline):
        try:
            state.library.ensure_download_baseline(old_title)
        except Exception as error:
            return None, tracker_texts.baseline_not_saved(type(error).__name__)
    edited = apply_edit(entry, draft)
    if "chapter" in draft and chapter_typed(draft) != stated_chapter(entry):
        restate_chapter(edited, chapter_typed(draft), [
            chapter.get("number") for chapter in state.get_available_chapters(old_title)])
    try:
        config.set("manga", [*old[:index], edited, *old[index + 1:]])
        config.save()
    except Exception as error:
        logger.warning("Could not save the edit of %r", old_title, exc_info=error)
        config.set("manga", old)
        return None, f"Could not save your library: {summarize_error(error)}"
    try:
        note = _move_state(controller, entry, edited)
    except NotSaved as error:
        _put_back(config, old)
        return None, str(error)
    if draft_of(edited)["primary"] != draft_of(entry)["primary"]:
        # The waits of the backup were for the old primary (as after a swap).
        try:
            state.clear_all_pending_backups(edited["title"])
        except Exception:
            logger.exception("Could not clear the backup waits of %r", edited["title"])
    return edited, note
