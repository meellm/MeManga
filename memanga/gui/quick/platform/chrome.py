"""Window chrome of the Qt Quick interface: how the title bar shares space
with the system's window controls, and the window actions QML may call.

This is the native tier: the system frame stays, QML draws no window
buttons and reserves no inset. Custom chrome tiers come later behind the
same type.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtGui import QWindow
from PySide6.QtQml import QmlElement, QmlUncreatable

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

NATIVE = "native"


@QmlElement
@QmlUncreatable("Created by the application")
class WindowChrome(QObject):
    """Title-bar insets and window actions for one top-level window."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._window: QWindow | None = None
        # The window was maximised when fullscreen began.
        self._was_maximized = False

    def attach(self, window: QWindow) -> None:
        """Follow ``window``: its state changes update ``maximized``,
        ``fullscreen`` and ``minimized``, and the slots act on it."""
        if self._window is window:
            return
        if self._window is not None:
            self._window.windowStateChanged.disconnect(self._on_state_changed)
        self._window = window
        window.windowStateChanged.connect(self._on_state_changed)
        self.changed.emit()

    def window(self) -> QWindow | None:
        """The window followed now (None before ``attach``)."""
        return self._window

    def _on_state_changed(self, _state=None) -> None:
        self.changed.emit()

    def _has_state(self, state: Qt.WindowState) -> bool:
        if self._window is None:
            return False
        return bool(self._window.windowStates() & state)

    def _get_mode(self) -> str:
        return NATIVE

    def _get_left_inset(self) -> int:
        return 0

    def _get_right_inset(self) -> int:
        return 0

    def _get_show_window_buttons(self) -> bool:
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

    @Slot()
    def startMove(self) -> None:
        if self._window is not None:
            self._window.startSystemMove()

    @Slot(int)
    def startResize(self, edges: int) -> None:
        """``edges`` is a combination of Qt.Edge values from QML."""
        if self._window is not None:
            self._window.startSystemResize(Qt.Edge(edges))

    mode = Property(str, _get_mode, constant=True)
    leftInset = Property(int, _get_left_inset, notify=changed)
    rightInset = Property(int, _get_right_inset, notify=changed)
    showWindowButtons = Property(bool, _get_show_window_buttons, notify=changed)
    maximized = Property(bool, _get_maximized, notify=changed)
    fullscreen = Property(bool, _get_fullscreen, notify=changed)
    minimized = Property(bool, _get_minimized, notify=changed)
