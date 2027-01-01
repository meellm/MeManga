"""The reader view-model's chapter ends: the read rule, the panels'
values, the strip's arming notice and changing the chapter (N, P, the
panels' buttons and a second key press at an edge); and the reading
progress, written once the chapter asked for has opened.

The read rule (the widget reader's ``_on_scroll``, ``_forward_at_end``,
``_mark_read_if_unscrollable`` and ``_go_to_view``): in the strip, the
user's scroll that advances to the last page's bottom marks the chapter
read, and so does a forward key or wheel step with it on screen; a
paged turn that arrives on the view holding the last page marks it; a
chapter that fits the view (one paged view) is marked just after it is
first laid out. The reader's own moves (a restored place, a zoom, a
layout switch) never mark, and nothing does while pages of a chapter read
online are still to come.

With the settings on, an opened chapter asks for the next one
(``reader/prefetch.py``) once it is on screen, and the chapters read in
this visit go to the trash when the reader closes (the session's
``removals``; see ``_finish_removals``).

A mixin of :class:`reader.ReaderViewModel`, which holds ``_window``,
``_session``, ``_controller``, ``_nav``, ``_notice``, ``_turning``,
``_inputs``, ``_handed``, ``_base`` and ``_clock`` and provides
``_refresh`` and ``_is_open``. ``_hand_pages`` gives an opened
chapter's pages to the window.
"""

from __future__ import annotations

import logging
from typing import Any

from ..core.controller import QUIT_SAVE_S
from ..reader import options as reader_options
from ..reader.online import READS_ONLINE
from ..reader.prefetch import Prefetch
from ..reader.session import FAILED, OPEN, OPENING
from ..reader.turning import ARM_WINDOW_S, Book

logger = logging.getLogger("memanga.gui.quick")

NO_NEXT_TEXT = "The next chapter is not downloaded"
CAUGHT_UP_TEXT = "You are caught up"
# The controller events after which the neighbour chapters are found again:
# of the open series, and (whether a chapter can be read online) of any.
CHAPTER_EVENTS = ("download_complete", "chapter_removed")
ELIGIBILITY_EVENTS = ("network_online", "network_offline", "read_online_changed")


class ChapterBook(Book):
    """The open chapter as the turns see it (see ``turning.Book``)."""

    def __init__(self, vm: Any) -> None:
        self._vm = vm

    def read(self) -> bool:
        return bool(getattr(self._vm._session, "read_marked", False))

    def finish(self) -> None:
        self._vm._finish_view()

    def forward_at_end(self) -> None:
        self._vm._forward_at_end()

    def neighbour(self, direction: int) -> str | None:
        return self._vm._neighbour(direction)

    def cross(self, direction: int) -> None:
        self._vm._cross(direction)

    def arm(self, chapter: str) -> None:
        self._vm._arm(chapter)

    def disarm(self) -> None:
        self._vm._hide_arming()

    def now(self) -> float:
        return self._vm._clock()


