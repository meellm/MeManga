"""The interface's appearance: the light or dark theme, the point size of a
logical pixel and whether animations run.

The theme is stored in the same QSettings key the widget interface uses, so
both interfaces share the choice.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

THEMES = ("light", "dark")
DEFAULT_THEME = "dark"
THEME_KEY = "theme"


def _stored_theme(settings) -> str:
    name = str(settings.value(THEME_KEY, DEFAULT_THEME))
    return name if name in THEMES else DEFAULT_THEME


# QmlElement must be the outer decorator: it registers what the inner one
# set up.
@QmlElement
@QmlUncreatable("Created by the application")
class Appearance(QObject):
    """Theme choice and display constants, read by the QML Theme singleton."""

    themeChanged = Signal()

    def __init__(self, settings, pt_per_px: float = 0.75, motion: bool = True,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._theme = _stored_theme(settings)
        self._pt_per_px = float(pt_per_px)
        self._motion = bool(motion)

    def _get_theme(self) -> str:
        return self._theme

    def _get_dark(self) -> bool:
        return self._theme == "dark"

    def _get_pt_per_px(self) -> float:
        return self._pt_per_px

    def _get_motion(self) -> bool:
        return self._motion

    @Slot(str)
    def setTheme(self, name: str) -> None:
        """Switch to ``name`` ("light" or "dark") and store the choice.
        Unknown names and the current theme change nothing."""
        if name not in THEMES or name == self._theme:
            return
        self._theme = name
        self._settings.setValue(THEME_KEY, name)
        self._settings.sync()
        self.themeChanged.emit()

    theme = Property(str, _get_theme, notify=themeChanged)
    dark = Property(bool, _get_dark, notify=themeChanged)
    # Points per logical pixel: the mockup's fractional pixel sizes become
    # exact point sizes (QML pixel sizes are integers).
    ptPerPx = Property(float, _get_pt_per_px, constant=True)
    # False: no animations (MEMANGA_REDUCED_MOTION=1).
    motion = Property(bool, _get_motion, constant=True)
