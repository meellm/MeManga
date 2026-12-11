"""The system's quit (Command+Q, the Dock's Quit, a quit event sent to the
application) goes through the window's close, as its close button does.

The application is a ``QApplication``, whose quit closes widget windows
only: without this the Qt Quick window is never asked, and a quit is
accepted while ``App.closeFlow`` has a question to ask or work to wait
for. ``QuitRoute`` closes the window first and refuses the quit while the
window stays open; the flow closes the window itself once it is done,
and the application ends with its last window.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QCoreApplication, QEvent, QObject

logger = logging.getLogger("memanga.gui.quick")


class QuitRoute(QObject):
    """An application event filter owned by ``window`` (it goes with the
    window). Every event other than a quit passes at once."""

    def __init__(self, window: Any, app: Any = None) -> None:
        super().__init__(window if isinstance(window, QObject) else None)
        self._window = window
        app = app if app is not None else QCoreApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def eventFilter(self, _watched: Any, event: Any) -> bool:  # noqa: N802 (Qt's name)
        if event.type() != QEvent.Type.Quit:
            return False
        try:
            window = self._window
            # A hidden window was closed already; one that closes now lets
            # the quit go on.
            if not window.isVisible() or window.close():
                return False
        except Exception:
            # Never keep the user from quitting.
            logger.exception("The quit could not ask the window first")
            return False
        logger.info("Quit refused: the window stays open")
        event.ignore()
        return True
