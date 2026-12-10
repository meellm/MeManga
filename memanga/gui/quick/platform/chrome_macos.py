"""MeManga's own title bar on macOS. The window stays a native window with
the system's real traffic lights; the title bar's background and title
go and the content reaches the window's top, so the 54 px bars sit
under the lights and start to the right of them.

Three window settings do it, in this order: the full-size content bit of
the style mask, a transparent title bar, a hidden title. An empty
unified toolbar makes the title bar tall enough to centre the lights in
the bar (macOS 11 or later); without it they stay near the top, which is
logged, not a failure. Moving and zooming are S45's drag area; resizing,
fullscreen and tiling are the system's.

Used when ``gui.native_title_bar`` is false (or with
``MEMANGA_WINDOW_CHROME=custom``) until it is the default in
``chrome_select.DEFAULTS``. An install that fails restores what it
changed and leaves the system title bar for the run (``mode`` is then
"native"). After any window state change the three settings are checked
and applied again (the system and Qt may rewrite the style mask); three
failures stop that and report ``failed("reapply")``.

The Objective-C runtime is reached through ``objc`` only, and loaded in
``install``: this module imports on every system.
"""

from __future__ import annotations

import ctypes
import logging
from typing import Any, Callable

from PySide6.QtCore import QTimer, Slot
from PySide6.QtGui import QWindow

from ..core.guard import guarded
from . import objc
from .chrome import CUSTOM, FAILED_REAPPLY, NATIVE, WindowChrome

logger = logging.getLogger("memanga.gui.quick")

# NSWindowStyleMaskFullSizeContentView.
FULL_SIZE_CONTENT_VIEW = 1 << 15
# NSWindowTitleHidden.
TITLE_HIDDEN = 1
# NSWindowToolbarStyleUnified (macOS 11).
TOOLBAR_STYLE_UNIFIED = 3
TOOLBAR_IDENTIFIER = b"MeMangaTitleBar"

# The bars' content clear of the lights: the app bar's brand at
# 20 + 74 = 94 and "Add manga" 20 + 2 = 22 from the right; the reader's
# first control at 14 + 68 = 82 and its last 14 + 8 = 22 from the right.
LEFT_INSET = 74
RIGHT_INSET = 2
READER_LEFT_INSET = 68
READER_RIGHT_INSET = 8
# Failures of the check after a state change before it stops.
MAX_REAPPLY_ERRORS = 3

_NSUInteger = ctypes.c_ulong
_NSInteger = ctypes.c_long
_BOOL = ctypes.c_bool


def _later(function: Callable[[], Any]) -> None:
    QTimer.singleShot(0, function)


