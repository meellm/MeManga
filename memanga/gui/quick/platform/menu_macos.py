"""The macOS menu bar: the app menu's About and Settings items, File >
Close Window and Window > Minimize and Zoom.

A ``QMenuBar`` without a parent is the menu bar of every window on macOS,
the Qt Quick window included. The two items with a menu role move into
the app menu, where Qt gives them the system's text and key (Command+,
for Settings). Qt's own app menu items stay: Services, Hide, Show All and
Quit, which goes through ``QuitRoute`` and asks first.

Nothing here is macOS-specific: the module loads and is tested on every
system, and only :func:`menu_for` decides by the platform. Qt Widgets
(``QMenuBar`` and ``QMenu``, the only native menu bar Qt offers a plain
Qt Quick window) is imported when the bar is built, so only macOS loads
it from here.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Slot
from PySide6.QtGui import QAction, QKeySequence, QWindow

from ..core.close import IDLE
from ..core.guard import guarded

if TYPE_CHECKING:
    from PySide6.QtWidgets import QMenu, QMenuBar

logger = logging.getLogger("memanga.gui.quick")

_Role = QAction.MenuRole


class MenuActions(QObject):
    """What the menu items do; a child of the bar, so its connections go
    with it. About and Settings act only while no dialog is open and no
    close is under way, as the window's shortcuts; Minimize and Zoom not
    in full screen."""

    def __init__(self, bar: QMenuBar, *, nav: Any, dialogs: Any, window: Any,
                 close_flow: Any = None) -> None:
        super().__init__(bar)
        self._nav = nav
        self._dialogs = dialogs
        self._window = window
        self._close_flow = close_flow
        # Held for the bar's life: each wrapper stays valid while the bar
        # owns its object.
        self.menus: tuple[QMenu, ...] = ()
        self.items: dict[str, QAction] = {}
        # The items greyed out while a dialog is open.
        self.dialog_items: tuple[QAction, ...] = ()

    def _free(self) -> bool:
        flow = self._close_flow
        return self._dialogs.depth == 0 and (flow is None or flow.state == IDLE)

    def _windowed_or_maximized(self) -> bool:
        return self._window.visibility() != QWindow.Visibility.FullScreen

    @Slot()
    @guarded
    def sync(self) -> None:
        enabled = self._dialogs.depth == 0
        for action in self.dialog_items:
            action.setEnabled(enabled)

    @Slot()
    @guarded
    def about(self) -> None:
        if self._free():
            self._nav.openSettings("about")

    @Slot()
    @guarded
    def settings(self) -> None:
        if self._free():
            self._nav.openSettings("")

    @Slot()
    @guarded
    def close_window(self) -> None:
        # The window's closing handler asks first.
        self._window.close()

    @Slot()
    @guarded
    def minimize(self) -> None:
        if self._windowed_or_maximized():
            self._window.showMinimized()

    @Slot()
    @guarded
    def zoom(self) -> None:
        if not self._windowed_or_maximized():
            return
        if self._window.visibility() == QWindow.Visibility.Maximized:
            self._window.showNormal()
        else:
            self._window.showMaximized()


def _add(menu: QMenu, text: str, role: QAction.MenuRole, slot: Any, keys: str = "") -> QAction:
    action = QAction(text, menu)
    # Set on every item: the default role moves items by their text.
    action.setMenuRole(role)
    if keys:
        # "Ctrl" is Command on macOS.
        action.setShortcut(QKeySequence(keys))
    action.triggered.connect(slot)
    menu.addAction(action)
    return action


def build(*, nav: Any, dialogs: Any, window: Any, close_flow: Any = None) -> QMenuBar:
    """The menu bar over ``window``. ``nav`` opens the settings,
    ``dialogs`` is the dialog stack (its ``depth`` and ``changed``),
    ``close_flow`` the window's close (None: always idle). The caller
    keeps the bar for the run and deletes it."""
    from PySide6.QtWidgets import QMenu, QMenuBar

    bar = QMenuBar()
    actions = MenuActions(bar, nav=nav, dialogs=dialogs, window=window, close_flow=close_flow)
    # Made here with the bar as their parent: the bar owns them, and
    # ``actions`` keeps their wrappers.
    file_menu = QMenu("File", bar)
    window_menu = QMenu("Window", bar)
    items = [
        _add(file_menu, "About MeManga", _Role.AboutRole, actions.about),
        _add(file_menu, "Settings…", _Role.PreferencesRole, actions.settings),
        _add(file_menu, "Close Window", _Role.NoRole, actions.close_window, "Ctrl+W"),
        _add(window_menu, "Minimize", _Role.NoRole, actions.minimize, "Ctrl+M"),
        _add(window_menu, "Zoom", _Role.NoRole, actions.zoom),
    ]
    bar.addMenu(file_menu)
    bar.addMenu(window_menu)
    actions.menus = (file_menu, window_menu)
    actions.items = {item.text(): item for item in items}
    actions.dialog_items = (items[0], items[1])
    # Whoever keeps the bar keeps the wrappers too.
    bar.menu_actions = actions
    dialogs.changed.connect(actions.sync)
    actions.sync()
    return bar


def menu_for(platform: str, **parts: Any) -> QMenuBar | None:
    """The menu bar on macOS (``platform`` is ``sys.platform``), None
    elsewhere and when it cannot be made (logged; the window works
    without it). ``parts``: those of :func:`build`."""
    if platform != "darwin":
        return None
    try:
        return build(**parts)
    except Exception:
        logger.exception("The menu bar could not be made")
        return None
