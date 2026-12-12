"""The "Data" section of the Advanced tab (``App.settings.data``; the
widget's import and export, cover cache and logs rows): the library
backup, the cache of covers and online pages with its size limit, the
browser components and the logs folder.

A backup is read and written in the background and checked before
anything changes; "Import (replace)" asks first. The write into the
config and the state waits for a running tracker job (shown in the row,
with Cancel), runs on the GUI thread, and every view reads the new
library (``controller.reload``). The cache is measured and cleared in the
background.

Lifetime: the settings view-model is the parent and is held weakly; the
dialog stack holds weak calls; close() drops running work, ends a wait
(the trackers resume) and stops following the bus and the installer.
"""

from __future__ import annotations

import copy
import functools
import logging
import weakref
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ...tracker_service import EVENT_IDLE
from ...tracker_texts import IMPORT_CANCELLED
from ..core import settings_advanced as advanced
from ..core.backup_io import BackupProblem, export_to, read_backup, write_merge, write_replace
from ..core.errors import summarize_error
from ..core.guard import guarded
from ..core.weak import WeakCall

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

EXPORT_TITLE, IMPORT_TITLE = "Export the library", "Import a backup"
EXPORT_NAME, FILTER = "memanga_export.json", "JSON (*.json)"
EXPORTING = "Exporting…"
READING = "Reading the backup…"
WAITING = "Waiting for the tracker sync to finish…"
WRITING = "Importing…"
EXPORTED = "Exported {} series to {}"
DETAILS = " (details in Notifications)"
EXPORT_FAILED = "Export failed"
IMPORT_FAILED = "Import failed"
REPLACE_TITLE = "Replace your library?"
REPLACE_MESSAGE = ("Your {} series are replaced by the {} series of this backup. Downloaded "
                   "files stay on this device.")
REPLACE_LABEL = "Replace"
REPLACED = "Replaced your library with {} series"
IMPORTED = "Imported {} series"
NOTHING_NEW = "Nothing to import: every series is already in your library"
CLEAR_TITLE = "Clear the cache?"
CLEAR_MESSAGE = ("Cached covers and online pages are removed. They are downloaded again when "
                 "needed.")
CLEAR_LABEL = "Clear cache"
CLEARED = "Cache cleared"
CLEAR_FAILED = "The cache could not be cleared: {}"
LOGS_OPENED = "Opened the logs folder"
LOGS_FAILED = "Couldn't open the logs folder"


