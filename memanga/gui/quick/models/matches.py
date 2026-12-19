"""The series found by name in "Add manga": one row per match, in the
order the lookup answered."""

from __future__ import annotations

from PySide6.QtQml import QmlElement, QmlUncreatable

from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1


@QmlElement
@QmlUncreatable("MatchesModel is provided by App.addManga")
class MatchesModel(RoleListModel):
    """Rows keyed by ``matchId``."""

    ROLES = ("matchId", "title", "metaText", "inLibrary", "coverUrl", "hue", "letter")
    KEY = 0