class ReaderChaptersMixin:
    """Marking read, the chapter panels and the neighbour chapters."""

    def _chapters_init(self, defer=None) -> None:
        """``defer(fn)`` calls ``fn`` on the next turn of the event loop
        (None: the view-model's ``_next_turn`` timer)."""
        # The furthest scroll position the strip reached (the read rule).
        self._furthest = 0.0
        self._arming_text = ""
        # (serial, previous, next, a later chapter exists) of the open
        # chapter; None: to be found again.
        self._near: tuple | None = None
        # The serial whose "fits the view" check is due (after its first
        # layout) and the one it was made for.
        self._fits_due: int | None = None
        # (title, chapter) asked for and not opened yet: its reading
        # progress is written when it opens.
        self._progress_due: tuple[str, str] | None = None
        self._deferred: list = []
        self._defer = defer if defer is not None else self._defer_to_next_turn
        self._prefetch = Prefetch(self._controller) if self._controller is not None else None
        # One bound method each: the bus unsubscribes by identity.
        self._chapters_handler = self._on_chapters_event
        self._check_handler = self._on_check_complete
        self._eligibility_handler = self._on_eligibility_event
        events = getattr(self._controller, "events", None)
        if events is not None:
            for event in CHAPTER_EVENTS:
                events.subscribe(event, self._chapters_handler)
            for event in ELIGIBILITY_EVENTS:
                events.subscribe(event, self._eligibility_handler)
            events.subscribe("check_complete", self._check_handler)

    def _chapters_close(self) -> None:
        events = getattr(self._controller, "events", None)
        if events is not None:
            for event in CHAPTER_EVENTS:
                events.unsubscribe(event, self._chapters_handler)
            for event in ELIGIBILITY_EVENTS:
                events.unsubscribe(event, self._eligibility_handler)
            events.unsubscribe("check_complete", self._check_handler)

    def _defer_to_next_turn(self, fn) -> None:
        self._deferred.append(fn)
        self._next_turn.start()

    def _run_deferred(self) -> None:
        """The ``_next_turn`` timer: the calls deferred since."""
        calls, self._deferred = self._deferred, []
        for fn in calls:
            try:
                fn()
            except Exception:
                logger.exception("The reader's deferred call failed")

    def _finish_removals(self, left_unsaved: bool = False) -> None:
        """Close, after the session and the window shut down: the chapters
        read go to the trash once the state is saved (none when it cannot
        be, or when the user closed without saving it: the removal would
        be recorded nowhere). The controller's final save records them."""
        controller = self._controller
        removals = getattr(self._session, "removals", None)
        if controller is None or removals is None:
            return
        try:
            if left_unsaved:
                removals.finish(saved=False)
                return
            if not removals.waiting:
                removals.finish(saved=True)  # nothing to save first
                return
            state = controller.state
            saved = not state.load_error and state.flush_pending(QUIT_SAVE_S)
            removals.finish(saved=bool(saved))
        except Exception:
            logger.exception("The reader could not finish the removals after reading")

    # ── the values ──────────────────────────────────────────────────

    def _panel_values(self, base: dict) -> dict:
        """The panels' values; ``base`` (the page's values) gains the
        panel in its accessible name."""
        session, window = self._session, self._window
        is_open = session.state == OPEN and bool(session.pages)
        chapter = session.chapter
        previous, following, later = self._near_values()
        boundary = (window.boundary or "") if is_open else ""
        if boundary:
            base["pageName"] += ", end of chapter" if boundary == "end" else ", start of chapter"
        rtl = window.paged and window.direction == "rtl"
        forward, back = ("←", "→") if rtl else ("→", "←")
        read_text = ""
        if getattr(session, "read_marked", False):
            read_text = "Marked as read"
            syncing = list(getattr(session, "syncing", []) or [])
            if syncing:
                read_text += " · queued for " + " and ".join(syncing)
        return {
            "boundary": boundary,
            # Not while pages are to come: the chapter is not read yet.
            "endPanel": (is_open and not window.pending
                         and (not window.paged or boundary == "end")),
            "endTitle": f"End of Chapter {chapter}" if chapter else "",
            "startTitle": f"Start of Chapter {chapter}" if chapter else "",
            "endText": read_text,
            "nextText": f"Next: Chapter {following} ››" if following else "",
            "nextName": f"Next chapter: Chapter {following}" if following else "",
            "noNextText": "" if following else (NO_NEXT_TEXT if later else CAUGHT_UP_TEXT),
            "prevText": f"‹‹ Previous: Chapter {previous}" if previous else "",
            "prevName": f"Previous chapter: Chapter {previous}" if previous else "",
            "endHint": (f"Press {forward} again to continue"
                        + (READS_ONLINE if self._next_online() else "")
                        if window.paged and following else ""),
            "startHint": (f"Press {back} again to go back a chapter"
                          if window.paged and previous else ""),
        }

    def _near_values(self) -> tuple:
        """(previous, next, a later chapter exists) of the chapter shown
        (opening, open or failed), found once per chapter and after a
        download or removal."""
        session = self._session
        if session.state not in (OPENING, OPEN, FAILED) or not session.chapter:
            return (None, None, False)
        serial = getattr(session, "serial", 0)
        if self._near is None or self._near[0] != serial:
            following = session.neighbour(+1)
            reads_online = getattr(session, "reads_online", None)
            self._near = (serial, session.neighbour(-1), following, session.has_later(),
                          bool(following and reads_online is not None
                               and reads_online(following)))
        return self._near[1:4]

    def _next_online(self) -> bool:
        """Whether the next chapter would open online (after
        :meth:`_near_values`)."""
        return bool(self._near is not None and self._near[4])

    def _neighbour(self, direction: int) -> str | None:
        previous, following, _later = self._near_values()
        return following if direction > 0 else previous

    def _hand_pages(self) -> None:
        """An opened chapter's pages go to the window once; any other state
        empties it."""
        session = self._session
        serial = getattr(session, "serial", 0)
        if session.state == OPEN:
            if self._handed != serial:
                self._handed = serial
                self._base = None
                self._inputs.reset()
                self._notice.hide()
                self._chapter_opening()
                self._window.open(session.pages, getattr(session, "saved", None),
                                  options=getattr(session, "options", None),
                                  pending=session.pending)
                self._schedule_fits()
                if self._window.paged:
                    # Which way the chapter reads.
                    self._notice.show(reader_options.DIRECTION_NAMES.get(
                        self._window.direction, ""))
        elif self._handed is not None:
            self._handed = None
            self._inputs.reset()
            self._notice.hide()
            self._window.close()

    # ── the reading progress ────────────────────────────────────────

    def _progress_asked(self, manga: Any, title: str, chapter: str) -> None:
        """A chapter of a series in the library was asked for. It becomes
        the series' reading progress once it has opened (a chapter that
        fails to load leaves "Resume" as it was; the read set waits for
        the chapter's end)."""
        self._progress_due = (title, chapter) if manga is not None and title else None

    def _write_progress(self) -> None:
        """The chapter asked for opened: it is the series' reading
        progress, once per request."""
        due = self._progress_due
        session = self._session
        if due is None or session.state != OPEN or (session.title, session.chapter) != due:
            return
        self._progress_due = None
        self._controller.state.set_reading_progress(*due)
        # The Library's hero and card menus name the chapter to continue.
        events = getattr(self._controller, "events", None)
        if events is not None:
            events.publish("reading_progress", {"title": due[0], "chapter": due[1]})

    # ── the read rule ───────────────────────────────────────────────

    def _chapter_opening(self) -> None:
        """New pages go to the window: the read rule starts again (before
        the window restores a place, which sets the furthest point) and
        the "fits the view" check is due after the first layout."""
        self._furthest = 0.0
        self._near = None
        self._turning.reset()
        self._hide_arming()
        self._fits_due = getattr(self._session, "serial", 0)
        self._schedule_prefetch()

    def _schedule_prefetch(self) -> None:
        """Ask for the next chapter once this one is on screen (setting
        on; a chapter replaced meanwhile asks for nothing; nothing for a
        chapter read online, which saves nothing unasked)."""
        session, prefetch = self._session, self._prefetch
        if (prefetch is None or not session.pages or getattr(session, "online", False)
                or not getattr(self._controller.config, "reader_prefetch_enabled", False)):
            return
        serial = getattr(session, "serial", 0)

        def run() -> None:
            if getattr(self._session, "serial", 0) == serial:
                prefetch.run(getattr(self._session, "manga", None), self._session.chapter)

        self._defer(run)

    def _schedule_fits(self) -> None:
        """Once the chapter is laid out and every page is there, check on
        the next turn of the event loop whether it fits the view."""
        if self._fits_due is None or self._window.geometry is None or self._window.pending:
            return
        self._defer(self._on_fits_due)

    def _on_fits_due(self) -> None:
        try:
            due, self._fits_due = self._fits_due, None
            window = self._window
            if (due is None or due != getattr(self._session, "serial", 0)
                    or not self._is_open() or window.geometry is None):
                return
            if window.paged:
                if window.view_count() == 1:
                    self._mark()
            elif window.y == 0 and not window.restoring and window.strip_read():
                self._mark()
        except Exception:
            self._log_failure("check whether the chapter fits the view")

    def _after_scroll(self, by_user: bool) -> None:
        """The strip's read rule, after every scroll report."""
        self._turning.disarm()
        window = self._window
        if window.paged or not self._is_open():
            return
        y = window.y
        if not by_user:
            self._furthest = y
            return
        if window.pending:
            return  # not the chapter's end yet, wherever this is
        end = window.page_end()
        if min(y, end) > min(self._furthest, end):
            self._furthest = y
            if window.strip_read():
                self._mark()

    def _forward_at_end(self) -> None:
        """A forward move in the strip ended: its end on screen marks the
        chapter (a resize or a zoom that showed it does not)."""
        window = self._window
        if (window.paged or not self._is_open() or window.geometry is None
                or window.restoring or getattr(self._session, "read_marked", False)):
            return
        if window.strip_read():
            self._mark()

    def _finish_view(self) -> None:
        """A paged turn ended: the view holding the last page marks."""
        window = self._window
        if not window.paged or not self._is_open() or not window.views or window.pending:
            return
        if max(window.views[window.view_at()]) >= len(window.pages) - 1:
            self._mark()

    def _mark(self) -> None:
        if self._session.mark_read():
            self._refresh()

    def _log_failure(self, what: str) -> None:
        logger.exception("The reader could not %s", what)

    # ── arming and changing the chapter ─────────────────────────────

    def _arm(self, chapter: str) -> None:
        self._arming_text = f"Press again for Chapter {chapter}"
        self._notice.show(self._arming_text, int(ARM_WINDOW_S * 1000))

    def _hide_arming(self) -> None:
        """The arming notice goes (another notice on screen stays)."""
        text, self._arming_text = self._arming_text, ""
        if text and self._notice.text == text:
            self._notice.hide()

    def _cross(self, direction: int) -> None:
        """Open the neighbour chapter that way, when there is one."""
        chapter = self._neighbour(direction)
        if chapter is not None and self._nav is not None:
            self._nav.openReader(self._session.title, chapter)

    def _change_chapter(self, direction: int, *, say: bool) -> None:
        """N, P and the panels' buttons: an opening, open or failed chapter
        of a library series. N without a next chapter says so (``say``).
        A chapter still opening is left as by Back: its open is ended by
        the next one and it is neither read nor the reading progress."""
        session = self._session
        if session.state not in (OPENING, OPEN, FAILED):
            return
        if self._neighbour(direction) is not None:
            self._cross(direction)
        elif say and direction > 0 and session.chapter:
            _previous, _following, later = self._near_values()
            self._notice.show(NO_NEXT_TEXT if later else CAUGHT_UP_TEXT)

    def _prefetch_context(self) -> tuple:
        """(series, chapter) a prefetch may be for now: an open chapter
        with its pages, not read online; else (None, "")."""
        session = self._session
        if session.state != OPEN or not session.pages or getattr(session, "online", False):
            return (None, "")
        return (getattr(session, "manga", None), session.chapter)

    def _on_check_complete(self, payload: Any) -> None:
        """A check finished: the prefetch's own forced check acts for the
        chapter being read; any check may have listed a next chapter that
        can be read online."""
        try:
            if self._prefetch is not None:
                self._prefetch.on_check_complete(payload, *self._prefetch_context())
            self._find_neighbours_again()
        except Exception:
            self._log_failure("follow the chapter check")

    def _on_eligibility_event(self, _payload: Any = None) -> None:
        """The network came or went, or reading online was switched: a
        neighbour read online may have come or gone."""
        try:
            self._find_neighbours_again()
        except Exception:
            self._log_failure("follow the network")

    def _find_neighbours_again(self) -> None:
        if self._session.state in (OPENING, OPEN, FAILED):
            self._near = None
            self._refresh()

    def _on_chapters_event(self, payload: Any) -> None:
        """A download finished or a chapter was removed: a neighbour of the
        open chapter may have come or gone."""
        try:
            title = payload.get("title") if isinstance(payload, dict) else None
            if title and title == self._session.title:
                self._near = None
                self._refresh()
        except Exception:
            self._log_failure("follow the series' chapters")
