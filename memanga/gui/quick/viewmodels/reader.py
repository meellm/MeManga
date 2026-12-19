"""The reader page (``App.reader``): the chapter ``Nav`` opens, shown
through a :class:`ReaderSession`, and its pages through a
:class:`PageWindow` in the series' layout: the continuous strip, single
pages or two-page spreads (``setLayout``, stored for the series), with
the reading options of the View menu (``setOption``, ``useAsDefault``,
``resetSeries``; the bodies are in ``reader_view_options``) and a short
notice (``noticeText``).

The page shows the top bar's title, the credit line, and either the strip
or one message: "Opening chapter…" or why the chapter could not be opened.
Esc goes back to the series through :meth:`key`, the entry point every
reading key goes through. The strip reports its size (:meth:`viewport`)
and every scroll (:meth:`scrolled`); page pixels reach it through the
``page`` image provider, which calls :meth:`page_image`.

A move the reader asks for itself (``placeRequested``, a new content
size) is its own; every other one is the user's, and only the user's moves
(and page turns) start the position autosave. The place is saved before
the window lets go of the chapter (leaving, another chapter, closing).
Every key runs the key map (``R`` and a page's Retry button try failed
pages again, or the whole chapter when it failed to open or its file
changed on disk; the reading keys scroll and turn, ``reader.turning``). The
pages of a chapter read online arrive one by one (``reader_online``).

The zoom (``zoomText``, ``zoomIn``, ``zoomOut``; + / = / - and Ctrl+0) is
100 % on entering the reader and kept from chapter to chapter. The page
area reports every wheel, pinch, drag, click and mouse Back / Forward
(``wheel``, ``pinch``, ``panned``, ``clicked``, ``mouseTurn``); a click
on a side third turns while ``clickZones``. The slot bodies are in
``reader_input``.

At the chapter's ends (``reader_chapters``): the chapter is marked read
when its end is reached, a paged layout shows the end and start panels
(``boundary``), the strip its end panel under the last page, and N, P,
the bar's and panels' buttons and a second key press change the
chapter. The bottom bar (``reader_seek``) shows the place, seeks and
goes to a page. F, F11 and the bar's button toggle fullscreen
(``reader_fullscreen``), which Esc leaves first.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core.guard import guarded
from ..core.reload import GONE_TEXT
from ..models.reader_window import ReaderWindowModel
from ..providers import page_maths
from ..reader import options as reader_options
from ..reader.notice import Notice
from ..reader.session import OPEN, ReaderSession
from ..reader.turning import Turning
from ..reader.window import PageWindow
from ..reader.zoom import label as zoom_label
from .reader_chapters import ChapterBook, ReaderChaptersMixin
from .reader_fullscreen import ReaderFullscreenMixin
from .reader_input import Inputs, ReaderInputMixin
from .reader_online import ReaderOnlineMixin, keep_chapter
from .reader_view_options import ReaderOptionsMixin
from .reader_seek import ReaderSeekMixin
from .reader_values import (ANNOUNCE_ROUNDS, layout_values, library_entry, logged, values,
                            wheel_lines)
from .reader_values import value as _value

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "reader"


@QmlElement
@QmlUncreatable("ReaderViewModel is provided by App")
class ReaderViewModel(ReaderInputMixin, ReaderChaptersMixin, ReaderSeekMixin,
                      ReaderFullscreenMixin, ReaderOptionsMixin, ReaderOnlineMixin, QObject):
    """The reader's values; ``changed`` is emitted only when one of them
    differs."""

    changed = Signal()
    geometryChanged = Signal()
    # Put the view's top left at (x, y) (after geometryChanged).
    placeRequested = Signal(float, float)
    # G: the page field becomes a number entry.
    pageEntryRequested = Signal()
    # Fullscreen began: QML reports the pointer once (after ``changed``).
    pointerWanted = Signal()

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None, *,
                 session: ReaderSession | None = None,
                 window: PageWindow | None = None, notice: Notice | None = None,
                 clock: Callable[[], float] | None = None,
                 lines: Callable[[], int] | None = None,
                 defer: Callable[[Callable[[], None]], object] | None = None,
                 chrome: Any = None, fs_timer: Any = None, read_online: Any = None,
                 appearance: Any = None) -> None:
        super().__init__(parent)
        self._controller = controller
        # "Always dark" of the Reader settings: the page takes the dark scheme.
        self._appearance = appearance
        if appearance is not None:
            appearance.readerBackgroundChanged.connect(self._on_notice_changed)
        self._clock = clock if clock is not None else time.monotonic
        # The platform's lines per wheel notch.
        self._lines = lines if lines is not None else wheel_lines
        self._inputs = Inputs()
        self._nav = nav
        self._inside = False
        self._session = (session if session is not None
                         else ReaderSession(controller, self, read_online=read_online))
        self._window = (window if window is not None
                        else PageWindow(getattr(self._session, "files", None), self))
        self._turning = Turning(self._window, self._user_move, self._turned,
                                ChapterBook(self))
        self._model = ReaderWindowModel(self)
        self._notice = notice if notice is not None else Notice(self)
        # The next turn of the event loop (the "fits the view" check).
        self._next_turn = QTimer(self)
        self._next_turn.setSingleShot(True)
        self._next_turn.setInterval(0)
        self._next_turn.timeout.connect(self._run_deferred)
        self._chapters_init(defer)
        self._seek_init()
        self._fullscreen_init(chrome, fs_timer)
        # The session serial whose pages the window shows (None: none).
        self._handed: int | None = None
        # ``changed`` is being delivered; a refresh asked meanwhile waits.
        self._announcing = False
        self._announce_again = False
        # ``geometryChanged`` is being delivered; a size asked meanwhile, and
        # a place asked after it, wait for the end of that delivery.
        self._geometry_announcing = False
        self._geometry_again = False
        self._place_waiting: tuple[float, float] | None = None
        self._values = self._current_values()
        # True while the strip moves by the reader's own request.
        self._own = False
        # (anchor page, y) of the last save or own move: the autosave base.
        self._base: tuple[int, float] | None = None
        self._session.position_source = self._window.position
        self._session.position_saved.connect(self._on_position_saved)
        self._window.rows_changed.connect(self._on_rows_changed)
        self._window.geometry_changed.connect(self._on_geometry_changed)
        self._window.place_requested.connect(self._on_place_requested)
        self._session.changed.connect(self._on_session_changed)
        self._session.page_arrived.connect(self._on_page_arrived)
        self._session.pages_settled.connect(self._on_pages_settled)
        self._notice.changed.connect(self._on_notice_changed)
        if nav is not None:
            nav.register(PAGE, self._activate, self._deactivate)

    # ── what QML reads ──────────────────────────────────────────────

    state = Property(str, _value("state"), notify=changed)
    title = Property(str, _value("title"), notify=changed)
    chapterText = Property(str, _value("chapterText"), notify=changed)
    titleTip = Property(str, _value("titleTip"), notify=changed)
    creditText = Property(str, _value("creditText"), notify=changed)
    creditTail = Property(str, _value("creditTail"), notify=changed)
    readOnline = Property(bool, _value("readOnline"), notify=changed)
    messageText = Property(str, _value("messageText"), notify=changed)
    pageCount = Property(int, _value("pageCount"), notify=changed)
    pageName = Property(str, _value("pageName"), notify=changed)
    controlsEnabled = Property(bool, _value("controlsEnabled"), notify=changed)
    forceDark = Property(bool, _value("forceDark"), notify=changed)
    layout = Property(str, _value("layout"), notify=changed)
    direction = Property(str, _value("direction"), notify=changed)
    paged = Property(bool, _value("paged"), notify=changed)
    viewCount = Property(int, _value("viewCount"), notify=changed)
    viewIndex = Property(int, _value("viewIndex"), notify=changed)
    fit = Property(str, _value("fit"), notify=changed)
    coverAlone = Property(bool, _value("coverAlone"), notify=changed)
    stripWidth = Property(str, _value("stripWidth"), notify=changed)
    pageGap = Property(str, _value("pageGap"), notify=changed)
    canResetSeries = Property(bool, _value("canResetSeries"), notify=changed)
    noticeText = Property(str, _value("noticeText"), notify=changed)
    zoomText = Property(str, _value("zoomText"), notify=changed)
    canZoomIn = Property(bool, _value("canZoomIn"), notify=changed)
    canZoomOut = Property(bool, _value("canZoomOut"), notify=changed)
    clickZones = Property(bool, _value("clickZones"), notify=changed)
    # The chapter's ends (see reader_chapters).
    boundary = Property(str, _value("boundary"), notify=changed)
    endPanel = Property(bool, _value("endPanel"), notify=changed)
    endTitle = Property(str, _value("endTitle"), notify=changed)
    startTitle = Property(str, _value("startTitle"), notify=changed)
    endText = Property(str, _value("endText"), notify=changed)
    nextText = Property(str, _value("nextText"), notify=changed)
    nextName = Property(str, _value("nextName"), notify=changed)
    noNextText = Property(str, _value("noNextText"), notify=changed)
    prevText = Property(str, _value("prevText"), notify=changed)
    prevName = Property(str, _value("prevName"), notify=changed)
    endHint = Property(str, _value("endHint"), notify=changed)
    startHint = Property(str, _value("startHint"), notify=changed)
    # The bottom bar and the bar's chapter buttons (see reader_seek).
    pageText = Property(str, _value("pageText"), notify=changed)
    pageDescription = Property(str, _value("pageDescription"), notify=changed)
    percentText = Property(str, _value("percentText"), notify=changed)
    seekUnits = Property(int, _value("seekUnits"), notify=changed)
    seekUnit = Property(int, _value("seekUnit"), notify=changed)
    seekEnabled = Property(bool, _value("seekEnabled"), notify=changed)
    seekMirrored = Property(bool, _value("seekMirrored"), notify=changed)
    pageNumber = Property(int, _value("pageNumber"), notify=changed)
    hasPrevious = Property(bool, _value("hasPrevious"), notify=changed)
    hasNext = Property(bool, _value("hasNext"), notify=changed)
    # Fullscreen and its floating bars (see reader_fullscreen).
    fullscreen = Property(bool, _value("fullscreen"), notify=changed)
    barsShown = Property(bool, _value("barsShown"), notify=changed)
    cursorHidden = Property(bool, _value("cursorHidden"), notify=changed)

    def _get_window(self) -> ReaderWindowModel:
        return self._model

    def _get_content_width(self) -> int:
        return self._window.content_width

    def _get_content_height(self) -> int:
        return self._window.content_height

    def _get_strip_end(self) -> int:
        return self._window.strip_end()

    # The page items of the kept range.
    window = Property(ReaderWindowModel, _get_window, constant=True)
    contentWidth = Property(int, _get_content_width, notify=geometryChanged)
    contentHeight = Property(int, _get_content_height, notify=geometryChanged)
    # The bottom of the strip's last page (its end panel goes under it).
    stripEnd = Property(int, _get_strip_end, notify=geometryChanged)

    @property
    def session(self) -> ReaderSession:
        return self._session

    @property
    def page_window(self) -> PageWindow:
        return self._window

    @property
    def notice(self) -> Notice:
        return self._notice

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

    @Slot()
    @logged("toggle fullscreen")
    def toggleFullscreen(self) -> None:
        self._toggle_fullscreen()

    @Slot(float, float, bool, float)
    @logged("follow the pointer")
    def fullscreenPointer(self, x: float, y: float, inside: bool, height: float) -> None:
        """The pointer over the page ``height`` tall (fullscreen only)."""
        self._fullscreen_pointer(x, y, inside, height)

    @Slot(bool)
    @logged("keep the bars")
    def barsPinned(self, pinned: bool) -> None:
        """A bar is in use (focus, its menu, the page field, the slider)."""
        self._bars_pinned(pinned)

    @Slot(int, int, bool, result=bool)
    def key(self, key: int, modifiers: int, autoRepeat: bool) -> bool:
        """A key pressed on the reader; True when it was used. Never
        raises."""
        try:
            return self._key(key, modifiers, autoRepeat)
        except Exception:
            logger.exception("Reader key %s failed", key)
            return False

    @Slot(float, float, float)
    def viewport(self, width: float, height: float, ratio: float) -> None:
        """The strip's size and the screen's pixel ratio. Never raises."""
        try:
            self._window.set_viewport(width, height, ratio)
            self._schedule_fits()
        except Exception:
            logger.exception("The reader could not take the strip's size")

    @Slot(float, float)
    def scrolled(self, x: float, y: float) -> None:
        """The view's top left is at (``x``, ``y``) (once per scroll
        frame). Never raises."""
        try:
            by_user = not self._own
            self._window.scrolled(x, y, by_user)
            self._note_move(by_user)
            self._after_scroll(by_user)
            self._after_seek_scroll()
        except Exception:
            logger.exception("The reader could not follow the scroll")

    @Slot()
    @logged("zoom in")
    def zoomIn(self) -> None:
        """One rung in (also before the chapter is open: the level then
        waits). Never raises."""
        self._zoom_step(+1)

    @Slot()
    @logged("zoom out")
    def zoomOut(self) -> None:
        """One rung out. Never raises."""
        self._zoom_step(-1)

    @Slot(float, float, float, float, int, float, float)
    @logged("take the wheel")
    def wheel(self, angleX: float, angleY: float, pixelX: float, pixelY: float,
              modifiers: int, x: float, y: float) -> None:
        """A wheel event over the pages at (``x``, ``y``). Never raises."""
        self._wheel(angleX, angleY, pixelX, pixelY, modifiers, x, y)

    @Slot()
    @logged("start the pinch")
    def pinchStarted(self) -> None:
        self._pinch_started()

    @Slot(float, float, float)
    @logged("take the pinch")
    def pinch(self, scale: float, x: float, y: float) -> None:
        """The pinch's scale since it began, at (``x``, ``y``). Never
        raises."""
        self._pinch(scale, x, y)

    @Slot()
    def pinchEnded(self) -> None:
        self._inputs.pinch.end()

    @Slot()
    @logged("start the drag")
    def panStarted(self) -> None:
        self._pan_started()

    @Slot(float, float)
    @logged("follow the drag")
    def panned(self, dx: float, dy: float) -> None:
        """The pointer moved (``dx``, ``dy``) since the drag's press.
        Never raises."""
        self._panned(dx, dy)

    @Slot()
    def panEnded(self) -> None:
        self._inputs.pan.end()

    @Slot(float, float, int)
    @logged("take the click")
    def clicked(self, x: float, width: float, modifiers: int) -> None:
        """A click (no drag) at ``x`` of the page area ``width`` wide, with
        the modifiers held at the press. Never raises."""
        self._clicked(x, width, modifiers)

    @Slot(int)
    @logged("turn by the mouse")
    def mouseTurn(self, direction: int) -> None:
        """The mouse's Back (-1) or Forward (+1) button. Never raises."""
        self._mouse_turn(direction)

    @Slot(str)
    def setLayout(self, mode: str) -> None:
        """Show the chapter in ``mode`` at the same place and remember it
        for the series. Never raises."""
        self._set_layout(mode)

    @Slot(str, "QVariant")
    def setOption(self, option: str, value: Any) -> None:
        """Apply a reading option at the same place and remember it for
        the series. Never raises."""
        self._set_option(option, value)

    @Slot()
    @logged("save its options as the default")
    def useAsDefault(self) -> None:
        """Make the layout and options on screen every series' default."""
        self._use_as_default()

    @Slot()
    @logged("reset the series' options")
    def resetSeries(self) -> None:
        """Follow the defaults again at the same place."""
        self._reset_series()

    @Slot()
    @logged("open the next chapter")
    def nextChapter(self) -> None:
        """The end panel's Next button."""
        self._change_chapter(+1, say=False)

    @Slot()
    @logged("open the previous chapter")
    def previousChapter(self) -> None:
        """The start panel's Previous button."""
        self._change_chapter(-1, say=False)

    @Slot(float)
    @logged("make room for the end panel")
    def panelHeight(self, height: float) -> None:
        """The strip's end panel is ``height`` tall (0: not shown); it
        goes 32 px under the last page."""
        self._window.set_tail(32 + height if height > 0 else 0)

    @Slot(float, float)
    @logged("show the focused control")
    def reveal(self, y: float, height: float) -> None:
        """A control at content ``y`` got focus by Tab: scroll it into
        view (the reader's own move, which reads nothing)."""
        self._window.reveal(y, y + height)

    @Slot()
    @logged("follow the press")
    def pointerPressed(self) -> None:
        """A press on the page area drops the strip's arming."""
        self._turning.disarm()
        self._fs_activity()

    @Slot(int)
    @logged("hold the slider")
    def seekPressed(self, unit: int) -> None:
        """The slider is pressed at step ``unit`` (the page field shows it)."""
        self._seek_pressed(unit)

    @Slot(int)
    @logged("follow the slider")
    def seekMoved(self, unit: int) -> None:
        self._seek_moved(unit)

    @Slot(int)
    @logged("jump to the slider's place")
    def seekReleased(self, unit: int) -> None:
        """Let go at step ``unit``: one jump there."""
        self._seek_released(unit)

    @Slot(int)
    @logged("go to the page")
    def goToPage(self, number: int) -> None:
        """The page entry's number (1-based, clamped)."""
        self._go_to_page(number)

    @Slot(int)
    @logged("retry page {}")
    def retry(self, page: int) -> None:
        """A page's Retry button."""
        self._retry_page(page)

    @Slot()
    @logged("download the chapter")
    def keepChapter(self) -> None:
        """"Download this chapter" on the online strip."""
        keep_chapter(self._controller, self._session, self._notice)

    def reload(self) -> None:
        """The library was replaced in place: an open chapter of a series
        that is gone is left for the library, saying so once."""
        title, nav, controller = self._session.title, self._nav, self._controller
        if (self._inside and title and nav is not None and controller is not None
                and nav.page == PAGE and library_entry(controller, title) is None):
            nav.go("library")
            controller.toast(GONE_TEXT, "info")

    def save_reading_position(self) -> None:
        """The close's save point: the open chapter's place is written
        before the state is saved (nothing while no chapter is open)."""
        if self._inside:
            self._session.save_position()

    def close(self, state_left_unsaved: bool = False) -> None:
        """Stop following the page changes; nothing opens after this.
        ``state_left_unsaved``: the user closed although the state could
        not be saved, so no chapter read goes to the trash."""
        self._inside = False
        if self._nav is not None:
            self._nav.register(PAGE, None, None)
        if self._appearance is not None:
            self._appearance.readerBackgroundChanged.disconnect(self._on_notice_changed)
            self._appearance = None
        self._chapters_close()
        self._fullscreen_close()
        self._next_turn.stop()
        # The session saves the place from the window first.
        self._session.shutdown()
        self._window.shutdown()
        self._finish_removals(left_unsaved=state_left_unsaved)

    # ── internals ───────────────────────────────────────────────────

    def _activate(self, params: dict | None = None) -> None:
        params = params or {}
        title = str(params.get("mangaKey") or "")
        chapter = str(params.get("chapter") or "")
        manga = library_entry(self._controller, title)
        entering = not self._inside
        self._inside = True
        if entering:
            # 100 % on entering; another chapter keeps the zoom.
            self._window.zoom = 1.0
        self._progress_asked(manga, title, chapter)
        self._session.open(manga, title, chapter, entering=entering)

    def _deactivate(self) -> None:
        self._progress_due = None
        self._leave_fullscreen()
        self._inside = False
        self._notice.hide()
        # Saves the place while the window still holds it.
        self._session.leave()
        # The strip goes with the page; the next visit reports its own.
        self._window.set_viewport(0, 0, 1)

    def _on_session_changed(self) -> None:
        try:
            self._write_progress()
        except Exception:
            logger.exception("The reading progress could not be saved")
        try:
            self._hand_pages()
            self._refresh()
        except Exception:
            logger.exception("The reader could not show its state")

    def _on_notice_changed(self) -> None:
        """The notice or the reader background changed."""
        try:
            self._refresh()
        except Exception:
            logger.exception("The reader could not show its notice")

    def _current_values(self) -> dict:
        controller = self._controller
        can_reset = (controller is not None and reader_options.series_has_options(
            controller.config, self._session.title))
        window = self._window
        out, zoom_in = window.can_zoom() if self._session.state == OPEN else (False, False)
        base = values(self._session, self._fs)
        # These first: they add the place and the panel to the page's name.
        bar = self._seek_values(base)
        panel = self._panel_values(base)
        return {**base, **layout_values(window), **panel, **bar,
                "canResetSeries": can_reset, "noticeText": self._notice.text,
                "zoomText": zoom_label(window.zoom), "canZoomIn": zoom_in, "canZoomOut": out,
                "clickZones": self._click_zones(), **self._fullscreen_values(),
                "forceDark": bool(getattr(self._appearance, "readerDark", False))}

    def _refresh(self) -> None:
        """Announce the values when one of them differs (not while held).
        A refresh asked by a handler of ``changed`` (QML answering it: a
        focus change pins the bars) goes out after that delivery ends: a
        second ``changed`` inside the first reaches bindings that are still
        being written (a binding loop)."""
        if self._announce_holds:
            return
        if self._announcing:
            self._announce_again = True
            return
        for _round in range(ANNOUNCE_ROUNDS):
            self._announce_again = False
            new = self._current_values()
            if new == self._values:
                return
            self._values = new
            self._announcing = True
            try:
                self.changed.emit()
            finally:
                self._announcing = False
            if not self._announce_again:
                return
        logger.warning("The reader's values kept changing while announced")

    def _on_rows_changed(self) -> None:
        try:
            self._model.set_range(self._window.rows())
        except Exception:
            logger.exception("The reader could not show its pages")
