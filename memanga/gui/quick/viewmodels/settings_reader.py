"""The Reader tab of the Settings page (``App.settings.reader``): the
choices of the six reader defaults and of the reader background, and the
hint of removing a chapter after reading it. The values live in the
settings draft. After a save that changed "Read online without
downloading" the open pages are told; after a reset the reader background
follows the theme again.

Lifetime: the settings view-model is the parent and is held weakly; the
effect and the reset hook are kept by the draft as weak calls.
"""

from __future__ import annotations

import weakref
from typing import Any

from PySide6.QtCore import Property, QObject
from PySide6.QtQml import QmlElement, QmlUncreatable

from ...trash import trash_name
from ..core import settings_reader as reader

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

REMOVE_HINT = ("Moves the file to the {} when you finish the chapter, so it can be restored "
               "from there. Your reading progress is kept.")


@QmlElement
@QmlUncreatable("ReaderSettings is provided by App.settings")
class ReaderSettings(QObject):
    """What the Reader panel shows beside the draft's values."""

    def __init__(self, settings: Any, controller: Any, appearance: Any = None, *,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = weakref.ref(settings)
        self._controller = controller
        self._appearance = appearance
        self._remove_hint = REMOVE_HINT.format(trash_name())

    def attach(self) -> None:
        """Build the tab: its fields join the draft (the background read
        from the appearance), the pages hear of a changed online switch,
        a reset puts the background back."""
        settings = self._settings()
        if settings is None:
            return
        reader.register(self._appearance)
        settings.register_tab(reader.TAB)
        settings.add_effect(("read_online",), self._read_online_changed)
        settings.add_reset(self._reset)

    # ── what QML reads ──────────────────────────────────────────────

    def _modes(self) -> list:
        return reader.choices(reader.MODE_LABELS)

    def _directions(self) -> list:
        return reader.choices(reader.DIRECTION_LABELS)

    def _fits(self) -> list:
        return reader.choices(reader.FIT_LABELS)

    def _strips(self) -> list:
        return reader.choices(reader.STRIP_LABELS)

    def _gaps(self) -> list:
        return reader.choices(reader.GAP_LABELS)

    def _backgrounds(self) -> list:
        return reader.choices(reader.BACKGROUND_LABELS)

    def _get_remove_hint(self) -> str:
        return self._remove_hint

    modeChoices = Property("QVariantList", _modes, constant=True)
    directionChoices = Property("QVariantList", _directions, constant=True)
    fitChoices = Property("QVariantList", _fits, constant=True)
    stripChoices = Property("QVariantList", _strips, constant=True)
    gapChoices = Property("QVariantList", _gaps, constant=True)
    backgroundChoices = Property("QVariantList", _backgrounds, constant=True)
    removeHint = Property(str, _get_remove_hint, constant=True)

    # ── internals ───────────────────────────────────────────────────

    def _read_online_changed(self, values: dict) -> None:
        events = getattr(self._controller, "events", None)
        if events is not None:
            events.publish(reader.READ_ONLINE_EVENT, {})

    def _reset(self) -> None:
        if self._appearance is not None:
            self._appearance.setReaderBackground("theme")
