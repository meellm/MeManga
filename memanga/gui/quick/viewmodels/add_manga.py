"""The "Add manga" dialog's view model (``App.addManga``): the draft the
dialog edits, what is wrong with it, and adding it to the library.

It lives for the run; each opening starts from a clean draft, or from a
search result's title and address. Adding writes the series, then, when
online, starts its cover lookup and first check (as the widget dialog
did), closes the dialog and shows a toast with Open.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import add_series
from ..core.errors import summarize_error
from ..core.guard import guarded
from ..core.strings import status_label

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

DIALOG = "add"
TITLE_PLACEHOLDER = "Auto-detected from URL"
FIND_TIP = "Not available yet"


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "AddMangaViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("AddMangaViewModel is provided by App")
class AddMangaViewModel(QObject):
    """The draft of one opening of the dialog and its checks."""

    changed = Signal()

    def __init__(self, controller: Any = None, nav: Any = None, dialogs: Any = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._dialogs = dialogs
        self._serial = 0
        self._draft = self._clean()
        self._save_error = ""
        self._values = self._compute()
        # One bound method object: the bus unsubscribes by identity.
        self._library_handler = self._on_library_updated
        events = getattr(controller, "events", None)
        if events is not None:
            events.subscribe("library_updated", self._library_handler)

    # ── what QML reads ──────────────────────────────────────────────

    url = Property(str, _value("url"), notify=changed)
    title = Property(str, _value("title"), notify=changed)
    backupOn = Property(bool, _value("backupOn"), notify=changed)
    backupUrl = Property(str, _value("backupUrl"), notify=changed)
    delay = Property(int, _value("delay"), notify=changed)
    chapter = Property(str, _value("chapter"), notify=changed)
    status = Property(str, _value("status"), notify=changed)
    urlState = Property(str, _value("urlState"), notify=changed)
    host = Property(str, _value("host"), notify=changed)
    titlePlaceholder = Property(str, _value("titlePlaceholder"), notify=changed)
    shownTitle = Property(str, _value("shownTitle"), notify=changed)
    titleProblem = Property(str, _value("titleProblem"), notify=changed)
    backupProblem = Property(str, _value("backupProblem"), notify=changed)
    saveError = Property(str, _value("saveError"), notify=changed)
    canAdd = Property(bool, _value("canAdd"), notify=changed)
    # One map per status: value, label.
    statuses = Property("QVariantList", _value("statuses"), notify=changed)
    findAvailable = Property(bool, _value("findAvailable"), notify=changed)
    findTip = Property(str, _value("findTip"), notify=changed)

    # ── opening ─────────────────────────────────────────────────────

    @property
    def is_open(self) -> bool:
        return self._serial != 0

    @Slot()
    @guarded
    def open(self) -> None:
        """Open the dialog on a clean draft."""
        self._begin("", "")

    @Slot(str, str, str)
    @guarded
    def openPrefilled(self, title: str, url: str, source: str = "") -> None:
        """Open the dialog on a search result's title and address. The
        source key is the address's own host, as for a typed address."""
        self._begin(str(title or ""), str(url or ""))

    def _begin(self, title: str, url: str) -> None:
        if self.is_open or self._dialogs is None:
            return
        self._draft = self._clean()
        self._draft.update(title=title, url=url)
        self._save_error = ""
        self._announce()
        self._serial = self._dialogs.open(DIALOG, on_close=self._closed)

    def _closed(self) -> None:
        self._serial = 0

    # ── edits ───────────────────────────────────────────────────────

    def _set(self, name: str, value: Any) -> None:
        self._draft[name] = value
        self._announce()

    @Slot(str)
    @guarded
    def setUrl(self, text: str) -> None:
        self._set("url", str(text or ""))

    @Slot(str)
    @guarded
    def setTitle(self, text: str) -> None:
        self._set("title", str(text or ""))

    @Slot(str)
    @guarded
    def setBackupUrl(self, text: str) -> None:
        self._set("backupUrl", str(text or ""))

    @Slot(str)
    @guarded
    def setChapter(self, text: str) -> None:
        self._set("chapter", str(text or ""))

    @Slot(str)
    @guarded
    def setStatus(self, value: str) -> None:
        if value in add_series.STATUSES:
            self._set("status", value)

    @Slot(bool)
    @guarded
    def setBackupOn(self, on: bool) -> None:
        self._set("backupOn", bool(on))

    @Slot(int)
    @guarded
    def setDelay(self, days: int) -> None:
        self._set("delay", max(0, min(add_series.MAX_DELAY, int(days))))

    # ── adding ──────────────────────────────────────────────────────

    @Slot(result=bool)
    @guarded
    def add(self) -> bool:
        """Add the draft to the library and close the dialog. False, with
        nothing written, when it cannot be added or the save failed."""
        self._announce()  # against the library as it is now
        controller = self._controller
        if not self._values["canAdd"] or controller is None or controller.closing:
            return False
        draft = self._draft
        url = draft["url"].strip()
        title = self._title()
        entry = add_series.build_entry(
            title=title, url=url, status=draft["status"],
            backup_url=draft["backupUrl"] if draft["backupOn"] else "",
            delay=draft["delay"], chapter=draft["chapter"])
        error = add_series.add_entry(controller.config, entry)
        if error is not None:
            logger.warning("Could not add %r to the library", title, exc_info=error)
            self._save_error = f"Could not save your library: {summarize_error(error)}"
            self._announce()
            return False
        controller.events.publish("library_updated", {"title": title, "action": "add"})
        online = not self._offline()
        if online:
            self._find_cover(title, url, self._values["host"])
            controller.worker.check_updates([entry], controller.state, controller.config,
                                            force=True)
        if self.is_open:
            self._dialogs.accept(self._serial)
        self._toast(title, online)
        return True

    @Slot()
    @guarded
    def seeSources(self) -> None:
        """Close the dialog and show the supported sources."""
        if self.is_open:
            self._dialogs.reject(self._serial)
        if self._nav is not None:
            self._nav.go("sources")

    def close(self) -> None:
        """Stop following the library (end of the run)."""
        events = getattr(self._controller, "events", None)
        if events is not None:
            events.unsubscribe("library_updated", self._library_handler)

    # ── after the write ─────────────────────────────────────────────

    def _find_cover(self, title: str, url: str, host: str) -> None:
        from ...cover_fallback import find_cover

        controller = self._controller
        config = controller.config

        def done(cover: Any) -> None:
            if not cover or controller.closing:
                return
            changed = []

            def set_cover(entry: dict) -> bool:
                if entry.get("cover_url"):
                    return False
                entry["cover_url"] = cover
                changed.append(True)
                return True

            try:
                config.update_manga(title, set_cover)
            except Exception:
                logger.debug("Could not store the cover of %r", title, exc_info=True)
                return
            if changed:
                controller.events.publish("library_updated", {"title": title})

        def failed(error: BaseException) -> None:
            logger.debug("No cover found for %r: %s", title, error)

        controller.tasks.run(lambda: find_cover(config, host, url, title), done, failed)

    def _toast(self, title: str, online: bool) -> None:
        toasts = getattr(self._controller, "toasts", None)
        if toasts is None or self._controller.closing:
            return
        nav = self._nav

        def open_series() -> None:
            if nav is not None:
                nav.openDetail(title)

        if online:
            toasts.show(f"Added {title} · checking for chapters", "success",
                        action_label="Open", action=open_series)
        else:
            toasts.show(f"Added {title}. It will be checked when you're back online.",
                        "info", action_label="Open", action=open_series)

    # ── internals ───────────────────────────────────────────────────

    @staticmethod
    def _clean() -> dict:
        return {"url": "", "title": "", "backupOn": True, "backupUrl": "",
                "delay": add_series.DEFAULT_DELAY, "chapter": "", "status": "reading"}

    def _on_library_updated(self, _data: Any = None) -> None:
        if self.is_open:
            self._announce()

    def _offline(self) -> bool:
        network = getattr(self._controller, "network", None)
        return network is not None and not network.is_online

    def _title(self) -> str:
        """The typed title, else the one the address suggests."""
        typed = self._draft["title"].strip()
        return typed or add_series.derive_title(self._draft["url"])

    def _compute(self) -> dict:
        draft = self._draft
        state, host = add_series.judge_url(draft["url"])
        ok = state == add_series.OK
        typed = draft["title"].strip()
        effective = typed or (add_series.derive_title(draft["url"]) if ok else "")
        config = getattr(self._controller, "config", None)
        title_problem = ""
        if config is not None and effective:
            title_problem = add_series.title_problem(config, effective,
                                                     draft["url"] if ok else "")
        backup_problem = ""
        if draft["backupOn"] and draft["backupUrl"].strip():
            backup_problem = add_series.backup_problem(draft["url"], draft["backupUrl"])
        return {
            **draft,
            "urlState": state,
            "host": host,
            "titlePlaceholder": TITLE_PLACEHOLDER,
            "shownTitle": effective if ok else "",
            "titleProblem": title_problem,
            "backupProblem": backup_problem,
            "saveError": self._save_error,
            "canAdd": ok and not title_problem and not backup_problem,
            "statuses": [{"value": v, "label": status_label(v)}
                         for v in add_series.STATUSES],
            "findAvailable": False,
            "findTip": FIND_TIP,
        }

    def _announce(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()
