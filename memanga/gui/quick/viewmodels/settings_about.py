"""The About tab (``App.settings.about``; the widget's About tab): the
version, the diagnostics for bug reports with Copy diagnostics, the
download folder and the settings file with Open folder, and the license.

The slow checks (keyring, browser components) are the probe the browser
installer's view-model owns: asked for once, shared. Until they are in,
their rows read "Checking…"; Copy diagnostics pressed then says
"Collecting…" and copies when they arrive. The copied text is
``doctor.format_about`` only: no folder path, user name, address or
password. The two paths are shown on the page and never copied.

Lifetime: the settings view-model is the parent and is held weakly; the
copy timer is a child; close() stops it and stops following the probe.
"""

from __future__ import annotations

import logging
import weakref
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from .... import __version__
from ..core.guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

TAB = "about"
VERSION = "MeManga {}"
LICENSE = "MIT"
COPY = "Copy diagnostics"
COLLECTING = "Collecting…"
COPIED = "Copied"
COPIED_MS = 1500
SHOW_DETAILS = "Show details"
HIDE_DETAILS = "Hide details"
DOWNLOADS_FAILED = "Couldn't open the download folder"
CONFIG_FAILED = "Couldn't open the settings folder"
# A probe that failed or gave nothing reads as no keyring and a browser
# check that could not run (as the widget did).
FAILED_CHECKS = {"keyring": {"backend": None}, "browsers": {"status": "error"}}


def _basics() -> dict:
    from ....doctor import about_basics

    return about_basics()


def _rows_of(info: dict) -> list:
    from ....doctor import about_rows

    return about_rows(info)


def _text_of(info: dict) -> str:
    from ....doctor import format_about

    return format_about(info)


def _open_folder(path: Any) -> bool:
    from ..._subprocess import open_in_file_manager

    return open_in_file_manager(path)


