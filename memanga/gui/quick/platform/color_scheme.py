"""Tells the system which colour scheme the interface uses, so what the
system draws (a native title bar, native dialogs and menus) matches the
theme. macOS and Windows follow it; a Linux platform theme may not.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QObject, Qt, Slot

logger = logging.getLogger("memanga.gui.quick")


def apply(app: Any, dark: bool) -> None:
    """Ask for the dark or the light scheme; nothing before Qt 6.8, which
    cannot be asked."""
    ask = getattr(app.styleHints(), "setColorScheme", None)
    if ask is not None:
        ask(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)


class SchemeSync(QObject):
    """Applies the theme of ``appearance`` now and at each change; its
    child. A failure is logged once and changes nothing else."""

    def __init__(self, app: Any, appearance: Any) -> None:
        super().__init__(appearance)
        self._app = app
        self._appearance = appearance
        self._failed = False
        appearance.themeChanged.connect(self.update)
        self.update()

    @Slot()
    def update(self) -> None:
        try:
            apply(self._app, self._appearance.dark)
        except Exception:
            if not self._failed:
                self._failed = True
                logger.exception("The system could not be told the colour scheme")
