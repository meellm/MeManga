"""A list model of fixed roles whose rows are tuples, replaced as a whole
list: rows that keep their keys and order are updated in place (one
``dataChanged`` per run of changed rows), anything else resets the model.

Runs on the GUI thread.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import (Property, QAbstractListModel, QModelIndex, QObject, Qt, Signal,
                            Slot)

FIRST_ROLE = int(Qt.ItemDataRole.UserRole.value) + 1


class RoleListModel(QAbstractListModel):
    """Rows of ``len(ROLES)`` values; role ``i`` is ``Qt.UserRole + 1 + i``
    and ``ROLES[KEY]`` identifies a row. ``data`` does no formatting."""

    ROLES: tuple[str, ...] = ()
    KEY: int = 0

    countChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._rows: list[tuple] = []
        self._rows_by_key: dict[Any, int] = {}

    # ── Qt model ────────────────────────────────────────────────────

    def roleNames(self) -> dict:
        return {FIRST_ROLE + i: name.encode() for i, name in enumerate(self.ROLES)}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: B008 (Qt's default)
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        column = int(role) - FIRST_ROLE
        if not 0 <= column < len(self.ROLES):
            return None
        return self._rows[index.row()][column]

    def _get_count(self) -> int:
        return len(self._rows)

    count = Property(int, _get_count, notify=countChanged)

    # ── rows ────────────────────────────────────────────────────────

    def rows(self) -> list[tuple]:
        return list(self._rows)

    def set_rows(self, rows) -> str:
        """Show ``rows``: "same" when nothing differs, "changed" when only
        values changed (same keys in the same order), else "reset"."""
        rows = [tuple(row) for row in rows]
        old = self._rows
        if [row[self.KEY] for row in rows] == [row[self.KEY] for row in old]:
            changed = [i for i, (before, after) in enumerate(zip(old, rows)) if before != after]
            if not changed:
                return "same"
            self._rows = rows
            for first, last in _runs(changed):
                roles = sorted({FIRST_ROLE + column
                                for i in range(first, last + 1)
                                for column in range(len(self.ROLES))
                                if old[i][column] != rows[i][column]})
                self.dataChanged.emit(self.index(first), self.index(last), roles)
            return "changed"
        self.beginResetModel()
        self._rows = rows
        self._rows_by_key = {}
        for i, row in enumerate(rows):
            self._rows_by_key.setdefault(row[self.KEY], i)
        self.endResetModel()
        if len(rows) != len(old):
            self.countChanged.emit()
        return "reset"

    def insert_row(self, index: int, row) -> None:
        """Insert ``row`` before ``index`` (clamped to the rows) as one
        ``rowsInserted``: the rows already shown keep their items."""
        row = tuple(row)
        index = max(0, min(int(index), len(self._rows)))
        self.beginInsertRows(QModelIndex(), index, index)
        self._rows.insert(index, row)
        for key, at in self._rows_by_key.items():
            if at >= index:
                self._rows_by_key[key] = at + 1
        self._rows_by_key.setdefault(row[self.KEY], index)
        self.endInsertRows()
        self.countChanged.emit()

    def set_row(self, key, row) -> bool:
        """Replace the row called ``key`` in place; False when there is none.
        Emits ``dataChanged`` for the changed roles only, nothing when equal.
        ``row`` keeps the key (a new key would need a reset)."""
        index = self.row_of(key)
        if index < 0:
            return False
        row = tuple(row)
        old = self._rows[index]
        if row[self.KEY] != old[self.KEY]:
            raise ValueError("set_row cannot change a row's key")
        if row == old:
            return True
        self._rows[index] = row
        roles = [FIRST_ROLE + column for column in range(len(self.ROLES))
                 if old[column] != row[column]]
        self.dataChanged.emit(self.index(index), self.index(index), roles)
        return True

    def row_of(self, key) -> int:
        """The row of ``key``; -1 when absent."""
        return self._rows_by_key.get(key, -1)

    @Slot(int, result="QVariantMap")
    def get(self, row: int) -> dict:
        """The roles of ``row`` by name; {} when out of range."""
        if not 0 <= row < len(self._rows):
            return {}
        return dict(zip(self.ROLES, self._rows[row]))

    @Slot(str, result=int)
    def rowOf(self, key: str) -> int:
        """:meth:`row_of` for QML."""
        return self.row_of(key)

    @Slot(str, result="QVariantMap")
    def byKey(self, key: str) -> dict:
        """The roles of the row of ``key`` by name; {} when absent."""
        return self.get(self.row_of(key))


def _runs(indexes: list[int]) -> list[tuple[int, int]]:
    """Sorted indexes as ``(first, last)`` runs of consecutive values."""
    runs = []
    first = last = indexes[0]
    for i in indexes[1:]:
        if i == last + 1:
            last = i
            continue
        runs.append((first, last))
        first = last = i
    runs.append((first, last))
    return runs
