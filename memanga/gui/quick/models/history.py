"""The Downloads page's history rows: saved chapters and failed records,
newest first, each saying whether it starts a day of the shown list.

The rows are replaced as a whole list (``RoleListModel.set_rows``): an
equal list changes nothing, the same rows with new values change in
place, anything else resets the model.
"""

from __future__ import annotations

from PySide6.QtQml import QmlElement, QmlUncreatable

from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

ROLES = ("rowKey", "kind", "title", "chapter", "statusText", "metaText", "tone", "kindle",
         "timeText", "dayText", "startsDay", "canRead", "coverUrl", "hue", "letter")


@QmlElement
@QmlUncreatable("HistoryModel is provided by App.downloads.history")
class HistoryModel(RoleListModel):
    """History rows keyed by ``rowKey``."""

    ROLES = ROLES
    KEY = 0

    def row_for(self, key: str) -> dict:
        """The roles of the row called ``key`` by name; {} when absent."""
        return self.byKey(key)
