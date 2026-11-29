"""The import table's model and filter: one row per plan row, no widget
per row.

:class:`ImportTableModel` shows a session (``memanga.gui.tracker_import``)
in six columns. Its two check boxes are the check-state role with
``ItemIsUserCheckable``: no delegate, editor or index widget. A row's
view is asked of the session once and kept by row number; ``data()`` asks
nothing more. Row identity is the key: no model index is stored, and
every edit continues by key.

:class:`ImportFilterProxy` sorts only when asked and filters by a frozen
set of keys, worked out once per :meth:`ImportFilterProxy.set_filter`: an
edit never moves a row and never makes one vanish or appear.

Qt facts used (Qt 6 documentation): a table model implements
``rowCount``, ``columnCount`` and ``data``; ``setData`` emits
``dataChanged`` itself; model indexes should not be stored; a proxy whose
``dynamicSortFilter`` is on should not have its source changed through
it, so it is off here; whether the proxy's sort is stable is not stated,
so ties fall back to the plan order.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal

from .. import tracker_import_texts as texts

COL_IMPORT, COL_TITLE, COL_LISTS, COL_RESULT, COL_SOURCE, COL_AUTO = range(6)
COLUMNS = 6


def _role(value: Any) -> int:
    """A role as a plain number, whether it came as a Qt enum or an int."""
    return int(getattr(value, "value", value))


_DISPLAY = _role(Qt.ItemDataRole.DisplayRole)
_CHECK = _role(Qt.ItemDataRole.CheckStateRole)
_TOOLTIP = _role(Qt.ItemDataRole.ToolTipRole)
_ACCESSIBLE = _role(Qt.ItemDataRole.AccessibleTextRole)
KEY_ROLE = _role(Qt.ItemDataRole.UserRole) + 1
SORT_ROLE = _role(Qt.ItemDataRole.UserRole) + 2

_NO_BOX = ("linked", "skipped")  # rows with no Import box
_AUTO_BOX = ("blocked", "off", "on")  # auto states with a box
_AUTO_ORDER = {"absent": 0, "manual_only": 1, "blocked": 2, "off": 3, "on": 4}

SHOWS = (
    "all",
    "selected",
    "not_selected",
    "needs_choice",
    "disagree",
    "in_library",
    "skipped",
)
STATUSES = ("any", "reading", "plan", "on-hold", "completed", "dropped")


def needs_choice(view: Any) -> bool:
    """A row that cannot be imported until the user links or renames it."""
    return not view.select and view.select_issue in ("unresolved", "link_needed")


def _checked(value: Any) -> bool:
    if isinstance(value, Qt.CheckState):
        return value == Qt.CheckState.Checked
    try:
        return int(value) == Qt.CheckState.Checked.value
    except (TypeError, ValueError):
        return False


class ImportTableModel(QAbstractTableModel):
    """The session's rows, in plan order. ``edited(EditResult)`` follows
    every check-box edit, refused ones included."""

    edited = Signal(object)

    def __init__(self, session: Any, parent: Any = None):
        super().__init__(parent)
        self._session = session
        self._keys: List[str] = list(session.keys())
        self._rows = {key: n for n, key in enumerate(self._keys)}
        self._views: List[Any] = [None] * len(self._keys)
        # Sort values per row and column, kept and dropped with the view.
        self._sorts: List[Optional[Dict[int, Any]]] = [None] * len(self._keys)

    # ── Rows by number and by key ──────────────────────────────────────

    def view(self, row: int) -> Any:
        """The cached view of ``row`` (asked of the session once)."""
        found = self._views[row]
        if found is None:
            found = self._views[row] = self._session.view(self._keys[row])
        return found

    def key(self, row: int) -> str:
        return self._keys[row]

    def row_of(self, key: str) -> Optional[int]:
        return self._rows.get(key)

    def refresh(self, keys: Iterable[str]) -> None:
        """Ask the session again for these rows and draw them again."""
        for key in keys:
            row = self._rows.get(key)
            if row is None:
                continue
            self._views[row] = self._session.view(key)
            self._sorts[row] = None
            self.dataChanged.emit(self.index(row, 0), self.index(row, COLUMNS - 1), [])

    def refresh_all(self) -> None:
        """After an edit that may change other rows (a rename, a link):
        every cached view is dropped and one ``dataChanged`` covers all
        rows. No model reset, so the selection and the scroll position
        stay. Views come back as they are painted or counted."""
        self._views = [None] * len(self._keys)
        self._sorts = [None] * len(self._keys)
        if self._keys:
            self.dataChanged.emit(
                self.index(0, 0), self.index(len(self._keys) - 1, COLUMNS - 1), []
            )

    def reset(self) -> None:
        """After a bulk edit: one model reset, not one signal per row."""
        self.beginResetModel()
        self._views = [None] * len(self._keys)
        self._sorts = [None] * len(self._keys)
        self.endResetModel()

    def sort_value(self, row: int, column: int) -> Any:
        """The sort value of a cell, built once per view."""
        values = self._sorts[row]
        if values is None:
            values = self._sorts[row] = {}
        if column not in values:
            values[column] = self._sort_value(self.view(row), column)
        return values[column]

    # ── Qt model ───────────────────────────────────────────────────────

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._keys)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else COLUMNS

    def headerData(self, section: int, orientation: Any, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation != Qt.Orientation.Horizontal or not 0 <= section < COLUMNS:
            return None
        if _role(role) in (_DISPLAY, _ACCESSIBLE):
            return texts.HEADERS[section]
        return None

    def flags(self, index: QModelIndex) -> Any:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = (
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemNeverHasChildren
        )
        view = self.view(index.row())
        column = index.column()
        if column == COL_IMPORT and view.match not in _NO_BOX:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        elif column == COL_AUTO and view.auto in _AUTO_BOX:
            # A blocked box is enabled too: ticking it reaches the engine,
            # which refuses it with its reason (the cell says it in words).
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        view = self.view(index.row())
        column = index.column()
        role = _role(role)
        if role == _DISPLAY:
            return self._display(view, column)
        if role == _CHECK:
            return self._check_state(view, column)
        if role == _TOOLTIP:
            return self._tooltip(view, column)
        if role == _ACCESSIBLE:
            return texts.cell_sentence(column, view)
        if role == KEY_ROLE:
            return view.key
        if role == SORT_ROLE:
            return self.sort_value(index.row(), column)
        return None

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid() or _role(role) != _CHECK:
            return False
        row, column = index.row(), index.column()
        view = self.view(row)
        on = _checked(value)
        if column == COL_IMPORT and view.match not in _NO_BOX:
            result = self._session.set_selected(view.key, on)
        elif column == COL_AUTO and view.auto in _AUTO_BOX:
            result = self._session.set_auto_download(view.key, on)
        else:
            return False  # no box: nothing to tick
        if result.ok:
            self.refresh(result.changed)
        self.edited.emit(result)
        return bool(result.ok)

    # ── Cells ──────────────────────────────────────────────────────────

    @staticmethod
    def _display(view: Any, column: int) -> Optional[str]:
        if column == COL_IMPORT:
            return texts.NO_CONTROL if view.match in _NO_BOX else None
        if column == COL_TITLE:
            return texts.title_text(view)
        if column == COL_LISTS:
            return texts.lists_text(view)
        if column == COL_RESULT:
            return texts.result_text(view)
        if column == COL_SOURCE:
            return texts.source_text(view)
        return texts.auto_cell_text(view) or None

    @staticmethod
    def _check_state(view: Any, column: int) -> Any:
        if column == COL_IMPORT and view.match not in _NO_BOX:
            return Qt.CheckState.Checked if view.select else Qt.CheckState.Unchecked
        if column == COL_AUTO and view.auto in _AUTO_BOX:
            return Qt.CheckState.Checked if view.auto == "on" else Qt.CheckState.Unchecked
        return None

    @classmethod
    def _tooltip(cls, view: Any, column: int) -> Optional[str]:
        if column == COL_IMPORT:
            return texts.result_text(view) if view.match in _NO_BOX else None
        if column == COL_AUTO:
            return texts.auto_reason(view) or None
        return cls._display(view, column)

    @staticmethod
    def _sort_value(view: Any, column: int) -> Any:
        if column == COL_IMPORT:
            return -1 if view.match in _NO_BOX else int(view.select)
        if column == COL_TITLE:
            return texts.title_text(view).casefold()
        if column == COL_LISTS:
            return texts.lists_text(view).casefold()
        if column == COL_RESULT:
            return texts.result_text(view).casefold()
        if column == COL_SOURCE:
            return texts.source_text(view).casefold()
        return _AUTO_ORDER.get(view.auto, 0)


def _shows(view: Any, show: str) -> bool:
    if show == "selected":
        return bool(view.select)
    if show == "not_selected":
        return not view.select and view.match not in _NO_BOX
    if show == "needs_choice":
        return needs_choice(view)
    if show == "disagree":
        return bool(view.conflict)
    if show == "in_library":
        return view.match == "linked"
    if show == "skipped":
        return view.match == "skipped"
    return True


def _has_status(view: Any, status: str) -> bool:
    if status == "any":
        return True
    if status == "dropped":
        return bool(view.dropped)
    return not view.dropped and view.status == status


class ImportFilterProxy(QSortFilterProxyModel):
    """Sorting by a header only, and a filter that is a frozen set of
    keys. ``set_filter`` is the one thing that changes which rows show."""

    def __init__(self, parent: Any = None):
        super().__init__(parent)
        self.setDynamicSortFilter(False)
        self.setSortRole(SORT_ROLE)
        self._shown: Optional[frozenset] = None  # None: every row
        self._filter = ("", "all", "any")

    def set_filter(self, text: str = "", show: str = "all", status: str = "any") -> None:
        """Work out the shown keys once, from the views as they are now."""
        if show not in SHOWS or status not in STATUSES:
            raise ValueError("unknown filter")
        model = self.sourceModel()
        needle = (text or "").strip().casefold()
        shown: Optional[frozenset] = None
        if needle or show != "all" or status != "any":
            keys = []
            for row in range(model.rowCount()):
                view = model.view(row)
                if needle and not any(
                    needle in t.casefold() for t in (view.title, *view.titles)
                ):
                    continue
                if _shows(view, show) and _has_status(view, status):
                    keys.append(view.key)
            shown = frozenset(keys)
        self._filter = (needle, show, status)
        begin = getattr(self, "beginFilterChange", None)
        end = getattr(self, "endFilterChange", None)
        if begin is not None and end is not None:  # Qt 6.10 and later
            begin()
            self._shown = shown
            end()
        else:
            self._shown = shown
            self.invalidateFilter()
        if self.sortColumn() >= 0:
            # Where rows that come back are put is not stated while
            # dynamicSortFilter is off: sort again as the user asked.
            self.sort(self.sortColumn(), self.sortOrder())

    def shown_keys(self) -> List[str]:
        """The keys of the shown rows, in the order they are shown."""
        return [
            self.data(self.index(row, 0), KEY_ROLE) for row in range(self.rowCount())
        ]

    def source_key(self, index: QModelIndex) -> Optional[str]:
        """The key of the row at a proxy index, now."""
        if not index.isValid():
            return None
        source = self.mapToSource(index)
        return self.sourceModel().key(source.row())

    def hidden(self) -> Dict[str, int]:
        """Of the rows the filter hides: how many are selected, have
        auto-download on, and still need a choice."""
        found = {"selected": 0, "auto_download": 0, "needs_choice": 0, "rows": 0}
        if self._shown is None:
            return found
        model = self.sourceModel()
        for row in range(model.rowCount()):
            if model.key(row) in self._shown:
                continue
            view = model.view(row)
            found["rows"] += 1
            found["selected"] += int(bool(view.select))
            found["auto_download"] += int(view.auto == "on")
            found["needs_choice"] += int(needs_choice(view))
        return found

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if self._shown is None:
            return True
        return self.sourceModel().key(source_row) in self._shown

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        a, b = left.data(SORT_ROLE), right.data(SORT_ROLE)
        if a != b:
            return a < b
        # Equal values keep the plan order in either direction: the source
        # row is the plan index.
        if self.sortOrder() == Qt.SortOrder.DescendingOrder:
            return left.row() > right.row()
        return left.row() < right.row()
