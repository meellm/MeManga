"""Choose a source for one series: one search per press of Search, or a
pasted address.

The sweep is the app's worker on its own channel (``source_choice``), so
the Search page sees none of it and no chapter count is asked for. An
event of any sweep but the current one is dropped. Nothing is ever
selected for the user: a single hit and an exact title are not taken.
Both ways out pass the engine's address rule
(``downloader.sources.source_url_issue``); the caller then asks the
engine again with its own edit.

The dialog knows nothing of an import: it is given a title, other titles,
the worker, the event bus, the sources to search and whether the app is
online, and answers ``on_done(url or None)`` once, when it closes. Every
widget is made in ``build_body``; results are list items.
"""

from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
)

from .. import tracker_import_texts as IT
from .tracker_dialogs import _TrackerDialog, _button, _plain, _set_text

CHANNEL = "source_choice"
_EVENTS = ("started", "result", "source_done", "source_failed", "complete")
_URL_ROLE = int(Qt.ItemDataRole.UserRole.value)


def _choice_list(name: str) -> QListWidget:
    """A list the user selects one line of; nothing is selected for them."""
    view = QListWidget()
    view.setAccessibleName(name)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setUniformItemSizes(True)
    view.setWordWrap(False)
    view.setTextElideMode(Qt.TextElideMode.ElideRight)
    view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return view