class MacChrome(WindowChrome):
    """The bars under the system's traffic lights. ``load``: makes the
    Objective-C runtime (``objc.load`` unless given); ``later``: runs a
    function once the current event is done (a zero timer unless
    given)."""

    def __init__(self, parent=None, *, load: Callable[[], Any] | None = None,
                 later: Callable[[Callable[[], Any]], Any] | None = None) -> None:
        super().__init__(parent)
        self._load = load or objc.load
        self._later = later or _later
        self._runtime: Any = None
        self._ns_window: int | None = None
        # styleMask, titleVisibility, titlebarAppearsTransparent before
        # install.
        self._saved: tuple[int, int, bool] | None = None
        self._toolbar: int | None = None
        # False once install failed: native values.
        self._active = True
        self._applied = False
        self._reapply_errors = 0
        self._reapply_stopped = False

    # ── set-up ────────────────────────────────────────────────────────

    def install(self, window: QWindow) -> None:
        """Steps 1 to 5 of the design note; any failure goes on to
        ``attach`` (which reports ``install``) after what was changed is
        restored."""
        try:
            runtime = self._load()
            view = int(window.winId())
            if not view:
                raise RuntimeError("The window has no native view")
            ns_window = runtime.send(view, "window")
            if not ns_window:
                raise RuntimeError("The window's view has no NSWindow")
            self._runtime, self._ns_window = runtime, int(ns_window)
            self._saved = (
                int(runtime.send(ns_window, "styleMask", restype=_NSUInteger)),
                int(runtime.send(ns_window, "titleVisibility", restype=_NSInteger)),
                bool(runtime.send(ns_window, "titlebarAppearsTransparent", restype=_BOOL)),
            )
        except Exception:
            self._deactivate()
            raise
        try:
            self._apply()
            self._attach_toolbar()
            window.windowStateChanged.connect(self._state_changed)
        except Exception:
            self._restore()
            self._deactivate()
            raise
        self._applied = True

    def _apply(self) -> None:
        """The full-size content bit, a transparent title bar and a hidden
        title, in that order."""
        runtime, ns_window = self._runtime, self._ns_window
        mask = int(runtime.send(ns_window, "styleMask", restype=_NSUInteger))
        runtime.send(ns_window, "setStyleMask:", mask | FULL_SIZE_CONTENT_VIEW, restype=None,
                     argtypes=(_NSUInteger,))
        runtime.send(ns_window, "setTitlebarAppearsTransparent:", True, restype=None,
                     argtypes=(_BOOL,))
        runtime.send(ns_window, "setTitleVisibility:", TITLE_HIDDEN, restype=None,
                     argtypes=(_NSInteger,))

    def _restore(self) -> None:
        """The three saved values back, each on its own."""
        if self._saved is None:
            return
        mask, visibility, transparent = self._saved
        steps = (("setStyleMask:", mask, _NSUInteger),
                 ("setTitlebarAppearsTransparent:", transparent, _BOOL),
                 ("setTitleVisibility:", visibility, _NSInteger))
        for selector, value, kind in steps:
            try:
                self._runtime.send(self._ns_window, selector, value, restype=None,
                                   argtypes=(kind,))
            except Exception:
                logger.exception("The window's %s could not be restored", selector)

    def _attach_toolbar(self) -> None:
        """An empty unified toolbar, each call only when the object
        answers it. Never raises: without it the lights stay at the
        system's place."""
        runtime, ns_window = self._runtime, self._ns_window
        try:
            toolbar_class = runtime.cls("NSToolbar")
            string_class = runtime.cls("NSString")
            if not (runtime.responds(toolbar_class, "alloc")
                    and runtime.responds(string_class, "stringWithUTF8String:")
                    and runtime.responds(ns_window, "setToolbar:")):
                logger.info("No toolbar for the title bar: the lights stay at their place")
                return
            toolbar = runtime.send(toolbar_class, "alloc")
            if not runtime.responds(toolbar, "initWithIdentifier:"):
                logger.info("No toolbar for the title bar: the lights stay at their place")
                return
            identifier = runtime.send(string_class, "stringWithUTF8String:", TOOLBAR_IDENTIFIER,
                                      argtypes=(ctypes.c_char_p,))
            toolbar = runtime.send(toolbar, "initWithIdentifier:", identifier,
                                   argtypes=(ctypes.c_void_p,))
            if not toolbar:
                logger.info("The title bar's toolbar could not be made")
                return
            if runtime.responds(toolbar, "setShowsBaselineSeparator:"):
                runtime.send(toolbar, "setShowsBaselineSeparator:", False, restype=None,
                             argtypes=(_BOOL,))
            runtime.send(ns_window, "setToolbar:", toolbar, restype=None,
                         argtypes=(ctypes.c_void_p,))
            self._toolbar = int(toolbar)
            if runtime.responds(ns_window, "setToolbarStyle:"):
                runtime.send(ns_window, "setToolbarStyle:", TOOLBAR_STYLE_UNIFIED, restype=None,
                             argtypes=(_NSInteger,))
            else:
                logger.info("No unified toolbar before macOS 11: the lights stay near the top")
        except Exception:
            logger.exception("The title bar's toolbar could not be attached")

    def _deactivate(self) -> None:
        was_active, self._active = self._active, False
        if was_active:
            self.changed.emit()

    # ── after a state change ──────────────────────────────────────────

    def _state_changed(self, _state=None) -> None:
        # After Qt and the system are done with the change.
        self._later(self._reapply)

    @Slot()
    @guarded
    def _reapply(self) -> None:
        """Outside fullscreen, apply the three settings again when one of
        them was lost; three failures stop it and report ``reapply``."""
        if not self._applied or self._reapply_stopped or self._get_fullscreen():
            return
        runtime, ns_window = self._runtime, self._ns_window
        try:
            mask = int(runtime.send(ns_window, "styleMask", restype=_NSUInteger))
            transparent = bool(runtime.send(ns_window, "titlebarAppearsTransparent",
                                            restype=_BOOL))
            visibility = int(runtime.send(ns_window, "titleVisibility", restype=_NSInteger))
            if mask & FULL_SIZE_CONTENT_VIEW and transparent and visibility == TITLE_HIDDEN:
                return
            logger.info("The window lost MeManga's title bar settings; applying them again")
            self._apply()
        except Exception:
            logger.exception("MeManga's title bar settings could not be applied again")
            self._reapply_errors += 1
            if self._reapply_errors >= MAX_REAPPLY_ERRORS:
                self._reapply_stopped = True
                self._fail(FAILED_REAPPLY)

    # ── what QML reads ────────────────────────────────────────────────

    def _windowed(self, inset: int) -> int:
        return inset if self._active and not self._get_fullscreen() else 0

    def _get_mode(self) -> str:
        return CUSTOM if self._active else NATIVE

    def _get_left_inset(self) -> int:
        return self._windowed(LEFT_INSET)

    def _get_right_inset(self) -> int:
        return self._windowed(RIGHT_INSET)

    def _get_reader_left_inset(self) -> int:
        return self._windowed(READER_LEFT_INSET)

    def _get_reader_right_inset(self) -> int:
        return self._windowed(READER_RIGHT_INSET)

    def _get_button_side(self) -> str:
        return "left"
