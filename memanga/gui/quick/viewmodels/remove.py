"""The "Remove series" dialog's view model (``App.removeSeries``): which
series, what removing it does with the two boxes as they are, and the
removal.

The series page's "Remove" and the library card menu open the same
dialog. Both boxes start off: history and files are kept unless asked.
After a removal from the series page the library is shown. The toast
"Removed '{title}'." offers Undo (``controller.undo``): the chosen
deletions are carried out only when that offer has ended.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import remove_series
from ..core.guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

DIALOG = "remove"
KEPT_TEXT = ("Read progress and download history are kept. "
             "Add it again to pick up where you left off.")
FILES_KEPT_TEXT = "Downloaded files stay in your download folder."
PURGE_LABEL = "Also delete progress and history"


def purged_text(title: str) -> str:
    return (f"Read progress and download history saved under '{title}' "
            "are deleted. This can't be undone.")


def files_moved_text(trash_name: str) -> str:
    return f"Its downloaded files are moved to the {trash_name}."


def refused_text(title: str, trash_name: str) -> str:
    return (f"The files of '{title}' could not be moved to the {trash_name} "
            "and stay in your download folder.")


def files_label(count: int) -> str:
    chapters = "1 downloaded chapter" if count == 1 else f"{count} downloaded chapters"
    return f"Also delete {chapters} from this device"


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "RemoveSeriesViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("RemoveSeriesViewModel is provided by App")
class RemoveSeriesViewModel(QObject):
    """One opening of the dialog: the series, the boxes and the removal."""

    changed = Signal()

    def __init__(self, controller: Any = None, nav: Any = None, dialogs: Any = None,
                 trash: Any = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._dialogs = dialogs
        if trash is None:
            from ... import trash as trash_module
            trash = trash_module
        self._trash = trash
        self._serial = 0
        self._title = ""
        self._count = 0
        self._has_files = False
        self._delete_files = False
        self._purge = False
        self._save_error = ""
        self._values = self._compute()

    # ── what QML reads ──────────────────────────────────────────────

    title = Property(str, _value("title"), notify=changed)
    dialogTitle = Property(str, _value("dialogTitle"), notify=changed)
    question = Property(str, _value("question"), notify=changed)
    effects = Property(str, _value("effects"), notify=changed)
    hasFiles = Property(bool, _value("hasFiles"), notify=changed)
    filesLabel = Property(str, _value("filesLabel"), notify=changed)
    purgeLabel = Property(str, _value("purgeLabel"), notify=changed)
    deleteFiles = Property(bool, _value("deleteFiles"), notify=changed)
    purge = Property(bool, _value("purge"), notify=changed)
    saveError = Property(str, _value("saveError"), notify=changed)

    @property
    def is_open(self) -> bool:
        return self._serial != 0

    # ── opening ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def open(self, key: str) -> None:
        """Open the dialog for the series titled ``key``."""
        controller = self._controller
        key = str(key or "")
        if (self.is_open or self._dialogs is None or controller is None
                or controller.closing or not key):
            return
        if not any(isinstance(m, dict) and m.get("title") == key
                   for m in controller.config.get("manga", []) or []):
            return
        self._title = key
        self._count = remove_series.downloaded_count(controller, key)
        self._has_files = (self._count > 0
                           and remove_series.files_folder(controller, key) is not None)
        self._delete_files = False
        self._purge = False
        self._save_error = ""
        self._announce()
        self._serial = self._dialogs.open(DIALOG, on_close=self._closed)

    def _closed(self) -> None:
        self._serial = 0

    def close(self) -> None:
        """End of the run: nothing to stop."""

    # ── the boxes ───────────────────────────────────────────────────

    @Slot(bool)
    @guarded
    def setDeleteFiles(self, on: bool) -> None:
        self._delete_files = bool(on)
        self._announce()

    @Slot(bool)
    @guarded
    def setPurge(self, on: bool) -> None:
        self._purge = bool(on)
        self._announce()

    # ── removing ────────────────────────────────────────────────────

    @Slot(result=bool)
    @guarded
    def remove(self) -> bool:
        """Remove the series and close the dialog. False, with the dialog
        left open, when the library could not be written."""
        controller = self._controller
        if not self.is_open or controller is None or controller.closing:
            return False
        title = self._title
        removal, problem = remove_series.remove(
            controller, title, purge=self._purge,
            delete_files=self._delete_files and self._has_files, trash=self._trash,
            defer=True)
        if removal is None:
            self._save_error = problem
            self._announce()
            return False
        self._dialogs.accept(self._serial)
        nav = self._nav
        if nav is not None and nav.page == "detail" and nav.mangaKey == title:
            nav.go("library")
        undo = getattr(controller, "undo", None)
        if undo is None:
            # Nothing can be undone: carried out now, the toast says what.
            done = remove_series.finish(controller, removal, self._trash)
            controller.toast(*remove_series.removed_text(done, self._trash.trash_name()))
            return True
        undo.offer(f"Removed '{title}'.", "success",
                   restore=lambda: remove_series.restore(controller, removal),
                   commit=lambda: self._finish(removal))
        return True

    def _finish(self, removal: remove_series.Removal) -> None:
        """The undo offer ended: the held-back deletions are carried out."""
        controller = self._controller
        done = remove_series.finish(controller, removal, self._trash)
        if done.files == remove_series.REFUSED:
            controller.toast(refused_text(done.title, self._trash.trash_name()), "warning")

    # ── internals ───────────────────────────────────────────────────

    def _compute(self) -> dict:
        title = self._title
        delete_files = self._delete_files and self._has_files
        history = purged_text(title) if self._purge else KEPT_TEXT
        files = files_moved_text(self._trash.trash_name()) if delete_files else FILES_KEPT_TEXT
        return {
            "title": title,
            "dialogTitle": f"Remove {title}?" if title else "",
            "question": (f"{title} leaves your library. "
                         "Your tracker accounts are not changed.") if title else "",
            "effects": f"{history}\n{files}",
            "hasFiles": self._has_files,
            "filesLabel": files_label(self._count) if self._has_files else "",
            "purgeLabel": PURGE_LABEL,
            "deleteFiles": delete_files,
            "purge": self._purge,
            "saveError": self._save_error,
        }

    def _announce(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()
