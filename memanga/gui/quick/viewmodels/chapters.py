"""The series page's chapter list (``App.detail.chapters``): the rows of
the shown series, its filter and sort, how many rows are shown, the
row actions (download, retry, send to Kindle again, open), a row's menu
(``menuFor``, ``act``), and the "Download chapters" dialog's view model
(``range``).

The context is read once per refresh (``chapter_rows.context``); the
filter, the sort and showing all rows rebuild from it. Download events of
the shown series change only their own row; other changes cause one
refresh 200 ms after the first. Events about another series, or arriving
while another page is shown, are ignored: showing the page reads
everything again. The actions' rules and texts are the widget series
page's (``_download_chapter``, ``_send_pending``,
``_on_kindle_resend_done``).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ....email_settings import (
    app_password_reader,
    kindle_delivery_settings,
    kindle_scope,
    manga_sends_to_kindle,
)
from ... import tracker_texts
from ..core import read_marks
from ..core.chapter_download import request_chapter
from ..core.guard import guarded
from ..core.reload import handled_by_reload
from ..models.chapters import ChapterListModel
from . import chapter_rows
from .download_range import DownloadRangeViewModel
from .library import OFFLINE_TOAST

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "detail"
REFRESH_MS = 200
REFRESH_EVENTS = ("chapter_read", "chapter_removed", "check_complete",
                  "check_complete_silent", "library_updated",
                  # What reads online follows the network and the setting.
                  "network_online", "network_offline", "read_online_changed")
FINISH_EVENTS = ("download_complete", "download_error", "download_cancelled")
NO_CHAPTERS = "No chapters yet. Use Check now to see what's available."
NO_MATCH = "No chapters match this filter."
CHIP_LABELS = {"all": "All", "downloaded": "Downloaded", "partial": "Partial",
               "not_downloaded": "Not downloaded", "unread": "Unread"}
KINDLE_OFF = "Kindle delivery is off for this manga"
KINDLE_SETUP = "Turn on Kindle email delivery in Settings first"
RANGE_DIALOG = "downloadRange"


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "ChaptersViewModel") -> Any:
        return self._values[name]
    return get


def _chip(key: str, count: int, selected: bool) -> dict:
    label = CHIP_LABELS[key]
    noun = "chapter" if count == 1 else "chapters"
    return {"key": key, "label": label, "count": str(count), "selected": selected,
            "a11yName": f"{label}, {count} {noun}"}


@QmlElement
@QmlUncreatable("Created by the application")
class ChaptersViewModel(QObject):
    """The chapter rows of one series. Reads the controller's config and
    state at each refresh and keeps only that read's plain data."""

    changed = Signal()

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None, dialogs: Any = None,
                 read_online: Any = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._dialogs = dialogs
        self._read_online = read_online
        self._model = ChapterListModel(self)
        self._range = DownloadRangeViewModel(controller, self, self)
        self._subscriptions: list[tuple[str, Callable]] = []
        self._title = ""
        self._ctx: dict | None = None
        # Downloads seen since the last context read: number ->
        # ("queued", 0) or ("downloading", percent, -1 before the first).
        self._live: dict[str, tuple[str, int]] = {}
        self._sort = "newest"
        self._filter = "all"
        self._collapsed = True
        # Kindle resends running, as (title, number). Kept across series:
        # a resend may finish after the page changed.
        self._resends: set[tuple[str, str]] = set()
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
            handlers["kindle_resend_done"] = self._on_resend_done
            for event, handler in handlers.items():
                self._subscribe(event, handler)

    # ── what QML reads ──────────────────────────────────────────────

    def _get_model(self) -> ChapterListModel:
        return self._model

    def _get_range(self) -> DownloadRangeViewModel:
        return self._range

    def _get_sort_choices(self) -> list:
        return [{"value": key, "label": chapter_rows.SORT_LABELS[key]}
                for key in chapter_rows.SORTS]

    model = Property(ChapterListModel, _get_model, constant=True)
    range = Property(DownloadRangeViewModel, _get_range, constant=True)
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
    filter = Property(str, _value("filter"), notify=changed)
    # One map per filter: key, label, count (text), selected, a11yName.
    chips = Property("QVariantList", _value("chips"), notify=changed)
    canOpenRange = Property(bool, _value("canOpenRange"), notify=changed)
    # "Mark all read": a list is shown and a listed chapter is unread.
    canMarkAllRead = Property(bool, _value("canMarkAllRead"), notify=changed)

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
    def setFilter(self, key: str) -> None:
        """Show the chapters of one filter chip; any filter but All shows
        every matching row."""
        if key not in chapter_rows.FILTERS or key == self._filter:
            return
        self._filter = key
        self._rebuild()

    @Slot(str)
    @guarded
    def open(self, num: str) -> None:
        """The reader at chapter ``num`` when it is on disk or reads online;
        else nothing."""
        num = str(num)
        if self._ctx is None or self._nav is None:
            return
        if num in self._ctx["downloaded"] or num in self._ctx["openable"]:
            self._nav.openReader(self._title, num)

    @Slot(str)
    @guarded
    def download(self, num: str) -> None:
        """Queue chapter ``num``."""
        self._request(str(num), ("download",))

    @Slot(str)
    @guarded
    def retry(self, num: str) -> None:
        """Download a failed or partial chapter again."""
        self._request(str(num), ("retry", "retryPartial"))

    @Slot(str)
    @guarded
    def send(self, num: str) -> None:
        """Send a saved chapter whose Kindle delivery failed again."""
        num = str(num)
        manga = self._entry()
        if manga is None or self._row_values(num).get("send") != "send":
            return
        controller = self._controller
        config = controller.config
        if not manga_sends_to_kindle(manga, kindle_scope(config)):
            controller.toast(KINDLE_OFF, "error")
            return
        kindle_cfg = kindle_delivery_settings(config, resolve_password=False)
        if kindle_cfg is None:
            controller.toast(KINDLE_SETUP, "error")
            return
        key = (self._title, num)
        self._resends.add(key)
        self._update_row(num)
        try:
            # The password is read on the worker thread when it sends.
            controller.worker.send_pending(manga, num, controller.state, kindle_cfg,
                                           delete_after_send=config.delivery.delete_after_send,
                                           app_password=app_password_reader(config))
        except Exception:
            self._resends.discard(key)
            self._update_row(num)
            raise
        controller.toast(f"Sending Chapter {num} to Kindle", "info")

    @Slot()
    @guarded
    def markAllRead(self) -> None:
        """Mark every unread chapter of the list read (not only the shown
        rows), with Undo; nothing when all are read, here or elsewhere."""
        ctx = self._ctx
        if ctx is None or not self._title or self._controller is None:
            return
        read_marks.offer_mark_all(self._controller, self._title,
                                  chapter_rows.unread(ctx, ctx["merged"]), self.refresh,
                                  whole_list=True)

    @Slot()
    @guarded
    def openRange(self) -> None:
        """Open "Download chapters" on the list the page shows."""
        manga = self._entry()
        if manga is None or self._dialogs is None or self._range.is_open:
            return
        self._range.begin(manga, self._ctx, self._live)
        self._dialogs.open(RANGE_DIALOG, on_close=self._range.end)

    def mark_queued(self, numbers: list[str]) -> None:
        """Chapters just admitted: their rows read "Queued" (one update)."""
        for num in numbers:
            self._live[str(num)] = ("queued", 0)
        self._rebuild()

    @Slot(str)
    @guarded
    def activate(self, num: str) -> None:
        """The row's main action (Enter on the list)."""
        num = str(num)
        values = self._row_values(num)
        action = values.get("action")
        if action in ("continue", "open") or (action == "download" and values.get("canOpen")):
            # A chapter that reads online opens; its Download stays a button.
            self.open(num)
        elif action == "download":
            self.download(num)
        elif action in ("retry", "retryPartial"):
            self.retry(num)

    @Slot(str, result="QVariantList")
    @guarded
    def menuFor(self, num: str) -> list:
        """Chapter ``num``'s menu items (``chapter_rows.menu``)."""
        values = self._row_values(str(num))
        return chapter_rows.menu(self._ctx, values, self._network_up()) if values else []

    @Slot(str, str)
    @guarded
    def act(self, num: str, item: str) -> None:
        """Run ``item`` (an id of ``menuFor``) for chapter ``num``."""
        num = str(num)
        run = {"open": self.open, "markRead": self._mark_read, "markUnread": self._mark_unread,
               "markPrevious": self._mark_previous, "download": self.download,
               "retry": self.retry, "send": self.send}.get(str(item))
        if run is not None and self._ctx is not None and num in self._ctx["merged"]:
            run(num)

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
        return self._read_context(manga, controller.state, controller.config, is_pending,
                                  self._read_online, self._network_up())

    def _network_up(self) -> bool:
        network = getattr(self._controller, "network", None)
        return network is None or bool(network.is_online)

    def _mark_read(self, num: str) -> None:
        ctx = self._ctx
        if ctx is not None:
            read_marks.offer_mark_all(self._controller, self._title,
                                      chapter_rows.unread(ctx, [num]), self.refresh)

    def _mark_unread(self, num: str) -> None:
        read_marks.offer_unmark(self._controller, self._title, [num], self.refresh)

    def _mark_previous(self, num: str) -> None:
        """Every unread chapter up to and including ``num``."""
        ctx = self._ctx
        if ctx is None:
            return
        read_marks.offer_mark_all(self._controller, self._title,
                                  chapter_rows.unread(ctx, chapter_rows.up_to(ctx, num)),
                                  self.refresh)

    def _sending(self) -> set | None:
        """Kindle resends running."""
        return self._resends

    def _row_values(self, num: str) -> dict:
        """Chapter ``num``'s roles by name from the cached context, shown or
        not; {} for a chapter the list does not have."""
        if self._ctx is None or num not in self._ctx["merged"]:
            return {}
        values = chapter_rows.row(self._ctx, num, self._live, self._sending(), self._now())
        return dict(zip(self._model.ROLES, values))

    def _request(self, num: str, actions: tuple[str, ...]) -> None:
        """The widget's single-chapter download, refused offline and for a
        chapter already in the queue."""
        row = self._row_values(num)
        manga = self._entry()
        if manga is None or row.get("action") not in actions:
            return
        controller = self._controller
        if not self._network_up():
            controller.toast(OFFLINE_TOAST, "warning")
            return
        is_pending = getattr(controller.worker, "is_pending", None)
        if is_pending is not None and is_pending(f"{self._title}:{num}"):
            controller.toast(f"Chapter {num} is already in the queue", "info")
            return
        error = request_chapter(controller, manga, self._ctx["merged"][num])
        if error:
            controller.toast(error, "error")
            return
        self._set_live(num, ("queued", 0))
        if row.get("kind") == "partial":
            controller.toast(f"Retrying partial Chapter {num}", "info")
        else:
            controller.toast(f"Queued Chapter {num}", "info")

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
        self._range.refresh_context(ctx, self._live)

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
        counts = (chapter_rows.counts(ctx) if ctx is not None
                  else dict.fromkeys(chapter_rows.FILTERS, 0) | {"unread": 0})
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
                # Only the footer shows it: "" while the footer is not drawn.
                "listNote": ("" if not has_more
                             else f"Showing the latest {chapter_rows.COLLAPSED_ROWS} ·"
                             if collapsed else f"Showing all {total} ·"),
                "listLink": f"Show all {total}" if collapsed else "Show fewer",
                "emptyText": empty, "filter": self._filter,
                "canOpenRange": ctx is not None,
                "canMarkAllRead": ctx is not None and counts["unread"] > 0,
                "chips": [_chip(key, counts[key], key == self._filter)
                          for key in chapter_rows.FILTERS]}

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
        self._range.refresh_context(self._ctx, self._live)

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
        # The series page refreshes this list in its own reload.
        if handled_by_reload(self._controller, self.parent(), data):
            return
        if self._about_this_series(data) and not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _on_resend_done(self, data=None) -> None:
        """A resend finished: the app has noted the result in
        Notifications; the page says it and shows the row again."""
        if not isinstance(data, dict):
            return
        key = (data.get("title"), str(data.get("chapter", "")))
        if key not in self._resends:
            return
        self._resends.discard(key)
        if key[0] != self._title or not self._on_page():
            return
        if data.get("sent"):
            self._controller.toast(f"Sent Chapter {key[1]} to Kindle", "success")
        else:
            self._controller.toast(f"Chapter {key[1]} was not sent — see Notifications",
                                   "error")
        self.refresh()

    def _on_refresh_timeout(self) -> None:
        try:
            self.refresh()
        except Exception:
            logger.exception("Chapter list refresh failed")
