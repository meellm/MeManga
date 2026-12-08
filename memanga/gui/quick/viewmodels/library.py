"""The Library page's shelf: the status chips, the text filter and the rows
of :class:`LibraryModel`, refreshed when the library changes.

The rules are the widget Library page's: the filter applies 250 ms after
the last keystroke, and library events arriving together cause one refresh
300 ms after the first. Events that arrive while another page is shown only
mark the shelf stale; it refreshes when the page is shown again.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import strings
from ..core.guard import guarded
from ..models.library import LibraryModel, build_row, filter_and_sort, status_counts

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

FILTER_MS = 250
REFRESH_MS = 300
ALL_LABEL = "All"
FILTERS = ("all", *strings.STATUS_ORDER)
REFRESH_EVENTS = ("check_complete_silent", "download_complete", "chapter_read",
                  "chapter_removed", "library_updated")


def chip_maps(counts: dict[str, int], selected: str) -> list[dict]:
    """The six status chips, "All" first."""
    chips = []
    for key in FILTERS:
        label = ALL_LABEL if key == "all" else strings.status_label(key)
        count = str(counts.get(key, 0))
        chips.append({"key": key, "label": label, "count": count,
                      "selected": key == selected, "a11yName": f"{label}, {count} series"})
    return chips


@QmlElement
@QmlUncreatable("LibraryViewModel is provided by App")
class LibraryViewModel(QObject):
    """The shelf's state. Reads the controller's config and state at each
    refresh (they can be replaced) and never caches them."""

    changed = Signal()

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._model = LibraryModel(self)
        self._subscriptions: list[tuple[str, Callable]] = []
        self._status_filter = "all"
        self._query = ""
        self._refreshed = False
        self._stale = False
        # (statusFilter, query, chips, total, empty, noMatches) as last
        # announced.
        self._values = ("all", "", chip_maps({}, "all"), 0, True, False)
        self._filter_timer = self._timer(FILTER_MS, self._on_filter_timeout)
        self._refresh_timer = self._timer(REFRESH_MS, self._on_refresh_timeout)
        if controller is not None:
            self._subscribe("check_complete", self._on_check_complete)
            for event in REFRESH_EVENTS:
                self._subscribe(event, self._on_event)
        if nav is not None:
            nav.register("library", self._activate, self._deactivate)
        if self._active():
            self.refresh()

    # ── what QML reads ──────────────────────────────────────────────

    def _get_model(self) -> LibraryModel:
        return self._model

    def _get_chips(self) -> list:
        return self._values[2]

    def _get_status_filter(self) -> str:
        return self._status_filter

    def _get_query(self) -> str:
        return self._query

    def _get_total(self) -> int:
        return self._values[3]

    def _get_empty(self) -> bool:
        return self._values[4]

    def _get_no_matches(self) -> bool:
        return self._values[5]

    model = Property(LibraryModel, _get_model, constant=True)
    chips = Property("QVariantList", _get_chips, notify=changed)
    statusFilter = Property(str, _get_status_filter, notify=changed)
    query = Property(str, _get_query, notify=changed)
    total = Property(int, _get_total, notify=changed)
    empty = Property(bool, _get_empty, notify=changed)
    noMatches = Property(bool, _get_no_matches, notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setStatusFilter(self, key: str) -> None:
        """Show one status ("all" or a status key; others mean "all")."""
        key = str(key or "")
        self._status_filter = key if key in FILTERS else "all"
        self.refresh()

    @Slot(str)
    @guarded
    def setQuery(self, text: str) -> None:
        """Keep ``text``; the shelf follows it ``FILTER_MS`` after the last
        change."""
        text = str(text or "")
        if text == self._query:
            return
        self._query = text
        self._filter_timer.start()
        self._values = (self._values[0], text, *self._values[2:])
        self.changed.emit()

    @Slot()
    @guarded
    def clearFilters(self) -> None:
        self._filter_timer.stop()
        self._status_filter = "all"
        self._query = ""
        self.refresh()

    @Slot(str)
    @guarded
    def open(self, key: str) -> None:
        """Open the series' detail page."""
        if self._nav is not None:
            self._nav.openDetail(str(key or ""))

    def refresh(self) -> None:
        """Rebuild the rows and the chips; ``changed`` only when a value
        changed."""
        self._refreshed = True
        self._stale = False
        self._refresh_timer.stop()
        controller = self._controller
        if controller is None:
            shelf = (chip_maps({}, self._status_filter), 0, True, False)
        else:
            config = controller.config
            state = controller.state
            manga_list = [m for m in (config.get("manga", []) or []) if isinstance(m, dict)]
            shown = filter_and_sort(manga_list, state, self._status_filter,
                                    self._query, config.get("gui.sort_by", "title"))
            self._model.set_rows([build_row(manga, state) for manga in shown])
            counts = status_counts(manga_list)
            total = counts["all"]
            shelf = (chip_maps(counts, self._status_filter), total, total == 0,
                     total > 0 and not shown)
        values = (self._status_filter, self._query, *shelf)
        if values != self._values:
            self._values = values
            self.changed.emit()

    def close(self) -> None:
        """Stop following the bus and the page changes."""
        self._filter_timer.stop()
        self._refresh_timer.stop()
        controller = self._controller
        if controller is not None:
            for event, handler in self._subscriptions:
                controller.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        if self._nav is not None:
            self._nav.register("library", None, None)

    # ── internals ───────────────────────────────────────────────────

    def _timer(self, interval: int, slot: Callable) -> QTimer:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(interval)
        timer.timeout.connect(slot)
        return timer

    def _subscribe(self, event: str, handler: Callable) -> None:
        self._subscriptions.append((event, handler))
        self._controller.events.subscribe(event, handler)

    def _active(self) -> bool:
        return self._nav is None or self._nav.page == "library"

    def _activate(self, _params=None) -> None:
        if self._stale or not self._refreshed:
            self.refresh()

    def _deactivate(self) -> None:
        if self._refresh_timer.isActive():
            self._refresh_timer.stop()
            self._stale = True

    def _on_check_complete(self, data=None) -> None:
        # A correlated check (a single series, from its page) is answered
        # where it was asked.
        if isinstance(data, dict) and data.get("request_id") is not None:
            return
        self._schedule()

    def _on_event(self, _data=None) -> None:
        self._schedule()

    def _schedule(self) -> None:
        if not self._active():
            self._stale = True
        elif not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _on_filter_timeout(self) -> None:
        try:
            self.refresh()
        except Exception:
            logger.exception("Library filter refresh failed")

    def _on_refresh_timeout(self) -> None:
        try:
            self.refresh()
        except Exception:
            logger.exception("Library refresh failed")
