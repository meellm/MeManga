"""The interface's appearance: the light or dark theme, the reader's
background and whether animations run.

The theme is stored in the same QSettings key the widget interface uses, so
both interfaces share the choice. The reader's background ("theme": follow
the theme; "dark": always dark) is stored beside it.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

THEMES = ("light", "dark")
DEFAULT_THEME = "dark"
THEME_KEY = "theme"
READER_BACKGROUNDS = ("theme", "dark")
READER_BACKGROUND_KEY = "reader/background"


def _stored_theme(settings) -> str:
    name = str(settings.value(THEME_KEY, DEFAULT_THEME))
    return name if name in THEMES else DEFAULT_THEME


def _stored_background(settings) -> str:
    name = str(settings.value(READER_BACKGROUND_KEY, READER_BACKGROUNDS[0]))
    return name if name in READER_BACKGROUNDS else READER_BACKGROUNDS[0]


# QmlElement must be the outer decorator: it registers what the inner one
# set up.
@QmlElement
@QmlUncreatable("Created by the application")
class Appearance(QObject):
    """Theme choice and display constants, read by the QML Theme singleton."""

    themeChanged = Signal()
    readerBackgroundChanged = Signal()

    def __init__(self, settings, motion: bool = True,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._theme = _stored_theme(settings)
        self._background = _stored_background(settings)
        self._motion = bool(motion)

    def _get_theme(self) -> str:
        return self._theme

    def _get_dark(self) -> bool:
        return self._theme == "dark"

    def _get_motion(self) -> bool:
        return self._motion

    def _get_background(self) -> str:
        return self._background

    def _get_reader_dark(self) -> bool:
        return self._background == "dark"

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

    @Slot(str)
    def setReaderBackground(self, name: str) -> None:
        """Switch the reader's background to ``name`` ("theme" or "dark")
        and store the choice. Unknown names and the current one change
        nothing."""
        if name not in READER_BACKGROUNDS or name == self._background:
            return
        self._background = name
        self._settings.setValue(READER_BACKGROUND_KEY, name)
        self._settings.sync()
        self.readerBackgroundChanged.emit()

    theme = Property(str, _get_theme, notify=themeChanged)
    dark = Property(bool, _get_dark, notify=themeChanged)
    # False: no animations (MEMANGA_REDUCED_MOTION=1).
    motion = Property(bool, _get_motion, constant=True)
    readerBackground = Property(str, _get_background, notify=readerBackgroundChanged)
    # True: the reader uses the dark scheme whatever the theme.
    readerDark = Property(bool, _get_reader_dark, notify=readerBackgroundChanged)
