"""Opening a chapter: find its file, index its pages off the interface
thread, and say what the reader shows (the open state machine of the
widget reader's ``_load_chapter``, ``_on_chapter_indexed``,
``_show_opening_notice`` and ``_finish_open``).

A chapter whose index is done within the grace wait opens in the same call;
a slower one is ``opening`` and opens when the indexer reports back, with
"Opening chapter…" due once ``OPENING_NOTICE_MS`` have passed. Only the
chapter asked for last ever opens; leaving or shutting down waits for
nothing.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from ...pages.reader_pages import ChapterIndexer, FilesInUse, IndexJob, PageRef, index_chapter
from . import artifact
from .credit import chapter_credit

logger = logging.getLogger("memanga.gui.quick")

# A chapter indexed within OPEN_GRACE_MS opens in the same call; a slower
# one says "Opening chapter…" once OPENING_NOTICE_MS have passed. A chapter
# entered from another page does not wait at all.
OPEN_GRACE_MS = 50
OPENING_NOTICE_MS = 150
ENTER_GRACE_MS = 0

IDLE, OPENING, OPEN, FAILED = "idle", "opening", "open", "failed"

NOT_IN_LIBRARY = "This series is not in the library."
UNAVAILABLE = ("This chapter is unavailable at the scanlation group's request. "
               "Recheck the series for current chapters.")


def missing_text(chapter: str, folder: Path) -> str:
    return (f"Could not load chapter {chapter} images.\n\n"
            f"Looked in: {folder}\n"
            f"The file may not have been downloaded yet.")


class ReaderSession(QObject):
    """The chapter the reader shows. Its attributes are set before
    ``changed``, which is emitted once per transition."""

    changed = Signal()

    def __init__(self, controller: Any = None, parent: QObject | None = None, *,
                 files: FilesInUse | None = None,
                 indexer: ChapterIndexer | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self.state = IDLE
        self.notice = False
        self.title = ""
        self.chapter = ""
        self.pages: list[PageRef] = []
        self.artifact_path: Path | None = None
        self.credit = ""
        self.failure = ""
        self.serial = 0
        self.files = files if files is not None else FilesInUse()
        self._indexer = indexer if indexer is not None else ChapterIndexer(self.files, parent=self)
        self._indexer.indexed.connect(self._on_indexed)
        self._job: IndexJob | None = None
        self._unavailable = False
        self._closed = False
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self._on_notice_timeout)

    # ── requests ────────────────────────────────────────────────────

    def open(self, manga: dict | None, title: str, chapter: str, *,
             entering: bool) -> None:
        """Open ``chapter`` of ``manga`` (its library entry; None when the
        series is not in the library). ``entering``: from another page."""
        if self._closed:
            return
        self.serial += 1
        self._notice_timer.stop()
        self._indexer.cancel()
        self._job = None
        self.pages = []
        self.artifact_path = None
        self.notice = False
        self.failure = ""
        self._unavailable = False
        self.title = str(title)
        self.chapter = str(chapter)
        self.credit = ""
        if manga is None:
            self._fail(NOT_IN_LIBRARY)
            return
        controller = self._controller
        credit = chapter_credit(manga, self.chapter, controller.state, controller.config)
        self.credit = credit.text
        self._unavailable = credit.unavailable
        if credit.unavailable:
            self._finish([])
            return
        download_dir = controller.config.download_dir
        resolved = (None if download_dir is None else
                    artifact.resolve(Path(download_dir), manga.get("title", ""), self.chapter))
        if resolved is None:
            self._finish([])
            return
        path, is_folder = resolved
        self.artifact_path = path
        try:
            job = self._indexer.request(path, is_folder)
        except RuntimeError as error:
            # The pool refused the job: index here, as before.
            logger.warning("Couldn't index chapter %s off the UI thread (%s); "
                           "indexing it in place", path, error)
            self._finish(index_chapter(path, is_folder))
            return
        if job is None:
            return  # shutting down: nothing opens
        self._job = job
        # The notice is due OPENING_NOTICE_MS after the open began, so its
        # timer runs through the grace wait.
        self._notice_timer.start(OPENING_NOTICE_MS)
        # Only an Event wait: the worker needs nothing from this thread.
        grace = ENTER_GRACE_MS if entering else OPEN_GRACE_MS
        if job.done.wait(max(0, grace) / 1000) and job.pages is not None:
            self._finish(job.pages)
            return
        self.state = OPENING
        self.changed.emit()

    def leave(self) -> None:
        """The reader is left: nothing still opening opens."""
        was = (self.state, self.notice, bool(self.pages))
        self._stop()
        if was != (IDLE, False, False):
            self.changed.emit()

    def shutdown(self) -> None:
        """Application close: nothing opens after this; no worker is
        waited for."""
        self._closed = True
        self._stop()
        self._indexer.shutdown()

    # ── internals ───────────────────────────────────────────────────

    def _stop(self) -> None:
        self._notice_timer.stop()
        self._indexer.cancel()
        self._job = None
        self.state = IDLE
        self.notice = False
        self.pages = []

    def _on_indexed(self, token: int) -> None:
        """The index job of the chapter being opened is done (queued from
        its worker). Any other result changes nothing."""
        try:
            job = self._job
            if (job is None or job.token != token or token != self._indexer.token
                    or self.state != OPENING or job.pages is None):
                return
            self._finish(job.pages)
        except Exception:
            logger.exception("Opening chapter %s failed", self.chapter)

    def _on_notice_timeout(self) -> None:
        try:
            if self.state == OPENING and not self.notice:
                self.notice = True
                self.changed.emit()
        except Exception:
            logger.exception("The opening notice failed")

    def _fail(self, text: str) -> None:
        self.state = FAILED
        self.failure = text
        self.changed.emit()

    def _finish(self, pages: list[PageRef]) -> None:
        self._notice_timer.stop()
        self._job = None
        self.notice = False
        self.pages = list(pages)
        if not self.pages:
            self.state = FAILED
            if self._unavailable:
                self.failure = UNAVAILABLE
            else:
                download_dir = self._controller.config.download_dir
                self.failure = missing_text(self.chapter,
                                            artifact.looked_in(download_dir, self.title))
        else:
            self.state = OPEN
        self.changed.emit()
