"""Windows: the window stays hidden until its first frame is drawn.

Between the window's show (the end of ``engine.load``) and its first
presented frame the native window has no content, and Windows composes
it white. ``FirstFrame`` cloaks the window in the compositor
(``DWMWA_CLOAK``: composed, not shown; the window keeps its style, place
and swap chain) right after the load, and uncloaks it once, on the first
of: its first swapped frame, a graphics error, the limit timer, or the
window being hidden. A cloak that fails leaves the window as it was.

``ctypes`` is used here only, and this module imports on every system:
``dwmapi`` is loaded inside :func:`dwm_cloak`. Only :func:`cover` decides by
the platform.
"""

from __future__ import annotations

import ctypes
import logging
from typing import Any, Callable

from PySide6.QtCore import QElapsedTimer, QObject, Qt, QTimer, Slot
from PySide6.QtGui import QWindow
from PySide6.QtQuick import QQuickWindow

from .chrome_windows import _bind

logger = logging.getLogger("memanga.gui.quick")

# dwmapi.h DWMWINDOWATTRIBUTE.
DWMWA_CLOAK = 13
# The longest the window stays hidden without a frame.
LIMIT_MS = 1500
# The wait before a failed uncloak is tried once more.
RETRY_MS = 100

Cloak = Callable[[int, bool], bool]


def _set_window_attribute() -> Any:
    """``DwmSetWindowAttribute`` (Windows only: elsewhere ``ctypes.WinDLL``
    does not exist and this raises AttributeError)."""
    dll = ctypes.WinDLL("dwmapi")
    return _bind(dll, "DwmSetWindowAttribute", ctypes.c_long, ctypes.c_void_p,
                 ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32)


def dwm_cloak(hwnd: int, on: bool) -> bool:
    """Cloak (``on``) or uncloak the window ``hwnd``; whether the system
    accepted it (the HRESULT is S_OK)."""
    set_attribute = _set_window_attribute()
    value = ctypes.c_int(1 if on else 0)  # BOOL
    return set_attribute(hwnd, DWMWA_CLOAK, ctypes.byref(value), ctypes.sizeof(value)) == 0


class FirstFrame(QObject):
    """Keeps ``window`` cloaked from :meth:`start` until it is revealed.
    ``cloak``: the native call (:func:`dwm_cloak` unless given); ``timer``:
    makes the limit timer (tests)."""

    def __init__(self, window: Any, *, cloak: Cloak | None = None,
                 timer: Callable[[QObject], Any] | None = None, limit_ms: int = LIMIT_MS,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._window = window
        self._cloak = cloak if cloak is not None else dwm_cloak
        self._hwnd = 0
        self._limit_ms = limit_ms
        # "waiting" from a successful cloak; "revealing" once an uncloak
        # was asked for; "done" after it (or a give-up).
        self._phase = "idle"
        self._why = ""
        self._failures = 0
        self._connections: list[Any] = []
        self._clock = QElapsedTimer()
        self._timer = (timer if timer is not None else QTimer)(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timed_out)

    def start(self) -> bool:
        """Cloak the window; whether it is now hidden. A cloak that fails
        is logged once and nothing else is connected."""
        try:
            self._hwnd = int(self._window.winId())
            cloaked = bool(self._cloak(self._hwnd, True))
        except Exception as error:
            logger.info("Window: not hidden until its first frame (%s)", error)
            return False
        if not cloaked:
            logger.info("Window: not hidden until its first frame (the system refused)")
            return False
        self._phase = "waiting"
        self._clock.start()
        window = self._window
        queued = Qt.ConnectionType.QueuedConnection
        # Queued: the render thread reports the frame and the error. Each
        # connection is kept, so the reveal removes exactly these.
        self._connections = [
            window.frameSwapped.connect(self._frame_swapped, queued),
            window.sceneGraphError.connect(self._graphics_failed, queued),
            window.visibilityChanged.connect(self._visibility_changed),
        ]
        self._timer.setInterval(self._limit_ms)
        self._timer.start()
        # One more frame, swapped after the cloak: a frame drawn before
        # it was reported before the connection.
        window.update()
        return True

    @Slot()
    def _frame_swapped(self) -> None:
        self._reveal("its first frame")

    @Slot(QQuickWindow.SceneGraphError, str)
    def _graphics_failed(self, _error=None, _message="") -> None:
        self._reveal("a graphics error")

    def _visibility_changed(self, _visibility=None) -> None:
        if self._window.visibility() == QWindow.Visibility.Hidden:
            self._reveal("it was hidden")

    @Slot()
    def _timed_out(self) -> None:
        if self._phase == "waiting":
            self._reveal("the limit")
        elif self._phase == "revealing":
            self._uncloak()

    def _reveal(self, why: str) -> None:
        """The first call uncloaks; later ones change nothing."""
        if self._phase != "waiting":
            return
        self._phase, self._why = "revealing", why
        self._timer.stop()
        connections, self._connections = self._connections, []
        for connection in connections:
            try:
                removed = bool(QObject.disconnect(connection))
            except Exception:
                removed = False
            if not removed:
                # The phase still keeps a late call out; the uncloak must
                # happen whatever this says.
                logger.warning("Window: a first-frame connection could not be removed")
        self._uncloak()

    def _uncloak(self) -> None:
        try:
            shown = bool(self._cloak(self._hwnd, False))
            problem = "" if shown else "the system refused"
        except Exception as error:
            shown, problem = False, str(error) or type(error).__name__
        if shown:
            self._phase = "done"
            logger.info("Window: shown after %s (%d ms)", self._why, self._clock.elapsed())
            return
        self._failures += 1
        if self._failures == 1:
            logger.warning("Window: could not be shown (%s); trying once more", problem)
            self._timer.setInterval(RETRY_MS)
            self._timer.start()
        else:
            self._phase = "done"
            logger.error("Window: could not be shown (%s)", problem)


def cover(platform: str, window: Any, *, cloak: Cloak | None = None,
          timer: Callable[[QObject], Any] | None = None) -> FirstFrame | None:
    """On Windows (``platform`` is ``sys.platform``), ``window`` hidden
    until its first frame by a :class:`FirstFrame` it owns; None elsewhere
    and when the window could not be hidden. ``cloak``, ``timer``: tests."""
    if platform != "win32":
        return None
    try:
        made = FirstFrame(window, cloak=cloak, timer=timer, parent=window)
    except Exception:
        logger.exception("Window: not hidden until its first frame")
        return None
    if made.start():
        return made
    made.deleteLater()
    return None