def _open_folder(path: Any) -> bool:
    from ..._subprocess import open_in_file_manager

    return open_in_file_manager(path)


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "DataSettings") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("DataSettings is provided by App.settings")
class DataSettings(QObject):
    """What the Data section shows and does."""

    changed = Signal()

    def __init__(self, settings: Any, controller: Any, pickers: Any = None,
                 dialogs: Any = None, browser_install: Any = None, read_online: Any = None, *,
                 opener: Callable[[Any], bool] = _open_folder,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = weakref.ref(settings)
        self._controller = controller
        self._pickers = pickers
        self._dialogs = dialogs
        self._browser = browser_install
        self._read_online = read_online
        self._opener = opener
        tasks = getattr(controller, "tasks", None)
        self._scope = tasks.scope() if tasks is not None else None
        self._closed = False
        self._shown = False
        # (replace, manga, manga state) asked about or waiting for the trackers.
        self._asked: tuple | None = None
        self._waiting: tuple | None = None
        self._cache_bytes = 0
        self._values = {"backupBusy": "", "backupText": "", "cacheValue": advanced.CACHE_EMPTY,
                        "cacheBusy": False}
        self._idle_handler = self._on_tracker_idle
        self._events = getattr(controller, "events", None)
        if self._events is not None:
            self._events.subscribe(EVENT_IDLE, self._idle_handler)
        if browser_install is not None:
            browser_install.changed.connect(self._on_browser)

    def attach(self) -> None:
        """A saved or reset size limit applies to the live cache."""
        settings = self._settings()
        if settings is not None:
            settings.add_effect(("cover_cache_max_mb",), self._apply_limit)

    def close(self) -> None:
        """Drop running work; a wait ends and the trackers resume."""
        self._closed = True
        if self._scope is not None:
            self._scope.reset()
        if self._waiting is not None:
            self._waiting = None
            self._resume()
        self._asked = None
        if self._events is not None:
            self._events.unsubscribe(EVENT_IDLE, self._idle_handler)
            self._events = None
        if self._browser is not None:
            try:
                self._browser.changed.disconnect(self._on_browser)
            except (RuntimeError, TypeError):
                pass
            self._browser = None

    # ── what QML reads ──────────────────────────────────────────────

    def _get_can_cancel(self) -> bool:
        return self._values["backupBusy"] == "waiting"

    def _get_cache_hint(self) -> str:
        return advanced.CACHE_HINT

    def _get_browser_hint(self) -> str:
        return self._browser.property("statusText") if self._browser is not None else ""

    # "" (idle), "export", "reading", "waiting" or "writing".
    backupBusy = Property(str, _value("backupBusy"), notify=changed)
    backupText = Property(str, _value("backupText"), notify=changed)
    canCancelBackup = Property(bool, _get_can_cancel, notify=changed)
    cacheValue = Property(str, _value("cacheValue"), notify=changed)
    cacheBusy = Property(bool, _value("cacheBusy"), notify=changed)
    cacheHint = Property(str, _get_cache_hint, constant=True)
    browserHint = Property(str, _get_browser_hint, notify=changed)

    # ── backup ──────────────────────────────────────────────────────

    @Slot()
    @guarded
    def exportBackup(self) -> None:
        controller = self._controller
        if self._busy() or controller is None or self._pickers is None:
            return
        path = self._pickers.save_file(EXPORT_TITLE, EXPORT_NAME, FILTER)
        if not path:
            return
        # A copy taken here: the writer never reads objects the GUI changes.
        library = {"manga": copy.deepcopy(controller.config.get("manga", []))}
        state = {"manga": copy.deepcopy(controller.state.get("manga", {}))}

        def job() -> int:
            return export_to(path, library, state)

        self._set(backupBusy="export", backupText=EXPORTING)
        if not self._run(job, functools.partial(self._exported, Path(path).name),
                         self._export_failed):
            self._export_failed(RuntimeError("the export could not be started"))

    @Slot()
    @guarded
    def importMerge(self) -> None:
        self._import(False)

    @Slot()
    @guarded
    def importReplace(self) -> None:
        self._import(True)

    @Slot()
    @guarded
    def cancelBackup(self) -> None:
        """End the wait for the trackers; nothing is written."""
        if self._waiting is None:
            return
        self._waiting = None
        self._resume()
        self._idle()
        self._toast(IMPORT_CANCELLED, "info")

    # ── cache ───────────────────────────────────────────────────────

    @Slot()
    @guarded
    def shown(self) -> None:
        """The Advanced tab was shown: the cache is measured, and whether
        the browser components are installed is found out once."""
        self._shown = True
        self._measure()
        if self._browser is not None:
            self._browser.probe_once()

    @Slot()
    @guarded
    def clearCache(self) -> None:
        if self._values["cacheBusy"] or self._dialogs is None or self._controller is None:
            return
        self._dialogs.confirm(CLEAR_TITLE, CLEAR_MESSAGE, CLEAR_LABEL,
                              on_confirm=WeakCall(self._clear))

    # ── the others ──────────────────────────────────────────────────

    @Slot()
    @guarded
    def installBrowsers(self) -> None:
        if self._browser is not None:
            self._browser.open()

    @Slot()
    @guarded
    def openLogs(self) -> None:
        controller = self._controller
        if controller is None:
            return
        if self._opener(controller.config.config_dir):
            self._toast(LOGS_OPENED, "info")
        else:
            self._toast(LOGS_FAILED, "error")

    # ── internals: backup ───────────────────────────────────────────

    def _busy(self) -> bool:
        return self._closed or self._values["backupBusy"] != ""

    def _import(self, replace: bool) -> None:
        if self._busy() or self._controller is None or self._pickers is None:
            return
        path = self._pickers.open_file(IMPORT_TITLE, "", FILTER)
        if not path:
            return
        self._set(backupBusy="reading", backupText=READING)
        # A file that is not a backup is an answer, told in a toast.
        if not self._run(functools.partial(read_backup, path),
                         functools.partial(self._read, replace), self._read_failed,
                         expected=(BackupProblem,)):
            self._read_failed(RuntimeError("the backup could not be read"))

    def _read(self, replace: bool, result: Any) -> None:
        manga, manga_state = result
        self._idle()
        if not replace:
            self._guarded_write(False, manga, manga_state)
            return
        have = len(self._controller.config.get("manga", []) or [])
        self._asked = (True, manga, manga_state)
        self._dialogs.confirm(REPLACE_TITLE, REPLACE_MESSAGE.format(have, len(manga)),
                              REPLACE_LABEL, danger=True, on_confirm=WeakCall(self._replace),
                              on_cancel=WeakCall(self._declined))

    def _read_failed(self, error: BaseException) -> None:
        self._idle()
        if isinstance(error, BackupProblem):
            self._toast(error.text, "error")
        else:
            self._failed(IMPORT_FAILED, error)

    def _replace(self) -> None:
        asked, self._asked = self._asked, None
        if asked is not None and not self._closed:
            self._guarded_write(*asked)

    def _declined(self) -> None:
        self._asked = None

    def _guarded_write(self, replace: bool, manga: list, manga_state: dict) -> None:
        """The write never runs beside tracker work (a drain or an account
        save reads and writes the same series)."""
        trackers = getattr(self._controller, "trackers", None)
        if trackers is None:
            self._write(replace, manga, manga_state)
            return
        if trackers.pause():
            try:
                self._write(replace, manga, manga_state)
            finally:
                trackers.resume()
            return
        self._waiting = (replace, manga, manga_state)
        self._set(backupBusy="waiting", backupText=WAITING)

    def _on_tracker_idle(self, _data: Any = None) -> None:
        waiting, self._waiting = self._waiting, None
        if waiting is None or self._closed:
            return
        try:
            self._write(*waiting)
        finally:
            self._resume()

    def _resume(self) -> None:
        trackers = getattr(self._controller, "trackers", None)
        if trackers is not None:
            try:
                trackers.resume()
            except Exception:
                logger.exception("The trackers could not resume")

    def _write(self, replace: bool, manga: list, manga_state: dict) -> None:
        controller = self._controller
        self._set(backupBusy="writing", backupText=WRITING)
        try:
            if replace:
                count = write_replace(controller.config, controller.state, manga, manga_state)
            else:
                count = write_merge(controller.config, controller.state, manga, manga_state)
        except Exception as error:
            logger.exception("The backup could not be imported")
            self._idle()
            self._failed(IMPORT_FAILED, error)
            return
        self._idle()
        controller.reload("import")
        if replace:
            self._toast(REPLACED.format(count), "success")
        elif count:
            self._toast(IMPORTED.format(count), "success")
        else:
            self._toast(NOTHING_NEW, "info")

    def _exported(self, name: str, count: int) -> None:
        self._idle()
        self._toast(EXPORTED.format(count, name), "success")

    def _export_failed(self, error: BaseException) -> None:
        self._idle()
        self._failed(EXPORT_FAILED, error)

    def _failed(self, what: str, error: BaseException) -> None:
        notifier = getattr(self._controller, "notifier", None)
        if notifier is not None:
            try:
                notifier.error(what, error)
            except Exception:
                logger.exception("The failure could not be noted")
        self._toast(f"{what}: {summarize_error(error)}{DETAILS}", "error")

    def _idle(self) -> None:
        self._set(backupBusy="", backupText="")

    # ── internals: cache ────────────────────────────────────────────

    def _cache(self) -> Any:
        return getattr(self._controller, "cover_cache", None)

    def _limit(self) -> int:
        cache = self._cache()
        if cache is not None:
            return int(cache.disk_limit_bytes)
        config = getattr(self._controller, "config", None)
        return advanced._cache_limit(config) * advanced.MB if config is not None else 0

    def _measure(self) -> None:
        if self._closed or self._controller is None:
            return
        cache, online = self._cache(), self._read_online

        def job() -> int:
            total = cache.disk_usage() if cache is not None else 0
            if online is not None:
                total += int(online.cache_bytes())
            return total

        self._run(job, self._measured, self._measure_failed)

    def _measured(self, total: Any) -> None:
        self._cache_bytes = int(total or 0)
        self._set(cacheValue=advanced.cache_value(self._cache_bytes, self._limit()))

    def _measure_failed(self, _error: BaseException) -> None:
        logger.warning("The cache could not be measured")

    def _clear(self) -> None:
        if self._closed or self._values["cacheBusy"]:
            return
        cache, online = self._cache(), self._read_online

        def job() -> None:
            if cache is not None:
                cache.clear()
            if online is not None:
                online.clear_cache()

        self._set(cacheBusy=True)
        if not self._run(job, self._cleared, self._clear_failed):
            self._clear_failed(RuntimeError("the cache could not be cleared"))

    def _cleared(self, _result: Any = None) -> None:
        self._set(cacheBusy=False)
        covers = getattr(self._controller, "covers", None)
        if covers is not None:
            covers.forget_cached()
        self._toast(CLEARED, "success")
        self._measure()

    def _clear_failed(self, error: BaseException) -> None:
        self._set(cacheBusy=False)
        self._toast(CLEAR_FAILED.format(summarize_error(error)), "error")
        self._measure()

    def _apply_limit(self, values: dict) -> None:
        cache = self._cache()
        if cache is None or self._closed:
            return
        limit = values.get("cover_cache_max_mb")

        # Trimming to a lower limit removes files: in the background.
        def job() -> None:
            cache.set_disk_limit_mb(limit)

        self._run(job, self._limit_applied, self._limit_failed)

    def _limit_applied(self, _result: Any = None) -> None:
        self._measure()

    def _limit_failed(self, _error: BaseException) -> None:
        logger.warning("The cover cache limit could not be applied")
        self._measure()

    # ── internals ───────────────────────────────────────────────────

    def _on_browser(self) -> None:
        self.changed.emit()

    def _run(self, job: Callable[[], Any], done: Callable[[Any], Any],
             failed: Callable[[BaseException], Any], *,
             expected: tuple[type[BaseException], ...] = ()) -> int:
        if self._scope is None:
            return 0
        return self._scope.run(job, done, failed, expected=expected)

    def _set(self, **values: Any) -> None:
        new = {**self._values, **values}
        if new != self._values:
            self._values = new
            self.changed.emit()

    def _toast(self, text: str, kind: str) -> None:
        controller = self._controller
        if controller is not None:
            controller.toast(text, kind)
