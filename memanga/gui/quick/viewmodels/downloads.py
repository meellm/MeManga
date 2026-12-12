"""The Downloads page's active downloads (the widget Downloads page's
event handlers, actions and meta line).

Rows are chapters being downloaded, just saved (they leave after
``LINGER_MS``) or failed (they stay until dismissed). Waiting chapters
are the "Up next" line and a source that asked to wait is one line per
source. Events carry an attempt id: an event of an attempt older than
the one known for its chapter changes nothing. Counts, holds and the
lines are refreshed together at most every ``REFRESH_MS``; row progress
is applied at once. The view-model lives for the whole run, so rows
exist before the page is first opened. It owns the page's history
(``download_history``), which it tells when the page shows and hides.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ...counts import plural, verb
from ..core.covers import hue_for, letter_for
from ..core.errors import summarize_error
from ..core.guard import guarded
from ..models.downloads import ActiveDownloadsModel
from .download_history import DownloadHistoryViewModel, size_text

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

REFRESH_MS = 250
LINGER_MS = 2000
UP_NEXT_SHOWN = 4
SEP = " · "
NO_ACTIVE = "No active downloads"
PAUSED_TOAST = "Downloads paused. Chapters already downloading finish."
RESUMED_TOAST = "Downloads resumed"
CANCELLED_TOAST = "Cancelled all downloads"
CANCELLING = "cancelling"
CANCELLING_TEXT = "Cancelling…"
ROW_EVENTS = ("download_queued", "download_started", "download_progress",
              "download_complete", "download_error", "download_cancelled")
REFRESH_EVENTS = ("source_hold", "source_resumed", "downloads_paused",
                  "downloads_resumed", "downloads_admitted", "downloads_listing")
# What QML reads, by position (see ``_current``).
(STATUS, LIVE, PAUSED, FAILED_ONLY, UP_NEXT, HOLDS) = range(6)


class _Linger(QTimer):
    """A saved row's delay before it leaves: one shot of ``LINGER_MS``
    for the chapter ``task_id`` started as ``start``. It carries its
    chapter, so its timeout goes to a bound slot of the view-model; a
    closure there would keep the view-model alive from its own child
    and free it while that child is being deleted."""

    def __init__(self, task_id: str, start: Any, parent: QObject) -> None:
        super().__init__(parent)
        self.task_id = task_id
        self.start_mark = start
        self.setSingleShot(True)
        self.setInterval(LINGER_MS)


def pages_text(current: int, total: int) -> str:
    return f"{current} / {total} pages"


def partial_text(partial: dict) -> str:
    missing = len(partial.get("failed_pages") or [])
    total = partial.get("total") or 0
    return f"Saved · {missing} of {total} pages missing" if total \
        else f"Saved · {missing} pages missing"


def history_totals(history, now: datetime) -> tuple[int, float]:
    """(chapters saved today, megabytes of every saved chapter), as the
    widget page's stat cards counted them."""
    today, disk_mb = 0, 0.0
    for entry in history or []:
        if not isinstance(entry, dict):
            continue
        size = entry.get("size_mb", 0) or 0
        disk_mb += size
        try:
            when = datetime.fromisoformat(entry["timestamp"])
        except (KeyError, TypeError, ValueError):
            continue
        if when.date() == now.date():
            today += 1
    return today, disk_mb


def status_line(counts: dict, failed: int, today: int, disk_mb: float) -> str:
    running, waiting = int(counts.get("running") or 0), int(counts.get("waiting") or 0)
    if running or waiting:
        parts = [text for n, text in ((running, f"{running} active"),
                                      (waiting, f"{waiting} queued")) if n]
        if counts.get("paused"):
            parts.append("paused")
    else:
        parts = [NO_ACTIVE]
    if failed:
        parts.append(f"{failed} failed")
    if today:
        parts.append(f"{today} completed today")
    if disk_mb > 0:
        parts.append(f"{size_text(disk_mb)} on this device")
    return SEP.join(parts)


def up_next_text(names: list[str]) -> str:
    if not names:
        return ""
    text = "Up next: " + SEP.join(names[:UP_NEXT_SHOWN])
    if len(names) > UP_NEXT_SHOWN:
        text += f" and {len(names) - UP_NEXT_SHOWN} more"
    return text


def hold_lines(held: dict) -> list[dict]:
    lines = []
    for key, info in held.items():
        host = str(info.get("host") or key)
        n = int(info.get("waiting") or 0)
        if info.get("stopped"):
            text = f"Stopped · {host} kept asking to wait · {n} waiting"
        else:
            text = (f"{host} asked to wait · {plural(n, 'chapter')} "
                    f"{verb(n, 'continues by itself', 'continue by themselves')}")
        lines.append({"key": str(key), "host": host, "text": text,
                      "stopped": bool(info.get("stopped"))})
    return [{k: v for k, v in line.items() if k != "host"}
            for line in sorted(lines, key=lambda line: line["host"].lower())]