def _system_clipboard() -> Any:
    from PySide6.QtGui import QGuiApplication

    return QGuiApplication.clipboard()


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "AboutSettings") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("AboutSettings is provided by App.settings")
class AboutSettings(QObject):
    """What the About tab shows and does."""

    changed = Signal()
    # A short text for screen readers ("Copied").
    announced = Signal(str)

    def __init__(self, settings: Any, controller: Any, browser_install: Any = None, *,
                 basics: Callable[[], dict] = _basics,
                 rows_of: Callable[[dict], list] = _rows_of,
                 text_of: Callable[[dict], str] = _text_of,
                 opener: Callable[[Any], bool] = _open_folder,
                 clipboard: Any = None,
                 timers: Callable[[QObject], Any] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = weakref.ref(settings)
        self._controller = controller
        self._browser = browser_install
        self._basics_of = basics
        self._rows_of = rows_of
        self._text_of = text_of
        self._opener = opener
        self._clipboard = clipboard
        self._closed = False
        # The basics, then merged with the checks once they are in.
        self._info: dict | None = None
        self._checked = False
        self._asked = False
        self._collecting = False
        self._values = {"rows": self._rows({}), "detailsShown": False, "copyLabel": COPY,
                        "downloadDir": "", "configPath": ""}
        self._read_paths()
        make = timers if timers is not None else QTimer
        self._copied_timer = make(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.setInterval(COPIED_MS)
        self._copied_timer.timeout.connect(self._copied_due)
        if browser_install is not None:
            browser_install.probed.connect(self._on_probed)

    def attach(self) -> None:
        """Build the tab (it has no fields: no footer); the download
        folder follows a saved change."""
        settings = self._settings()
        if settings is None:
            return
        settings.register_tab(TAB)
        settings.add_effect(("download_dir",), self._paths_changed)

    def reload(self) -> None:
        """The config was replaced in place: the paths again."""
        if not self._closed:
            self._read_paths()

    def close(self) -> None:
        """No timer fires and no probe result is taken after this."""
        self._closed = True
        self._collecting = False
        self._copied_timer.stop()
        if self._browser is not None:
            try:
                self._browser.probed.disconnect(self._on_probed)
            except (RuntimeError, TypeError):
                pass
            self._browser = None

    # ── what QML reads ──────────────────────────────────────────────

    def _get_version(self) -> str:
        return VERSION.format(__version__)

    def _get_details_label(self) -> str:
        return HIDE_DETAILS if self._values["detailsShown"] else SHOW_DETAILS

    def _get_license(self) -> str:
        return LICENSE

    versionText = Property(str, _get_version, constant=True)
    # [{label, value}] in the order of the copied text.
    rows = Property("QVariantList", _value("rows"), notify=changed)
    detailsShown = Property(bool, _value("detailsShown"), notify=changed)
    detailsLabel = Property(str, _get_details_label, notify=changed)
    # "Copy diagnostics", "Collecting…" or "Copied".
    copyLabel = Property(str, _value("copyLabel"), notify=changed)
    downloadDir = Property(str, _value("downloadDir"), notify=changed)
    configPath = Property(str, _value("configPath"), notify=changed)
    license = Property(str, _get_license, constant=True)

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def shown(self) -> None:
        """The tab became current: the basics are read once, the checks
        asked for once, the paths read again."""
        self._show()

    @Slot()
    @guarded
    def copy(self) -> None:
        """The diagnostics to the clipboard; before the checks are in,
        "Collecting…" and the copy when they arrive."""
        if self._closed or self._collecting:
            return
        if self._checked:
            self._copy_now()
            return
        self._collecting = True
        self._copied_timer.stop()
        self._set(copyLabel=COLLECTING)
        self._show()

    @Slot()
    @guarded
    def toggleDetails(self) -> None:
        self._set(detailsShown=not self._values["detailsShown"])

    @Slot()
    @guarded
    def openDownloads(self) -> None:
        config = getattr(self._controller, "config", None)
        if config is None:
            return
        # The opener makes the folder when no download has yet.
        if not self._opener(config.download_dir):
            self._toast(DOWNLOADS_FAILED, "error")

    @Slot()
    @guarded
    def openConfigFolder(self) -> None:
        config = getattr(self._controller, "config", None)
        if config is None:
            return
        if not self._opener(Path(str(config.config_path)).parent):
            self._toast(CONFIG_FAILED, "error")

    # ── internals ───────────────────────────────────────────────────

    def _show(self) -> None:
        if self._closed:
            return
        self._read_paths()
        if self._info is None:
            try:
                self._info = dict(self._basics_of() or {})
            except Exception:
                logger.exception("The About details could not be read")
                self._info = {}
            self._set(rows=self._rows(self._info))
        if self._checked:
            return
        browser = self._browser
        found = browser.checks() if browser is not None else {}
        if found is not None:
            self._merge(found)
        elif not self._asked:
            self._asked = True
            browser.probe_once()

    def _rows(self, info: dict) -> list:
        return [{"label": str(label), "value": str(value)}
                for label, value in self._rows_of(info)]

    def _on_probed(self) -> None:
        if self._closed or self._checked or self._info is None:
            return
        browser = self._browser
        self._merge(browser.checks() if browser is not None else {})

    def _merge(self, found: dict | None) -> None:
        info = dict(self._info or {})
        info.update(found or FAILED_CHECKS)
        self._info = info
        self._checked = True
        self._set(rows=self._rows(info))
        if self._collecting:
            self._collecting = False
            self._copy_now()

    def _copy_now(self) -> None:
        clipboard = self._clipboard if self._clipboard is not None else _system_clipboard()
        clipboard.setText(self._text_of(self._info or {}))
        self._set(copyLabel=COPIED)
        self._copied_timer.start()
        self.announced.emit(COPIED)

    def _copied_due(self) -> None:
        try:
            self._set(copyLabel=COPY)
        except Exception:
            logger.exception("The About tab could not be updated")

    def _paths_changed(self, _values: Any = None) -> None:
        if not self._closed:
            self._read_paths()

    def _read_paths(self) -> None:
        config = getattr(self._controller, "config", None)
        if config is None:
            return
        try:
            folder = str(getattr(config, "download_dir", "") or "")
            path = str(getattr(config, "config_path", "") or "")
        except Exception:
            logger.warning("The About paths could not be read", exc_info=True)
            return
        self._set(downloadDir=folder, configPath=path)

    def _set(self, **values: Any) -> None:
        new = {**self._values, **values}
        if new != self._values:
            self._values = new
            self.changed.emit()

    def _toast(self, text: str, kind: str) -> None:
        controller = self._controller
        if controller is not None:
            controller.toast(text, kind)
