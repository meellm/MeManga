"""Import from the trackers: read the lists, review the rows, Import.

``TrackerImportDialog`` is a front end of the import session
(``memanga.gui.tracker_import``): every edit is a session call, Import is
the service's ``import_apply``, and every refusal is the engine's code
shown through ``tracker_import_texts``. The dialog decides nothing that
the engine decides; it only hides a control a row cannot use.

The table (``ImportTableView``) has no widget, editor or delegate per row.
A row is addressed by its key at the time of each event; no model index
is kept. It filters and sorts only when asked (Apply, Enter in the filter
field, a header click). Every widget of the dialog is made in
``build_body`` and is in a layout before it gets a text or is shown;
what varies is list items and label texts.

Nothing here sends anything to a tracker or starts a check, a download, a
chapter count, a cover request or a drain.
"""

import contextlib
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout,
    QHeaderView, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea,
    QTableView, QVBoxLayout, QWidget,
)

from .. import tracker_import_texts as IT
from .. import tracker_texts as TT
from .source_chooser import SourceChooserDialog
from .tracker_dialogs import (
    _TrackerDialog, _button, _plain, _set_text, fill_list, read_only_list,
)
from .tracker_import_model import (
    COL_AUTO, COL_IMPORT, COL_LISTS, COL_RESULT, COL_SOURCE, COL_TITLE, SHOWS, STATUSES,
    ImportFilterProxy, ImportTableModel,
)

_CHECK = Qt.ItemDataRole.CheckStateRole
_NO_BOX = ("linked", "skipped")
_DATA = int(Qt.ItemDataRole.UserRole.value)


@contextlib.contextmanager
def _wait_cursor():
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


