"""The Downloads page's active rows: one per chapter being downloaded,
just saved (for a moment) or failed. Waiting chapters are not rows.

Rows are inserted at the end and changed in place (only the changed
roles), never reset, so a bar animates and a focused button keeps its
focus while progress arrives.
"""

from __future__ import annotations

from PySide6.QtCore import QModelIndex
from PySide6.QtQml import QmlElement, QmlUncreatable

from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

ROLES = ("taskId", "title", "chapter", "status", "pagesText", "progress", "subText",
         "coverUrl", "hue", "letter", "attempt")
DEFAULTS = {"taskId": "", "title": "", "chapter": "", "status": "running", "pagesText": "",
            "progress": 0.0, "subText": "", "coverUrl": "", "hue": 0, "letter": 0,
            "attempt": 0}
LIVE = ("running", "cancelling")  # a cancelling row still runs
FAILED = "failed"


@QmlElement
@QmlUncreatable("ActiveDownloadsModel is provided by App.downloads")
class ActiveDownloadsModel(RoleListModel):
    """Rows keyed by task id, in the order they started."""

    ROLES = ROLES
    KEY = 0

    def row_for(self, task_id: str) -> dict:
        """The roles of the row of ``task_id`` by name; {} when absent."""
        return self.byKey(task_id)

    def upsert(self, task_id: str, **fields) -> None:
        """Insert a row for ``task_id`` at the end (missing roles take
        their defaults), or change the given roles of its row."""
        unknown = set(fields) - set(ROLES)
        if unknown:
            raise ValueError(f"unknown roles: {sorted(unknown)}")
        index = self.row_of(task_id)
        if index < 0:
            values = {**DEFAULTS, **fields, "taskId": task_id}
            self.insert_row(len(self._rows), tuple(values[name] for name in ROLES))
            return
        values = dict(zip(ROLES, self._rows[index]))
        values.update(fields)
        self.set_row(task_id, tuple(values[name] for name in ROLES))

    def remove(self, task_id: str) -> bool:
        """Remove the row of ``task_id``; False when there is none."""
        index = self.row_of(task_id)
        if index < 0:
            return False
        self.beginRemoveRows(QModelIndex(), index, index)
        del self._rows[index]
        self._rows_by_key = {}
        for i, row in enumerate(self._rows):
            self._rows_by_key.setdefault(row[self.KEY], i)
        self.endRemoveRows()
        self.countChanged.emit()
        return True

    def failed_ids(self) -> list[str]:
        return [row[0] for row in self._rows if row[3] == FAILED]

    def live_count(self) -> int:
        return sum(1 for row in self._rows if row[3] in LIVE)

    def clear_failed(self) -> int:
        """Remove every failed row; returns how many."""
        failed = self.failed_ids()
        for task_id in failed:
            self.remove(task_id)
        return len(failed)
