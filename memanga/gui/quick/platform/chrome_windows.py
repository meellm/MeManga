"""MeManga's own title bar on Windows. The window keeps the system's frame
styles (shadow, snapping, the system's animations and its window menu)
but loses the system title bar: the 54 px bars are the caption.

A native event filter answers four of the window's messages:

- ``WM_NCCALCSIZE``: the client area is the whole window (inset by the
  frame while maximised, which reaches past the screen's edges);
- ``WM_NCHITTEST``: the resize borders, the maximise button (the system's
  own area, so Windows 11 shows its snap layouts over it), the bar's
  controls and the caption (``hit_test``);
- the non-client mouse messages over the maximise button: its hover and
  press for QML (``maxHovered``, ``maxPressed``), and the click.

Used when ``gui.native_title_bar`` is false (or with
``MEMANGA_WINDOW_CHROME=custom``) until it is the default in
``chrome_select.DEFAULTS``. If ``install`` fails, the filter is removed
and the window keeps the system title bar for the run (``mode`` is then
"native"); a filter that raises three times removes itself, gives the
title bar back and reports ``failed("filter")``.

``ctypes`` is used here only, and this module imports on every system:
``user32`` is loaded inside ``install``.
"""

from __future__ import annotations

import ctypes
import logging
from typing import Any, Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QTimer, Slot
from PySide6.QtGui import QWindow

from ..core.guard import guarded
from . import hit_test
from .chrome import CUSTOM, FAILED_FILTER, NATIVE, WindowChrome
from .chrome_linux import APP_RIGHT_INSET, READER_RIGHT_INSET

logger = logging.getLogger("memanga.gui.quick")

# The event types of a message to one of the application's windows (the
# second is not expected for them; the window handle is checked anyway).
EVENT_TYPES = frozenset({b"windows_generic_MSG", b"windows_dispatcher_MSG"})

# Messages (winuser.h).
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCLBUTTONDBLCLK = 0x00A3
WM_NCMOUSELEAVE = 0x02A2
HANDLED_MESSAGES = frozenset({WM_NCCALCSIZE, WM_NCHITTEST, WM_NCMOUSEMOVE, WM_NCLBUTTONDOWN,
                              WM_NCLBUTTONUP, WM_NCLBUTTONDBLCLK, WM_NCMOUSELEAVE})

# TrackMouseEvent flags.
TME_LEAVE = 0x00000002
TME_NONCLIENT = 0x00000010

# GetSystemMetricsForDpi indexes.
SM_CYCAPTION = 4
SM_CXSIZEFRAME = 32
SM_CYSIZEFRAME = 33
SM_CXPADDEDBORDER = 92

# SetWindowPos flags.
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020

USER_DEFAULT_DPI = 96
# The resize border inside the window, in logical pixels.
BORDER = 8
# Exceptions in the filter after which it removes itself.
MAX_ERRORS = 3

NOT_HANDLED = (False, 0)


class MSG(ctypes.Structure):
    """winuser.h ``MSG`` (``pt`` as two fields)."""

    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint32),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint32),
        ("pt_x", ctypes.c_int32),
        ("pt_y", ctypes.c_int32),
    ]


class RECT(ctypes.Structure):
    """windef.h ``RECT`` (``LONG`` is 32 bits on Windows)."""

    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


class TRACKMOUSEEVENT(ctypes.Structure):
    """winuser.h ``TRACKMOUSEEVENT``."""

    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("hwndTrack", ctypes.c_void_p),
        ("dwHoverTime", ctypes.c_uint32),
    ]


def _bind(dll: Any, name: str, restype: Any, *argtypes: Any) -> Any:
    function = getattr(dll, name)
    function.restype = restype
    function.argtypes = list(argtypes)
    return function


def _failed(name: str) -> OSError:
    error = ctypes.get_last_error()
    return OSError(error, f"{name} failed (error {error})")


