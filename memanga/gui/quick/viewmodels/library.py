"""The Library page's shelf: the status chips, the text filter and the rows
of :class:`LibraryModel`, refreshed when the library changes.

The rules are the widget Library page's: the filter applies 250 ms after
the last keystroke, and library events arriving together cause one refresh
300 ms after the first. Events that arrive while another page is shown only
mark the shelf stale; it refreshes when the page is shown again.

The cards above the shelf (the hero, the new chapters) and the
first-launch texts are refreshed with it (``library_home``). The sort and
the view (grid or list) are stored in the config (``gui.sort_by``,
``gui.view_mode``), and the card menu's actions are the widget page's
context menu.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import strings
from ..core.guard import guarded
from ..core.reload import handled_by_reload
from ..models.library import (SORT_KEYS, LibraryModel, build_row, filter_and_sort,
                              status_counts)
from . import detail_facts, library_home

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

FILTER_MS = 250
REFRESH_MS = 300
ALL_LABEL = "All"
FILTERS = ("all", *strings.STATUS_ORDER)
REFRESH_EVENTS = ("check_complete_silent", "download_complete", "chapter_read",
                  "chapter_removed", "library_updated", "reading_progress")
OFFLINE_TOAST = "You're offline. Connect to download new chapters."
SORT_LABELS = {"title": "Title A–Z", "last_updated": "Last updated",
               "recently_added": "Recently added", "chapter_count": "Chapter count",
               "status": "Status"}
VIEW_MODES = ("grid", "list")
# (statusFilter, query, chips, total, empty, noMatches, hero, newRows,
# newTotal, caughtUpText, facts, sortBy, viewMode): what QML reads, by
# position.
HERO, NEW_ROWS, NEW_TOTAL, CAUGHT_UP, FACTS, SORT_BY, VIEW_MODE = range(6, 13)


def stored_choice(config, key: str, choices, default: str) -> str:
    """A stored choice; the default when unset or unknown."""
    value = config.get(key, default) if config is not None else default
    return value if value in choices else default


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
                 parent: QObject | None = None, read_online: Any = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._read_online = read_online
        self._model = LibraryModel(self)
        self._subscriptions: list[tuple[str, Callable]] = []
        self._status_filter = "all"
        self._query = ""
        self._refreshed = False
        self._stale = False
        self._facts: dict | None = None  # computed again after a folder change
        self._closed = False
        self._now: Callable[[], datetime] = datetime.now
        # The values QML reads (see HERO), as last announced.
        self._values = ("all", "", chip_maps({}, "all"), 0, True, False, {}, [], 0,
                        library_home.NOT_CHECKED, {}, "title", "grid")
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

    def _get_hero(self) -> dict:
        return self._values[HERO]

    def _get_new_rows(self) -> list:
        return self._values[NEW_ROWS]

    def _get_new_total(self) -> int:
        return self._values[NEW_TOTAL]

    def _get_caught_up_text(self) -> str:
        return self._values[CAUGHT_UP]

    def _get_facts(self) -> dict:
        return self._values[FACTS]

    def _get_sort_by(self) -> str:
        return self._values[SORT_BY]

    def _get_sort_label(self) -> str:
        return SORT_LABELS[self._values[SORT_BY]]

    def _get_sort_choices(self) -> list:
        return [{"key": key, "label": SORT_LABELS[key]} for key in SORT_KEYS]

    def _get_view_mode(self) -> str:
        return self._values[VIEW_MODE]

    model = Property(LibraryModel, _get_model, constant=True)
    chips = Property("QVariantList", _get_chips, notify=changed)
    statusFilter = Property(str, _get_status_filter, notify=changed)
    query = Property(str, _get_query, notify=changed)
    total = Property(int, _get_total, notify=changed)
    empty = Property(bool, _get_empty, notify=changed)
    noMatches = Property(bool, _get_no_matches, notify=changed)
    # The hero card ({} for an empty library): key, title, coverUrl,
    # eyebrow, line, meta, progress, button, chapter.
    hero = Property("QVariantMap", _get_hero, notify=changed)
    # Up to four series with new chapters: key, title, coverUrl, text.
    newRows = Property("QVariantList", _get_new_rows, notify=changed)
    newTotal = Property(int, _get_new_total, notify=changed)
    caughtUpText = Property(str, _get_caught_up_text, notify=changed)
    # The first-launch texts: sources, formats, kindle, folder.
    facts = Property("QVariantMap", _get_facts, notify=changed)
    sortBy = Property(str, _get_sort_by, notify=changed)
    sortLabel = Property(str, _get_sort_label, notify=changed)
    sortChoices = Property("QVariantList", _get_sort_choices, constant=True)
    viewMode = Property(str, _get_view_mode, notify=changed)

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

    @Slot()
    @guarded
    def resume(self) -> None:
        """The hero's button: the reader where the user left off, or the
        series page."""
        hero = self._values[HERO]
        if hero:
            self._resume(hero.get("key", ""), hero.get("chapter", ""))

    @Slot(str)
    @guarded
    def getNew(self, key: str) -> None:
        """Ask for the series' new chapters, then show the downloads."""
        manga = self._entry(key)
        if manga is not None:
            self._request([manga], force=True, queue_all=True)

    @Slot()
    @guarded
    def getAllNew(self) -> None:
        """Ask for the new chapters of every series that has some, in one
        request."""
        controller = self._controller
        if controller is None:
            return
        pending = library_home.pending_series(self._manga_list(), controller.state)
        if pending:
            self._request(pending, force=True, queue_all=True)

    @Slot(str)
    @guarded
    def setSort(self, key: str) -> None:
        """Sort the shelf by ``key`` (one of ``SORT_KEYS``) and store it."""
        controller = self._controller
        if controller is None or key not in SORT_KEYS:
            return
        controller.config.set("gui.sort_by", key)
        controller.config.save()
        self.refresh()

    @Slot(str)
    @guarded
    def setViewMode(self, mode: str) -> None:
        """Show the shelf as a grid or a list and store it."""
        controller = self._controller
        if controller is None or mode not in VIEW_MODES:
            return
        controller.config.set("gui.view_mode", mode)
        controller.config.save()
        if mode != self._values[VIEW_MODE]:
            self._values = (*self._values[:VIEW_MODE], mode, *self._values[VIEW_MODE + 1:])
            self.changed.emit()

    @Slot(str)
    @guarded
    def continueReading(self, key: str) -> None:
        """The card menu's "Continue": the reader at the series' reading
        position when that chapter is on disk, else the series page."""
        manga = self._entry(key)
        if manga is None:
            return
        progress = self._controller.state.get_reading_progress(manga["title"]) or {}
        chapter = progress.get("last_chapter")
        self._resume(manga["title"], "" if chapter is None else str(chapter))

    @Slot(str)
    @guarded
    def checkSeries(self, key: str) -> None:
        """Check the series for new chapters, then show the downloads."""
        manga = self._entry(key)
        if manga is not None:
            self._request([manga], force=True)

    @Slot(str)
    @guarded
    def downloadAll(self, key: str) -> None:
        """Download every listed chapter of the series that is not on disk,
        then show the downloads."""
        manga = self._entry(key)
        if manga is None:
            return
        # Issue #15: don't wipe the `downloaded` list — that's what was
        # causing already-on-disk (already read) chapters to be queued
        # again. The request carries its own start (as `memanga check
        # --all`), so every listed chapter that isn't downloaded is
        # selected, chapter 0 and unnumbered ones included, and the
        # stored last-chapter cursor is left as it is.
        self._request([manga], force=True, queue_all=True, from_chapter=0.0)

    @Slot(str, str)
    @guarded
    def setStatus(self, key: str, status: str) -> None:
        """Set the series' reading status (one of ``STATUS_ORDER``)."""
        manga = self._entry(key)
        if manga is None or status not in strings.STATUS_ORDER:
            return
        manga["status"] = status
        controller = self._controller
        controller.config.save()
        controller.events.publish("library_updated", {"title": manga["title"],
                                                      "action": "status"})
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the rows and the chips; ``changed`` only when a value
        changed."""
        self._refreshed = True
        self._stale = False
        self._refresh_timer.stop()
        controller = self._controller
        if controller is None:
            shelf = (chip_maps({}, self._status_filter), 0, True, False)
            home = ({}, [], 0, library_home.NOT_CHECKED, {}, "title", "grid")
        else:
            config = controller.config
            state = controller.state
            manga_list = self._manga_list()
            sort_by = stored_choice(config, "gui.sort_by", SORT_KEYS, "title")
            shown = filter_and_sort(manga_list, state, self._status_filter,
                                    self._query, sort_by)
            self._model.set_rows([build_row(manga, state) for manga in shown])
            counts = status_counts(manga_list)
            total = counts["all"]
            shelf = (chip_maps(counts, self._status_filter), total, total == 0,
                     total > 0 and not shown)
            hero = library_home.hero(manga_list, state) or {}
            rows, new_total = library_home.new_chapters(manga_list, state, hero.get("key"))
            if self._facts is None:
                self._facts = library_home.first_launch_facts(config)
            home = (hero, rows, new_total,
                    library_home.caught_up_text(state.get("last_check"), self._now()),
                    self._facts, sort_by,
                    stored_choice(config, "gui.view_mode", VIEW_MODES, "grid"))
        values = (self._status_filter, self._query, *shelf, *home)
        if values != self._values:
            self._values = values
            self.changed.emit()

    def reload(self) -> None:
        """The library was replaced in place: rows, counts, the hero and
        the new-chapters card again; sort, filter and view stay."""
        if self._closed or self._controller is None:
            return
        self._facts = None
        self.refresh()

    def close(self) -> None:
        """Stop following the bus and the page changes."""
        self._closed = True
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

    def _manga_list(self) -> list[dict]:
        config = self._controller.config
        return [m for m in (config.get("manga", []) or []) if isinstance(m, dict)]

    def _entry(self, key) -> dict | None:
        """The config entry of the series called ``key``."""
        if self._controller is None:
            return None
        key = str(key or "")
        return next((m for m in self._manga_list() if m.get("title") == key), None)

    def _offline(self) -> bool:
        network = getattr(self._controller, "network", None)
        if network is not None and not network.is_online:
            self._controller.toast(OFFLINE_TOAST, "warning")
            return True
        return False

    def _request(self, manga_list: list[dict], **options) -> None:
        """Check ``manga_list`` with ``options`` (the worker's), then show
        the downloads. Offline: a warning and nothing else."""
        if self._offline():
            return
        controller = self._controller
        controller.worker.check_updates(manga_list, controller.state, controller.config,
                                        **options)
        if self._nav is not None:
            self._nav.go("downloads")

    def _resume(self, key: str, chapter: str) -> None:
        """The reader at ``chapter``, else the series page and why."""
        manga = self._entry(key)
        if manga is None or self._nav is None:
            return
        state, title = self._controller.state, manga["title"]
        page, target = library_home.resume_target(manga, state, chapter, self._read_online)
        if page == "reader":
            self._nav.openReader(title, target)
            return
        network = getattr(self._controller, "network", None)
        offline = network is not None and not network.is_online
        self._nav.openDetail(title)
        self._controller.toast(
            detail_facts.not_readable(state, title, chapter, offline=offline), "info")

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

    def _on_event(self, data=None) -> None:
        if handled_by_reload(self._controller, self, data):
            return
        if isinstance(data, dict) and data.get("action") == "download_dir":
            self._facts = None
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