class ImportTableView(QTableView):
    """The rows. Space ticks the box of the current row (the
    Auto-download box on that column, else the Import box); Enter opens
    the row. Both are handled here and never passed on, so one key toggles
    once. Tab leaves the table."""

    open_row = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setTabKeyNavigation(False)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setAlternatingRowColors(False)
        # The headers are made and owned by Qt's table. Their Python
        # wrappers are held here for the table's whole life and are the
        # only way this code reaches them: a header wrapper left to the
        # cyclic garbage collector was seen to be deallocated while the
        # table was in use, and its deallocation destroyed the C++ header
        # under the table. A wrapper that stays reachable is never
        # collected, and PySide hands out the wrapper it already has for
        # an object, so no other wrapper of these headers comes to exist.
        self.vheader = self.verticalHeader()
        self.hheader = self.horizontalHeader()
        self.vheader.hide()
        self.vheader.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.vheader.setDefaultSectionSize(self.fontMetrics().height() + 12)
        self.hheader.setSortIndicatorClearable(True)
        self.hheader.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.setAccessibleName("Rows to import")
        self.setAccessibleDescription("Space ticks the box of the row. Enter opens the row.")

    def set_proxy(self, proxy) -> None:
        """Once: the model, then sorting (opened in plan order: no sort
        indicator, so the first sort is by column -1)."""
        self.setModel(proxy)
        self.setSortingEnabled(True)

    def set_columns(self) -> None:
        """The column widths and modes, once the header has its sections:
        after the proxy got a source model. Qt applies a section's size and
        mode only to a section that exists ("The logical index should
        exist at the time this function is called")."""
        header = self.hheader
        if header.count() <= COL_AUTO:
            return
        for column, width in ((COL_IMPORT, 64), (COL_LISTS, 240), (COL_SOURCE, 150),
                              (COL_AUTO, 150)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            header.resizeSection(column, width)
        for column in (COL_TITLE, COL_RESULT):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)

    # ── Identity ───────────────────────────────────────────────────────

    def current_key(self) -> Optional[str]:
        model = self.model()
        index = self.currentIndex()
        if model is None or not index.isValid():
            return None
        return model.source_key(index)

    def select_key(self, key: Optional[str], column: int = COL_TITLE) -> bool:
        """Make the row of ``key`` current, selected and in view."""
        proxy = self.model()
        if proxy is None or key is None:
            return False
        source = proxy.sourceModel()
        row = source.row_of(key) if source is not None else None
        if row is None:
            return False
        index = proxy.mapFromSource(source.index(row, column))
        if not index.isValid():
            return False
        self.setCurrentIndex(index)
        self.scrollTo(index)
        return True

    # ── Keys and the mouse ─────────────────────────────────────────────

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Space and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self._toggle_current()
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            found = self.current_key()
            if found is not None:
                self.open_row.emit(found)
            event.accept()
            return
        super().keyPressEvent(event)

    def _toggle_current(self) -> None:
        index = self.currentIndex()
        model = self.model()
        if model is None or not index.isValid():
            return
        column = COL_AUTO if index.column() == COL_AUTO else COL_IMPORT
        target = index.siblingAtColumn(column)
        state = model.data(target, _CHECK)
        if state is None:
            return  # no box on this row
        checked = state == Qt.CheckState.Checked or state == Qt.CheckState.Checked.value
        new = Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked
        model.setData(target, new, _CHECK)

    def mouseDoubleClickEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and index.column() not in (COL_IMPORT, COL_AUTO):
            found = self.model().source_key(index)
            if found is not None:
                self.open_row.emit(found)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class TrackerImportDialog(_TrackerDialog):
    """Import from trackers.

    ``service`` is the app's TrackerService; ``providers`` the connected
    trackers; ``register`` / ``unregister`` route results by request
    number; ``worker``, ``events``, ``get_sources`` and ``is_online`` are
    for the source chooser; ``get_config`` / ``get_state`` are read for the
    Result step; ``on_closed()`` runs when the dialog closes."""

    def __init__(
        self,
        parent,
        *,
        service: Any,
        providers: List[str],
        register: Callable[[int, Callable[[Any], None]], None],
        unregister: Callable[[int], None],
        worker: Any,
        events: Any,
        get_sources: Callable[[], List[str]],
        is_online: Callable[[], bool],
        get_config: Callable[[], Any],
        get_state: Callable[[], Any],
        on_closed: Optional[Callable[[], None]] = None,
    ):
        self._svc = service
        self._providers = list(providers)
        self._register = register
        self._unregister = unregister
        self._worker = worker
        self._events = events
        self._get_sources = get_sources
        self._is_online = is_online
        self._get_config = get_config
        self._get_state = get_state
        self._on_closed = on_closed
        self._rid: Optional[int] = None
        self._refresh_series = 0  # library series of the running Import
        self._session: Any = None
        self._model: Optional[ImportTableModel] = None
        self._key: Optional[str] = None  # the row of Edit row
        self._step = ""
        self._phase = "read"  # "read" or "import": what a failure is about
        self._importing = False
        self._closed = False
        self._chooser: Optional[SourceChooserDialog] = None
        self._applied = ("", "all", "any", 0)
        self._read_providers = list(providers)
        top = parent.window() if parent is not None else None
        width = min(1120, (top.width() if top is not None else 1168) - 48)
        super().__init__(parent, IT.IMPORT_TITLE, width=max(480, width))
        self.finished.connect(self._on_finished)
        QApplication.instance().focusChanged.connect(self._follow_focus)
        if len(self._providers) == 1:
            self._read(self._providers)
        else:
            self._show_start()

    # ── Widgets (all made here, once) ──────────────────────────────────

    def _line(self, layout, *, hint: bool = False):
        label = _plain(hint=hint)  # empty, so hidden until it has a parent
        layout.addWidget(label)
        return label

    def build_body(self):
        bl = self.body_layout
        bl.setSpacing(10)
        self.status = self._line(bl)

        # Start
        self._start_page = QWidget()
        sl = QVBoxLayout(self._start_page)
        sl.setContentsMargins(0, 0, 0, 0)
        self._provider_boxes: Dict[str, QCheckBox] = {}
        for provider in TT.PROVIDERS:
            box = QCheckBox(TT.label(provider))
            box.setAccessibleName(f"Read {TT.label(provider)}")
            box.setChecked(True)
            box.toggled.connect(self._update_start)
            sl.addWidget(box)
            self._provider_boxes[provider] = box
        self.start_text = self._line(sl)
        bl.addWidget(self._start_page)
        _set_text(self.start_text, IT.START_TEXT)

        # Reading
        self._reading_page = QWidget()
        rl = QVBoxLayout(self._reading_page)
        rl.setContentsMargins(0, 0, 0, 0)
        self.reading_list = read_only_list("Reading")
        rl.addWidget(self.reading_list)
        self.reading_hint = self._line(rl, hint=True)
        bl.addWidget(self._reading_page)
        _set_text(self.reading_hint, IT.READING_HINT)

        self._build_review(bl)
        self._build_edit(bl)
        self._build_confirm(bl)
        self._build_result(bl)
        self.message = self._line(bl)

        # Foot: left to right as they are shown.
        self.read_lists_btn = _button("Read lists", "Read the lists")
        self.read_lists_btn.clicked.connect(self._read_ticked)
        self.review_again_btn = _button("Read again…", "Read the lists again")
        self.review_again_btn.clicked.connect(self._ask_read_again)
        self.read_again_btn = _button("Read again", "Read the lists again")
        self.read_again_btn.clicked.connect(self._read_again)
        self.back_list_btn = _button("Back to the list", "Back to the list")
        self.back_list_btn.clicked.connect(self._back_to_list)
        self.back_btn = _button("Back", "Back to the list")
        self.back_btn.clicked.connect(self._back_to_list)
        self.continue_btn = _button("Continue…", "Continue to the summary")
        self.continue_btn.clicked.connect(self._continue)
        self.import_btn = _button("Import", "Import")
        self.import_btn.clicked.connect(self._import)
        self.close_done_btn = _button("Close", "Close")
        self.close_done_btn.clicked.connect(self.accept)
        self._foot_buttons = (
            self.read_lists_btn, self.review_again_btn, self.read_again_btn,
            self.back_list_btn, self.back_btn, self.continue_btn, self.import_btn,
            self.cancel_btn, self.close_done_btn)
        at = self.foot_layout.indexOf(self.cancel_btn)
        for n, button in enumerate(self._foot_buttons[:7]):
            self.foot_layout.insertWidget(at + n, button)
        self.foot_layout.addWidget(self.close_done_btn)
        for button in self._foot_buttons:
            button.hide()

    def _build_review(self, bl):
        self._review_page = QWidget()
        vl = QVBoxLayout(self._review_page)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(8)
        bar = QHBoxLayout()
        self.filter_text = QLineEdit()
        self.filter_text.setAccessibleName("Filter by title")
        self.filter_text.setPlaceholderText("Title contains…")
        self.filter_text.setMinimumHeight(34)
        self.filter_text.returnPressed.connect(self._apply_filter)
        self.filter_text.textChanged.connect(self._pending)
        self.show_box = QComboBox()
        self.show_box.setAccessibleName("Show")
        for value in SHOWS:
            self.show_box.addItem(IT.SHOW_WORDS[value], value)
        self.status_box = QComboBox()
        self.status_box.setAccessibleName("Status")
        for value in STATUSES:
            self.status_box.addItem(IT.STATUS_WORDS[value], value)
        self.sort_box = QComboBox()
        self.sort_box.setAccessibleName("Sort")
        for n, (words, _column, _desc) in enumerate(IT.SORT_CHOICES):
            self.sort_box.addItem(words, n)
        for box in (self.show_box, self.status_box, self.sort_box):
            box.currentIndexChanged.connect(self._pending)
        self.apply_btn = _button("Apply", "Apply filter and sort")
        self.apply_btn.clicked.connect(self._apply_filter)
        self.clear_btn = _button("Clear", "Clear the filter")
        self.clear_btn.clicked.connect(self._clear_filter)
        # Two rows, the same widgets in the same order: the field (at least
        # 240 px) with Show and Status, then Sort and the two actions.
        self.filter_text.setMinimumWidth(240)
        bar.addWidget(self.filter_text, 1)
        bar.addWidget(self.show_box)
        bar.addWidget(self.status_box)
        vl.addLayout(bar)
        actions = QHBoxLayout()
        actions.addWidget(self.sort_box)
        actions.addStretch(1)
        actions.addWidget(self.apply_btn)
        actions.addWidget(self.clear_btn)
        vl.addLayout(actions)

        self.proxy = ImportFilterProxy(self)
        self.table = ImportTableView()
        vl.addWidget(self.table, 1)
        self.table.set_proxy(self.proxy)
        self.table.open_row.connect(self._open_row)
        self.table.hheader.sortIndicatorChanged.connect(self._header_sorted)
        self.table.selectionModel().currentRowChanged.connect(self._current_changed)

        rows = QHBoxLayout()
        self.edit_btn = _button("Edit row…", "Edit the current row")
        self.edit_btn.clicked.connect(lambda _=False: self._open_row(self.table.current_key()))
        self.choose_btn = _button("Choose source…", "Choose a source for the current row")
        self.choose_btn.clicked.connect(
            lambda _=False: self._choose_source(self.table.current_key(), self.choose_btn))
        self.select_shown_btn = _button("Select shown", "Select the shown rows")
        self.select_shown_btn.clicked.connect(lambda _=False: self._bulk(True))
        self.unselect_shown_btn = _button("Unselect shown", "Unselect the shown rows")
        self.unselect_shown_btn.clicked.connect(lambda _=False: self._bulk(False))
        self.unselect_all_btn = _button("Unselect all", "Unselect every row")
        self.unselect_all_btn.clicked.connect(self._unselect_all)
        for widget in (self.edit_btn, self.choose_btn):
            rows.addWidget(widget)
        rows.addStretch(1)
        for widget in (self.select_shown_btn, self.unselect_shown_btn,
                       self.unselect_all_btn):
            rows.addWidget(widget)
        vl.addLayout(rows)
        self.showing = self._line(vl, hint=True)
        self.hidden_line = self._line(vl, hint=True)
        self.pending_line = self._line(vl, hint=True)
        self.totals_line = self._line(vl)
        self.truncated_line = self._line(vl, hint=True)
        bl.addWidget(self._review_page, 1)

    def _build_edit(self, bl):
        self._edit_page = QScrollArea()
        self._edit_page.setFrameShape(QFrame.Shape.NoFrame)
        self._edit_page.setWidgetResizable(True)
        self._edit_page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._edit_page.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        content = QWidget()
        el = QVBoxLayout(content)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(8)
        self._edit_content = content
        self.edit_heading = self._line(el)
        self.edit_facts = read_only_list("About this row")
        el.addWidget(self.edit_facts)
        self.edit_result = self._line(el)
        self.edit_import_box = QCheckBox("Import this row")
        self.edit_import_box.setAccessibleName("Import this row")
        self.edit_import_box.clicked.connect(self._edit_import_clicked)
        el.addWidget(self.edit_import_box)

        title_row = QHBoxLayout()
        self.edit_title = QLineEdit()
        self.edit_title.setAccessibleName("Title in the library")
        self.edit_title.setMinimumHeight(34)
        self.edit_title.returnPressed.connect(self._set_title)
        self.set_title_btn = _button("Set title", "Set the title")
        self.set_title_btn.clicked.connect(self._set_title)
        title_row.addWidget(self.edit_title, 1)
        title_row.addWidget(self.set_title_btn)
        el.addLayout(title_row)

        link_row = QHBoxLayout()
        self.edit_links = QListWidget()
        self.edit_links.setAccessibleName("Add or link")
        self.edit_links.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.edit_links.setUniformItemSizes(True)
        self.edit_links.setMaximumHeight(6 * (self.edit_links.fontMetrics().height() + 8))
        self.apply_link_btn = _button("Apply choice", "Apply the choice")
        self.apply_link_btn.clicked.connect(self._apply_link)
        link_row.addWidget(self.edit_links, 1)
        link_row.addWidget(self.apply_link_btn, 0, Qt.AlignmentFlag.AlignTop)
        el.addLayout(link_row)
        self.link_note = self._line(el, hint=True)

        follow_row = QHBoxLayout()
        self.edit_follow = QComboBox()
        self.edit_follow.setAccessibleName("Follow")
        self.follow_btn = _button("Follow this list", "Follow this list")
        self.follow_btn.clicked.connect(self._apply_follow)
        follow_row.addWidget(self.edit_follow, 1)
        follow_row.addWidget(self.follow_btn)
        el.addLayout(follow_row)

        source_row = QHBoxLayout()
        self.edit_source = self._line(source_row)
        self.edit_choose_btn = _button("Choose source…", "Choose a source for this row")
        self.edit_choose_btn.clicked.connect(
            lambda _=False: self._choose_source(self._key, self.edit_choose_btn))
        self.remove_source_btn = _button("Remove source", "Remove the source")
        self.remove_source_btn.clicked.connect(self._remove_source)
        source_row.addStretch(1)
        source_row.addWidget(self.edit_choose_btn)
        source_row.addWidget(self.remove_source_btn)
        el.addLayout(source_row)

        self.edit_auto_box = QCheckBox("Download new chapters automatically")
        self.edit_auto_box.setAccessibleName("Download new chapters automatically")
        self.edit_auto_box.clicked.connect(self._edit_auto_clicked)
        el.addWidget(self.edit_auto_box)
        self.edit_auto_reason = self._line(el, hint=True)
        self.edit_dropped = self._line(el)
        self.edit_message = self._line(el)
        el.addStretch(1)
        self._edit_page.setWidget(content)
        bl.addWidget(self._edit_page, 1)
        self._edit_rows = (title_row, link_row, follow_row, source_row)

    def _build_confirm(self, bl):
        self._confirm_page = QWidget()
        cl = QVBoxLayout(self._confirm_page)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        self.confirm_totals = self._line(cl)
        self.confirm_changes = self._line(cl)
        self.confirm_auto_heading = self._line(cl)
        self.confirm_auto_list = read_only_list("Auto-download rows")
        cl.addWidget(self.confirm_auto_list)
        self.confirm_risk = self._line(cl)
        self.confirm_refresh = self._line(cl)
        self.confirm_sent = self._line(cl)
        cl.addStretch(1)
        bl.addWidget(self._confirm_page, 1)

    def _build_result(self, bl):
        self._result_page = QWidget()
        rl = QVBoxLayout(self._result_page)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        self.result_summary = self._line(rl)
        self.result_added = read_only_list("Added series")
        rl.addWidget(self.result_added)
        self.result_auto = read_only_list("Auto-download series")
        rl.addWidget(self.result_auto)
        self.result_auto_note = self._line(rl, hint=True)
        self.result_ahead = self._line(rl)
        self.result_no_source = self._line(rl, hint=True)
        self.result_sent = self._line(rl, hint=True)
        rl.addStretch(1)
        bl.addWidget(self._result_page, 1)

    # ── Steps ──────────────────────────────────────────────────────────

    def _pages(self):
        return (self._start_page, self._reading_page, self._review_page,
                self._edit_page, self._confirm_page, self._result_page)

    def _show(self, step: str, page: Optional[QWidget], buttons, default=None) -> None:
        self._step = step
        for each in self._pages():
            each.setVisible(each is page)
        for button in self._foot_buttons:
            button.setVisible(button in buttons)
        for button in self.findChildren(QPushButton):
            button.setDefault(False)
        if default is not None:
            self._set_default(default)
        self._close_btn.setEnabled(step != "importing")
        self._fit(step in ("review", "edit", "confirm", "result"))

    def _fit(self, full: bool) -> None:
        top = self.parentWidget()
        limit = max(240, (top.height() if top is not None else self.height()) - 48)
        if full:
            self.panel.setFixedHeight(limit)
        else:
            self.panel.setMinimumHeight(0)
            self.panel.setMaximumHeight(limit)
        self._relayout()

    def _follow_focus(self, _old, now) -> None:
        try:
            if now is not None and self._edit_content.isAncestorOf(now):
                self._edit_page.ensureWidgetVisible(now, 0, 24)
        except RuntimeError:
            pass  # the dialog is being deleted

    def _say(self, text: str) -> None:
        _set_text(self.message, text)
        self._relayout()

    def _show_start(self) -> None:
        _set_text(self.status, "")
        self._say("")
        self._show("start", self._start_page,
                   (self.read_lists_btn, self.cancel_btn), self.cancel_btn)
        self._update_start()
        self.cancel_btn.setFocus()

    def _update_start(self, *_):
        self.read_lists_btn.setEnabled(any(
            box.isChecked() for p, box in self._provider_boxes.items()
            if p in self._providers))
        for provider, box in self._provider_boxes.items():
            box.setVisible(provider in self._providers)

    def _read_ticked(self):
        chosen = [p for p in self._providers if self._provider_boxes[p].isChecked()]
        if chosen:
            self._read(chosen)

    def _end_request(self) -> None:
        """Stop receiving the request's results and end it (nothing is
        stored for a request that had no Import running)."""
        rid, self._rid = self._rid, None
        if rid is not None:
            self._unregister(rid)
            self._svc.cancel(rid)

    def _read(self, providers: List[str]) -> None:
        self._end_request()
        self._drop_session()
        self._read_providers = list(providers)
        self._phase = "read"
        _set_text(self.status, "")
        self._say("")
        fill_list(self.reading_list, [])
        self._show("reading", self._reading_page, (self.cancel_btn,), self.cancel_btn)
        self.cancel_btn.setFocus()
        self._rid = self._svc.import_fetch(self._read_providers)
        self._register(self._rid, self._on_result)

    def _drop_session(self) -> None:
        self._session = None
        self._key = None
        old, self._model = self._model, None
        self.proxy.setSourceModel(None)
        if old is not None:
            old.deleteLater()

    def _read_again(self):
        self._read(self._read_providers)

    def _ask_read_again(self):
        if self._session is not None and self._session.edited:
            _set_text(self.status, IT.DISCARD_TEXT)
            self._say("")
            self._show("discard", None, (self.read_again_btn, self.back_list_btn),
                       self.back_list_btn)
            self.back_list_btn.setFocus()
            return
        self._read_again()

    # ── Results of the service ─────────────────────────────────────────

    def _on_result(self, result: Any) -> None:
        if self._closed or result.request != self._rid:
            return
        step = result.step
        if step == "reading":
            lines = [self.reading_list.item(i).text()
                     for i in range(self.reading_list.count())]
            lines.append(IT.reading_text(result.data.get("provider"),
                                         result.data.get("step")))
            fill_list(self.reading_list, lines)
            self._relayout()
        elif step == "plan":
            self._show_plan(result.data)
        elif step == "refused":
            self._show_refused(result.code, result.data)
        elif step == "failed":
            self._unregister(result.request)
            self._rid = None
            self._show_failed(result.code, result.data)
        elif step == "done":
            self._unregister(result.request)
            self._rid = None
            self._show_result(result.data)

    def _show_plan(self, data: Dict[str, Any]) -> None:
        session = self._svc.import_session(self._rid)
        if session is None:
            return
        if not session.size:
            self._end_request()
            _set_text(self.status, IT.EMPTY_TEXT)
            self._show("empty", None, (self.read_again_btn, self.close_done_btn),
                       self.close_done_btn)
            self.close_done_btn.setFocus()
            return
        self._session = session
        self._model = ImportTableModel(session, self)
        self._model.edited.connect(self._on_edited)
        self.proxy.setSourceModel(self._model)
        self.table.set_columns()  # the header has its six sections now
        self.table.hheader.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self._reset_filter_controls()
        self.proxy.set_filter()
        self._applied = self._controls()
        notes = [IT.truncated_text(t.get("provider"), t.get("count") or 0)
                 for t in data.get("truncated") or []]
        _set_text(self.truncated_line, " ".join(notes))
        self._show_review()
        self.table.select_key(self._model.key(0))
        self.table.setFocus()

    def _show_review(self) -> None:
        _set_text(self.status, "")
        self._show("review", self._review_page,
                   (self.review_again_btn, self.continue_btn, self.cancel_btn))
        self._update_counts()
        self._current_changed()

    # ── Review ─────────────────────────────────────────────────────────

    def _controls(self):
        return (self.filter_text.text().strip(), self.show_box.currentData(),
                self.status_box.currentData(), self.sort_box.currentIndex())

    def _reset_filter_controls(self) -> None:
        for widget in (self.filter_text, self.show_box, self.status_box, self.sort_box):
            widget.blockSignals(True)
        self.filter_text.clear()
        self.show_box.setCurrentIndex(0)
        self.status_box.setCurrentIndex(0)
        self.sort_box.setCurrentIndex(0)
        for widget in (self.filter_text, self.show_box, self.status_box, self.sort_box):
            widget.blockSignals(False)

    def _pending(self, *_):
        _set_text(self.pending_line,
                  IT.FILTER_PENDING if self._controls() != self._applied else "")
        self._relayout()

    def _apply_filter(self):
        if self._model is None:
            return
        key = self.table.current_key()
        text, show, status, sort = self._controls()
        with _wait_cursor():
            self.proxy.set_filter(text, show or "all", status or "any")
            if 0 <= sort < len(IT.SORT_CHOICES):
                _words, column, descending = IT.SORT_CHOICES[sort]
                column = -1 if column is None else column
                order = (Qt.SortOrder.DescendingOrder if descending
                         else Qt.SortOrder.AscendingOrder)
                if (self.proxy.sortColumn(), self.proxy.sortOrder()) != (column, order) \
                        and not (column == -1 and self.proxy.sortColumn() == -1):
                    self.table.sortByColumn(column, order)
        self._applied = self._controls()
        if not self.table.select_key(key) and self.proxy.rowCount():
            self.table.setCurrentIndex(self.proxy.index(0, COL_TITLE))
        self._update_counts()
        self._current_changed()

    def _clear_filter(self):
        self._reset_filter_controls()
        self._apply_filter()

    def _header_sorted(self, column: int, order) -> None:
        """A header click sorts as Qt does; the Sort list follows."""
        descending = order == Qt.SortOrder.DescendingOrder
        match = -1
        for n, (_words, choice, desc) in enumerate(IT.SORT_CHOICES):
            if (choice is None and column < 0) or (choice == column and desc == descending):
                match = n
                break
        self.sort_box.blockSignals(True)
        self.sort_box.setCurrentIndex(match)
        self.sort_box.blockSignals(False)
        self._applied = self._applied[:3] + (match,)
        self._pending()

    def _update_counts(self) -> None:
        if self._model is None or self._session is None:
            return
        _set_text(self.showing, IT.showing_text(self.proxy.rowCount(),
                                                self._model.rowCount()))
        hidden = self.proxy.hidden()
        _set_text(self.hidden_line, IT.hidden_text(hidden) if hidden.get("rows") else "")
        _set_text(self.totals_line, IT.totals_text(self._totals()))
        self._pending()

    def _totals(self) -> Dict[str, int]:
        """The engine's totals, plus the library series already linked:
        what the texts call "already in the library"."""
        return dict(self._session.totals(),
                    refresh_series=self._session.refreshed_series())

    def _current_view(self):
        key = self.table.current_key()
        if key is None or self._model is None:
            return None
        row = self._model.row_of(key)
        return self._model.view(row) if row is not None else None

    def _current_changed(self, *_):
        view = self._current_view()
        self.edit_btn.setEnabled(view is not None)
        self.choose_btn.setEnabled(view is not None and bool(view.can_source))

    def _provider_of(self, key: Optional[str]) -> Optional[str]:
        """The tracker of a row on one list; None otherwise."""
        if key is None or self._model is None:
            return None
        row = self._model.row_of(key)
        if row is None:
            return None
        lists = self._model.view(row).lists
        return lists[0][0] if len(lists) == 1 else None

    def _show_row(self, key: Optional[str]) -> None:
        """Select the row a refusal names, clearing a filter that hides it."""
        if key is None or self._model is None:
            return
        if self.table.select_key(key):
            return
        self._clear_filter()
        self.table.select_key(key)

    def _on_edited(self, result: Any) -> None:
        if self._closed:
            return
        if result.ok:
            self._say(IT.AUTO_OFF_TEXT if result.auto_off else "")
        else:
            text = IT.edit_refusal_text(result.code, self._provider_of(result.key))
            current = self.table.current_key()
            if result.key is not None and result.key != current:
                self._show_row(result.key)
                text = f"{text} {IT.MOVED_TEXT}"
            self._say(text)
        self._update_counts()
        self._current_changed()

    def _bulk(self, on: bool) -> None:
        if self._session is None or self._model is None:
            return
        keys = []
        for key in self.proxy.shown_keys():
            row = self._model.row_of(key)
            if row is not None and self._model.view(row).match not in _NO_BOX:
                keys.append(key)
        with _wait_cursor():
            result = self._session.select_many(keys, on)
        self._after_bulk(result, on)

    def _unselect_all(self):
        if self._session is None:
            return
        with _wait_cursor():
            result = self._session.unselect_all()
        self._after_bulk(result, False)

    def _after_bulk(self, result: Any, on: bool) -> None:
        key = self.table.current_key()
        if result.ok:
            if result.changed:
                self._model.reset()
            self.table.select_key(key)
            text = IT.bulk_text(len(result.changed), result.refused, on)
            if result.auto_off:
                text = f"{text} {IT.AUTO_OFF_TEXT}"
            self._say(text)
        else:
            self._say(f"{IT.BULK_UNDONE_TEXT} "
                      f"{IT.edit_refusal_text(result.code, self._provider_of(result.key))}")
            self._show_row(result.key or key)
        self._update_counts()
        self._current_changed()

    # ── Edit row ───────────────────────────────────────────────────────

    def _open_row(self, key: Optional[str]) -> None:
        if key is None or self._session is None:
            return
        self._key = key
        self._show("edit", self._edit_page, (self.back_list_btn,))
        self._fill_edit()
        self._say("")
        _set_text(self.edit_message, "")
        first = next((w for w in (self.edit_import_box, self.edit_title, self.edit_links,
                                  self.edit_follow, self.edit_choose_btn,
                                  self.edit_auto_box) if not w.isHidden()),
                     self.back_list_btn)
        first.setFocus()

    def _edit_view(self):
        row = self._model.row_of(self._key) if self._model is not None else None
        return self._model.view(row) if row is not None else None

    def _fill_edit(self) -> None:
        view = self._edit_view()
        if view is None:
            return
        _set_text(self.edit_heading, IT.title_text(view))
        # The tracker lines first (status and progress are what a row is
        # decided on), then "Novel", then the titles: the list shows six
        # lines before it scrolls.
        facts = []
        for provider, status, repeating, progress, total, updated in view.lists:
            amount = f"{progress} of {total}" if total else f"{progress}"
            words = "Re-reading" if repeating else TT.status_words(status)
            line = f"{TT.label(provider)}: {words} · {amount}"
            if updated:
                line += f" · updated {TT.local_date(updated)}"
            facts.append(line)
        if view.novel:
            facts.append("Novel")
        facts += [f"Title on the list: {t}" for t in view.titles]
        fill_list(self.edit_facts, facts)
        self.edit_facts.scrollToTop()
        _set_text(self.edit_result, IT.result_text(view))

        has_box = view.match not in _NO_BOX
        self.edit_import_box.setVisible(has_box)
        self.edit_import_box.setChecked(bool(view.select))

        title_on = bool(view.can_source)
        self.edit_title.setVisible(title_on)
        self.set_title_btn.setVisible(title_on)
        if title_on:
            self.edit_title.setText(view.title)

        linked = view.match == "linked"
        links_on = bool(view.candidates) and not linked
        self.edit_links.setVisible(links_on)
        self.apply_link_btn.setVisible(links_on)
        if linked:
            _set_text(self.link_note, IT.LINKED_NOTE)
        else:
            _set_text(self.link_note, IT.LINK_NOTE if links_on else "")
        self.edit_links.clear()
        if links_on:
            items = [] if view.match == "suggested" else [("Add as a new series", None)]
            items += [(f"Link to ‘{title}’", title) for title in view.candidates]
            for text, value in items:
                item = QListWidgetItem(text)
                item.setData(_DATA, value)
                item.setToolTip(text)
                self.edit_links.addItem(item)
                if value == view.link_to:
                    self.edit_links.setCurrentItem(item)

        follow_on = len(view.lists) == 2
        self.edit_follow.setVisible(follow_on)
        self.follow_btn.setVisible(follow_on)
        self.edit_follow.clear()
        if follow_on:
            (pa, sa, _ra, _pa, _ta, ua), (pb, sb, _rb, _pb, _tb, ub) = view.lists
            later_a = ua is not None and ub is not None and ua > ub
            later_b = ua is not None and ub is not None and ub > ua
            for provider, status, later in ((pa, sa, later_a), (pb, sb, later_b)):
                self.edit_follow.addItem(IT.follow_choice(provider, status, later), provider)
            self.edit_follow.setCurrentIndex(0 if view.follow == pa else 1)

        source_on = bool(view.can_source)
        _set_text(self.edit_source,
                  f"Source: {view.source_url or IT.NO_SOURCE}" if source_on else "")
        self.edit_choose_btn.setVisible(source_on)
        self.remove_source_btn.setVisible(source_on)
        self.remove_source_btn.setEnabled(view.source_url is not None)

        auto_on = view.auto in ("blocked", "off", "on")
        self.edit_auto_box.setVisible(auto_on)
        self.edit_auto_box.setChecked(view.auto == "on")
        _set_text(self.edit_auto_reason, IT.auto_reason(view) if auto_on else "")
        _set_text(self.edit_dropped,
                  IT.dropped_text(view) if view.auto == "manual_only" else "")
        self._relayout()

    def _after_edit(self, result: Any, *, all_rows: bool = False) -> None:
        if result.ok:
            if all_rows:
                self._model.refresh_all()
            else:
                self._model.refresh(result.changed or [self._key])
            _set_text(self.edit_message, IT.AUTO_OFF_TEXT if result.auto_off else "")
        else:
            _set_text(self.edit_message,
                      IT.edit_refusal_text(result.code, self._provider_of(result.key)))
        self._fill_edit()
        self._update_counts()

    def _edit_import_clicked(self, checked: bool):
        if self._session is None or self._key is None:
            return
        self._after_edit(self._session.set_selected(self._key, bool(checked)))

    def _set_title(self):
        if self._session is None or self._key is None or self.edit_title.isHidden():
            return
        self._after_edit(self._session.set_title(self._key, self.edit_title.text()),
                         all_rows=True)

    def _apply_link(self):
        item = self.edit_links.currentItem()
        if self._session is None or self._key is None or item is None:
            return
        self._after_edit(self._session.set_link(self._key, item.data(_DATA)),
                         all_rows=True)

    def _apply_follow(self):
        provider = self.edit_follow.currentData()
        if self._session is None or self._key is None or provider is None:
            return
        self._after_edit(self._session.set_follow(self._key, provider))

    def _remove_source(self):
        if self._session is None or self._key is None:
            return
        self._after_edit(self._session.set_source(self._key, None))

    def _edit_auto_clicked(self, checked: bool):
        if self._session is None or self._key is None:
            return
        self._after_edit(self._session.set_auto_download(self._key, bool(checked)))

    def _back_to_list(self):
        if self._session is None:
            self._show_start()
            return
        key = self._key or self.table.current_key()
        self._key = None
        self._show_review()
        self.table.select_key(key)
        self._say("")
        self.table.setFocus()

    # ── Source chooser ─────────────────────────────────────────────────

    def _choose_source(self, key: Optional[str], origin: QPushButton) -> None:
        if key is None or self._session is None or self._chooser is not None:
            return
        row = self._model.row_of(key)
        view = self._model.view(row) if row is not None else None
        if view is None or not view.can_source:
            return
        chooser = SourceChooserDialog(
            self, title=view.title, titles=list(view.titles), worker=self._worker,
            events=self._events, get_sources=self._get_sources,
            is_online=self._is_online,
            on_done=lambda url, k=key: self._source_chosen(k, url))
        self._chooser = chooser
        chooser.finished.connect(lambda _code, o=origin: self._chooser_closed(o))
        chooser.open()

    def _source_chosen(self, key: str, url: Optional[str]) -> None:
        if self._closed or url is None or self._session is None:
            return
        result = self._session.set_source(key, url)
        if result.ok:
            self._model.refresh([key])
            text = ""
        else:
            text = IT.edit_refusal_text(result.code, self._provider_of(result.key))
        if self._step == "edit" and key == self._key:
            _set_text(self.edit_message, text)
            self._fill_edit()
        else:
            self._say(text)
        self._update_counts()
        self._current_changed()

    def _chooser_closed(self, origin: QPushButton) -> None:
        self._chooser = None
        if self._closed:
            return
        # Back to the control that opened it. The dialog asks for the
        # activation once: a closing modal window does not hand it back by
        # itself on every platform.
        self.activateWindow()
        origin.setFocus()

    # ── Confirm and Import ─────────────────────────────────────────────

    def _continue(self):
        if self._session is None:
            return
        issue = self._session.check()
        if issue is not None:
            self._show_row(issue.key)
            self._say(IT.edit_refusal_text(issue.code, self._provider_of(issue.key)))
            self.table.setFocus()
            return
        totals = self._totals()
        _set_text(self.confirm_totals, IT.totals_text(totals))
        _set_text(self.confirm_changes,
                  IT.changes_text(self._session.changes(), creates=bool(totals["add"])))
        autos = self._session.auto_rows()
        _set_text(self.confirm_auto_heading, IT.auto_heading(len(autos)) if autos else "")
        fill_list(self.confirm_auto_list,
                  [IT.auto_line(title, progress, host) for _k, title, progress, host in autos])
        _set_text(self.confirm_risk, IT.AUTO_RISK_TEXT if autos else "")
        nothing = not totals.get("add") and not totals.get("link")
        _set_text(self.confirm_refresh,
                  IT.refresh_only_text(totals["refresh_series"]) if nothing else "")
        _set_text(self.confirm_sent, IT.CONFIRM_NOTHING_SENT)
        self._say("")
        self._show("confirm", self._confirm_page,
                   (self.back_btn, self.import_btn, self.cancel_btn))
        self.back_btn.setFocus()  # Import is reached by Tab, never by arriving

    def _import(self):
        if self._rid is None or self._session is None or self._importing:
            return
        if not self._svc.import_apply(self._rid):
            self._say(IT.NOT_STARTED_TEXT)
            return
        # Kept for Result: the session is dropped before Result is filled.
        self._refresh_series = self._session.refreshed_series()
        self._phase = "import"
        self._importing = True
        _set_text(self.status, IT.IMPORTING_TEXT)
        self._say("")
        self._show("importing", None, ())

    def reject(self):
        if self._importing:
            return  # Import is short and cannot be stopped
        super().reject()

    def _show_refused(self, code: Optional[str], data: Dict[str, Any]) -> None:
        self._importing = False
        key = data.get("key")
        _set_text(self.status, IT.refused_import_text(code, self._provider_of(key)))
        self._say("")
        if IT.import_refusal_needs_read(code):
            self._show("refused", None, (self.read_again_btn, self.close_done_btn),
                       self.close_done_btn)
            self.close_done_btn.setFocus()
        else:
            self._show("refused", None, (self.back_list_btn,))
            self._key = key
            self.back_list_btn.setFocus()

    def _show_failed(self, code: Optional[str], data: Dict[str, Any]) -> None:
        self._importing = False
        if self._phase == "import":
            text = IT.failed_import_text(code, data)
            again = code not in ("rollback_state", "rollback_config")
        else:
            text = IT.fetch_failed_text(code, data)
            again = True
        self._drop_session()
        _set_text(self.status, text)
        self._say("")
        buttons = (self.read_again_btn, self.close_done_btn) if again else (
            self.close_done_btn,)
        self._show("failed", None, buttons, self.close_done_btn)
        self.close_done_btn.setFocus()

    def _show_result(self, data: Dict[str, Any]) -> None:
        self._importing = False
        self._drop_session()
        config, state = self._get_config(), self._get_state()
        entries = {e.get("title"): e for e in (config.get("manga", []) or [])
                   if isinstance(e, dict)}
        added = list(data.get("added") or [])
        _set_text(self.result_summary,
                  IT.result_summary(data, self._refresh_series))
        lines = []
        for title in added:
            entry = entries.get(title) or {}
            try:
                progress = state.library.get_progress(title)
            except Exception:
                progress = None
            lines.append(IT.added_line(title, entry.get("status"), progress))
        fill_list(self.result_added, IT.capped(lines))
        fill_list(self.result_auto, IT.capped(
            IT.auto_result_line(a.get("title"), a.get("after"))
            for a in data.get("auto_download") or []))
        _set_text(self.result_auto_note,
                  IT.AUTO_RESULT_NOTE if data.get("auto_download") else "")
        ahead = int(data.get("ahead") or 0)
        _set_text(self.result_ahead, IT.ahead_text(ahead) if ahead > 0 else "")
        sourceless = any(not (entries.get(t) or {}).get("sources") for t in added)
        _set_text(self.result_no_source, IT.NO_SOURCE_NOTE if sourceless else "")
        _set_text(self.result_sent, IT.RESULT_NOTHING_SENT)
        _set_text(self.status, "")
        self._say("")
        self._show("result", self._result_page, (self.close_done_btn,),
                   self.close_done_btn)
        self.close_done_btn.setFocus()

    # ── Closing ────────────────────────────────────────────────────────

    def _on_finished(self, _code: int) -> None:
        self._closed = True
        try:
            QApplication.instance().focusChanged.disconnect(self._follow_focus)
        except (RuntimeError, TypeError):
            pass
        chooser, self._chooser = self._chooser, None
        if chooser is not None:
            chooser.reject()
        self._end_request()
        if self._on_closed is not None:
            self._on_closed()
