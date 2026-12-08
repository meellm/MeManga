"""The reader page (``App.reader``): the chapter ``Nav`` opens, shown
through a :class:`ReaderSession`.

This slice shows the top bar's title, the credit line and one message:
"Opening chapter…", why the chapter could not be opened, or its page
count. Esc goes back to the series through :meth:`key`, the entry point
every reading key goes through.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core.guard import guarded
from ..reader.session import FAILED, OPEN, OPENING, ReaderSession

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "reader"
OPENING_TEXT = "Opening chapter…"
FIELDS = ("state", "title", "chapterText", "titleTip", "creditText", "messageText",
          "pageCount", "pageName", "controlsEnabled", "forceDark")


def page_count_text(count: int) -> str:
    return "1 page" if count == 1 else f"{count} pages"


def values(session: Any) -> dict:
    """What the page shows for the session's current state."""
    state = session.state
    chapter = session.chapter
    count = len(session.pages) if state == OPEN else 0
    if state == OPENING:
        message = OPENING_TEXT if session.notice else ""
        page_name = f"Chapter {chapter}, opening"
    elif state == FAILED:
        message = session.failure
        page_name = f"Chapter {chapter}, could not be opened"
    elif state == OPEN:
        message = page_count_text(count)
        page_name = f"Chapter {chapter}"
    else:
        message = ""
        page_name = f"Chapter {chapter}" if chapter else ""
    return {
        "state": state,
        "title": session.title,
        "chapterText": f"Chapter {chapter}" if chapter else "",
        "titleTip": f"{session.title} · Chapter {chapter}" if chapter else session.title,
        "creditText": session.credit,
        "messageText": message,
        "pageCount": count,
        "pageName": page_name,
        "controlsEnabled": state == OPEN and count > 0,
        # The "always dark" setting arrives with the Reader settings tab.
        "forceDark": False,
    }


def _value(name: str):
    def get(self: "ReaderViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("ReaderViewModel is provided by App")
class ReaderViewModel(QObject):
    """The reader's values; ``changed`` is emitted only when one of them
    differs."""

    changed = Signal()

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None, *,
                 session: ReaderSession | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._inside = False
        self._session = session if session is not None else ReaderSession(controller, self)
        self._values = values(self._session)
        self._session.changed.connect(self._on_session_changed)
        if nav is not None:
            nav.register(PAGE, self._activate, self._deactivate)

    # ── what QML reads ──────────────────────────────────────────────

    state = Property(str, _value("state"), notify=changed)
    title = Property(str, _value("title"), notify=changed)
    chapterText = Property(str, _value("chapterText"), notify=changed)
    titleTip = Property(str, _value("titleTip"), notify=changed)
    creditText = Property(str, _value("creditText"), notify=changed)
    messageText = Property(str, _value("messageText"), notify=changed)
    pageCount = Property(int, _value("pageCount"), notify=changed)
    pageName = Property(str, _value("pageName"), notify=changed)
    controlsEnabled = Property(bool, _value("controlsEnabled"), notify=changed)
    forceDark = Property(bool, _value("forceDark"), notify=changed)

    @property
    def session(self) -> ReaderSession:
        return self._session

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def back(self) -> None:
        """Back to the series."""
        if self._nav is not None:
            self._nav.back()

    @Slot(int, int, bool, result=bool)
    def key(self, key: int, modifiers: int, autoRepeat: bool) -> bool:
        """A key pressed on the reader; True when it was used. Never
        raises."""
        try:
            if (key == Qt.Key.Key_Escape.value and not autoRepeat
                    and modifiers == Qt.KeyboardModifier.NoModifier.value):
                self.back()
                return True
            return False
        except Exception:
            logger.exception("Reader key %s failed", key)
            return False

    def close(self) -> None:
        """Stop following the page changes; nothing opens after this."""
        if self._nav is not None:
            self._nav.register(PAGE, None, None)
        self._session.shutdown()

    # ── internals ───────────────────────────────────────────────────

    def _entry(self, title: str) -> dict | None:
        """The library entry named ``title``."""
        if self._controller is None or not title:
            return None
        manga_list = self._controller.config.get("manga", []) or []
        return next((m for m in manga_list
                     if isinstance(m, dict) and m.get("title") == title), None)

    def _activate(self, params: dict | None = None) -> None:
        params = params or {}
        title = str(params.get("mangaKey") or "")
        chapter = str(params.get("chapter") or "")
        manga = self._entry(title)
        entering = not self._inside
        self._inside = True
        self._session.open(manga, title, chapter, entering=entering)
        if manga is not None and title:
            # The most recent chapter opened (the read set waits for the
            # chapter's end).
            self._controller.state.set_reading_progress(title, chapter)

    def _deactivate(self) -> None:
        self._inside = False
        self._session.leave()

    def _on_session_changed(self) -> None:
        try:
            new = values(self._session)
            if new != self._values:
                self._values = new
                self.changed.emit()
        except Exception:
            logger.exception("The reader could not show its state")
