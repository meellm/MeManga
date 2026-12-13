"""The Downloads page's history (the widget Downloads page's History tab
and its "Retry failed" and "Open folder" buttons): saved chapters and the
failed records of series still in the library in one list, newest first,
grouped by day; an All / Failed filter, a retry for every failed chapter
or for one row's series, and the download folder.

The state is read on the GUI thread, only while the Downloads page is
the current page: events elsewhere only mark the list stale and the next
activation reads it again. Events while it shows are coalesced into one
read every ``REFRESH_MS``. Only one retry check runs at a time
(``controller.admission.retry_pending``, cleared when it ends).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core.covers import hue_for, letter_for
from ..core.errors import summarize_error
from ..core.guard import guarded
from ..core.reload import handled_by_reload
from ..models.history import HistoryModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

LIMIT = 200
COLLAPSED = 50
REFRESH_MS = 250
SEP = " · "
EARLIER = "Earlier"
EVENTS = ("download_complete", "download_error", "check_complete", "library_updated",
          "chapter_removed", "kindle_resend_done")
FILTERS = ("all", "failed")
EMPTY = {"all": "No download history yet", "failed": "Nothing here."}
OFFLINE_TOAST = "You're offline. Failed chapters can be retried when you're back online."
RETRY_TOAST = "Checking failed chapters…"
FOLDER_TOAST = "Couldn't open the download folder"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov",
          "Dec")
_EPOCH = datetime(1970, 1, 1)


# ── pure functions ─────────────────────────────────────────────────────

def failed_records(config, state) -> dict:
    """Failed chapter records of series still in the library, by title."""
    titles = {m.get("title") for m in (config.get("manga", []) or []) if isinstance(m, dict)}
    try:
        records = state.get_all_failed_chapters() or {}
    except Exception:
        logger.exception("The download history could not read the failed chapters")
        return {}
    return {title: chapters for title, chapters in records.items()
            if title in titles and chapters}


def _when(text) -> datetime | None:
    """A recorded time as local naive time; None when unreadable."""
    try:
        when = datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None
    return when.astimezone().replace(tzinfo=None) if when.tzinfo else when


def day_label(day: date | None, today: date) -> str:
    if day is None:
        return EARLIER
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    text = f"{DAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]}"
    return text if day.year == today.year else f"{text} {day.year}"


def merged(saved: list, failed: dict, now: datetime) -> list[dict]:
    """One dict per row (``kind``, ``title``, ``chapter``, ``when``,
    ``dayText``, ``timeText``, ``record``), newest first; a row without a
    readable time comes last. Ties keep saved before failed, then the
    title."""
    rows = []
    for entry in saved or []:
        if isinstance(entry, dict):
            rows.append(("saved", str(entry.get("title") or ""), str(entry.get("chapter") or ""),
                         _when(entry.get("timestamp")), entry))
    for title, chapters in (failed or {}).items():
        for chapter, record in (chapters or {}).items():
            record = record if isinstance(record, dict) else {}
            rows.append(("failed", str(title), str(chapter), _when(record.get("failed_at")),
                         record))
    rows.sort(key=lambda row: (row[3] is None,
                               -(row[3] - _EPOCH).total_seconds() if row[3] else 0,
                               row[0] != "saved", row[1].casefold()))
    today = now.date()
    return [{"kind": kind, "title": title, "chapter": chapter, "when": when,
             "dayText": day_label(when.date() if when else None, today),
             "timeText": f"{when:%H:%M}" if when else "", "record": record}
            for kind, title, chapter, when, record in rows]


def size_text(mb: float) -> str:
    """Megabytes under 1024, else gigabytes with one decimal. Kept here,
    not in ``downloads``, which imports this module."""
    return f"{mb:.0f} MB" if mb < 1024 else f"{mb / 1024:.1f} GB"


def saved_meta(entry: dict) -> str:
    """"PDF · 14 MB", then what happened to the copy."""
    parts = [str(entry.get("format") or "").upper()]
    try:
        size = float(entry.get("size_mb") or 0)
    except (TypeError, ValueError):
        size = 0.0
    if size > 0:
        parts.append("under 1 MB" if size < 1 else size_text(size))
    if entry.get("partial"):
        parts.append("pages missing")
    if entry.get("deleted_after_send"):
        parts.append("local copy deleted")
    return SEP.join(part for part in parts if part)


def failed_meta(record: dict) -> str:
    error = record.get("error")
    summary = summarize_error(error, 60) if error else "Unknown error"
    source = str(record.get("source") or "")
    return f"{source}: {summary}" if source else summary


def row_key(row: dict) -> str:
    """"kind|title|chapter|time" of a merged row."""
    when = row["when"]
    return f"{row['kind']}|{row['title']}|{row['chapter']}|{when.isoformat() if when else ''}"


def _value(name: str):
    def getter(self):
        return self._values[name]
    return getter


# ── the view-model ─────────────────────────────────────────────────────

@QmlElement
@QmlUncreatable("DownloadHistoryViewModel is provided by App.downloads")
class DownloadHistoryViewModel(QObject):
    """The history list, its filter and its actions."""

    changed = Signal()

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._rows = HistoryModel(self)
        self._merged: list[dict] = []
        self._library: dict[str, dict] = {}
        self._readable: set[tuple[str, str]] = set()
        self._failed_count = 0
        self._filter = "all"
        self._collapsed = True
        self._active = False
        self._stale = True
        # (event, handler): the bus drops a handler by identity, so the
        # bound method subscribed is the one kept for ``close``.
        self._subscriptions: list[tuple[str, Any]] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self._refresh)
        self._values = self._current()
        if controller is not None:
            # After the controller's own handlers: a finished retry check
            # has cleared its flag before the delayed refresh reads it.
            handler = self._on_event
            for event in EVENTS:
                controller.events.subscribe(event, handler)
                self._subscriptions.append((event, handler))

    # ── what QML reads ──────────────────────────────────────────────

    def _get_rows(self) -> HistoryModel:
        return self._rows

    rows = Property(HistoryModel, _get_rows, constant=True)
    filter = Property(str, _value("filter"), notify=changed)
    filters = Property(list, _value("filters"), notify=changed)
    failedCount = Property(int, _value("failedCount"), notify=changed)
    retryLabel = Property(str, _value("retryLabel"), notify=changed)
    retryBusy = Property(bool, _value("retryBusy"), notify=changed)
    total = Property(int, _value("total"), notify=changed)
    collapsed = Property(bool, _value("collapsed"), notify=changed)
    moreText = Property(str, _value("moreText"), notify=changed)
    moreLink = Property(str, _value("moreLink"), notify=changed)
    emptyText = Property(str, _value("emptyText"), notify=changed)

    # ── the page ────────────────────────────────────────────────────

    def activate(self) -> None:
        self._active = True
        if self._stale:
            self._refresh()

    def deactivate(self) -> None:
        self._active = False
        if self._timer.isActive():
            self._timer.stop()
            self._stale = True

    def close(self) -> None:
        """Stop following the bus; no timer fires after this."""
        controller = self._controller
        if controller is not None:
            for event, handler in self._subscriptions:
                controller.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        self._timer.stop()
        self._active = False

    def reload(self) -> None:
        """The library was replaced in place: rebuilt from the state now
        when shown, else when next shown."""
        if self._controller is None or not self._subscriptions:
            return
        self._stale = True
        if self._active:
            self._refresh()

    def _on_event(self, *args) -> None:
        # Its downloads page reloads it in its own reload.
        if args and handled_by_reload(self._controller, self.parent(), args[0]):
            return
        self._stale = True
        if self._active and not self._timer.isActive():
            self._timer.start()

    # ── the refresh ─────────────────────────────────────────────────

    @guarded
    def _refresh(self) -> None:
        self._timer.stop()
        controller = self._controller
        if controller is None:
            return
        self._stale = False
        config, state = controller.config, controller.state
        self._library = {m.get("title"): m for m in (config.get("manga", []) or [])
                         if isinstance(m, dict)}
        saved = state.get_download_history(LIMIT)
        failed = failed_records(config, state)
        self._failed_count = sum(len(chapters) for chapters in failed.values())
        self._merged = merged(saved, failed, datetime.now())
        titles = {row["title"] for row in self._merged
                  if row["kind"] == "saved" and row["title"] in self._library}
        self._readable = {(title, str(chapter)) for title in titles
                          for chapter in (state.get_downloaded_chapters(title) or [])}
        self._show()

    def _can_read(self, row: dict) -> bool:
        return (row["kind"] == "saved" and row["title"] in self._library
                and (row["title"], row["chapter"]) in self._readable
                and not row["record"].get("deleted_after_send"))

    def _shown(self) -> list[dict]:
        rows = self._merged
        if self._filter == "failed":
            rows = [row for row in rows if row["kind"] == "failed"]
        return rows

    def _row_values(self, row: dict, starts_day: bool) -> tuple:
        title, record, failed = row["title"], row["record"], row["kind"] == "failed"
        entry = self._library.get(title) or {}
        letter = letter_for(title)
        tone = "red" if failed else "amber" if record.get("partial") else "ink3"
        return (row_key(row), row["kind"], title, row["chapter"], "Failed" if failed else "Saved",
                failed_meta(record) if failed else saved_meta(record), tone,
                not failed and bool(record.get("kindle_sent")), row["timeText"],
                row["dayText"], starts_day, self._can_read(row),
                str(entry.get("cover_url") or ""), hue_for(title), ord(letter) if letter else 0)

    def _show(self) -> None:
        shown = self._shown()
        if self._collapsed:
            shown = shown[:COLLAPSED]
        rows, day = [], None
        for i, row in enumerate(shown):
            rows.append(self._row_values(row, i == 0 or row["dayText"] != day))
            day = row["dayText"]
        self._rows.set_rows(rows)
        self._publish()

    def _current(self) -> dict:
        total = len(self._shown())
        failed = self._failed_count
        more = total > COLLAPSED
        admission = getattr(self._controller, "admission", None)
        return {"filter": self._filter,
                "filters": [{"value": "all", "label": "All"},
                            {"value": "failed", "label": f"Failed {failed}" if failed
                             else "Failed"}],
                "failedCount": failed, "retryLabel": f"Retry {failed} failed",
                "retryBusy": bool(getattr(admission, "retry_pending", False)),
                "total": total, "collapsed": self._collapsed,
                "moreText": ("" if not more else f"Showing the latest {COLLAPSED} ·"
                             if self._collapsed else f"Showing all {total} ·"),
                "moreLink": ("" if not more else f"Show all {total}" if self._collapsed
                             else "Show fewer"),
                "emptyText": EMPTY[self._filter] if total == 0 else ""}

    def _publish(self) -> None:
        values = self._current()
        if values != self._values:
            self._values = values
            self.changed.emit()

    # ── actions ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setFilter(self, value: str) -> None:
        if value not in FILTERS or value == self._filter:
            return
        self._filter = value
        self._collapsed = True
        self._show()

    @Slot()
    @guarded
    def toggleAll(self) -> None:
        self._collapsed = not self._collapsed
        self._show()

    def _row(self, key: str) -> dict | None:
        return next((row for row in self._merged if row_key(row) == key), None)

    def _retry(self, manga_list: list, toast: str) -> None:
        controller = self._controller
        admission = controller.admission
        if admission.retry_pending or not manga_list:
            return
        network = getattr(controller, "network", None)
        if network is not None and not network.is_online:
            controller.toast(OFFLINE_TOAST, "warning")
            return
        admission.retry_pending = True
        self._publish()
        try:
            controller.worker.check_updates(manga_list, controller.state, controller.config,
                                            force=True, queue_all=True, only_failed=True)
        except Exception:
            admission.retry_pending = False
            self._publish()
            raise
        controller.toast(toast, "info")

    @Slot()
    @guarded
    def retryFailed(self) -> None:
        controller = self._controller
        records = failed_records(controller.config, controller.state)
        manga_list = [m for m in (controller.config.get("manga", []) or [])
                      if isinstance(m, dict) and m.get("title") in records]
        self._retry(manga_list, RETRY_TOAST)

    @Slot(str)
    @guarded
    def retryRow(self, key: str) -> None:
        row = self._row(key)
        if row is None or row["kind"] != "failed":
            return
        controller = self._controller
        manga_list = [m for m in (controller.config.get("manga", []) or [])
                      if isinstance(m, dict) and m.get("title") == row["title"]][:1]
        self._retry(manga_list, f"Checking the failed chapters of {row['title']}…")

    @Slot(str)
    @guarded
    def read(self, key: str) -> None:
        row = self._row(key)
        if row is None or row["kind"] != "saved":
            return
        controller = self._controller
        title, chapter = row["title"], row["chapter"]
        in_library = any(isinstance(m, dict) and m.get("title") == title
                         for m in (controller.config.get("manga", []) or []))
        if (not in_library or row["record"].get("deleted_after_send")
                or not controller.state.is_chapter_downloaded(title, chapter)):
            return
        if self._nav is not None:
            self._nav.openReader(title, chapter)

    @Slot()
    @guarded
    def openFolder(self) -> None:
        from ... import _subprocess

        if not _subprocess.open_in_file_manager(self._controller.config.download_dir):
            self._controller.toast(FOLDER_TOAST, "error")