class SourceChooserDialog(_TrackerDialog):
    """``on_done`` gets the accepted address, or None for Cancel, Esc, the
    close button and a click outside."""

    def __init__(
        self,
        parent,
        *,
        title: str,
        titles: List[str],
        worker: Any,
        events: Any,
        get_sources: Callable[[], List[str]],
        is_online: Callable[[], bool],
        on_done: Callable[[Optional[str]], None],
    ):
        self._title = title or ""
        self._titles = [t for t in titles if t and t != title]
        self._worker = worker
        self._events = events
        self._get_sources = get_sources
        self._is_online = is_online
        self._on_done = on_done
        self._seq: Optional[int] = None  # the current sweep; None: none
        self._chosen: Optional[str] = None
        self._closed = False
        self._reset_counts()
        super().__init__(parent, IT.CHOOSER_TITLE, width=640)
        # Bound methods are new objects at every access: subscribe and
        # unsubscribe the same ones.
        self._handlers = tuple(
            (f"{CHANNEL}_{name}", getattr(self, f"_on_{name}")) for name in _EVENTS
        )
        for event, handler in self._handlers:
            self._events.subscribe(event, handler)
        self.finished.connect(self._on_finished)
        self.query.setFocus()

    def _reset_counts(self) -> None:
        self._total = 0
        self._done = 0
        self._failed = 0
        self._shown = 0
        self._dropped = 0
        self._per_source: Dict[str, int] = {}

    # ── Widgets ────────────────────────────────────────────────────────

    def build_body(self):
        bl = self.body_layout
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setAccessibleName("Search for")
        self.query.setMinimumHeight(34)
        self.query.returnPressed.connect(self._search)
        self.search_btn = _button("Search", "Search the sources")
        self.search_btn.clicked.connect(self._search)
        self.stop_btn = _button("Stop", "Stop the search")
        self.stop_btn.clicked.connect(self._stop)
        row.addWidget(self.query, 1)
        row.addWidget(self.search_btn)
        row.addWidget(self.stop_btn)
        bl.addLayout(row)
        self.query.setText(self._title)

        self.titles_heading = _plain(hint=True)
        bl.addWidget(self.titles_heading)
        titles_row = QHBoxLayout()
        self.titles_list = _choice_list("Other titles")
        self.use_title_btn = _button("Use this title", "Use this title for the search")
        self.use_title_btn.clicked.connect(self._use_title)
        titles_row.addWidget(self.titles_list, 1)
        titles_row.addWidget(self.use_title_btn, 0, Qt.AlignmentFlag.AlignTop)
        bl.addLayout(titles_row)
        for text in self._titles:
            item = QListWidgetItem(text)
            item.setToolTip(text)
            self.titles_list.addItem(item)
        self.titles_list.setFixedHeight(min(max(len(self._titles), 1), 3) * (
            self.titles_list.fontMetrics().height() + 8) + 4)
        self.titles_list.setVisible(bool(self._titles))
        self.use_title_btn.setVisible(bool(self._titles))
        _set_text(self.titles_heading, "Other titles of this series" if self._titles else "")

        self.progress = _plain(hint=True)
        bl.addWidget(self.progress)
        self.results = _choice_list("Search results")
        self.results.setMinimumHeight(160)
        self.results.itemSelectionChanged.connect(self._update)
        bl.addWidget(self.results, 1)
        self.use_btn = _button("Use this source", "Use the selected source")
        self.use_btn.clicked.connect(self._use_result)
        use_row = QHBoxLayout()
        use_row.addStretch(1)
        use_row.addWidget(self.use_btn)
        bl.addLayout(use_row)

        self.paste_heading = _plain()
        bl.addWidget(self.paste_heading)
        _set_text(self.paste_heading, "Or paste an address")
        paste_row = QHBoxLayout()
        self.address = QLineEdit()
        self.address.setAccessibleName("Source address")
        self.address.setMinimumHeight(34)
        self.address.returnPressed.connect(self._use_address)
        self.use_address_btn = _button("Use this address", "Use the pasted address")
        self.use_address_btn.clicked.connect(self._use_address)
        paste_row.addWidget(self.address, 1)
        paste_row.addWidget(self.use_address_btn)
        bl.addLayout(paste_row)
        self.message = _plain()
        bl.addWidget(self.message)
        self._update()

    def _update(self, *_):
        running = self._seq is not None
        self.search_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.use_btn.setEnabled(bool(self.results.selectedItems()))

    def _show_progress(self) -> None:
        _set_text(self.progress, IT.search_progress(
            self._done, self._total, self._shown, self._failed, self._dropped))

    # ── Search ─────────────────────────────────────────────────────────

    def _use_title(self):
        item = self.titles_list.currentItem()
        if item is not None:
            self.query.setText(item.text())  # fills the field, searches nothing
            self.query.setFocus()

    def _search(self):
        if self._closed or self._seq is not None:
            return
        query = self.query.text().strip()
        if not query:
            return
        _set_text(self.message, "")
        sources = list(self._get_sources() or [])
        if not sources:
            _set_text(self.message, IT.NO_SOURCES_TEXT)
            return
        if not self._is_online():
            _set_text(self.message, IT.OFFLINE_TEXT)
            return
        self.results.clear()
        self._reset_counts()
        self._total = len(sources)
        seq = self._worker.search_manga(query, sources, channel=CHANNEL)
        if seq is None or seq < 0:
            _set_text(self.message, IT.OFFLINE_TEXT)
            self._update()
            return
        self._seq = seq
        self._show_progress()
        self._update()
        self._relayout()

    def _end_sweep(self) -> bool:
        """Forget the current sweep, then cancel it: whatever of it arrives
        afterwards is dropped. Returns whether one was running."""
        running = self._seq is not None
        self._seq = None
        if running:
            self._worker.cancel_search(CHANNEL)
        return running

    def _stop(self):
        if self._end_sweep():
            _set_text(self.message, IT.STOPPED_TEXT)
        self._update()

    def _current(self, data: Any) -> bool:
        return (not self._closed and self._seq is not None and isinstance(data, dict)
                and data.get("seq") == self._seq)

    def _on_started(self, data):
        if self._current(data):
            self._total = int(data.get("total_sources") or self._total)
            self._show_progress()

    def _on_result(self, data):
        if not self._current(data):
            return
        source = str(data.get("source") or "")
        if (self._per_source.get(source, 0) >= IT.PER_SOURCE
                or self._shown >= IT.MAX_RESULTS):
            self._dropped += 1
        else:
            self._per_source[source] = self._per_source.get(source, 0) + 1
            line = IT.result_line(data)
            item = QListWidgetItem(line)
            item.setToolTip(line)
            item.setData(_URL_ROLE, str(data.get("url") or ""))
            # Added without touching the selection: what the user selected
            # stays selected, and nothing else becomes so.
            self.results.addItem(item)
            self._shown += 1
        self._show_progress()

    def _on_source_done(self, data):
        if self._current(data):
            self._done += 1
            self._show_progress()

    def _on_source_failed(self, data):
        if self._current(data):
            self._done += 1
            self._failed += 1
            self._show_progress()

    def _on_complete(self, data):
        if not self._current(data):
            return
        self._seq = None
        self._done = max(self._done, self._total)
        self._show_progress()
        if not self._shown:
            _set_text(self.message, IT.NO_RESULTS_TEXT)
        self._update()
        self._relayout()

    # ── The answer ─────────────────────────────────────────────────────

    def _offer(self, url: str) -> None:
        from ...downloader.sources import source_url_issue

        issue = source_url_issue(url)
        if issue is not None:
            _set_text(self.message, IT.edit_refusal_text(issue[0]))
            self._relayout()
            return
        self._chosen = url
        self.accept()

    def _use_result(self):
        items = self.results.selectedItems()
        if items:
            self._offer(str(items[0].data(_URL_ROLE) or ""))

    def _use_address(self):
        text = self.address.text().strip()
        if text:
            self._offer(text)

    def _on_finished(self, code: int) -> None:
        self._closed = True
        self._end_sweep()
        for event, handler in self._handlers:
            self._events.unsubscribe(event, handler)
        chosen = self._chosen if code == self.DialogCode.Accepted.value else None
        self._on_done(chosen)
