"""The "Add manga" dialog's view model (``App.addManga``): the draft the
dialog edits, what is wrong with it, and adding it to the library.

Two modes: "name" finds the series by its name and picks its sources
(the child ``name``, :mod:`add_by_name`), "link" takes its address. The
chapter and status are one draft for both. It lives for the run; each
opening starts clean, or from a search result's title and address.
Adding writes the series, then, when online, starts its cover lookup and
first check (as the widget dialog did), closes the dialog and shows a
toast with Open.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import add_series, after_add
from ..core.errors import summarize_error
from ..core.guard import guarded
from ..core.reload import handled_by_reload
from ..core.strings import status_label
from .add_by_name import AddByNameViewModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

DIALOG = "add"
TITLE_PLACEHOLDER = "Auto-detected from URL"
NAME, LINK = "name", "link"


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
                 parent: QObject | None = None, *, by_name: Any = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._dialogs = dialogs
        self._serial = 0
        self._mode = NAME
        self._draft = self._clean()
        self._save_error = ""
        # No seam: the name half asks nothing (QML-only tests).
        self._name = AddByNameViewModel(by_name,
                                        lambda: add_series.library_titles(self._config()), self)
        self._name.changed.connect(self._announce)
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
    mode = Property(str, _value("mode"), notify=changed)

    def _get_name(self) -> AddByNameViewModel:
        return self._name

    name = Property(AddByNameViewModel, _get_name, constant=True)

    # ── opening ─────────────────────────────────────────────────────

    @property
    def is_open(self) -> bool:
        return self._serial != 0

    @Slot()
    @guarded
    def open(self) -> None:
        """Open the dialog clean, on finding the series by name."""
        self._begin("", "", NAME)

    @Slot()
    @guarded
    def openLink(self) -> None:
        """Open the dialog clean, on pasting its address."""
        self._begin("", "", LINK)

    @Slot(str, str, str)
    @guarded
    def openPrefilled(self, title: str, url: str, source: str = "") -> None:
        """Open the dialog on a search result's title and address. The
        source key is the address's own host, as for a typed address."""
        self._begin(str(title or ""), str(url or ""), LINK)

    def _begin(self, title: str, url: str, mode: str) -> None:
        if self.is_open or self._dialogs is None:
            return
        self._mode = mode
        self._name.reset()
        self._draft = self._clean()
        self._draft.update(title=title, url=url)
        self._save_error = ""
        self._announce()
        self._serial = self._dialogs.open(DIALOG, on_close=self._closed)

    def _closed(self) -> None:
        """However the dialog closed: the name search stops (nothing typed
        is sent to a source after it). An add has read the pick before."""
        self._serial = 0
        self._name.reset()
        self._announce()

    # ── modes ───────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setMode(self, mode: str) -> None:
        if mode in (NAME, LINK) and mode != self._mode:
            self._mode = mode
            self._announce()

    @Slot()
    @guarded
    def toLink(self) -> None:
        """Paste a link instead, with the link draft as it is."""
        self.setMode(LINK)

    @Slot()
    @guarded
    def chooseMyself(self) -> None:
        """The link mode on the picked series: its title, primary address
        and backup address. The pick stays for switching back."""
        picked = self._name.picked()
        if picked is not None:
            self._draft.update(title=picked["title"], url=picked["url"],
                               backupOn=bool(picked["backup"]), backupUrl=picked["backup"])
        self._mode = LINK
        self._announce()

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
        picked = self._name.picked() if self._mode == NAME else None
        if picked is not None:
            title, url, backup, delay = (picked["title"], picked["url"], picked["backup"],
                                         add_series.DEFAULT_DELAY)
        else:
            title = draft["title"].strip() or add_series.derive_title(draft["url"])
            url = draft["url"].strip()
            backup = draft["backupUrl"] if draft["backupOn"] else ""
            delay = draft["delay"]
        entry = add_series.build_entry(title=title, url=url, status=draft["status"],
                                       backup_url=backup, delay=delay, chapter=draft["chapter"])
        error = add_series.add_entry(controller.config, entry)
        if error is not None:
            logger.warning("Could not add %r to the library", title, exc_info=error)
            self._save_error = f"Could not save your library: {summarize_error(error)}"
            self._announce()
            return False
        host = picked["host"] if picked else self._values["host"]
        online = after_add.follow_up(controller, entry, title, url, host)
        if self.is_open:
            self._dialogs.accept(self._serial)
        after_add.toast(controller, self._nav, title, online)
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
        """Stop following the library and the name lookups (end of the run)."""
        self._name.close()
        events = getattr(self._controller, "events", None)
        if events is not None:
            events.unsubscribe("library_updated", self._library_handler)

    # ── internals ───────────────────────────────────────────────────

    @staticmethod
    def _clean() -> dict:
        return {"url": "", "title": "", "backupOn": True, "backupUrl": "",
                "delay": add_series.DEFAULT_DELAY, "chapter": "", "status": "reading"}

    def reload(self) -> None:
        """The library was replaced in place: an open dialog checks the
        name rows and its own entry against it again."""
        self._on_library_updated()

    def _on_library_updated(self, data: Any = None) -> None:
        if handled_by_reload(self._controller, self, data):
            return
        if self.is_open:
            self._name.refresh_rows()
            self._announce()

    def _config(self) -> Any:
        return getattr(self._controller, "config", None)

    def _compute(self) -> dict:
        config = self._config()
        values = {
            **self._draft,
            **add_series.judge_link(config, self._draft),
            "mode": self._mode,
            "titlePlaceholder": TITLE_PLACEHOLDER,
            "saveError": self._save_error,
            "statuses": [{"value": v, "label": status_label(v)}
                         for v in add_series.STATUSES],
        }
        if self._mode == NAME:
            # The pick's own checks; the link draft waits for "link".
            values.update(add_series.judge_pick(config, self._name.picked()))
        return values

    def _announce(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()
