"""The series page's chapter list (``App.detail.chapters``): the rows of
the shown series, its sort and how many rows are shown.

The context is read once per refresh (``chapter_rows.context``); sorting
and showing all rows rebuild from it. Download events of the shown series
change only their own row; other changes cause one refresh 200 ms after
the first. Events about another series, or arriving while another page is
shown, are ignored: showing the page reads everything again.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_texts
from ..core.guard import guarded
from ..models.chapters import ChapterListModel
from . import chapter_rows

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "detail"
REFRESH_MS = 200
REFRESH_EVENTS = ("chapter_read", "chapter_removed", "check_complete",
                  "check_complete_silent", "library_updated")
FINISH_EVENTS = ("download_complete", "download_error", "download_cancelled")
NO_CHAPTERS = "No chapters yet. Use Check now to see what's available."
NO_MATCH = "No chapters match this filter."


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "ChaptersViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("Created by the application")
class ChaptersViewModel(QObject):
    """The chapter rows of one series. Reads the controller's config and
    state at each refresh and keeps only that read's plain data."""

    changed = Signal()

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._model = ChapterListModel(self)
        self._subscriptions: list[tuple[str, Callable]] = []
        self._title = ""
        self._ctx: dict | None = None
        # Downloads seen since the last context read: number ->
        # ("queued", 0) or ("downloading", percent, -1 before the first).
        self._live: dict[str, tuple[str, int]] = {}
        self._sort = "newest"
        self._filter = "all"
        self._collapsed = True
        self._now: Callable[[], datetime] = datetime.now
        self._read_context = chapter_rows.context
        self._values = self._compute()
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(REFRESH_MS)
        self._refresh_timer.timeout.connect(self._on_refresh_timeout)
        if controller is not None:
            handlers = {"download_queued": self._on_queued,
                        "download_started": self._on_started,
                        "download_progress": self._on_progress}
            handlers.update({event: self._on_finished for event in FINISH_EVENTS})
            handlers.update({event: self._on_changed for event in REFRESH_EVENTS})
            for event, handler in handlers.items():
                self._subscribe(event, handler)

    # ── what QML reads ──────────────────────────────────────────────

    def _get_model(self) -> ChapterListModel:
        return self._model

    def _get_sort_choices(self) -> list:
        return [{"value": key, "label": chapter_rows.SORT_LABELS[key]}
                for key in chapter_rows.SORTS]

    model = Property(ChapterListModel, _get_model, constant=True)
    sortChoices = Property("QVariantList", _get_sort_choices, constant=True)
    count = Property(int, _value("count"), notify=changed)
    total = Property(int, _value("total"), notify=changed)
    unreadText = Property(str, _value("unreadText"), notify=changed)
    sort = Property(str, _value("sort"), notify=changed)
    sortLabel = Property(str, _value("sortLabel"), notify=changed)
    collapsed = Property(bool, _value("collapsed"), notify=changed)
    hasMore = Property(bool, _value("hasMore"), notify=changed)
    listNote = Property(str, _value("listNote"), notify=changed)
    listLink = Property(str, _value("listLink"), notify=changed)
    emptyText = Property(str, _value("emptyText"), notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setSort(self, key: str) -> None:
        """Newest or oldest first; every matching row is shown when oldest."""
        if key not in chapter_rows.SORTS or key == self._sort:
            return
        self._sort = key
        self._rebuild()

    @Slot()
    @guarded
    def toggleAll(self) -> None:
        """Show every chapter, or the latest twelve again."""
        if not self._values["hasMore"]:
            return
        self._collapsed = not self._collapsed
        self._rebuild()

    @Slot(str)
    @guarded
    def open(self, num: str) -> None:
        """The reader at chapter ``num`` when it is on disk; else nothing."""
        num = str(num)
        if self._ctx is None or num not in self._ctx["downloaded"] or self._nav is None:
            return
        self._nav.openReader(self._title, num)

    # ── the shown series ────────────────────────────────────────────

    @property
    def series(self) -> str:
        return self._title

    def set_series(self, title: str) -> None:
        """Show ``title``'s chapters ("" shows none). A new series starts
        newest first, with the latest twelve."""
        title = str(title or "")
        if title != self._title:
            self._title = title
            self._sort = "newest"
            self._filter = "all"
            self._collapsed = True
        # What happened while the page was not shown is in the state now.
        self._live.clear()
        if not title:
            self._refresh_timer.stop()
            self._ctx = None
            self._rebuild()
            return
        self.refresh()

    def refresh(self) -> None:
        """Read the context again and update the rows that changed."""
        self._refresh_timer.stop()
        self._ctx = self._context()
        self._rebuild()

    def close(self) -> None:
        """Stop following the bus."""
        self._refresh_timer.stop()
        controller = self._controller
        if controller is not None:
            for event, handler in self._subscriptions:
                controller.events.unsubscribe(event, handler)
        self._subscriptions.clear()

    # ── internals ───────────────────────────────────────────────────

    def _subscribe(self, event: str, handler: Callable) -> None:
        self._subscriptions.append((event, handler))
        self._controller.events.subscribe(event, handler)

    def _entry(self) -> dict | None:
        if self._controller is None or not self._title:
            return None
        manga_list = self._controller.config.get("manga", []) or []
        return next((m for m in manga_list
                     if isinstance(m, dict) and m.get("title") == self._title), None)

    def _context(self) -> dict | None:
        manga = self._entry()
        if manga is None:
            return None
        controller = self._controller
        is_pending = getattr(controller.worker, "is_pending", None)
        if is_pending is None:
            def is_pending(_task_id: str) -> bool:
                return False
        return self._read_context(manga, controller.state, controller.config, is_pending)

    def _sending(self) -> set | None:
        """Kindle resends running; None while rows have no Send button."""
        return None

    def _collapses(self) -> bool:
        return self._filter == "all" and self._sort == "newest"

    def _rebuild(self) -> None:
        ctx = self._ctx
        if ctx is None:
            self._model.set_rows([])
        else:
            nums = chapter_rows.visible(ctx, self._filter, self._sort)
            if self._collapses() and self._collapsed:
                nums = nums[:chapter_rows.COLLAPSED_ROWS]
            self._model.set_rows(chapter_rows.rows(ctx, nums, self._live, self._sending(),
                                                   self._now()))
        self._announce()

    def _update_row(self, num: str) -> None:
        """Only ``num``'s row, from the cached context; nothing when the
        row is not shown."""
        if self._ctx is None or self._model.row_of(num) < 0:
            return
        self._model.set_row(num, chapter_rows.row(self._ctx, num, self._live,
                                                  self._sending(), self._now()))

    def _compute(self) -> dict:
        ctx = self._ctx
        total = len(ctx["merged"]) if ctx is not None else 0
        counts = chapter_rows.counts(ctx) if ctx is not None else {"unread": 0}
        shown = self._model.count
        has_more = self._collapses() and total > chapter_rows.COLLAPSED_ROWS
        collapsed = self._collapsed
        if ctx is None or shown:
            empty = ""
        elif total == 0:
            empty = NO_CHAPTERS if ctx["has_source"] else tracker_texts.NO_SOURCE_CHAPTERS
        else:
            empty = NO_MATCH
        return {"count": shown, "total": total,
                "unreadText": f"{counts['unread']} unread" if total else "",
                "sort": self._sort, "sortLabel": chapter_rows.SORT_LABELS[self._sort],
                "collapsed": collapsed, "hasMore": has_more,
                "listNote": (f"Showing the latest {chapter_rows.COLLAPSED_ROWS} ·" if collapsed
                             else f"Showing all {total} ·"),
                "listLink": f"Show all {total}" if collapsed else "Show fewer",
                "emptyText": empty}

    def _announce(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _on_page(self) -> bool:
        return bool(self._title) and (self._nav is None or self._nav.page == PAGE)

    def _number(self, data: Any) -> str:
        """The chapter a download event of the shown series is about; "" for
        another series or a payload without one."""
        if not self._on_page() or not isinstance(data, dict):
            return ""
        title = data.get("title")
        if isinstance(title, str) and title and title != self._title:
            return ""
        task_id = data.get("task_id")
        prefix = self._title + ":"
        if isinstance(task_id, str):
            return task_id[len(prefix):] if task_id.startswith(prefix) else ""
        chapter = data.get("chapter")
        if title == self._title and chapter not in (None, "", "?"):
            return str(chapter)
        return ""

    def _about_this_series(self, data: Any) -> bool:
        if not self._on_page():
            return False
        if not isinstance(data, dict):
            return True
        results = data.get("results")
        if isinstance(results, list) and results:
            return any(isinstance(r, dict) and isinstance(r.get("manga"), dict)
                       and r["manga"].get("title") == self._title for r in results)
        title = data.get("title")
        return not (isinstance(title, str) and title and title != self._title)

    def _set_live(self, num: str, value: tuple[str, int]) -> None:
        if self._live.get(num) == value:
            return
        self._live[num] = value
        self._update_row(num)

    def _on_queued(self, data=None) -> None:
        num = self._number(data)
        if num:
            self._set_live(num, ("queued", 0))

    def _on_started(self, data=None) -> None:
        num = self._number(data)
        if num:
            self._set_live(num, ("downloading", -1))

    def _on_progress(self, data=None) -> None:
        num = self._number(data)
        if num:
            self._set_live(num, ("downloading",
                                 chapter_rows.percent(data.get("current"), data.get("total"))))

    def _on_finished(self, data=None) -> None:
        num = self._number(data)
        if not num:
            return
        self._live.pop(num, None)
        self.refresh()

    def _on_changed(self, data=None) -> None:
        if self._about_this_series(data) and not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _on_refresh_timeout(self) -> None:
        try:
            self.refresh()
        except Exception:
            logger.exception("Chapter list refresh failed")
