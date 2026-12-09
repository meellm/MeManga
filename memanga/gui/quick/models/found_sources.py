"""The source finder's results: one row per result kept, in the order
the sources answered, each inserted on its own so the rows already shown
keep their items.
"""

from __future__ import annotations

from PySide6.QtQml import QmlElement, QmlUncreatable

from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1


@QmlElement
@QmlUncreatable("FoundSourcesModel is provided by App")
class FoundSourcesModel(RoleListModel):
    """Rows of ``(title, source, url)``."""

    ROLES = ("title", "source", "url")
    KEY = 2

    def append(self, title: str, source: str, url: str) -> None:
        self.insert_row(self.rowCount(), (str(title), str(source), str(url)))

    def clear(self) -> None:
        self.set_rows([])
