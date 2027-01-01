"""The "Edit series" dialog's view model (``App.editSeries``): the draft of
one series' title, chapter, addresses and backup delay, what is wrong with it, and
its save, with the "Find a source" step (``finder``).

The dialog's fields start from the draft and report edits; an address
found by the finder is written into its field through ``fieldFilled``.
Saving renames the series everywhere when the title changed, closes the
dialog and shows a toast. Nothing is checked or downloaded on save.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_texts
from ...tracker_detail import progress_facts
from ..core import add_series, cover_lookup, edit_series
from ..core.guard import guarded
from .source_finder import SourceFinderViewModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

DIALOG = "edit"
OWNER = "edit"  # this view-model's name for the source finder
FIELDS = ("primary", "backup")
SAVED = "Changes saved"
# Events after which the open draft is judged again (title guard 2).
WATCHED = ("library_updated", "download_queued", "download_complete",
           "download_cancelled", "download_error", "download_settled")

UNSUPPORTED = "No scraper for this site."
INVALID = "Enter the full address of the series page, starting with https://."
KEEPS_SOURCE = "A series keeps its primary source. Enter its address."
NO_SOURCE = "No source yet. Paste the series page, or find one."
BACKUP_EMPTY = "Paste the series page on a second site."
PRIMARY_FIRST = "Set the primary source first."


def detected(host: str) -> str:
    return f"Detected {host}"


def primary_note(text: str, has_source: bool) -> tuple[str, str]:
    """``(note, tone)`` under the primary address."""
    state, host = add_series.judge_url(text)
    if state == add_series.OK:
        return detected(host), "accent"
    if state == add_series.UNSUPPORTED:
        return UNSUPPORTED, "red"
    if state == add_series.INVALID:
        return INVALID, "red"
    return (KEEPS_SOURCE, "red") if has_source else (NO_SOURCE, "ink3")


def backup_note(primary: str, backup: str) -> tuple[str, str]:
    """``(note, tone)`` under the backup address."""
    if not str(backup or "").strip():
        return BACKUP_EMPTY, "ink3"
    if not str(primary or "").strip():
        return PRIMARY_FIRST, "red"
    problem = add_series.backup_problem(primary, backup)
    if problem:
        return problem, "red"
    return detected(add_series.judge_url(backup)[1]), "accent"


def comparable(draft: dict) -> tuple:
    """What saving ``draft`` would write: a backup toggled off or empty is
    no backup, and the delay counts only with one."""
    backup = str(draft.get("backup") or "").strip() if draft.get("backup_on") else ""
    return (str(draft.get("title") or "").strip(), edit_series.chapter_typed(draft),
            str(draft.get("primary") or "").strip(),
            backup, int(draft.get("delay", 0)) if backup else None)


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "EditSeriesViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("EditSeriesViewModel is provided by App")
class EditSeriesViewModel(QObject):
    """The draft of one opening of the dialog, its checks and its save."""

    changed = Signal()
    fieldFilled = Signal(str, str)  # "primary" | "backup", address

    def __init__(self, controller: Any = None, nav: Any = None, dialogs: Any = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._dialogs = dialogs
        self._serial = 0
        self._key = ""  # the title of the series being edited
        self._draft = self._blank()
        self._focus = "title"
        self._field = ""  # the field the finder was opened for
        self._save_error = ""
        self._finder = SourceFinderViewModel(controller, dialogs, self)
        self._finder.chosen.connect(self._on_chosen)
        self._values = self._compute()
        # One bound method object: the bus unsubscribes by identity.
        self._handler = self._on_event
        events = getattr(controller, "events", None)
        if events is not None:
            for event in WATCHED:
                events.subscribe(event, self._handler)

    # ── what QML reads ──────────────────────────────────────────────

    title = Property(str, _value("title"), notify=changed)
    chapter = Property(str, _value("chapter"), notify=changed)
    primary = Property(str, _value("primary"), notify=changed)
    backupOn = Property(bool, _value("backupOn"), notify=changed)
    backup = Property(str, _value("backup"), notify=changed)
    delay = Property(int, _value("delay"), notify=changed)
    focusField = Property(str, _value("focusField"), notify=changed)
    primaryNote = Property(str, _value("primaryNote"), notify=changed)
    primaryTone = Property(str, _value("primaryTone"), notify=changed)
    backupNote = Property(str, _value("backupNote"), notify=changed)
    backupTone = Property(str, _value("backupTone"), notify=changed)
    titleProblem = Property(str, _value("titleProblem"), notify=changed)
    saveError = Property(str, _value("saveError"), notify=changed)
    canSave = Property(bool, _value("canSave"), notify=changed)
    # "Swap with primary": the backup is on and both addresses are filled.
    canSwap = Property(bool, _value("canSwap"), notify=changed)

    def _get_finder(self) -> SourceFinderViewModel:
        return self._finder

    finder = Property(SourceFinderViewModel, _get_finder, constant=True)

    @property
    def is_open(self) -> bool:
        return self._serial != 0

    # ── opening and closing ─────────────────────────────────────────

    @Slot(str)
    @guarded
    def open(self, key: str) -> None:
        """Open the dialog on the series titled ``key``."""
        self._begin(str(key or ""), backup=False)

    @Slot(str)
    @guarded
    def openForBackup(self, key: str) -> None:
        """Open the dialog with the backup turned on and its field first."""
        self._begin(str(key or ""), backup=True)

    def _begin(self, key: str, backup: bool) -> None:
        if self.is_open or self._dialogs is None or self._controller is None:
            return
        entry = self._entry(key)
        if entry is None:
            return
        self._key = key
        self._draft = edit_series.draft_of(entry)
        if backup:
            self._draft["backup_on"] = True
        self._focus = "backup" if backup else "title"
        self._field = ""
        self._save_error = ""
        self._announce()
        self._serial = self._dialogs.open(DIALOG, on_close=self._closed)

    def cancel(self) -> None:
        """Close the dialog without saving; the finder first."""
        self._finder.cancel(OWNER)
        if self.is_open:
            self._dialogs.reject(self._serial)

    def _closed(self) -> None:
        self._serial = 0
        self._finder.cancel(OWNER)

    def close(self) -> None:
        """Stop following the bus (end of the run)."""
        self._finder.close()
        events = getattr(self._controller, "events", None)
        if events is not None:
            for event in WATCHED:
                events.unsubscribe(event, self._handler)

    # ── edits ───────────────────────────────────────────────────────

    def _set(self, name: str, value: Any) -> None:
        self._draft[name] = value
        self._announce()

    @Slot(str)
    @guarded
    def setTitle(self, text: str) -> None:
        self._set("title", str(text or ""))

    @Slot(str)
    @guarded
    def setChapter(self, text: str) -> None:
        self._set("chapter", str(text or ""))

    @Slot(str)
    @guarded
    def setPrimary(self, text: str) -> None:
        self._set("primary", str(text or ""))

    @Slot(str)
    @guarded
    def setBackup(self, text: str) -> None:
        self._set("backup", str(text or ""))

    @Slot(bool)
    @guarded
    def setBackupOn(self, on: bool) -> None:
        self._set("backup_on", bool(on))

    @Slot(int)
    @guarded
    def setDelay(self, days: int) -> None:
        self._set("delay", max(0, min(add_series.MAX_DELAY, int(days))))

    @Slot(str)
    @guarded
    def find(self, field: str) -> None:
        """Open the finder for the address ``field``."""
        if field not in FIELDS or not self.is_open:
            return
        self._field = field
        self._finder.open(self._draft["title"].strip() or self._key, OWNER)

    def _on_chosen(self, url: str) -> None:
        field = self._field
        if field not in FIELDS or not self.is_open or self._finder.owner != OWNER:
            return
        self._draft[field] = str(url)
        self.fieldFilled.emit(field, str(url))
        self._announce()

    @Slot()
    @guarded
    def swap(self) -> None:
        """The two address fields change places; "Save changes" writes it."""
        if not self.is_open or not self._values["canSwap"]:
            return
        draft = self._draft
        draft["primary"], draft["backup"] = draft["backup"], draft["primary"]
        self.fieldFilled.emit("primary", draft["primary"])
        self.fieldFilled.emit("backup", draft["backup"])
        self._announce()

    # ── saving ──────────────────────────────────────────────────────

    @Slot(result=bool)
    @guarded
    def save(self) -> bool:
        """Save the draft and close the dialog. False, with the dialog left
        open, when it cannot be saved or the save failed."""
        self._announce()  # against the library as it is now
        controller = self._controller
        if not self._values["canSave"] or controller is None or controller.closing:
            return False
        old_title = self._key
        before = self._entry(old_title) or {}
        had_source = bool(edit_series.draft_of(before)["primary"])
        entry, said = edit_series.save(controller, old_title, dict(self._draft))
        if entry is None:
            self._save_error = said
            self._announce()
            return False
        new_title = entry["title"]
        controller.events.publish("library_updated", {"title": new_title, "action": "edit"})
        nav = self._nav
        if (new_title != old_title and nav is not None and nav.page == "detail"
                and nav.mangaKey == old_title):
            nav.openDetail(new_title)
        self._look_up_cover(before, entry)
        self._key = new_title
        self._finder.cancel(OWNER)
        if self.is_open:
            self._dialogs.accept(self._serial)
        self._toast(entry, had_source, said)
        return True

    def _look_up_cover(self, before: dict, entry: dict) -> None:
        if entry.get("cover_url") or self._offline():
            return
        old = edit_series.draft_of(before)
        new = edit_series.draft_of(entry)
        if (old["title"], old["primary"]) == (new["title"], new["primary"]):
            return
        url = new["primary"]
        if not url:
            return
        sources = entry.get("sources") or []
        host = (sources[0].get("source") if sources and isinstance(sources[0], dict)
                else entry.get("source")) or ""
        cover_lookup.look_up(self._controller, new["title"], url, str(host))

    def _toast(self, entry: dict, had_source: bool, note: str) -> None:
        controller = self._controller
        if note:
            controller.toast(note, "warning")
            return
        if not had_source and edit_series.draft_of(entry)["primary"]:
            text = tracker_texts.source_set_text(progress_facts(entry, controller.state))
        else:
            text = SAVED
        controller.toast(text, "success")

    # ── internals ───────────────────────────────────────────────────

    @staticmethod
    def _blank() -> dict:
        return {"title": "", "chapter": "", "primary": "", "backup_on": False, "backup": "",
                "delay": add_series.DEFAULT_DELAY}

    def _entry(self, key: str) -> dict | None:
        config = getattr(self._controller, "config", None)
        if config is None or not key:
            return None
        return next((m for m in (config.get("manga", []) or [])
                     if isinstance(m, dict) and m.get("title") == key), None)

    def _on_event(self, _data: Any = None) -> None:
        if self.is_open:
            self._announce()

    def _offline(self) -> bool:
        network = getattr(self._controller, "network", None)
        return network is not None and not network.is_online

    def _compute(self) -> dict:
        draft = self._draft
        entry = self._entry(self._key)
        saved = edit_series.draft_of(entry) if entry is not None else None
        has_source = bool(saved and saved["primary"])
        p_note, p_tone = primary_note(draft["primary"], has_source)
        b_note, b_tone = backup_note(draft["primary"], draft["backup"])
        title_problem = ""
        if entry is not None:
            title_problem = edit_series.title_problem(self._controller, self._key,
                                                      draft["title"])
        can_save = (entry is not None and not title_problem and p_tone != "red"
                    and not edit_series.chapter_unreadable(draft)
                    and not (draft["backup_on"] and b_tone == "red")
                    and comparable(draft) != comparable(saved))
        return {
            "title": draft["title"],
            "chapter": draft["chapter"],
            "primary": draft["primary"],
            "backupOn": draft["backup_on"],
            "backup": draft["backup"],
            "delay": int(draft["delay"]),
            "focusField": self._focus,
            "primaryNote": p_note,
            "primaryTone": p_tone,
            "backupNote": b_note,
            "backupTone": b_tone,
            "titleProblem": title_problem,
            "saveError": self._save_error,
            "canSave": bool(can_save),
            "canSwap": bool(draft["backup_on"] and draft["primary"].strip()
                            and draft["backup"].strip()),
        }

    def _announce(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()