class User32:
    """The ``user32`` functions this backend calls, each with its exact
    argument and result types. ``dll`` is the loaded library; without it
    ``user32`` is loaded (Windows only: elsewhere ``ctypes.WinDLL`` does
    not exist and this raises AttributeError). A function the system
    lacks (``GetDpiForWindow`` and ``GetSystemMetricsForDpi`` need
    Windows 10 1607) raises AttributeError here."""

    def __init__(self, dll: Any = None) -> None:
        if dll is None:
            dll = ctypes.WinDLL("user32", use_last_error=True)
        hwnd, rect_p = ctypes.c_void_p, ctypes.POINTER(RECT)
        self._get_window_rect = _bind(dll, "GetWindowRect", ctypes.c_int, hwnd, rect_p)
        self._set_window_pos = _bind(dll, "SetWindowPos", ctypes.c_int, hwnd, hwnd, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
        self._get_dpi_for_window = _bind(dll, "GetDpiForWindow", ctypes.c_uint, hwnd)
        self._get_system_metrics_for_dpi = _bind(dll, "GetSystemMetricsForDpi", ctypes.c_int,
                                                 ctypes.c_int, ctypes.c_uint)
        self._is_zoomed = _bind(dll, "IsZoomed", ctypes.c_int, hwnd)
        self._track_mouse_event = _bind(dll, "TrackMouseEvent", ctypes.c_int,
                                        ctypes.POINTER(TRACKMOUSEEVENT))

    def window_rect(self, hwnd: int) -> hit_test.Rect:
        """The window's rectangle on the screen, frame included."""
        rect = RECT()
        if not self._get_window_rect(hwnd, ctypes.byref(rect)):
            raise _failed("GetWindowRect")
        return rect.left, rect.top, rect.right, rect.bottom

    def frame_changed(self, hwnd: int) -> None:
        """Make the system ask for the client area again
        (``WM_NCCALCSIZE``), nothing else changed."""
        flags = SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER
        if not self._set_window_pos(hwnd, None, 0, 0, 0, 0, flags):
            raise _failed("SetWindowPos")

    def dpi(self, hwnd: int) -> int:
        """The window's DPI (96 at 100 %; 96 if the system gives none)."""
        return int(self._get_dpi_for_window(hwnd)) or USER_DEFAULT_DPI

    def metric(self, index: int, dpi: int) -> int:
        return int(self._get_system_metrics_for_dpi(index, dpi))

    def is_zoomed(self, hwnd: int) -> bool:
        """Whether the window is maximised, as the system has it now."""
        return bool(self._is_zoomed(hwnd))

    def track_leave(self, hwnd: int) -> None:
        """Ask for ``WM_NCMOUSELEAVE`` when the pointer leaves the
        window's non-client area."""
        event = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), TME_LEAVE | TME_NONCLIENT, hwnd, 0)
        if not self._track_mouse_event(ctypes.byref(event)):
            raise _failed("TrackMouseEvent")


def _type_name(event_type: Any) -> bytes:
    data = getattr(event_type, "data", None)
    return bytes(data() if callable(data) else event_type)


def _rect(value: Any) -> tuple[float, float, float, float] | None:
    """``[x, y, width, height]`` from QML as ``(left, top, right, bottom)``;
    None for anything else or an empty one."""
    try:
        x, y, width, height = (float(part) for part in value)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return x, y, x + width, y + height


def _later(function: Callable[[], Any]) -> None:
    QTimer.singleShot(0, function)


class _Filter(QAbstractNativeEventFilter):
    """Hands each native message to the chrome."""

    def __init__(self, chrome: WindowsChrome) -> None:
        super().__init__()
        self._chrome = chrome

    def nativeEventFilter(self, event_type, message):  # noqa: N802 (Qt's name)
        # PySide takes (handled, result) back; a bare bool means "not
        # handled".
        return self._chrome.on_native(event_type, message)


