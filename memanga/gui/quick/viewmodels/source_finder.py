"""The "Find a source" dialog's view model (``App.editSeries.finder``): one
search over the enabled sources per press of Search, and the result the
user picks.

A port of the widget source chooser without its paste field (the edit
dialog's address field takes a pasted address). The sweep runs on the
worker's own channel (``source_choice``), so the Search page sees none of
it; an event of any sweep but the current one is dropped. Nothing is
ever picked for the user, and a picked address passes the engine's
address rule (``source_url_issue``) before it is answered.

The edit dialog and the import from the trackers share it: each opens it
with its own name (``owner``) and acts on ``chosen`` only while that
name is the finder's.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_import_texts as texts
from ..core.guard import guarded
from ..models.found_sources import FoundSourcesModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

DIALOG = "finder"
CHANNEL = "source_choice"
EVENTS = ("started", "result", "source_done", "source_failed", "complete")
NO_RESULTS = "No results."


def refusal_text(reason: str) -> str:
    return f"That address cannot be used: {reason}"


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "SourceFinderViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("SourceFinderViewModel is provided by App")
class SourceFinderViewModel(QObject):
    """The finder's query, its sweep and the results kept."""

    changed = Signal()
    chosen = Signal(str)

    def __init__(self, controller: Any = None, dialogs: Any = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._dialogs = dialogs
        self._serial = 0
        self._owner = ""  # who opened it last ("edit", "import")
        self._seq: int | None = None  # the current sweep; None: none
        self._query = ""
        self._message = ""
        self._refused = False
        self._searched = False
        self._reset_counts()
        self._results = FoundSourcesModel(self)
        self._values = self._compute()
        # One bound method object per event: the bus unsubscribes by identity.
        self._handlers = tuple((f"{CHANNEL}_{name}", getattr(self, f"_on_{name}"))
                               for name in EVENTS)
        events = getattr(controller, "events", None)
        if events is not None:
            for event, handler in self._handlers:
                events.subscribe(event, handler)

    # ── what QML reads ──────────────────────────────────────────────

    query = Property(str, _value("query"), notify=changed)
    running = Property(bool, _value("running"), notify=changed)
    progressText = Property(str, _value("progressText"), notify=changed)
    message = Property(str, _value("message"), notify=changed)
    refused = Property(bool, _value("refused"), notify=changed)

    def _get_results(self) -> FoundSourcesModel:
        return self._results

    results = Property(FoundSourcesModel, _get_results, constant=True)

    @property
    def is_open(self) -> bool:
        return self._serial != 0

    @property
    def owner(self) -> str:
        """Who opened the dialog last: the one ``chosen`` is for."""
        return self._owner

    # ── opening and closing ─────────────────────────────────────────

    def open(self, query: str, owner: str = "edit") -> None:
        """Open the dialog on ``query`` for ``owner``; nothing is searched
        yet."""
        if self.is_open or self._dialogs is None:
            return
        self._owner = str(owner or "")
        self._end_sweep()
        self._results.clear()
        self._reset_counts()
        self._searched = False
        self._query = str(query or "")
        self._say("")
        self._serial = self._dialogs.open(DIALOG, on_close=self._closed)

    def cancel(self, owner: str | None = None) -> None:
        """Close the dialog without a choice; with ``owner``, only when it
        was opened for that owner."""
        if owner is not None and owner != self._owner:
            return
        if self.is_open:
            self._dialogs.reject(self._serial)
        self._end_sweep()

    def _closed(self) -> None:
        self._serial = 0
        self._end_sweep()
        self._announce()

    def close(self) -> None:
        """Stop following the bus (end of the run)."""
        self._end_sweep()
        events = getattr(self._controller, "events", None)
        if events is not None:
            for event, handler in self._handlers:
                events.unsubscribe(event, handler)

    # ── the search ──────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setQuery(self, text: str) -> None:
        self._query = str(text or "")
        self._announce()

    @Slot()
    @guarded
    def search(self) -> None:
        """Start one sweep, unless one runs or the query is empty."""
        controller = self._controller
        query = self._query.strip()
        if self._seq is not None or not query or controller is None or controller.closing:
            return
        from ....search import compute_search_sources

        self._say("")
        sources = list(compute_search_sources(controller.config) or [])
        if not sources:
            self._say(texts.NO_SOURCES_TEXT)
            return
        network = getattr(controller, "network", None)
        if network is not None and not network.is_online:
            self._say(texts.OFFLINE_TEXT)
            return
        self._results.clear()
        self._reset_counts()
        self._total = len(sources)
        seq = controller.worker.search_manga(query, sources, channel=CHANNEL)
        if seq is None or seq < 0:
            self._say(texts.OFFLINE_TEXT)
            return
        self._seq = seq
        self._searched = True
        self._announce()

    @Slot()
    @guarded
    def stop(self) -> None:
        if self._end_sweep():
            self._say(texts.STOPPED_TEXT)

    @Slot(int)
    @guarded
    def choose(self, row: int) -> None:
        """Answer the address of result ``row``, when the engine takes it."""
        from ....downloader.sources import source_url_issue

        url = str(self._results.get(int(row)).get("url") or "")
        if not url or not self.is_open:
            return
        issue = source_url_issue(url)
        if issue is not None:
            self._say(refusal_text(issue[1]), refused=True)
            return
        self._end_sweep()
        self._dialogs.accept(self._serial)
        self.chosen.emit(url)

    # ── the sweep's events ──────────────────────────────────────────

    def _current(self, data: Any) -> bool:
        return (self._seq is not None and isinstance(data, dict)
                and data.get("seq") == self._seq)

    def _on_started(self, data: Any) -> None:
        if self._current(data):
            self._total = int(data.get("total_sources") or self._total)
            self._announce()

    def _on_result(self, data: Any) -> None:
        if not self._current(data):
            return
        source = str(data.get("source") or "")
        if (self._per_source.get(source, 0) >= texts.PER_SOURCE
                or self._shown >= texts.MAX_RESULTS):
            self._dropped += 1
        else:
            self._per_source[source] = self._per_source.get(source, 0) + 1
            self._results.append(str(data.get("title") or ""), source,
                                 str(data.get("url") or ""))
            self._shown += 1
        self._announce()

    def _on_source_done(self, data: Any) -> None:
        if self._current(data):
            self._done += 1
            self._announce()

    def _on_source_failed(self, data: Any) -> None:
        if self._current(data):
            self._done += 1
            self._failed += 1
            self._announce()

    def _on_complete(self, data: Any) -> None:
        if not self._current(data):
            return
        self._seq = None
        self._done = max(self._done, self._total)
        if not self._shown:
            self._say(NO_RESULTS)
        else:
            self._announce()

    # ── internals ───────────────────────────────────────────────────

    def _reset_counts(self) -> None:
        self._total = 0
        self._done = 0
        self._failed = 0
        self._shown = 0
        self._dropped = 0
        self._per_source: dict[str, int] = {}

    def _end_sweep(self) -> bool:
        """Forget the current sweep, then cancel it: whatever of it
        arrives afterwards is dropped. Returns whether one was running."""
        running = self._seq is not None
        self._seq = None
        if running and self._controller is not None:
            self._controller.worker.cancel_search(CHANNEL)
            self._announce()
        return running

    def _say(self, text: str, refused: bool = False) -> None:
        self._message = text
        self._refused = refused
        self._announce()

    def _compute(self) -> dict:
        progress = ""
        if self._searched:
            progress = texts.search_progress(self._done, self._total, self._shown,
                                             self._failed, self._dropped)
        return {
            "query": self._query,
            "running": self._seq is not None,
            "progressText": progress,
            "message": self._message,
            "refused": self._refused,
        }

    def _announce(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()
