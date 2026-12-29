"""Opening a chapter: find its file, index its pages off the interface
thread, and say what the reader shows (the open state machine of the
widget reader's ``_load_chapter``, ``_on_chapter_indexed``,
``_show_opening_notice`` and ``_finish_open``).

A chapter whose index is done within the grace wait opens in the same call;
a slower one is ``opening`` and opens when the indexer reports back, with
"Opening chapter…" due once ``OPENING_NOTICE_MS`` have passed. Only the
chapter asked for last ever opens; leaving or shutting down waits for
nothing.

The place in the chapter: an open reads the saved one (``saved``); the
place is saved ``AUTOSAVE_MS`` after the user moved it (a throttle, never
restarted while it runs), and when the chapter is left, another opens or
the application closes. The window's place comes from ``position_source``
(a strip place, or a :class:`position.PagedPlace` in a paged layout).

The series' layout and reading options (``options``) are resolved when a
chapter of a series in the library opens.

Reading to the end marks the chapter read once per visit (``mark_read``,
the widget reader's ``_mark_current_read``); the previous and next
chapters are the downloaded ones next to it, and those read online
(``neighbour``, see chapters.py). With the setting on, a chapter read goes
to the trash once the reader left it (``removals``, see removal.py).

A chapter without a saved copy that can be read online (``online``, see
online.py), and never recorded as downloaded, opens at the first page that
arrives, with a place for every page: the ones still to come are
``pending`` (``page_arrived`` follows each), and the ones that never came
are ``never_arrived`` once the fetch is over (``pages_settled``). It is not
indexed: each page comes with its size. A saved copy always wins. Its
pages are fetched from the saved place's page on. Its place, its read
mark (not before every page is settled) and the trackers work as for a
saved chapter; it is never recorded as downloaded and never goes to the
removal queue.

A chapter file that is there but gives no page says it may be damaged
(``unreadable_text``); one that is not there says it may not have been
downloaded (``missing_text``); one that would read online says that the
network is down while it is. R (``retry``) opens a chapter that failed
to open again, and an open chapter on disk with a failed page whose file
changed since it was indexed (``chapter_signature``), at its place.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal

from .page_files import (KIND_IMAGE, ChapterIndexer, FilesInUse, IndexJob, PageRef,
                         index_chapter)
from ...tracker_texts import LABELS, PROVIDERS
from . import artifact
from .chapters import Order, sort_key
from .credit import chapter_credit
from .online import OnlineReading
from .options import BUILT_INS, resolve
from .position import PagedPlace, Saved, read_saved, record_for, record_for_view
from .removal import Removals
from .retired import retire
from .unreadable import chapter_signature, keep_unreadable

logger = logging.getLogger("memanga.gui.quick")

# A chapter indexed within OPEN_GRACE_MS opens in the same call; a slower
# one says "Opening chapter…" once OPENING_NOTICE_MS have passed. A chapter
# entered from another page does not wait at all.
OPEN_GRACE_MS = 50
OPENING_NOTICE_MS = 150
ENTER_GRACE_MS = 0
# The place is saved this long after the user's first unsaved move.
AUTOSAVE_MS = 2000

IDLE, OPENING, OPEN, FAILED = "idle", "opening", "open", "failed"

NOT_IN_LIBRARY = "This series is not in the library."
UNAVAILABLE = ("This chapter is unavailable at the scanlation group's request. "
               "Recheck the series for current chapters.")
ONLINE_EMPTY = "This chapter could not be opened online."


def missing_text(chapter: str, folder: Path) -> str:
    return (f"Could not load chapter {chapter} images.\n\n"
            f"Looked in: {folder}\n"
            f"The file may not have been downloaded yet.")


def unreadable_text(chapter: str, path: Path) -> str:
    """The chapter's file is there but no page could be read from it."""
    return (f"Chapter {chapter} could not be read.\n\n"
            f"File: {path}\n"
            f"The file may be damaged. Download it again to replace it.")


