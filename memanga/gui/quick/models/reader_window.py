"""The reader strip's page items: one row per page of the kept range
(``reader.window.PageWindow.rows``). The range moves by rows removed and
inserted at its ends, so the items of pages that stay (and their
textures) are never made again."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex
from PySide6.QtQml import QmlElement, QmlUncreatable

from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

ROLES = ("key", "page", "pageX", "pageY", "pageWidth", "pageHeight", "pageState", "tiles",
         "label", "message", "a11yDescription", "canRetry")
PAGE = 1


# QmlElement must be the outer decorator: it registers what the inner one
# set up.
@QmlElement
@QmlUncreatable("ReaderWindowModel is provided by App.reader")
class ReaderWindowModel(RoleListModel):
    """Rows of consecutive pages, keyed by the page index as text."""

    ROLES = ROLES
    KEY = 0

    def set_range(self, rows) -> str:
        """Show ``rows`` (consecutive pages): "same", "changed" (values
        only), "moved" (rows removed or inserted at the ends) or "reset"
        (nothing in common)."""
        rows = [tuple(row) for row in rows]
        old = self._rows
        if not old or not rows:
            return self.set_rows(rows)
        if [row[self.KEY] for row in rows] == [row[self.KEY] for row in old]:
            return self.set_rows(rows)
        old_low, old_high = old[0][PAGE], old[-1][PAGE]
        new_low, new_high = rows[0][PAGE], rows[-1][PAGE]
        if new_high < old_low or new_low > old_high:
            return self.set_rows(rows)
        count = len(old)
        front = max(0, new_low - old_low)
        if front:
            self.beginRemoveRows(QModelIndex(), 0, front - 1)
            del self._rows[:front]
            self.endRemoveRows()
        back = max(0, old_high - new_high)
        if back:
            end = len(self._rows)
            self.beginRemoveRows(QModelIndex(), end - back, end - 1)
            del self._rows[end - back:]
            self.endRemoveRows()
        lead = [row for row in rows if row[PAGE] < old_low]
        if lead:
            self.beginInsertRows(QModelIndex(), 0, len(lead) - 1)
            self._rows[0:0] = lead
            self.endInsertRows()
        trail = [row for row in rows if row[PAGE] > old_high]
        if trail:
            end = len(self._rows)
            self.beginInsertRows(QModelIndex(), end, end + len(trail) - 1)
            self._rows.extend(trail)
            self.endInsertRows()
        self._rows_by_key = {row[self.KEY]: i for i, row in enumerate(self._rows)}
        for row in rows:
            self.set_row(row[self.KEY], row)
        if len(self._rows) != count:
            self.countChanged.emit()
        return "moved"
