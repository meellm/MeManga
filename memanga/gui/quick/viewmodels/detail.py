"""The series page (``App.detail``): the series ``Nav.mangaKey`` names,
followed while the page is shown.

Texts and numbers come from ``detail_facts``. Every per-series write goes
through ``core.entries.write_entry``: a failed save changes nothing and
says so. Events that name another series are ignored; the ones about this
series, arriving together, cause one refresh 300 ms after the first.
Events that arrive while another page is shown only mark the page stale.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import strings
from ..core.entries import write_entry
from ..core.guard import guarded
from . import detail_facts, library_home

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "detail"
REFRESH_MS = 300
REFRESH_EVENTS = ("check_complete", "check_complete_silent", "download_complete",
                  "chapter_read", "chapter_removed", "library_updated",
                  "kindle_resend_done")
NOTHING_TO_READ = "Nothing downloaded yet. Download a chapter to start reading."


def _empty(key: str) -> dict:
    """The values shown without a series."""
    return {"key": key, "found": False, "title": "", "author": "", "coverUrl": "",
            "readLabel": detail_facts.READ_START, "status": "", "statusPills": [],
            "progress": detail_facts.progress(0, 0, 0), "facts": []}


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "DetailViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("DetailViewModel is provided by App")
class DetailViewModel(QObject):
    """The shown series' values. Reads the controller's config and state
    at each refresh (they can be replaced) and never caches them."""

    changed = Signal()

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._subscriptions: list[tuple[str, Callable]] = []
        self._key = ""
        self._stale = False
        # The key the page last returned from because it was missing.
        self._left = ""
        self._now: Callable[[], datetime] = datetime.now
        self._values = _empty("")
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(REFRESH_MS)
        self._refresh_timer.timeout.connect(self._on_refresh_timeout)
        self._auto_check = None
        if controller is not None:
            for event in REFRESH_EVENTS:
                self._subscribe(event, self._on_event)
            auto_check = getattr(controller, "auto_check", None)
            if auto_check is not None and hasattr(auto_check, "changed"):
                auto_check.changed.connect(self._on_auto_check)
                self._auto_check = auto_check
        if nav is not None:
            nav.register(PAGE, self._activate, self._deactivate)
            if nav.page == PAGE:
                self._key = str(nav.mangaKey or "")
                self.refresh()

    # ── what QML reads ──────────────────────────────────────────────

    key = Property(str, _value("key"), notify=changed)
    found = Property(bool, _value("found"), notify=changed)
    title = Property(str, _value("title"), notify=changed)
    author = Property(str, _value("author"), notify=changed)
    coverUrl = Property(str, _value("coverUrl"), notify=changed)
    readLabel = Property(str, _value("readLabel"), notify=changed)
    status = Property(str, _value("status"), notify=changed)
    # One map per status: key, label, tone, selected.
    statusPills = Property("QVariantList", _value("statusPills"), notify=changed)
    # read, total, countText, percentText, readFraction, newFraction, a11y.
    progress = Property("QVariantMap", _value("progress"), notify=changed)
    # Three maps: value, label.
    facts = Property("QVariantList", _value("facts"), notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def read(self) -> None:
        """The reader at the reading position when that chapter is on
        disk (a series not started: the first downloaded chapter)."""
        manga = self._entry()
        if manga is None:
            return
        state = self._controller.state
        chapter = (state.get_reading_progress(manga["title"]) or {}).get("last_chapter")
        page, chapter = library_home.resume_target(
            manga, state, "" if chapter is None else str(chapter))
        if page == "reader" and self._nav is not None:
            self._nav.openReader(manga["title"], chapter)
        else:
            self._controller.toast(NOTHING_TO_READ, "info")

    @Slot(str)
    @guarded
    def setStatus(self, status: str) -> None:
        """Set the reading status (one of ``STATUS_ORDER``)."""
        manga = self._entry()
        if manga is None or status not in strings.STATUS_ORDER:
            return
        if status == strings.status_key(manga.get("status")):
            return
        controller = self._controller
        error = write_entry(controller.config, manga["title"], {"status": status})
        if error is not None:
            controller.toast(f"The status was not changed ({type(error).__name__}).", "error")
            self.refresh(force=True)
            return
        controller.events.publish("library_updated", {"title": manga["title"],
                                                      "action": "status"})
        controller.toast(f"Status: {strings.status_label(status)}", "info")
        self.refresh()

    @Slot()
    @guarded
    def refresh(self, force: bool = False) -> None:
        """Read every value again; ``changed`` only when one changed (or
        ``force``). A series that is gone while the page is shown returns
        to the library, once."""
        self._stale = False
        self._refresh_timer.stop()
        values = self._compute()
        if force or values != self._values:
            self._values = values
            self.changed.emit()
        if (not values["found"] and self._key and self._controller is not None
                and self._nav is not None and self._nav.page == PAGE
                and self._left != self._key):
            self._left = self._key
            self._nav.back()

    def close(self) -> None:
        """Stop following the bus, the auto-check and the page changes."""
        self._refresh_timer.stop()
        controller = self._controller
        if controller is not None:
            for event, handler in self._subscriptions:
                controller.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        if self._auto_check is not None:
            try:
                self._auto_check.changed.disconnect(self._on_auto_check)
            except (RuntimeError, TypeError):
                pass
            self._auto_check = None
        if self._nav is not None:
            self._nav.register(PAGE, None, None)

    # ── internals ───────────────────────────────────────────────────

    def _subscribe(self, event: str, handler: Callable) -> None:
        self._subscriptions.append((event, handler))
        self._controller.events.subscribe(event, handler)

    def _entry(self) -> dict | None:
        """The config entry of the shown series."""
        if self._controller is None or not self._key:
            return None
        manga_list = self._controller.config.get("manga", []) or []
        return next((m for m in manga_list
                     if isinstance(m, dict) and m.get("title") == self._key), None)

    def _next_due(self) -> datetime | None:
        auto_check = getattr(self._controller, "auto_check", None)
        if auto_check is None:
            return None
        return auto_check.next_due()

    def _compute(self) -> dict:
        manga = self._entry()
        if manga is None:
            return _empty(self._key)
        controller = self._controller
        state = controller.state
        title = str(manga.get("title") or "")
        read = int(state.get_read_count(title))
        total = int(state.get_available_chapter_count(title))
        new = int(state.get_new_chapters(title))
        status = strings.status_key(manga.get("status"))
        now = self._now()
        reading = (state.get_reading_progress(title) or {}).get("last_chapter")
        record = state.get_manga_state(title) or {}
        facts = detail_facts.facts(
            read=read, total=total, last_chapter=record.get("last_chapter"),
            last_updated=record.get("last_updated"),
            downloaded=len(state.get_downloaded_chapters(title) or []),
            output_format=getattr(controller.config, "output_format", "") or "",
            last_check=state.get("last_check"), next_due=self._next_due(), now=now)
        return {"key": self._key, "found": True, "title": title,
                "author": str(manga.get("author") or ""),
                "coverUrl": str(manga.get("cover_url") or ""),
                "readLabel": detail_facts.read_label(reading), "status": status,
                "statusPills": detail_facts.status_pills(status),
                "progress": detail_facts.progress(read, total, new), "facts": facts}

    def _about_this_series(self, data: Any) -> bool:
        """Whether an event's payload may concern the shown series: one
        that names another series is not."""
        if not isinstance(data, dict):
            return True
        results = data.get("results")
        if isinstance(results, list):
            return any(isinstance(r, dict) and isinstance(r.get("manga"), dict)
                       and r["manga"].get("title") == self._key for r in results)
        title = data.get("title")
        return not (isinstance(title, str) and title and title != self._key)

    def _activate(self, _params=None) -> None:
        key = str(self._nav.mangaKey or "") if self._nav is not None else self._key
        if key != self._key:
            self._key = key
            self._left = ""
        self.refresh()

    def _deactivate(self) -> None:
        # The values stay: the page may still be drawn during the change.
        if self._refresh_timer.isActive():
            self._refresh_timer.stop()
            self._stale = True

    def _on_event(self, data=None) -> None:
        if self._about_this_series(data):
            self._schedule()

    def _on_auto_check(self) -> None:
        self._schedule()

    def _schedule(self) -> None:
        if self._nav is not None and self._nav.page != PAGE:
            self._stale = True
        elif not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _on_refresh_timeout(self) -> None:
        try:
            self.refresh()
        except Exception:
            logger.exception("Series page refresh failed")