class WindowsChrome(WindowChrome):
    """The window's caption is MeManga's bar; the system still moves,
    resizes, snaps and maximises it. ``user32``: the functions to call
    (``User32`` unless given); ``later``: runs a function once the current
    message is done (a zero timer unless given)."""

    def __init__(self, parent=None, *, user32: Any = None,
                 later: Callable[[Callable[[], Any]], Any] | None = None) -> None:
        super().__init__(parent)
        self._user32 = user32
        self._later = later or _later
        self._filter = _Filter(self)
        self._filter_app: QCoreApplication | None = None
        self._hwnd: int | None = None
        # False once install failed or the filter gave up: native values.
        self._active = True
        self._dead = False
        self._errors = 0
        self._bar_height = 0.0
        self._exclusions: list[tuple[float, float, float, float]] = []
        self._max_button: tuple[float, float, float, float] | None = None
        self._max_hovered = False
        self._max_pressed = False

    # ── set-up and teardown ───────────────────────────────────────────

    def install(self, window: QWindow) -> None:
        """Load ``user32``, install the filter on the application and make
        the system ask for the client area again. On any failure the
        filter is removed, the window keeps its title bar and the error
        goes on to ``attach`` (which reports ``install``)."""
        try:
            if self._user32 is None:
                self._user32 = User32()
            self._hwnd = int(window.winId())
            app = QCoreApplication.instance()
            if app is None:
                raise RuntimeError("no application to filter the messages of")
            app.installNativeEventFilter(self._filter)
            self._filter_app = app
            self._user32.frame_changed(self._hwnd)
        except Exception:
            self._teardown(restore_frame=False)
            raise

    def release(self) -> None:
        """Stop answering the window's messages (the end of the run)."""
        self._dead = True
        try:
            self._remove_filter()
        except Exception:
            logger.exception("The window chrome's filter could not be removed")

    def _remove_filter(self) -> None:
        app, self._filter_app = self._filter_app, None
        if app is not None:
            app.removeNativeEventFilter(self._filter)

    def _teardown(self, *, restore_frame: bool) -> None:
        """Back to the system title bar for the rest of the run."""
        self._dead = True
        try:
            self._remove_filter()
        except Exception:
            logger.exception("The window chrome's filter could not be removed")
        was_active, self._active = self._active, False
        self._max_hovered = self._max_pressed = False
        if restore_frame and self._user32 is not None and self._hwnd is not None:
            try:
                self._user32.frame_changed(self._hwnd)
            except Exception:
                logger.exception("The system title bar could not be given back")
        if was_active:
            self.changed.emit()

    @Slot()
    @guarded
    def _give_up(self) -> None:
        """After repeated errors in the filter, outside the message: the
        filter goes, the title bar comes back, the failure is reported."""
        self._teardown(restore_frame=True)
        self._fail(FAILED_FILTER)

    # ── the messages ──────────────────────────────────────────────────

    def on_native(self, event_type: Any, message: Any) -> tuple[bool, int]:
        """The filter's answer for one message: ``(handled, result)``.
        Never raises."""
        if self._dead or self._hwnd is None:
            return NOT_HANDLED
        try:
            if _type_name(event_type) not in EVENT_TYPES:
                return NOT_HANDLED
            msg = MSG.from_address(int(message))
            if msg.message not in HANDLED_MESSAGES or (msg.hwnd or 0) != self._hwnd:
                return NOT_HANDLED
            return self._handle(msg.message, int(msg.wParam), int(msg.lParam))
        except Exception:
            logger.exception("The window chrome could not handle a message")
            self._errors += 1
            if self._errors >= MAX_ERRORS and not self._dead:
                self._dead = True
                self._later(self._give_up)
            return NOT_HANDLED

    def _handle(self, message: int, wparam: int, lparam: int) -> tuple[bool, int]:
        if message == WM_NCCALCSIZE:
            return self._calc_size(wparam, lparam)
        if message == WM_NCHITTEST:
            return self._hit_test(lparam)
        over_max = wparam == hit_test.HTMAXBUTTON
        if message == WM_NCMOUSEMOVE:
            if over_max and not self._max_hovered:
                self._user32.track_leave(self._hwnd)
            self._set_max(hovered=over_max)
            # The system's own handling stays (snap layouts).
            return NOT_HANDLED
        if message == WM_NCMOUSELEAVE:
            self._set_max(hovered=False, pressed=False)
            return NOT_HANDLED
        if message in (WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK):
            if not over_max:
                self._set_max(pressed=False)
                return NOT_HANDLED
            # Taken: the system would draw its own button.
            self._set_max(hovered=True, pressed=True)
            return True, 0
        # WM_NCLBUTTONUP
        pressed = self._max_pressed
        self._set_max(pressed=False)
        if not over_max:
            return NOT_HANDLED
        if pressed:
            self._later(self.toggleMaximize)
        return True, 0

    def _frame(self, dpi: int) -> tuple[int, int]:
        """The frame's thickness at ``dpi``: horizontal, vertical."""
        padded = self._user32.metric(SM_CXPADDEDBORDER, dpi)
        return (self._user32.metric(SM_CXSIZEFRAME, dpi) + padded,
                self._user32.metric(SM_CYSIZEFRAME, dpi) + padded)

    def asked_rect(self, rect: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        """Without the frame: the window is made with the system's, and
        its client area grows by it when the filter is installed."""
        if not self._active or self._hwnd is None:
            return rect
        dpi = self._user32.dpi(self._hwnd)
        ratio = dpi / USER_DEFAULT_DPI
        side, bottom = self._frame(dpi)
        top = bottom + self._user32.metric(SM_CYCAPTION, dpi)
        side, top, bottom = (int(round(part / ratio)) for part in (side, top, bottom))
        x, y, width, height = rect
        return x + side, y + top, width - 2 * side, height - top - bottom

    def _calc_size(self, wparam: int, lparam: int) -> tuple[bool, int]:
        """With ``wParam`` true, ``lParam`` points to NCCALCSIZE_PARAMS,
        whose first member is the proposed window rectangle; what is left
        in it is the client area. Returning 0 without changing it makes
        the whole window the client area."""
        if not wparam or not lparam or self._get_fullscreen():
            return NOT_HANDLED
        if self._user32.is_zoomed(self._hwnd):
            rect = RECT.from_address(lparam)
            frame = self._frame(self._user32.dpi(self._hwnd))
            client = hit_test.client_rect((rect.left, rect.top, rect.right, rect.bottom),
                                          maximized=True, frame=frame)
            rect.left, rect.top, rect.right, rect.bottom = client
        return True, 0

    def _hit_test(self, lparam: int) -> tuple[bool, int]:
        hwnd = self._hwnd
        x, y = hit_test.point_from_lparam(lparam)
        maximized = self._user32.is_zoomed(hwnd)
        dpi = self._user32.dpi(hwnd)
        ratio = dpi / USER_DEFAULT_DPI
        frame = self._frame(dpi) if maximized else (0, 0)
        window = hit_test.client_rect(self._user32.window_rect(hwnd), maximized=maximized,
                                      frame=frame)
        max_button = self._max_button
        code = hit_test.code(
            x, y, window,
            bar_height=int(round(self._bar_height * ratio)),
            exclusions=[hit_test.scale(rect, ratio) for rect in self._exclusions],
            max_button=hit_test.scale(max_button, ratio) if max_button else None,
            border=int(round(BORDER * ratio)),
            maximized=maximized, fullscreen=self._get_fullscreen())
        return NOT_HANDLED if code is None else (True, code)

    def _set_max(self, *, hovered: bool | None = None, pressed: bool | None = None) -> None:
        before = (self._max_hovered, self._max_pressed)
        if hovered is not None:
            self._max_hovered = hovered
        if pressed is not None:
            self._max_pressed = pressed
        if (self._max_hovered, self._max_pressed) != before:
            self.changed.emit()

    def _store_bar(self, height: float, exclusions: list, max_button: list) -> None:
        try:
            self._bar_height = max(0.0, float(height))
        except (TypeError, ValueError):
            self._bar_height = 0.0
        rects = (_rect(value) for value in (exclusions or []))
        self._exclusions = [rect for rect in rects if rect is not None]
        self._max_button = _rect(max_button) if max_button else None

    # ── what QML reads ────────────────────────────────────────────────

    def _windowed(self, inset: int) -> int:
        return inset if self._active and not self._get_fullscreen() else 0

    def _get_mode(self) -> str:
        return CUSTOM if self._active else NATIVE

    def _get_right_inset(self) -> int:
        return self._windowed(APP_RIGHT_INSET)

    def _get_reader_right_inset(self) -> int:
        return self._windowed(READER_RIGHT_INSET)

    def _get_show_window_buttons(self) -> bool:
        return self._active and not self._get_fullscreen()

    def _get_system_caption(self) -> bool:
        return self._active

    def _get_max_hovered(self) -> bool:
        return self._active and self._max_hovered

    def _get_max_pressed(self) -> bool:
        return self._active and self._max_pressed
