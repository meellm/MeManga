"""The reader view-model's part for a chapter read online.

Its pages arrive one by one: the session says when each can be shown and
when no more will come, and the window takes them with the place held. A
chapter that did not open, or whose pages did not all arrive, is opened
again by R and by the Retry of a page that never arrived. R and a page's
Retry also open a chapter on disk again when its file changed since it
was read (a damaged file replaced).

"Download this chapter": the chapter is asked of the download queue as
from the series page, and the reader's notice says what happened. The open
pages stay as they are; the next open of the chapter is from the device
once it is downloaded.

``ReaderOnlineMixin`` is a mixin of :class:`reader.ReaderViewModel`, which
holds ``_session``, ``_window``, ``_notice``, ``_inputs`` and ``_handed``
and provides ``_refresh`` and ``_schedule_fits``.
"""

from __future__ import annotations

import logging
from typing import Any

from ..core.chapter_download import request_chapter
from ..reader.online import listed_entries
from .library import OFFLINE_TOAST

QUEUED = "Chapter {chapter} queued for download"
PENDING = "Already in the download queue"
NOT_NOW = "This chapter can't be read online right now"
# How long the notice says why a chapter broke off.
ENDED_MS = 4000

logger = logging.getLogger("memanga.gui.quick")


class ReaderOnlineMixin:
    """The pages of a chapter read online as they arrive, and its retry."""

    def _on_page_arrived(self, page: int) -> None:
        """A page of the open chapter can be shown."""
        try:
            window = self._window
            if self._handed != self._session.serial:
                return
            x, y = window.x, window.y
            window.page_arrived(page, self._session.pages[page])
            # A drag goes on from where the new layout put the place.
            self._inputs.pan.shift(window.x - x, window.y - y)
            self._refresh()
        except Exception:
            logger.exception("The reader could not take page %s", page)

    def _on_pages_settled(self, text: str) -> None:
        """Every page came, or ``text`` says why some never did."""
        try:
            if self._handed != self._session.serial:
                return
            self._window.settle(self._session.never_arrived)
            if text:
                self._notice.show(text, ENDED_MS)
            # The read rule counts from here.
            self._schedule_fits()
            self._refresh()
        except Exception:
            logger.exception("The reader could not settle the chapter's pages")

    def _retry_page(self, page: int) -> None:
        """A page's Retry: a page that never arrived asks the chapter
        online again; any other asks the session first (a chapter file
        changed on disk is read again), then the window."""
        if page in self._window.never_arrived:
            self._retry_online()
        elif getattr(self._session, "online", False) or not self._retry_online():
            self._window.retry(page)

    def _retry_online(self) -> bool:
        """Open the chapter again: online, or from a file that changed on
        disk (see ``ReaderSession.retry``). False when there is nothing to
        open again. Pages that cannot be asked for now stay as they are,
        and the notice says so."""
        retry = getattr(self._session, "retry", None)
        if retry is not None and retry(failed_pages=bool(self._window.failed)):
            return True
        if not self._window.never_arrived:
            return False
        self._notice.show(NOT_NOW)
        return True


def keep_chapter(controller: Any, session: Any, notice: Any) -> None:
    """Queue the open chapter's download; ``notice`` says what happened."""
    text = keep_text(controller, session)
    if text:
        notice.show(text)


def keep_text(controller: Any, session: Any) -> str:
    """Queue the open chapter's download; the text to show ("" for none)."""
    manga = getattr(session, "manga", None)
    chapter = str(getattr(session, "chapter", "") or "")
    if controller is None or manga is None or not chapter:
        return ""
    network = getattr(controller, "network", None)
    if network is not None and not network.is_online:
        return OFFLINE_TOAST
    title = str(manga.get("title") or "")
    is_pending = getattr(controller.worker, "is_pending", None)
    if is_pending is not None and is_pending(f"{title}:{chapter}"):
        return PENDING
    entry = listed_entries(controller.state, title).get(chapter) or {"number": chapter}
    return request_chapter(controller, manga, entry) or QUEUED.format(chapter=chapter)
