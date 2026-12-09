"""Removing a chapter after reading it (the widget reader's
``_remove_after_read``, ``_finish_pending_removal``,
``_process_removal_queue`` and the removal part of
``shutdown_page_loader``).

A chapter marked read in this visit is ``pending`` while it is open. When
the reader leaves it, it joins the queue; a repeating timer then moves
each queued chapter to the system trash at the first tick at which
nothing reads its file. Leaving never waits. A chapter opened again
before its turn goes back to ``pending``. At application close the queue
gets one shared deadline (``WAIT_S``); a chapter whose file is still in
use then is kept and the user is told. Nothing is removed at close when
the state could not be saved: the removal would be recorded nowhere.

A file is never deleted: the only removal is ``trash.move_to_trash``. A
trash that refuses keeps the file and the downloaded record and says so.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer

logger = logging.getLogger("memanga.gui.quick")

WAIT_S = 2.0  # at application close only
RETRY_MS = 250

Item = tuple[str, str, Path]


class Removals(QObject):
    """The finished chapters waiting to go to the trash."""

    def __init__(self, controller: Any, files: Any, parent: QObject | None = None, *,
                 is_open: Callable[[Path], bool] | None = None,
                 forget: Callable[[Path], None] | None = None,
                 trash: Any = None, timer: Any = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(parent)
        self._controller = controller
        self._files = files
        self._is_open = is_open or (lambda _path: False)
        self._forget = forget or (lambda _path: None)
        if trash is None:
            from ... import trash as trash_module
            trash = trash_module
        self._trash = trash
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(RETRY_MS)
        self._timer = timer
        self._timer.timeout.connect(self._on_tick)
        self._clock = clock
        self.pending: Item | None = None
        self.queue: list[Item] = []
        self._finished = False

    @property
    def waiting(self) -> bool:
        """Whether a finished chapter waits to go."""
        return self.pending is not None or bool(self.queue)

    # ── requests ────────────────────────────────────────────────────

    def mark(self, title: str, chapter: str, path: Path) -> None:
        """The open chapter was read: it goes once the reader leaves it."""
        if self._finished:
            return
        self.pending = (str(title), str(chapter), Path(path))

    def left(self, reopening: tuple[str, str] | None = None) -> None:
        """The reader left the open chapter (``reopening``: the chapter
        about to open, whose queued removal waits again). Removes
        nothing itself."""
        if self._finished:
            return
        pending, self.pending = self.pending, None
        if pending is not None and pending not in self.queue:
            self.queue.append(pending)
        if reopening is not None:
            wanted = (str(reopening[0]), str(reopening[1]))
            for item in list(self.queue):
                if (item[0], item[1]) == wanted:
                    self.queue.remove(item)
                    self.pending = item
        if self.queue and not self._timer.isActive():
            self._timer.start()

    def finish(self, *, saved: bool, wait_s: float = WAIT_S) -> None:
        """Application close (after the page workers stopped): with the
        state saved, every queued chapter waits for its file until one
        shared deadline and goes; one still in use is kept and the user
        is told. Unsaved: nothing goes. Runs once."""
        if self._finished:
            return
        if not saved:
            kept = len(self.queue) + (self.pending is not None)
            self._stop()
            if kept:
                logger.error("%d finished chapter(s) kept: the state could not be saved", kept)
            return
        self.left()
        self._finished = True
        self._timer.stop()
        deadline = self._clock() + max(0.0, float(wait_s))
        items, self.queue = list(self.queue), []
        for title, chapter, path in items:
            try:
                if self._files.wait_idle(max(0.0, deadline - self._clock()), path):
                    self._remove(title, chapter, path)
                else:
                    self._notify("error", f"Couldn't move {title} Chapter {chapter} to the "
                                          f"{self._trash.trash_name()} after reading: the file "
                                          "was still in use, so it was kept.")
            except Exception:
                logger.exception("Chapter %s of %s could not be removed after reading",
                                 chapter, title)

    # ── internals ───────────────────────────────────────────────────

    def _stop(self) -> None:
        self._finished = True
        self.pending = None
        self.queue = []
        self._timer.stop()

    def _on_tick(self) -> None:
        """Never blocks: a chapter whose file is in use waits for a later
        tick; one open again goes back to ``pending``."""
        try:
            for item in list(self.queue):
                title, chapter, path = item
                try:
                    if self._is_open(path):
                        self.queue.remove(item)
                        if self.pending is None:
                            self.pending = item
                        continue
                    if not self._files.wait_idle(0, path):
                        continue
                    self.queue.remove(item)
                    self._remove(title, chapter, path)
                except Exception:
                    if item in self.queue:
                        self.queue.remove(item)
                    logger.exception("Chapter %s of %s could not be removed after reading",
                                     chapter, title)
            if not self.queue:
                self._timer.stop()
        except Exception:
            logger.exception("The removals after reading failed")

    def _remove(self, title: str, chapter: str, path: Path) -> None:
        """Move the chapter's file or folder to the trash and drop it from
        the downloaded set, when the setting is still on. A file already
        gone counts as moved, without a notification."""
        controller = self._controller
        if getattr(controller.config, "reader_remove_after_read", False) is not True:
            return
        name = self._trash.trash_name()
        if path.exists() or path.is_symlink():
            try:
                location = self._trash.move_to_trash(path)
            except OSError as error:
                self._notify("error", f"Couldn't move {title} Chapter {chapter} to the {name} "
                                      f"after reading, so it was kept: {error}")
                return
            self._notify("system", f"Moved {title} Chapter {chapter} to the {name} after reading.",
                         f"Now in the {name} at: {location}" if location else None)
        self._forget(path)
        controller.state.remove_downloaded_chapter(title, chapter)
        controller.events.publish("chapter_removed", {"title": title, "chapter": chapter})

    def _notify(self, ntype: str, message: str, details: str | None = None) -> None:
        self._controller.notifier.add(ntype, message, details)
