"""The Sources page's lists. The active list: one row per source a series
in the library uses, by domain; ``sync`` inserts, removes and updates rows
in place (never a reset after the first fill), so a focused "more" button
and an open menu survive a health refresh. The grid of every supported
source: one row per scraper."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex
from PySide6.QtQml import QmlElement, QmlUncreatable

from .base import FIRST_ROLE, RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1


@QmlElement
@QmlUncreatable("ActiveSourcesModel is provided by App.sources")
class ActiveSourcesModel(RoleListModel):
    """Rows keyed by ``domain``, in domain order."""

    ROLES = ("domain", "usedText", "dotTone", "healthText", "healthTone", "healthDetail",
             "checkedText", "excluded", "busy")
    KEY = 0

    def sync(self, rows) -> None:
        """Show ``rows`` (sorted by domain like the rows shown)."""
        rows = [tuple(row) for row in rows]
        before = len(self._rows)
        keep = {row[self.KEY] for row in rows}
        for index in reversed(range(len(self._rows))):
            if self._rows[index][self.KEY] not in keep:
                self.beginRemoveRows(QModelIndex(), index, index)
                del self._rows[index]
                self.endRemoveRows()
        for index, row in enumerate(rows):
            if index < len(self._rows) and self._rows[index][self.KEY] == row[self.KEY]:
                old = self._rows[index]
                if old != row:
                    self._rows[index] = row
                    roles = [FIRST_ROLE + column for column in range(len(self.ROLES))
                             if old[column] != row[column]]
                    self.dataChanged.emit(self.index(index), self.index(index), roles)
                continue
            self.beginInsertRows(QModelIndex(), index, index)
            self._rows.insert(index, row)
            self.endInsertRows()
        self._rows_by_key = {row[self.KEY]: i for i, row in enumerate(self._rows)}
        if len(self._rows) != before:
            self.countChanged.emit()


@QmlElement
@QmlUncreatable("SupportedSourcesModel is provided by App.sources")
class SupportedSourcesModel(RoleListModel):
    """The grid of every supported source, one row per scraper, keyed by
    its main ``domain``. ``set_rows`` replaces the rows (in place when the
    domains stay the same); ``set_on`` changes one switch."""

    ROLES = ("domain", "subText", "on", "canToggle", "adult", "a11yName")
    KEY = 0
    ON = 2

    def set_on(self, domain: str, on: bool) -> bool:
        """Show the switch of ``domain`` as ``on``; False without that row."""
        index = self.row_of(domain)
        if index < 0:
            return False
        row = list(self._rows[index])
        row[self.ON] = bool(on)
        return self.set_row(domain, row)
