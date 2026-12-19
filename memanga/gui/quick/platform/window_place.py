"""Where the window opens, and what is stored of it for the next start.

Two keys of the per-user interface settings:

- ``window/rect``: "x,y,width,height" of the normal window (neither
  maximised nor fullscreen), in Qt's device independent pixels;
- ``window/maximized``.

Fullscreen and minimised are never stored, nor a rectangle that fills a
screen (a maximise or full screen on its way). ``WindowPlace`` reads the keys
once, before the window is made; ``PlaceKeeper`` follows the window and
writes them. Wayland places windows itself: there the size and the
maximised state come back, the position does not.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Sequence

from PySide6.QtCore import Property, QObject, QSettings, QTimer, Slot
from PySide6.QtGui import QGuiApplication, QWindow
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core.guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

# (x, y, width, height)
Rect = tuple[int, int, int, int]

RECT_KEY = "window/rect"
MAXIMIZED_KEY = "window/maximized"
# The sizes of ``Theme/Metrics.qml``.
DEFAULT_SIZE = (1100, 750)
MINIMUM_SIZE = (900, 600)
# The part of the window's top that must lie on a screen to move it by.
GRIP = (120, 40)
# The room kept above a window placed here for the system's title bar.
TITLE_BAR = 40
SETTLE_MS = 500
# A smaller difference is the rounding of a fractional scale, not a move.
ROUNDING = 2


def parse(stored: Any) -> Rect | None:
    """The rectangle written as ``stored``, or None for anything else."""
    try:
        x, y, width, height = (int(part) for part in str(stored).split(","))
    except ValueError:
        return None
    return (x, y, width, height) if width > 0 and height > 0 else None


def _stored_flag(settings: Any) -> bool:
    # The INI format gives the text back, the others a bool or a number.
    return str(settings.value(MAXIMIZED_KEY, "")).lower() in ("1", "true")


def _overlap(one: Rect, other: Rect) -> tuple[int, int]:
    """The width and height two rectangles share."""
    across = min(one[0] + one[2], other[0] + other[2]) - max(one[0], other[0])
    down = min(one[1] + one[3], other[1] + other[3]) - max(one[1], other[1])
    return max(0, across), max(0, down)


def _screen_of(rect: Rect, screens: Sequence[Rect]) -> Rect:
    """The screen that holds most of ``rect``, else the nearest one."""
    x, y = rect[0] + rect[2] // 2, rect[1] + rect[3] // 2

    def rank(screen: Rect) -> tuple[int, int]:
        across, down = _overlap(rect, screen)
        dx = max(screen[0] - x, 0, x - (screen[0] + screen[2]))
        dy = max(screen[1] - y, 0, y - (screen[1] + screen[3]))
        return across * down, -(dx * dx + dy * dy)

    return max(screens, key=rank)


def _reachable(rect: Rect, screens: Sequence[Rect]) -> bool:
    """Whether enough of the middle third of the top is on one screen."""
    third = rect[2] // 3
    grip = (rect[0] + third, rect[1], third, GRIP[1])
    return any(across >= GRIP[0] and down >= GRIP[1]
               for across, down in (_overlap(grip, screen) for screen in screens))


def _onto(rect: Rect, screen: Rect, minimum: tuple[int, int], title_bar: int) -> Rect:
    """``rect`` moved the least that puts it on ``screen`` below the title
    bar, and made smaller where it does not fit (never below ``minimum``)."""
    left, top, across, down = screen
    top, down = top + title_bar, down - title_bar
    width = max(minimum[0], min(rect[2], across))
    height = max(minimum[1], min(rect[3], down))
    return (max(left, min(rect[0], left + across - width)),
            max(top, min(rect[1], top + down - height)), width, height)


def place(stored: Any, maximized: bool, screens: Sequence[Rect], minimum: tuple[int, int],
          default: tuple[int, int], title_bar: int = 0) -> tuple[int, int, int, int, bool]:
    """``(x, y, width, height, maximized)`` to open the window with.
    ``screens``: the available area of each screen, the primary one first.
    A stored place is kept while its top can be reached and its size fits
    the screen; otherwise it is moved onto the nearest screen. Without a
    readable one the default size is centred on the primary screen."""
    if not screens:
        return (0, 0, *default, maximized)
    rect = parse(stored)
    if rect is None:
        left, top, across, down = screens[0]
        width, height = default
        centred = (left + (across - width) // 2, top + (down - height) // 2, width, height)
        return (*_onto(centred, screens[0], minimum, title_bar), maximized)
    x, y, width, height = rect
    rect = (x, y, max(width, minimum[0]), max(height, minimum[1]))
    screen = _screen_of(rect, screens)
    fits = width <= screen[2] and height <= screen[3]
    if not fits or not _reachable(rect, screens):
        rect = _onto(rect, screen, minimum, title_bar)
    return (*rect, maximized)


def fills_a_screen(rect: Rect, screens: Sequence[Rect]) -> bool:
    """Whether ``rect`` covers the available area of one of ``screens``,
    each edge within ``ROUNDING``: a maximised or full-screen window
    reported before its state (macOS reports the full-screen rectangle
    while the window is still windowed)."""
    x, y, width, height = rect
    return any(x <= left + ROUNDING and y <= top + ROUNDING
               and x + width >= left + across - ROUNDING
               and y + height >= top + down - ROUNDING
               for left, top, across, down in screens)


def available_areas() -> list[Rect]:
    """The available area of every screen, the primary one first."""
    primary = QGuiApplication.primaryScreen()
    others = [screen for screen in QGuiApplication.screens() if screen != primary]
    areas = [screen.availableGeometry() for screen in [primary, *others] if screen is not None]
    return [(area.x(), area.y(), area.width(), area.height()) for area in areas]


@QmlElement
@QmlUncreatable("Created by the application")
class WindowPlace(QObject):
    """The place the window is made with, fixed for the run. ``title_bar``:
    the room for the system's title bar (0 without one). ``screens``: the
    available areas (the system's unless given)."""

    def __init__(self, settings: Any, *, title_bar: int = 0,
                 screens: Sequence[Rect] | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._place = place(settings.value(RECT_KEY, ""), _stored_flag(settings),
                            available_areas() if screens is None else screens,
                            MINIMUM_SIZE, DEFAULT_SIZE, title_bar)

    def _get_x(self) -> int:
        return self._place[0]

    def _get_y(self) -> int:
        return self._place[1]

    def _get_width(self) -> int:
        return self._place[2]

    def _get_height(self) -> int:
        return self._place[3]

    def _get_maximized(self) -> bool:
        return self._place[4]

    x = Property(int, _get_x, constant=True)
    y = Property(int, _get_y, constant=True)
    width = Property(int, _get_width, constant=True)
    height = Property(int, _get_height, constant=True)
    maximized = Property(bool, _get_maximized, constant=True)


class PlaceKeeper(QObject):
    """Stores the window's normal rectangle and whether it is maximised.

    A change counts once the window has rested for ``SETTLE_MS``: Windows
    reports the maximised rectangle just before the maximised state. A
    rectangle that fills a screen is never stored, however long it rested:
    macOS reports the full-screen one before the state, later than that.
    ``asked_rect``: turns the window's rectangle into the one to make it
    with (``WindowChrome.asked_rect``). ``screens``: the available areas
    now (tests). ``timer``: makes the timer (tests)."""

    def __init__(self, settings: Any, *, asked_rect: Callable[[Rect], Rect] = lambda rect: rect,
                 screens: Callable[[], Sequence[Rect]] = available_areas,
                 timer: Callable[[QObject], Any] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._asked_rect = asked_rect
        self._screens = screens
        self._screens_failed = False
        self._window: Any = None
        self._windowed = False
        # The windowed rectangle seen last, not settled yet.
        self._seen: Rect | None = None
        self._rect = parse(settings.value(RECT_KEY, ""))
        self._maximized = _stored_flag(settings)
        self._written = (self._rect, self._maximized)
        self._failed = False
        self._timer = (timer if timer is not None else QTimer)(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SETTLE_MS)
        self._timer.timeout.connect(self._settle)

    def watch(self, window: Any) -> None:
        """Follow ``window``."""
        self._window = window
        self._windowed = window.visibility() == QWindow.Visibility.Windowed
        for signal in (window.xChanged, window.yChanged, window.widthChanged,
                       window.heightChanged):
            signal.connect(self._geometry_changed)
        window.visibilityChanged.connect(self._visibility_changed)

    def _read(self) -> Rect:
        window = self._window
        return self._asked_rect((window.x(), window.y(), window.width(), window.height()))

    @guarded
    def _geometry_changed(self, _value=None) -> None:
        if self._window is None or self._window.visibility() != QWindow.Visibility.Windowed:
            return
        self._seen = self._read()
        self._timer.start()

    @guarded
    def _visibility_changed(self, _visibility=None) -> None:
        if self._window is None:
            return
        visibility = self._window.visibility()
        if visibility == QWindow.Visibility.Hidden:
            return  # closed: the state it had is the one to keep
        self._windowed = visibility == QWindow.Visibility.Windowed
        if not self._windowed:
            self._seen = None
        if self._windowed or visibility == QWindow.Visibility.Maximized:
            self._maximized = not self._windowed
            self._timer.start()

    @Slot()
    @guarded
    def _settle(self) -> None:
        if self._window is None:
            return
        if self._windowed and self._window.visibility() == QWindow.Visibility.Windowed:
            self._seen = self._read()
        self._write()

    def flush(self) -> None:
        """The end of the run: write what is known, without reading the
        window again, and stop following it."""
        self._window = None
        self._timer.stop()
        self._write()

    def _fills_a_screen(self, rect: Rect) -> bool:
        """``fills_a_screen`` over the screens there are now; False when
        they cannot be read (logged once)."""
        try:
            return fills_a_screen(rect, self._screens())
        except Exception:
            if not self._screens_failed:
                self._screens_failed = True
                logger.exception("The screens could not be read for the window's place")
            return False

    def _write(self) -> None:
        seen, self._seen = self._seen, None
        changed = seen is not None and (self._rect is None or any(
            abs(new - old) > ROUNDING for new, old in zip(seen, self._rect)))
        if changed and not self._fills_a_screen(seen):
            self._rect = seen
        now = (self._rect, self._maximized)
        if now == self._written:
            return
        try:
            if self._rect is not None:
                self._settings.setValue(RECT_KEY, ",".join(str(part) for part in self._rect))
            self._settings.setValue(MAXIMIZED_KEY, self._maximized)
            self._settings.sync()
            if self._settings.status() != QSettings.Status.NoError:
                raise OSError(f"the settings report {self._settings.status()}")
            self._written = now
        except Exception:
            if not self._failed:
                self._failed = True
                logger.exception("The window's place could not be stored")
