"""The reader page (``App.reader``): the chapter ``Nav`` opens, shown
through a :class:`ReaderSession`, and its pages through a
:class:`PageWindow` in the continuous strip.

The page shows the top bar's title, the credit line, and either the strip
or one message: "Opening chapter…" or why the chapter could not be opened.
Esc goes back to the series through :meth:`key`, the entry point every
reading key goes through. The strip reports its size (:meth:`viewport`)
and every scroll (:meth:`scrolled`); page pixels reach it through the
``page`` image provider, which calls :meth:`page_image`.

A scroll the reader asks for itself (``scrollRequested``, a new content
size) is its own; every other one is the user's, and only the user's moves
start the position autosave. The place is saved before the window lets go
of the chapter (leaving, another chapter, closing). ``R`` and a page's
Retry button try failed pages again.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core.guard import guarded
from ..models.reader_window import ReaderWindowModel
from ..providers import page_maths
from ..reader.session import FAILED, OPEN, OPENING, ReaderSession
from ..reader.window import PageWindow

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "reader"
OPENING_TEXT = "Opening chapter…"
FIELDS = ("state", "title", "chapterText", "titleTip", "creditText", "messageText",
          "pageCount", "pageName", "controlsEnabled", "forceDark")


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
    geometryChanged = Signal()
    # Put the strip's top at this y (after geometryChanged).
    scrollRequested = Signal(float)

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None, *,
                 session: ReaderSession | None = None,
                 window: PageWindow | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._inside = False
        self._session = session if session is not None else ReaderSession(controller, self)
        self._window = (window if window is not None
                        else PageWindow(getattr(self._session, "files", None), self))
        self._model = ReaderWindowModel(self)
        # The session serial whose pages the window shows (None: none).
        self._handed: int | None = None
        self._values = values(self._session)
        # True while the strip moves by the reader's own request.
        self._own = False
        # (anchor page, y) of the last save or own move: the autosave base.
        self._base: tuple[int, float] | None = None
        self._session.position_source = self._window.position
        self._session.position_saved.connect(self._on_position_saved)
        self._window.rows_changed.connect(self._on_rows_changed)
        self._window.geometry_changed.connect(self._on_geometry_changed)
        self._window.scroll_requested.connect(self._on_scroll_requested)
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

    def _get_window(self) -> ReaderWindowModel:
        return self._model

    def _get_content_width(self) -> int:
        return self._window.content_width

    def _get_content_height(self) -> int:
        return self._window.content_height

    # The page items of the kept range.
    window = Property(ReaderWindowModel, _get_window, constant=True)
    contentWidth = Property(int, _get_content_width, notify=geometryChanged)
    contentHeight = Property(int, _get_content_height, notify=geometryChanged)

    @property
    def session(self) -> ReaderSession:
        return self._session

    @property
    def page_window(self) -> PageWindow:
        return self._window

    def page_image(self, id: str) -> QImage | None:  # noqa: A002 (the provider's id)
        """The tile an ``image://page/<id>`` names; None when it is of
        another chapter, malformed or not in memory."""
        parsed = page_maths.parse_page_id(id)
        if parsed is None:
            return None
        serial, page, width, height, tile = parsed
        image = self._window.image(serial, page, width, height)
        if image is None:
            return None
        return page_maths.cut(image, width, height, tile)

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
            plain = not autoRepeat and modifiers == Qt.KeyboardModifier.NoModifier.value
            if key == Qt.Key.Key_Escape.value and plain:
                self.back()
                return True
            if key == Qt.Key.Key_R.value and plain:
                # The failed pages on screen (S56 moves this to the key map).
                self._window.retry_visible()
                return True
            return False
        except Exception:
            logger.exception("Reader key %s failed", key)
            return False

    @Slot(float, float, float)
    def viewport(self, width: float, height: float, ratio: float) -> None:
        """The strip's size and the screen's pixel ratio. Never raises."""
        try:
            self._window.set_viewport(width, height, ratio)
        except Exception:
            logger.exception("The reader could not take the strip's size")

    @Slot(float)
    def scrolled(self, y: float) -> None:
        """The strip's top is at ``y`` (once per scroll frame). Never
        raises."""
        try:
            by_user = not self._own
            self._window.scrolled(y, by_user)
            self._note_move(by_user)
        except Exception:
            logger.exception("The reader could not follow the scroll")

    @Slot(int)
    def retry(self, page: int) -> None:
        """A page's Retry button. Never raises."""
        try:
            self._window.retry(page)
        except Exception:
            logger.exception("The reader could not retry page %s", page)

    def close(self) -> None:
        """Stop following the page changes; nothing opens after this."""
        if self._nav is not None:
            self._nav.register(PAGE, None, None)
        # The session saves the place from the window first.
        self._session.shutdown()
        self._window.shutdown()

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
        # Saves the place while the window still holds it.
        self._session.leave()
        # The strip goes with the page; the next visit reports its own.
        self._window.set_viewport(0, 0, 1)

    def _on_session_changed(self) -> None:
        try:
            self._hand_pages()
            new = values(self._session)
            if new != self._values:
                self._values = new
                self.changed.emit()
        except Exception:
            logger.exception("The reader could not show its state")

    def _hand_pages(self) -> None:
        """An opened chapter's pages go to the window once; any other state
        empties it."""
        session = self._session
        serial = getattr(session, "serial", 0)
        if session.state == OPEN:
            if self._handed != serial:
                self._handed = serial
                self._base = None
                self._window.open(session.pages, getattr(session, "saved", None))
        elif self._handed is not None:
            self._handed = None
            self._window.close()

    def _on_rows_changed(self) -> None:
        try:
            self._model.set_range(self._window.rows())
        except Exception:
            logger.exception("The reader could not show its pages")

    def _on_geometry_changed(self) -> None:
        # A new content size may move the strip (clamped): the reader's own.
        with self._owning():
            self.geometryChanged.emit()

    def _on_scroll_requested(self, y: float) -> None:
        with self._owning():
            self.scrollRequested.emit(float(y))

    @contextmanager
    def _owning(self):
        previous, self._own = self._own, True
        try:
            yield
        finally:
            self._own = previous

    def _note_move(self, by_user: bool) -> None:
        """The widget's ``_note_strip_move``: a user's move to another
        anchor page, or a viewport height or more from the base, starts
        the autosave; the reader's own moves set the base."""
        place = self._window.place()
        if place is None:
            return
        base = self._base
        if not by_user or base is None:
            self._base = place
            return
        if (place[0] != base[0]
                or abs(place[1] - base[1]) >= max(1, self._window.viewport_height())):
            self._session.note_position_change()

    def _on_position_saved(self) -> None:
        self._base = self._window.place()
