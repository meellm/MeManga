"""The Search page: the query, the results streaming in from the enabled
sources, the progress and the summary, the offline state and the
Sources link (the widget Search page's ``_do_search`` and its event
handlers).

The worker tags every event of a search with the seq ``search_manga``
returns. The search shown is that seq, taken at once, so answers of an
earlier search still on their way are dropped even before the new one
starts; events with no seq or seq -1 (the worker's offline answer) are
always taken. Chapter counts are matched to rows by source and URL only.
The view-model lives for the whole run: leaving the page never stops a
search.

The failure details and recent searches are ``search_details``, the
language filter ``search_languages``.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core.guard import guarded
from ..core.reload import handled_by_reload
from ..models.search import SearchModel, build_row, library_urls, row_key
from .search_details import SearchDetailsMixin
from .search_languages import SearchLanguagesMixin

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

HINT = "Type a title and press Enter to search."
OFFLINE = "You're offline. Search resumes when the connection comes back."
NO_SOURCES = "No sources are switched on. Switch some on in Sources."
EMPTY_HINT = "Try a different title or spelling."
NO_LANGUAGE_SOURCES = "No source is switched on for the ticked languages."
IDLE, BUSY, DONE = "idle", "busy", "done"
SEARCH_EVENTS = ("search_started", "search_result", "search_source_done",
                 "search_source_failed", "search_complete")
# What QML reads, by position (see ``_current``).
(STATE, QUERY, MESSAGE, BUSY_TEXT, PROGRESS, PROGRESS_LABEL, HEADLINE, SUMMARY, FAILED,
 EMPTY, CAN_SEARCH, TIP, SOURCES_TEXT, SOURCES_NAME, FAILURES_OPEN, FAILURES, NOTICE, RECENT,
 LANGUAGE_AVAILABLE, LANGUAGE_SUMMARY, LANGUAGE_NAME, LANGUAGES, HAS_LANGUAGES) = range(23)


def _value(index: int) -> Callable[[Any], Any]:
    def getter(self):
        return self._values[index]
    return getter


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


@QmlElement
@QmlUncreatable("SearchViewModel is provided by App")
class SearchViewModel(SearchDetailsMixin, SearchLanguagesMixin, QObject):
    """The Search page's state. Reads the controller's config at each
    search (it can be replaced) and never caches it. ``seams`` gives the
    languages (None: no filter), ``settings`` keeps the ticked ones and
    ``clipboard(text)`` takes copied text (None: the system clipboard)."""

    changed = Signal()
    focusRequested = Signal()
    addRequested = Signal(str, str, str)  # title, url, source
    queryChosen = Signal(str)  # the page puts it in the field
    copied = Signal()

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None, *, seams: Any = None, settings: Any = None,
                 clipboard: Callable[[str], None] | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._model = SearchModel(self)
        self._subscriptions: list[tuple[str, Callable]] = []
        self._seq: int | None = None
        self._state = IDLE
        self._query = ""
        self._message = HINT
        self._total = self._answered = self._failed = 0
        self._results: dict[str, dict] = {}
        self._counts: dict[str, int] = {}
        self._library: set[str] = set()
        self._sources_text = ""  # "14 of 311" once known
        self._details_init(clipboard)
        self._languages_init(seams, settings)
        network = getattr(controller, "network", None)
        self._online = bool(network.is_online) if network is not None else True
        if not self._online:
            self._message = OFFLINE
        self._values = self._current()
        if controller is not None:
            handlers = {"search_started": self._on_started, "search_result": self._on_result,
                        "search_source_done": self._on_source_done,
                        "search_source_failed": self._on_source_failed,
                        "search_complete": self._on_complete,
                        "search_chapter_count": self._on_chapter_count,
                        "library_updated": self._on_library_updated,
                        "network_offline": self._on_offline,
                        "network_online": self._on_online}
            for event, handler in handlers.items():
                self._subscriptions.append((event, handler))
                controller.events.subscribe(event, handler)
        if nav is not None:
            nav.register("search", self._activate, None)

    # ── what QML reads ──────────────────────────────────────────────

    def _get_model(self) -> SearchModel:
        return self._model

    model = Property(SearchModel, _get_model, constant=True)
    state = Property(str, _value(STATE), notify=changed)
    query = Property(str, _value(QUERY), notify=changed)
    messageText = Property(str, _value(MESSAGE), notify=changed)
    busyText = Property(str, _value(BUSY_TEXT), notify=changed)
    progress = Property(float, _value(PROGRESS), notify=changed)
    progressLabel = Property(str, _value(PROGRESS_LABEL), notify=changed)
    headline = Property(str, _value(HEADLINE), notify=changed)
    summaryText = Property(str, _value(SUMMARY), notify=changed)
    failedText = Property(str, _value(FAILED), notify=changed)
    emptyHint = Property(str, _value(EMPTY), notify=changed)
    canSearch = Property(bool, _value(CAN_SEARCH), notify=changed)
    searchTip = Property(str, _value(TIP), notify=changed)
    sourcesText = Property(str, _value(SOURCES_TEXT), notify=changed)
    sourcesName = Property(str, _value(SOURCES_NAME), notify=changed)
    failuresOpen = Property(bool, _value(FAILURES_OPEN), notify=changed)
    failures = Property(list, _value(FAILURES), notify=changed)
    failuresNotice = Property(str, _value(NOTICE), notify=changed)
    recent = Property(list, _value(RECENT), notify=changed)
    languageAvailable = Property(bool, _value(LANGUAGE_AVAILABLE), notify=changed)
    languageSummary = Property(str, _value(LANGUAGE_SUMMARY), notify=changed)
    languageName = Property(str, _value(LANGUAGE_NAME), notify=changed)
    languages = Property(list, _value(LANGUAGES), notify=changed)
    hasLanguages = Property(bool, _value(HAS_LANGUAGES), notify=changed)

    # ── slots ───────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def search(self, text: str) -> None:
        """Start a search for ``text`` (trimmed; empty: nothing). Whatever
        the last search showed goes, and its answers are no longer taken."""
        query = str(text or "").strip()
        if not query:
            return
        self._clear()
        controller = self._controller
        if controller is None:
            self._announce()
            return
        if not self._online:
            self._idle(OFFLINE)
            return
        from ....search import compute_search_sources

        enabled = compute_search_sources(controller.config)
        self._library = library_urls(controller.config.get("manga", []))
        self._refresh_sources(len(enabled))
        if not enabled:
            self._idle(NO_SOURCES)
            return
        sources = self._searched(enabled)
        if not sources:
            self._idle(NO_LANGUAGE_SOURCES)
            return
        self._total = len(sources)
        self._state = BUSY
        self._query = query
        self._record(query)
        self._seq = controller.worker.search_manga(query, sources)
        self._announce()

    @Slot(str)
    @guarded
    def edited(self, text: str) -> None:
        """The field's text changed: emptied, the search shown goes."""
        if str(text or "").strip():
            return
        self._clear()
        self._idle(OFFLINE if not self._online else HINT)

    @Slot(str)
    @guarded
    def add(self, key: str) -> None:
        """Ask to add the result of ``key`` (not one in the library)."""
        values = self._model.byKey(str(key))
        if not values or values.get("inLibrary"):
            return
        self.addRequested.emit(values["title"], values["url"], values["source"])

    @Slot()
    @guarded
    def toggleFailures(self) -> None:
        """Show or hide why the sources failed (nothing without failures)."""
        self._toggle_failures()
        self._announce()

    @Slot()
    @guarded
    def copyFailures(self) -> None:
        """Put every failure's whole redacted text on the clipboard."""
        if self._copy_failures():
            self.copied.emit()

    @Slot()
    @guarded
    def installBrowser(self) -> None:
        """Where the browser components are installed."""
        if self._nav is not None:
            self._nav.openSettings("advanced")

    @Slot(str)
    @guarded
    def runRecent(self, text: str) -> None:
        """Search a recent query again; the page puts it in the field."""
        query = str(text or "").strip()
        if not query:
            return
        self.queryChosen.emit(query)
        self.search(query)

    @Slot(str)
    @guarded
    def toggleLanguage(self, code: str) -> None:
        """Tick or untick a language; a running search goes on as it is."""
        self._toggle_language(code)
        self._announce()

    @Slot()
    @guarded
    def clearLanguages(self) -> None:
        self._clear_languages()
        self._announce()

    @Slot()
    @guarded
    def openSources(self) -> None:
        if self._nav is not None:
            self._nav.go("sources")

    @Slot()
    @guarded
    def requestFocus(self) -> None:
        """Ask the page to put the cursor in the query field."""
        self.focusRequested.emit()

    def close(self) -> None:
        """Stop following the bus and the page changes."""
        controller = self._controller
        if controller is not None:
            for event, handler in self._subscriptions:
                controller.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        if self._nav is not None:
            self._nav.register("search", None, None)

    # ── the bus ─────────────────────────────────────────────────────

    def _fresh(self, data) -> bool:
        """The event belongs to the search shown (no seq or -1: always)."""
        if not isinstance(data, dict):
            return False
        seq = data.get("seq")
        if seq is None or seq == -1:
            return True
        return self._seq is not None and seq == self._seq

    @guarded
    def _on_started(self, data) -> None:
        if not self._fresh(data):
            return
        total = data.get("total_sources", self._total)
        if isinstance(total, int) and not isinstance(total, bool):
            self._total = total
        self._announce()

    @guarded
    def _on_result(self, data) -> None:
        if not self._fresh(data):
            return
        source, url = str(data.get("source") or ""), str(data.get("url") or "")
        key = row_key(source, url)
        if key in self._results:
            return
        self._results[key] = dict(data)
        self._model.add(build_row(data, in_library=self._in_library(url),
                                  language=self._language_label(source)))
        self._announce()
        controller = self._controller
        if controller is None or not controller.config.get("gui.search_chapter_counts", True):
            return
        try:
            controller.worker.count_chapters(source, url)
        except Exception:
            logger.debug("The chapter count of %s was not asked for", url, exc_info=True)

    @guarded
    def _on_source_done(self, data) -> None:
        if not self._fresh(data):
            return
        self._answered += 1
        self._announce()

    @guarded
    def _on_source_failed(self, data) -> None:
        if not self._fresh(data):
            return
        self._answered += 1
        self._failed += 1
        self._failures.add(data.get("source"), data.get("error"))
        self._announce()

    @guarded
    def _on_complete(self, data) -> None:
        if not self._fresh(data):
            return
        if data.get("offline"):
            self._clear()
            self._idle(OFFLINE)
            return
        self._state = DONE
        self._announce()

    @guarded
    def _on_chapter_count(self, data) -> None:
        if not isinstance(data, dict):
            return
        key = row_key(str(data.get("source") or ""), str(data.get("url") or ""))
        count = data.get("count")
        result = self._results.get(key)
        if (result is None or not isinstance(count, int) or isinstance(count, bool)
                or count <= 0):
            return
        self._counts[key] = count
        self._update_row(key)

    @guarded
    def _on_library_updated(self, data=None) -> None:
        if not handled_by_reload(self._controller, self, data):
            self._read_library()

    def reload(self) -> None:
        """The library was replaced in place: the "in your library" marks
        of the shown results again."""
        if self._subscriptions:
            self._read_library()

    @guarded
    def _on_offline(self, data=None) -> None:
        self._online = False
        if self._state == IDLE:
            self._message = OFFLINE
        self._announce()

    @guarded
    def _on_online(self, data=None) -> None:
        self._online = True
        if self._state == IDLE:
            self._message = HINT
        self._announce()

    # ── internals ───────────────────────────────────────────────────

    def _activate(self, _params=None) -> None:
        try:
            controller = self._controller
            if controller is None:
                return
            from ....search import compute_search_sources

            enabled = compute_search_sources(controller.config)
            self._refresh_sources(len(enabled))
            self._read_languages(enabled)
            self._read_recent()
            self._read_library()
            self._announce()
        except Exception:
            logger.exception("The search page could not be refreshed")

    def _refresh_sources(self, enabled: int) -> None:
        from ....scrapers import list_supported_sources

        self._sources_text = f"{enabled} of {len(list_supported_sources())}"

    def _read_library(self) -> None:
        """Take the library's URLs again and flag the rows that changed."""
        controller = self._controller
        if controller is None:
            return
        self._library = library_urls(controller.config.get("manga", []))
        for key in list(self._results):
            self._update_row(key)
        self._announce()

    def _update_row(self, key: str) -> None:
        result = self._results[key]
        row = build_row(result, in_library=self._in_library(str(result.get("url") or "")),
                        count=self._counts.get(key),
                        language=self._language_label(str(result.get("source") or "")))
        self._model.set_row(key, row)

    def _in_library(self, url: str) -> bool:
        return bool(url) and url.strip().rstrip("/") in self._library

    def _clear(self) -> None:
        """Drop the search shown: its rows, counters and seq."""
        self._seq = None
        self._total = self._answered = self._failed = 0
        self._results.clear()
        self._counts.clear()
        self._model.clear()
        self._clear_failures()

    def _idle(self, message: str) -> None:
        self._state = IDLE
        self._query = ""
        self._message = message
        self._announce()

    def _current(self) -> tuple:
        total, answered, failed = self._total, self._answered, self._failed
        rows = self._model.rowCount()
        done = self._state == DONE
        enabled = self._sources_text
        if enabled:
            name = f"Sources, {enabled} switched on for search. Open Sources."
        else:
            name = "Sources. Open Sources."
        return (self._state, self._query, self._message,
                f"Searching {plural(total, 'source')}…",
                answered / total if total > 0 else 0.0,
                f"{answered} of {plural(total, 'source')} answered",
                plural(rows, "result") if rows else "No results",
                f"{answered - failed} of {plural(total, 'source')} answered",
                f"{failed} failed · Failure details" if failed else "",
                EMPTY_HINT if done and rows == 0 else "",
                self._online, "" if self._online else OFFLINE, enabled, name,
                *self._details_values(), *self._language_values())

    def _announce(self) -> None:
        """``changed`` once, when a value QML reads differs."""
        values = self._current()
        if values != self._values:
            self._values = values
            self.changed.emit()
