"""Window chrome of the Qt Quick interface: how the title bar shares space
with the system's window controls, and the window actions QML may call.

This class is the native tier: the system frame stays, QML draws no
window buttons and reserves no inset. A custom backend (``chrome_linux``,
``chrome_windows``, ``chrome_macos``) derives from it and draws the
title bar in QML;
``chrome_select`` decides,
before the window is made, which one a run uses. A move or a resize the
system refuses is reported once per run (``failed``), so the next start
falls back to the system frame.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtGui import QWindow
from PySide6.QtQml import QmlElement, QmlUncreatable

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

NATIVE = "native"
CUSTOM = "custom"
# What ``failed`` reports.
FAILED_MOVE = "move"
FAILED_RESIZE = "resize"
FAILED_INSTALL = "install"
# A backend's handling of the system's messages kept failing.
FAILED_FILTER = "filter"
# A backend could not keep its window settings after a state change.
FAILED_REAPPLY = "reapply"


def _virtual(name: str):
    """A property getter that calls ``name`` on the object, so a backend's
    override is the one read."""
    def get(self):
        return getattr(self, name)()
    return get


@QmlElement
@QmlUncreatable("Created by the application")
class WindowChrome(QObject):
    """Title-bar insets and window actions for one top-level window."""

    changed = Signal()
    # The first refused move or resize of this run, or a backend that
    # could not be installed (FAILED_*); emitted once per run.
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._window: QWindow | None = None
        # The window was maximised when fullscreen began.
        self._was_maximized = False
        self._failed = False
        # Why this run uses the system frame although it was asked for
        # another one ("" or a FAILED_* / "start"); set by chrome_select.
        self.fallback = ""

    def attach(self, window: QWindow) -> None:
        """Follow ``window``: its state changes update ``maximized``,
        ``fullscreen`` and ``minimized``, and the slots act on it. The
        backend's ``install`` runs once per window; one that raises is
        reported as ``failed("install")``."""
        if self._window is window:
            return
        if self._window is not None:
            self._window.windowStateChanged.disconnect(self._on_state_changed)
        self._window = window
        window.windowStateChanged.connect(self._on_state_changed)
        try:
            self.install(window)
        except Exception:
            logger.exception("The window chrome could not be installed")
            self._fail(FAILED_INSTALL)
        self.changed.emit()

    def install(self, window: QWindow) -> None:
        """What a backend sets up on ``window``; nothing here."""

    def _fail(self, kind: str) -> None:
        if self._failed:
            return
        self._failed = True
        logger.warning("The window chrome failed: %s", kind)
        self.failed.emit(kind)

    def window(self) -> QWindow | None:
        """The window followed now (None before ``attach``)."""
        return self._window

    def asked_rect(self, rect: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        """The ``(x, y, width, height)`` to make the window with so that
        it is at ``rect`` once this chrome is installed."""
        return rect

    def _on_state_changed(self, _state=None) -> None:
        self.changed.emit()

    def _has_state(self, state: Qt.WindowState) -> bool:
        if self._window is None:
            return False
        return bool(self._window.windowStates() & state)

    def _get_mode(self) -> str:
        return NATIVE

    def _get_frameless(self) -> bool:
        return False

    def _get_left_inset(self) -> int:
        return 0

    def _get_right_inset(self) -> int:
        return 0

    def _get_reader_left_inset(self) -> int:
        return 0

    def _get_reader_right_inset(self) -> int:
        return 0

    def _get_button_side(self) -> str:
        return "right"

    def _get_show_window_buttons(self) -> bool:
        return False

    def _get_system_caption(self) -> bool:
        return False

    def _get_max_hovered(self) -> bool:
        return False

    def _get_max_pressed(self) -> bool:
        return False

    def _get_maximized(self) -> bool:
        return self._has_state(Qt.WindowState.WindowMaximized)

    def _get_fullscreen(self) -> bool:
        return self._has_state(Qt.WindowState.WindowFullScreen)

    def _get_minimized(self) -> bool:
        return self._has_state(Qt.WindowState.WindowMinimized)

    @Slot(bool)
    def setFullscreen(self, on: bool) -> None:
        """Make the window fullscreen, or give back the state it had: a
        window that was maximised is maximised again. A window already in
        the asked state is left alone."""
        window = self._window
        if window is None:
            return
        if on:
            if not self._get_fullscreen():
                self._was_maximized = self._get_maximized()
                window.showFullScreen()
        elif self._get_fullscreen():
            if self._was_maximized:
                window.showMaximized()
            else:
                window.showNormal()

    @Slot()
    def minimize(self) -> None:
        if self._window is not None:
            self._window.showMinimized()

    @Slot()
    def toggleMaximize(self) -> None:
        if self._window is None:
            return
        if self._get_maximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    @Slot()
    def close(self) -> None:
        if self._window is not None:
            self._window.close()

    @Slot(float, "QVariantList", "QVariantList")
    def setBar(self, height: float, exclusions: list, max_button: list) -> None:
        """The shown bar's layout, in logical pixels of the window: its
        ``height``, the ``[x, y, width, height]`` of each control on it
        (``exclusions``) and of the maximise button (``max_button``, empty
        without one). Used by a backend whose caption is the system's
        (``systemCaption``); ignored here."""
        self._store_bar(height, exclusions, max_button)

    def _store_bar(self, height: float, exclusions: list, max_button: list) -> None:
        """What a backend keeps of ``setBar``; nothing here."""

    def release(self) -> None:
        """Undo what ``install`` set up, at the end of the run; nothing
        here. Never raises."""

    @Slot(result=bool)
    def startMove(self) -> bool:
        """Let the system move the window with the pointer; its answer
        (False without a window). A refusal is reported once."""
        if self._window is None:
            return False
        moved = bool(self._window.startSystemMove())
        if not moved:
            self._fail(FAILED_MOVE)
        return moved

    @Slot(int, result=bool)
    def startResize(self, edges: int) -> bool:
        """``edges`` is a combination of Qt.Edge values from QML; the
        system's answer (False without a window). A refusal is reported
        once."""
        if self._window is None:
            return False
        resized = bool(self._window.startSystemResize(Qt.Edge(edges)))
        if not resized:
            self._fail(FAILED_RESIZE)
        return resized

    # A backend that could not be installed reports "native" from then on.
    mode = Property(str, _virtual("_get_mode"), notify=changed)
    frameless = Property(bool, _virtual("_get_frameless"), constant=True)
    leftInset = Property(int, _virtual("_get_left_inset"), notify=changed)
    rightInset = Property(int, _virtual("_get_right_inset"), notify=changed)
    readerLeftInset = Property(int, _virtual("_get_reader_left_inset"), notify=changed)
    readerRightInset = Property(int, _virtual("_get_reader_right_inset"), notify=changed)
    buttonSide = Property(str, _virtual("_get_button_side"), notify=changed)
    showWindowButtons = Property(bool, _virtual("_get_show_window_buttons"), notify=changed)
    maximized = Property(bool, _virtual("_get_maximized"), notify=changed)
    fullscreen = Property(bool, _virtual("_get_fullscreen"), notify=changed)
    minimized = Property(bool, _virtual("_get_minimized"), notify=changed)
    # The system moves the window from the bar and maximises it on a double
    # click (the bar is its caption), so QML's own drag area takes nothing.
    systemCaption = Property(bool, _virtual("_get_system_caption"), notify=changed)
    # The maximise button is the system's area: its hover and press as the
    # system reports them (``systemCaption`` only).
    maxHovered = Property(bool, _virtual("_get_max_hovered"), notify=changed)
    maxPressed = Property(bool, _virtual("_get_max_pressed"), notify=changed)