def _value(index: int) -> Callable[[Any], Any]:
    def getter(self):
        return self._values[index]
    return getter


@QmlElement
@QmlUncreatable("DownloadsViewModel is provided by App")
class DownloadsViewModel(QObject):
    """The active downloads, their counts and the page's actions."""

    changed = Signal()
    emptied = Signal()  # the last row left

    def __init__(self, controller: Any = None, parent: QObject | None = None, *,
                 dialogs: Any = None, nav: Any = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._dialogs = dialogs
        self._nav = nav
        self._rows = ActiveDownloadsModel(self)
        self._history = DownloadHistoryViewModel(controller, nav, self)
        # The newest attempt per chapter; outlives its row.
        self._attempts: dict[str, int] = {}
        # Waiting chapters in their order: task id -> (title, chapter).
        self._waiting: dict[str, tuple[str, str]] = {}
        self._sources: dict[str, str] = {}
        # Starts per chapter: a saved row leaves only if not started since.
        self._starts: dict[str, int] = {}
        self._lingers: set[_Linger] = set()
        self._subscriptions: list[tuple[str, Callable]] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self._refresh)
        self._values = (NO_ACTIVE, False, False, False, "", [])
        if controller is not None:
            handlers = {"download_queued": self._on_queued,
                        "download_started": self._on_started,
                        "download_progress": self._on_progress,
                        "download_complete": self._on_complete,
                        "download_error": self._on_error,
                        "download_cancelled": self._on_cancelled}
            handlers.update(dict.fromkeys(REFRESH_EVENTS, self._schedule))
            for event, handler in handlers.items():
                self._subscriptions.append((event, handler))
                controller.events.subscribe(event, handler)
            self._refresh()
        if nav is not None:
            nav.register("downloads", self._activate, self._deactivate)
            if getattr(nav, "page", "") == "downloads":
                self._history.activate()

    # ── what QML reads ──────────────────────────────────────────────

    def _get_rows(self) -> ActiveDownloadsModel:
        return self._rows

    def _get_history(self) -> DownloadHistoryViewModel:
        return self._history

    def _get_pause_label(self) -> str:
        return "Resume all" if self._values[PAUSED] else "Pause all"

    rows = Property(ActiveDownloadsModel, _get_rows, constant=True)
    history = Property(DownloadHistoryViewModel, _get_history, constant=True)
    statusLine = Property(str, _value(STATUS), notify=changed)
    hasLiveWork = Property(bool, _value(LIVE), notify=changed)
    paused = Property(bool, _value(PAUSED), notify=changed)
    pauseLabel = Property(str, _get_pause_label, notify=changed)
    failedOnly = Property(bool, _value(FAILED_ONLY), notify=changed)
    upNext = Property(str, _value(UP_NEXT), notify=changed)
    holdLines = Property(list, _value(HOLDS), notify=changed)

    def reload(self) -> None:
        """The library was replaced in place: the status, the queue
        lines and the history again; rows of running tasks stay."""
        if self._controller is None or not self._subscriptions:
            return
        self._refresh()
        self._history.reload()

    def close(self) -> None:
        """Stop following the bus; no timer fires after this."""
        self._history.close()
        if self._nav is not None:
            self._nav.register("downloads", None, None)
            self._nav = None
        controller = self._controller
        if controller is not None:
            for event, handler in self._subscriptions:
                controller.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        self._timer.stop()
        for timer in list(self._lingers):
            timer.stop()
        self._lingers.clear()

    # ── the page ────────────────────────────────────────────────────

    def _activate(self, _params=None) -> None:
        self._history.activate()

    def _deactivate(self) -> None:
        self._history.deactivate()

    # ── the bus ─────────────────────────────────────────────────────

    def _older(self, data) -> bool:
        """``data`` is an event of an attempt older than the newest known
        for its chapter; one without an attempt counts as current."""
        attempt = data.get("attempt")
        known = self._attempts.get(data.get("task_id"))
        return attempt is not None and known is not None and attempt < known

    def _note(self, data) -> None:
        attempt = data.get("attempt")
        if attempt is not None:
            self._attempts[data["task_id"]] = attempt

    def _remove(self, task_id: str) -> None:
        if self._rows.remove(task_id) and self._rows.count == 0:
            self.emptied.emit()

    def _schedule(self, *_args) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def _new_row_fields(self, task_id: str, data) -> dict:
        title, chapter = self._waiting.get(task_id, ("", ""))
        title = str(data.get("title") or title)
        chapter = str(data.get("chapter") if data.get("chapter") is not None else chapter)
        config = self._controller.config
        entry = next((m for m in (config.get("manga", []) or [])
                      if isinstance(m, dict) and m.get("title") == title), {})
        letter = letter_for(title)
        source = self._sources.get(task_id) or str(entry.get("source") or "")
        fmt = str(config.output_format or "").upper()
        return {"title": title, "chapter": chapter, "coverUrl": str(entry.get("cover_url") or ""),
                "hue": hue_for(title), "letter": ord(letter) if letter else 0,
                "subText": SEP.join(part for part in (source, fmt) if part)}

    @guarded
    def _on_queued(self, data) -> None:
        if self._older(data):
            return
        self._note(data)
        task_id = data["task_id"]
        # Queued again (deferred, or asked for again): it waits, with no
        # old pages or error.
        self._waiting[task_id] = (str(data.get("title") or ""), str(data.get("chapter") or ""))
        # The domain, as people read it ("source" is the scheduler's key).
        if data.get("domain"):
            self._sources[task_id] = str(data["domain"])
        self._remove(task_id)
        self._schedule()

    @guarded
    def _on_started(self, data) -> None:
        if self._older(data):
            return
        task_id = data["task_id"]
        row = self._rows.row_for(task_id)
        attempt = data.get("attempt")
        if attempt is None:
            attempt = (row.get("attempt", 0) if row else self._attempts.get(task_id, 0)) + 1
        self._note(data)
        self._starts[task_id] = self._starts.get(task_id, 0) + 1
        # A failed row started again loses its error.
        fields = self._new_row_fields(task_id, data)
        self._waiting.pop(task_id, None)
        self._rows.upsert(task_id, **fields, status="running", progress=0.0,
                          pagesText="Starting…", attempt=int(attempt))
        self._schedule()

    @guarded
    def _on_progress(self, data) -> None:
        task_id = data.get("task_id")
        if self._older(data) or self._rows.row_of(task_id) < 0:
            return
        if self._rows.row_for(task_id).get("status") == CANCELLING:
            return  # it stops at its next page; the row says so already
        current, total = int(data.get("current") or 0), int(data.get("total") or 0)
        self._rows.upsert(task_id, pagesText=pages_text(current, total),
                          progress=current / total if total > 0 else 0.0)
        self._schedule()

    @guarded
    def _on_complete(self, data) -> None:
        task_id = data.get("task_id")
        row = self._rows.row_for(task_id)
        if self._older(data) or not row:
            self._schedule()
            return
        partial = data.get("partial")
        if partial:
            self._rows.upsert(task_id, status="partial", pagesText=partial_text(partial),
                              progress=1.0)
        else:
            self._rows.upsert(task_id, status="saved", pagesText="Saved", progress=1.0)
        self._waiting.pop(task_id, None)
        timer = _Linger(task_id, self._starts.get(task_id), self)
        timer.timeout.connect(self._linger_done)
        self._lingers.add(timer)
        timer.start()
        self._schedule()

    @Slot()
    @guarded
    def _linger_done(self) -> None:
        timer = self.sender()
        if not isinstance(timer, _Linger) or timer not in self._lingers:
            return
        self._lingers.discard(timer)
        timer.deleteLater()
        task_id = timer.task_id
        row = self._rows.row_for(task_id)
        # Queued or started again since it was saved: not done.
        if row and self._starts.get(task_id) == timer.start_mark \
                and row.get("status") in ("saved", "partial"):
            self._remove(task_id)
            self._attempts.pop(task_id, None)
            self._starts.pop(task_id, None)
            self._schedule()

    @guarded
    def _on_error(self, data) -> None:
        if self._older(data):
            return
        task_id = data["task_id"]
        title, chapter = str(data.get("title") or ""), str(data.get("chapter") or "")
        try:
            kept = bool(title) and self._controller.state.is_chapter_downloaded(title, chapter)
        except Exception:
            kept = False
        text = f"Error: {summarize_error(data.get('error', 'Unknown error'), 40)}"
        if kept:
            text += " · existing copy kept"
        row = self._rows.row_for(task_id)
        fields = {} if row else self._new_row_fields(task_id, data)
        fields["subText"] = text
        self._waiting.pop(task_id, None)
        self._rows.upsert(task_id, **fields, status="failed", pagesText="", progress=0.0)
        self._schedule()

    @guarded
    def _on_cancelled(self, data) -> None:
        if self._older(data):
            return
        task_id = data["task_id"]
        is_pending = getattr(self._controller.worker, "is_pending", None)
        self._remove(task_id)
        if not (is_pending is not None and is_pending(task_id)):
            # Asked for again meanwhile: it still waits. Else it is gone.
            self._waiting.pop(task_id, None)
            self._attempts.pop(task_id, None)
            self._starts.pop(task_id, None)
        self._schedule()

    # ── the refresh ─────────────────────────────────────────────────

    def _current(self) -> tuple:
        controller = self._controller
        worker = controller.worker
        counts = worker.download_counts()
        held = worker.held_sources()
        failed = len(self._rows.failed_ids())
        try:
            history = controller.state.get("download_history") or []
        except Exception:
            history = []
        today, disk_mb = history_totals(history, datetime.now())
        # A "Download all" still listing its chapters is live work too.
        live = bool(counts.get("running") or counts.get("waiting") or counts.get("listing"))
        stopped = any(info.get("stopped") for info in held.values())
        is_pending = getattr(worker, "is_pending", None)
        for task_id in list(self._waiting):
            # One the worker forgot (and no row shows): the line never goes stale.
            if is_pending is not None and not is_pending(task_id) \
                    and self._rows.row_of(task_id) < 0:
                self._waiting.pop(task_id)
        names = [f"{title} {chapter}".strip() for title, chapter in self._waiting.values()]
        return (status_line(counts, failed, today, disk_mb), live,
                bool(worker.is_paused()) or stopped, bool(failed) and not live,
                up_next_text(names), hold_lines(held))

    @guarded
    def _refresh(self) -> None:
        self._timer.stop()
        if self._controller is None:
            return
        values = self._current()
        if values != self._values:
            self._values = values
            self.changed.emit()

    # ── actions ─────────────────────────────────────────────────────

    def _toast(self, text: str, kind: str) -> None:
        self._controller.toast(text, kind)

    @Slot(str)
    @guarded
    def cancel(self, task_id: str) -> None:
        row = self._rows.row_for(task_id)
        if row and row.get("status") == "failed":
            # Nothing runs: dismiss the row. Its failed record is kept.
            self._remove(task_id)
            self._refresh()
            return
        self._controller.worker.cancel_download(task_id)
        self._mark_cancelling(task_id)

    def _mark_cancelling(self, task_id: str) -> None:
        # A running chapter stops at its next page, which may take a few
        # seconds: its row says so at once.
        row = self._rows.row_for(task_id)
        if row and row.get("status") == "running":
            self._rows.upsert(task_id, status=CANCELLING, pagesText=CANCELLING_TEXT)

    @Slot()
    @guarded
    def togglePause(self) -> None:
        worker = self._controller.worker
        stopped = any(info.get("stopped") for info in worker.held_sources().values())
        if worker.is_paused() or stopped:
            worker.resume_all()
            self._toast(RESUMED_TOAST, "info")
        else:
            worker.pause_all()
            self._toast(PAUSED_TOAST, "info")
        self._refresh()

    @Slot()
    @guarded
    def cancelAll(self) -> None:
        self._refresh()
        if not self._values[LIVE]:
            return
        counts = self._controller.worker.download_counts()
        n = int(counts.get("running") or 0) + int(counts.get("waiting") or 0)
        listing = int(counts.get("listing") or 0)
        message = f"{plural(n, 'chapter')} {verb(n, 'is', 'are')} downloading or waiting."
        if listing:
            message += (f" {plural(listing, 'download request')} still listing chapters "
                        f"{verb(listing, 'queues', 'queue')} nothing.")
        message += " Chapters already saved stay."
        if self._dialogs is None:
            self._cancel_all_now()
            return
        self._dialogs.confirm("Cancel all downloads?", message, "Cancel all",
                              cancel_label="Keep downloading", danger=True,
                              on_confirm=self._cancel_all_now)

    @guarded
    def _cancel_all_now(self) -> None:
        # Under one lock the worker drops queued chapters (with their
        # events) and signals running ones; those settle when they stop.
        worker = self._controller.worker
        listing = int(worker.download_counts().get("listing") or 0)
        queued_ids, running_ids = worker.cancel_all()
        if not queued_ids and not running_ids and not listing:
            return
        for task_id in queued_ids:
            self._waiting.pop(task_id, None)
        for task_id in running_ids:
            self._mark_cancelling(task_id)
        self._toast(CANCELLED_TOAST, "warning")
        self._refresh()

    @Slot()
    @guarded
    def clearFailed(self) -> None:
        had_rows = self._rows.count > 0
        cleared = self._rows.clear_failed()
        if had_rows and self._rows.count == 0:
            self.emptied.emit()
        if cleared:
            self._toast(f"Cleared {plural(cleared, 'failed row')}. "
                        f"{verb(cleared, 'Its record is', 'Their records are')} kept.", "info")
        self._refresh()

    @Slot(str)
    @guarded
    def resumeSource(self, key: str) -> None:
        worker = self._controller.worker
        resume_source = getattr(worker, "resume_source", None)
        if resume_source is not None:
            resume_source(key)
        else:
            worker.resume_all()
        self._refresh()