class ReaderSession(QObject):
    """The chapter the reader shows. Its attributes are set before
    ``changed``, which is emitted once per transition."""

    changed = Signal()
    position_saved = Signal()  # a save wrote (or cleared) the place
    page_arrived = Signal(int)  # pages[index] can be shown now
    # No page is pending any more; the text says why some never arrived ("").
    pages_settled = Signal(str)

    def __init__(self, controller: Any = None, parent: QObject | None = None, *,
                 files: FilesInUse | None = None,
                 indexer: ChapterIndexer | None = None,
                 autosave_timer: Any = None, removal_timer: Any = None,
                 read_online: Any = None, online_defer: Any = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self.state = IDLE
        self.notice = False
        self.title = ""
        self.chapter = ""
        self.pages: list[PageRef] = []
        # Of a chapter read online: the pages still to come, and the ones
        # the fetch ended without. Both empty for a chapter on disk.
        self.pending: set[int] = set()
        self.never_arrived: set[int] = set()
        self.artifact_path: Path | None = None
        self._artifact_folder = False
        # The chapter's file as it was when indexed (chapter_signature).
        self._signature: tuple | None = None
        # (serial, record): the place an open of that serial starts at
        # instead of the saved one (R reading a changed file again).
        self._held: tuple[int, dict | None] | None = None
        self.credit = ""
        self.failure = ""
        # Read online (no saved copy), and from which source.
        self.online = False
        self.online_source = ""
        # The pages of an online open so far, as (current, total).
        self.loading: tuple[int, int] | None = None
        self._online = OnlineReading(read_online, defer=online_defer)
        self.serial = 0
        # The place saved for the open chapter (None: its start).
        self.saved: Saved | None = None
        # Set once the chapter was marked read in this visit: its place is
        # not saved again.
        self.read_marked = False
        # The trackers the read chapter is being sent to (display names),
        # when marking it queued an update.
        self.syncing: list[str] = []
        # The layout ("mode") and reading options of the open series.
        self.options = dict(BUILT_INS)
        # Returns the window's place (see position_source above), or None.
        self.position_source: Callable[[], tuple | None] | None = None
        self._series = ""
        self._manga: dict | None = None
        self._order = Order()
        self.files = files if files is not None else FilesInUse()
        self.removals = Removals(controller, self.files, self, is_open=self._holds,
                                 forget=self._forget, timer=removal_timer)
        # An indexer made here is retired on shutdown (see retired.py).
        self._owns_indexer = indexer is None
        self._indexer = indexer if indexer is not None else ChapterIndexer(self.files, parent=self)
        self._indexer.indexed.connect(self._on_indexed)
        self._job: IndexJob | None = None
        self._unavailable = False
        self._closed = False
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self._on_notice_timeout)
        if autosave_timer is None:
            autosave_timer = QTimer(self)
            autosave_timer.setSingleShot(True)
            autosave_timer.setInterval(AUTOSAVE_MS)
        self._autosave_timer = autosave_timer
        self._autosave_timer.timeout.connect(self._on_autosave)

    # ── requests ────────────────────────────────────────────────────

    def open(self, manga: dict | None, title: str, chapter: str, *,
             entering: bool) -> None:
        """Open ``chapter`` of ``manga`` (its library entry; None when the
        series is not in the library). ``entering``: from another page."""
        if self._closed:
            return
        self._leave_chapter()
        self.serial += 1
        self.saved = None
        self.read_marked = False
        self.syncing = []
        series = str(manga.get("title", "")) if manga is not None else ""
        # The finished chapter left goes; this one, if queued, waits again.
        self.removals.left(reopening=(series, str(chapter)))
        if series != self._series:
            self._order.reset()
        self._series = series
        self._manga = manga
        self.options = dict(BUILT_INS)
        self._notice_timer.stop()
        self._indexer.cancel()
        self._job = None
        self._no_pages()
        self.artifact_path = None
        self._signature = None
        self._drop_online()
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
        self.options = resolve(controller.config, self._series)
        credit = chapter_credit(manga, self.chapter, controller.state, controller.config)
        self.credit = credit.text
        self._unavailable = credit.unavailable
        if credit.unavailable:
            self._finish([])
            return
        download_dir = controller.config.download_dir
        resolved = (None if download_dir is None else
                    artifact.resolve(Path(download_dir), manga.get("title", ""), self.chapter,
                                     **artifact.known_for(controller.config, controller.state,
                                                          manga, self.chapter)))
        if resolved is None:
            # A chapter recorded as downloaded whose file is gone says so;
            # reading online is for chapters never downloaded.
            if self._recorded(self.chapter) or not self._open_online(manga):
                self._finish([])
            return
        path, is_folder = resolved
        self._index(path, is_folder, ENTER_GRACE_MS if entering else OPEN_GRACE_MS)

    def _index(self, path: Path, is_folder: bool, grace: int) -> None:
        """Index the chapter at ``path``; it opens within ``grace`` ms or
        when the indexer reports back."""
        self.artifact_path = path
        self._artifact_folder = is_folder
        # Taken before the index: a change while it runs shows later.
        self._signature = chapter_signature(path, is_folder)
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
        if job.done.wait(max(0, grace) / 1000) and job.pages is not None:
            self._finish(job.pages)
            return
        if self.state != OPENING:
            self.state = OPENING
            self.changed.emit()

    def _recorded(self, chapter: str) -> bool:
        """Whether the state records ``chapter`` of the open series as
        downloaded (then it never reads online, its file gone or not)."""
        controller = self._controller
        return bool(controller is not None and self._series
                    and controller.state.is_chapter_downloaded(self._series, str(chapter)))

    def _open_online(self, manga: dict) -> bool:
        """Ask the seam for the chapter when it reads online: the session is
        opening until its first page, or a refusal, arrives (offline: that
        the network is down)."""
        entry = self._online.entry(self._controller.state, self._series, self.chapter)
        if not self._online.offered(manga, entry):
            return False
        self.online = True
        self.online_source = self._online.source(manga, entry)
        self.state = OPENING
        self._notice_timer.start(OPENING_NOTICE_MS)
        self.changed.emit()
        serial = self.serial
        self._online.start(manga, entry, lambda _folder: self._on_online_done(serial),
                           lambda text: self._on_online_failed(serial, text),
                           lambda current, total: self._on_online_progress(serial, current,
                                                                           total),
                           page=lambda *page: self._on_online_page(serial, *page),
                           ended=lambda text: self._on_online_ended(serial, text),
                           first=self._first_page())
        return True

    def _first_page(self) -> int:
        """The page of the saved place, fetched first; 0 without one (an
        older record has only a ratio) or when the state cannot say."""
        try:
            record = self._saved_record(self._held)
        except Exception:
            logger.debug("No saved place for chapter %s", self.chapter, exc_info=True)
            return 0
        index = record.get("page_index") if isinstance(record, dict) else None
        return index if type(index) is int and index >= 0 else 0

    def _on_online_progress(self, serial: int, current: int, total: int) -> None:
        if (serial == self.serial and not self._closed and self.state == OPENING
                and total > 0):
            self.loading = (min(current, total), total)
            self.changed.emit()

    def _on_online_page(self, serial: int, index: int, total: int, path: Path, width: int,
                        height: int) -> None:
        """A page can be shown: the first one opens the chapter, with
        stand-ins for the others; each later one takes its place."""
        if serial != self.serial or self._closed:
            return
        page = PageRef(path, KIND_IMAGE, width=width, height=height)
        if self.state == OPENING:
            if not 0 <= index < total:
                return
            self._notice_timer.stop()
            self.notice = False
            folder = path.parent
            self.pages = [PageRef(folder / f"page_{i:03d}", KIND_IMAGE) for i in range(total)]
            self.pages[index] = page
            self.pending = set(range(total)) - {index}
            self.artifact_path = folder
            self._artifact_folder = True
            self._read_saved()
            self.state = OPEN
            self.changed.emit()
        elif self.state == OPEN and index in self.pending:
            self.pages[index] = page
            self.pending.discard(index)
            self.page_arrived.emit(index)

    def _on_online_done(self, serial: int) -> None:
        """Every page was given."""
        if serial != self.serial or self._closed:
            return
        if self.state == OPENING:
            self._finish([])  # an answer without a page
        else:
            self._settle_pages("")

    def _on_online_ended(self, serial: int, text: str) -> None:
        """The fetch broke off after a page: what came stays."""
        if serial == self.serial and not self._closed:
            self._settle_pages(text)

    def _settle_pages(self, text: str) -> None:
        if self.state != OPEN:
            return
        self.never_arrived, self.pending = self.pending, set()
        self.pages_settled.emit(text)

    def _on_online_failed(self, serial: int, text: str) -> None:
        if serial == self.serial and not self._closed and self.state == OPENING:
            self._notice_timer.stop()
            self.notice = False
            self._fail(text)

    def _drop_online(self) -> None:
        """No online open is pending and its folder goes."""
        self._online.cancel()
        self._online.let_go(now=self._closed)
        self.online = False
        self.online_source = ""
        self.loading = None

    @property
    def retryable(self) -> bool:
        """Whether R would open the chapter that failed to open again."""
        return (self.state == FAILED and not self._closed and self._manga is not None
                and not self._unavailable)

    def retry(self, failed_pages: bool = False) -> bool:
        """R and a page's Retry. Opens again: a chapter that failed to open
        (online: asked again; on disk: looked for and indexed again, its
        file may be there now); an online one whose pages did not all
        arrive, at its place; one on disk with ``failed_pages`` whose file
        changed since it was indexed, at its place (its pages may have
        other names now); a place held for an open that failed is kept for
        the next try. False otherwise, then the window's page retry runs,
        and for an online one that could not open now (it keeps the pages
        it has)."""
        if self._closed:
            return False
        if self.state == FAILED:
            if not self.retryable:
                return False
            if self._held is not None and self._held[0] == self.serial:
                self._held = (self.serial + 1, self._held[1])
        elif self.state != OPEN:
            return False
        elif self.online:
            if not self.never_arrived or not (self._recorded(self.chapter)
                                              or self.reads_online(self.chapter)):
                return False
            self._hold_place()
        elif (not failed_pages or self.artifact_path is None
              or chapter_signature(self.artifact_path, self._artifact_folder)
              == self._signature):
            return False
        else:
            self._hold_place()
            logger.info("Chapter %s changed on disk; opening it again", self.chapter)
        self.open(self._manga, self.title, self.chapter, entering=False)
        return True

    def reads_online(self, chapter: str) -> bool:
        """Whether ``chapter`` of the open series would open online."""
        controller = self._controller
        if controller is None or not self._series or self._online.seam is None:
            return False
        if self._recorded(str(chapter)):
            return False
        entry = self._online.entry(controller.state, self._series, str(chapter))
        return self._online.can_read(self._manga, entry)

    @property
    def read_online(self) -> Any:
        """The online reading seam (None: nothing reads online)."""
        return self._online.seam

    def leave(self) -> None:
        """The reader is left: the place is saved and nothing still opening
        opens."""
        self._leave_chapter()
        self.removals.left()
        self._order.reset()
        was = (self.state, self.notice, bool(self.pages))
        self._stop()
        if was != (IDLE, False, False):
            self.changed.emit()
        self._drop_online()

    def shutdown(self) -> None:
        """Application close: the place is saved, then nothing opens after
        this; no worker is waited for. The indexer is retired: a worker
        still finishing an emit never meets a deleted object."""
        if not self._closed:
            self._leave_chapter()
        self.removals.left()
        self._closed = True
        self._stop()
        self._drop_online()
        self._indexer.shutdown()
        if self._owns_indexer:
            self._owns_indexer = False
            retire(self._indexer, self._indexer.indexed, self._on_indexed)

    def save_position(self) -> None:
        """Write the open chapter's place (clear it at the start). Nothing
        for a chapter without pages or read in this visit, without a place,
        or while the saved place is still being restored (never left)."""
        if (self.state != OPEN or not self.pages or self.read_marked or not self._series
                or self._controller is None):
            return
        known, record = self._place_record()
        if not known:
            return
        state = self._controller.state
        if record is None:
            state.clear_reader_position(self._series, self.chapter)
        else:
            state.set_reader_position(self._series, self.chapter, **record)
        self.position_saved.emit()

    def note_position_change(self) -> None:
        """The user moved the place: save it within AUTOSAVE_MS of the first
        unsaved move (the timer is not restarted while it runs)."""
        if (self.read_marked or not self.pages or self._closed
                or self._autosave_timer.isActive()):
            return
        self._autosave_timer.start()

    def neighbour(self, direction: int) -> str | None:
        """The downloaded chapter after (``direction`` > 0) or before the
        open one; None without a series or at that end."""
        if not self._series or not self.chapter or self._controller is None:
            return None
        state = self._controller.state
        downloaded = [str(c) for c in state.get_downloaded_chapters(self._series) or []]
        online = self._online.readable(state, self._manga, self._series, set(downloaded))
        hidden = state.get_hidden_chapters(self._series)
        chapters = [c for c in downloaded if c not in hidden] + online
        return self._order.neighbour(direction, chapters, self.chapter)

    def has_later(self) -> bool:
        """Whether the series has a chapter numbered above the open one
        (downloaded or not)."""
        current = sort_key(self.chapter)
        if not self._series or current is None or self._controller is None:
            return False
        available = self._controller.state.get_listed_chapters(self._series)
        for entry in available or []:
            number = sort_key(entry.get("number")) if isinstance(entry, dict) else None
            if number is not None and number > current:
                return True
        return False

    def mark_read(self) -> bool:
        """Mark the open chapter read: once per visit, and not while pages
        are pending. The trackers get it only when it is newly read; its
        place is cleared and ``chapter_read`` is published. Returns whether
        it was marked now."""
        if (self.read_marked or self.pending or not self._series or not self.chapter
                or self._controller is None):
            return False
        self.read_marked = True
        # A pending autosave must not bring back the place cleared below.
        self._autosave_timer.stop()
        controller = self._controller
        state = controller.state
        newly = state.mark_chapter_read(self._series, self.chapter)
        trackers = getattr(controller, "trackers", None)
        if newly and trackers is not None:
            queued = trackers.chapter_finished(self._series, [self.chapter])
            self.syncing = self._linked_names() if queued else []
        state.clear_reader_position(self._series, self.chapter)
        # Also for a chapter read before (as the widget reader did).
        if (getattr(controller.config, "reader_remove_after_read", False) is True
                and self.artifact_path is not None and not self.online):
            self.removals.mark(self._series, self.chapter, self.artifact_path)
        events = getattr(controller, "events", None)
        if events is not None:
            events.publish("chapter_read", {"title": self._series, "chapter": self.chapter})
        return True

    @property
    def manga(self) -> dict | None:
        """The open series' library entry (None outside the library)."""
        return self._manga

    # ── internals ───────────────────────────────────────────────────

    def _holds(self, path: Path) -> bool:
        """Whether the reader has ``path`` open or opening."""
        return self.state in (OPEN, OPENING) and self.artifact_path == path

    def _forget(self, path: Path) -> None:
        """The chapter at ``path`` went to the trash."""
        if self.artifact_path == path:
            self.artifact_path = None

    def _place_record(self) -> tuple[bool, dict | None]:
        """(known, record) of the window's place: ``known`` False without
        a place or while the saved one is still being restored; ``record``
        None at the chapter's start."""
        if self.position_source is None:
            return False, None
        place = self.position_source()
        if place is None:
            return False, None
        if isinstance(place, PagedPlace):
            return True, record_for_view(place.mode, place.views, place.current_page,
                                         len(self.pages))
        anchor, y, maximum, restoring = place
        if restoring:
            return False, None
        return True, record_for(anchor, y, maximum, len(self.pages))

    def _hold_place(self) -> None:
        """The next open starts where the window is now, also when the
        chapter was read in this visit (its saved place is cleared)."""
        known, record = self._place_record()
        self._held = (self.serial + 1, record) if known else None

    def _linked_names(self) -> list[str]:
        links = (self._manga or {}).get("trackers")
        if not isinstance(links, dict):
            return []
        return [LABELS[provider] for provider in PROVIDERS if links.get(provider)]

    def _leave_chapter(self) -> None:
        """Before the open chapter is left, replaced or closed: no autosave
        is due any more, and its place is saved now."""
        self._autosave_timer.stop()
        try:
            self.save_position()
        except Exception:
            logger.exception("The reading position of chapter %s could not be saved",
                             self.chapter)

    def _on_autosave(self) -> None:
        try:
            if not self._closed and not self.read_marked and self.pages:
                self.save_position()
        except Exception:
            logger.exception("The reading position of chapter %s could not be saved",
                             self.chapter)

    def _no_pages(self) -> None:
        self.pages = []
        self.pending = set()
        self.never_arrived = set()

    def _saved_record(self, held: tuple[int, dict | None] | None) -> dict | None:
        """The record of the chapter being opened: ``held`` when it is held
        for this open, else the state's."""
        if held is not None and held[0] == self.serial:
            return held[1]
        return self._controller.state.get_reader_position(self._series, self.chapter)

    def _read_saved(self) -> None:
        """The place saved for the chapter being opened, in its pages (the
        place held for this open, if any, is used up)."""
        held, self._held = self._held, None
        if self.pages and self._series:
            self.saved = read_saved(self._saved_record(held), len(self.pages))

    def _stop(self) -> None:
        self._notice_timer.stop()
        self._indexer.cancel()
        self._job = None
        self.state = IDLE
        self.notice = False
        self._no_pages()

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
        # A page the indexer could not read keeps its place (a failure).
        self.pages = keep_unreadable(pages, self.artifact_path, self._artifact_folder)
        self._read_saved()
        if not self.pages:
            self.state = FAILED
            if self._unavailable:
                self.failure = UNAVAILABLE
            elif self.online:
                self.failure = ONLINE_EMPTY
            elif self.artifact_path is not None and self.artifact_path.exists():
                self.failure = unreadable_text(self.chapter, self.artifact_path)
            else:
                download_dir = self._controller.config.download_dir
                self.failure = missing_text(self.chapter,
                                            artifact.looked_in(download_dir, self.title))
        else:
            self.state = OPEN
        self.changed.emit()
