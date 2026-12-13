"""What the reader page shows, as plain values: the texts per session
state, the layout's values and the property getters of
:class:`reader.ReaderViewModel`."""

from __future__ import annotations

import functools
import logging
from typing import Any

from PySide6.QtGui import QGuiApplication

from ..reader.session import FAILED, OPEN, OPENING

logger = logging.getLogger("memanga.gui.quick")

# Announcements in a row when each delivery asks for another (a guard):
# the values (``changed``) and the content size (``geometryChanged``).
ANNOUNCE_ROUNDS = 8

OPENING_TEXT = "Opening chapter…"
# An online open once its pages arrive.
LOADING_TEXT = "Loading page {current} of {total}…"
# ``where``: the chapter's credit (MangaDex and its groups), else the host
# the pages come from, cut here to WHERE_MAX characters. The page shows the
# head and the tail apart: only the head elides, so the end of the sentence
# always shows, whatever the width of the name's letters.
ONLINE_HEAD = "Reading online from {where}"
ONLINE_TAIL = " · not added to your downloads"
ONLINE_TEXT = ONLINE_HEAD + ONLINE_TAIL
WHERE_MAX = 48
# Under the message of a chapter that failed to open and that R opens
# again (online, or on disk: its file may be there or replaced now).
ONLINE_RETRY = "Press R to try again."
FIELDS = ("state", "title", "chapterText", "titleTip", "creditText", "messageText",
          "pageCount", "pageName", "controlsEnabled", "forceDark", "layout", "direction",
          "paged", "viewCount", "viewIndex", "fit", "coverAlone", "stripWidth", "pageGap",
          "canResetSeries", "noticeText", "zoomText", "canZoomIn", "canZoomOut",
          "clickZones", "boundary", "endPanel", "endTitle", "startTitle", "endText",
          "nextText", "nextName", "noNextText", "prevText", "prevName", "endHint",
          "startHint", "pageText", "pageDescription", "percentText", "seekUnits",
          "seekUnit", "seekEnabled", "seekMirrored", "pageNumber", "hasPrevious",
          "hasNext", "fullscreen", "barsShown", "cursorHidden", "readOnline",
          "creditTail")


def online_where(session: Any) -> str:
    """Where an online chapter is read from, at most WHERE_MAX characters:
    its credit, else its host, else "the source"."""
    where = (str(getattr(session, "credit", "") or "")
             or str(getattr(session, "online_source", "") or "") or "the source")
    return where if len(where) <= WHERE_MAX else where[:WHERE_MAX - 1] + "…"


def values(session: Any, fullscreen: bool = False) -> dict:
    """What the page shows for the session's current state (no credit
    line in fullscreen). A chapter read online has the online line in the
    credit line's place, its head in ``creditText`` and its end in
    ``creditTail`` (``readOnline``: with "Download this chapter")."""
    state = session.state
    chapter = session.chapter
    online = bool(getattr(session, "online", False))
    count = len(session.pages) if state == OPEN else 0
    if state == OPENING:
        loading = getattr(session, "loading", None)
        message = ("" if not session.notice
                   else LOADING_TEXT.format(current=loading[0], total=loading[1]) if loading
                   else OPENING_TEXT)
        page_name = f"Chapter {chapter}, opening"
    elif state == FAILED:
        retryable = online or bool(getattr(session, "retryable", False))
        message = f"{session.failure}\n\n{ONLINE_RETRY}" if retryable else session.failure
        page_name = f"Chapter {chapter}, could not be opened"
    elif state == OPEN:
        # The pages are the body (a chapter without pages has failed).
        message = ""
        page_name = f"Chapter {chapter}"
    else:
        message = ""
        page_name = f"Chapter {chapter}" if chapter else ""
    return {
        "state": state,
        "title": session.title,
        "chapterText": f"Chapter {chapter}" if chapter else "",
        "titleTip": f"{session.title} · Chapter {chapter}" if chapter else session.title,
        "creditText": ("" if fullscreen
                       else ONLINE_HEAD.format(where=online_where(session)) if online
                       else session.credit),
        "creditTail": ONLINE_TAIL if online and not fullscreen else "",
        "readOnline": online and not fullscreen,
        "messageText": message,
        "pageCount": count,
        "pageName": page_name,
        "controlsEnabled": state == OPEN and count > 0,
        # The reader view-model sets it from the appearance ("Always dark").
        "forceDark": False,
    }


def layout_values(window: Any) -> dict:
    """The layout part of what the page shows."""
    return {"layout": window.mode, "direction": window.direction, "paged": window.paged,
            "viewCount": window.view_count(), "viewIndex": window.view_at(),
            "fit": window.fit, "coverAlone": bool(window.cover_alone),
            "stripWidth": window.strip_width, "pageGap": window.page_gap}


def library_entry(controller: Any, title: str) -> dict | None:
    """The library entry named ``title``."""
    if controller is None or not title:
        return None
    manga_list = controller.config.get("manga", []) or []
    return next((m for m in manga_list
                 if isinstance(m, dict) and m.get("title") == title), None)


def wheel_lines() -> int:
    """The platform's lines per wheel notch."""
    return QGuiApplication.styleHints().wheelScrollLines()


def value(name: str):
    """The getter of the view-model's value ``name``."""
    def get(self) -> Any:
        return self._values[name]
    return get


def logged(what: str):
    """A slot body that never raises: a failure is logged as "The reader
    could not <what>", where "{}" in ``what`` names the slot's first
    argument (the page of "retry page {}")."""
    def wrap(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception:
                said = what.format(args[1]) if "{}" in what and len(args) > 1 else what
                logger.exception("The reader could not %s", said)
                return None
        return run
    return wrap
