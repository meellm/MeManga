"""The General tab of the Settings page (``App.settings.general``): the
format as five choices with the image types under "Images", the Kindle
notice, the directory hint and Browse, the file name preview, and the
"Use the system title bar" row: shown where MeManga has a title bar of
its own, on as the window chrome rule says this system starts
(``chrome_select.effective_native``), written only when the user moves
it, so a missing key keeps following the system's default. Turning it
off forgets a recorded chrome failure, so the next start tries MeManga's
title bar again; its hint says when such a failure is recorded. The
values themselves live in the settings draft; this view-model follows
it.

Lifetime: the settings view-model is the parent and is held weakly; the
draft's change signal is connected to a bound method, and the effect and
the notice are kept by the draft as weak calls.
"""

from __future__ import annotations

import dataclasses
import logging
import sys
import weakref
from datetime import date
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import settings_general as general
from ..core.guard import guarded
from ..platform import chrome_select

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

IMAGES = "images"
FORMAT_CHOICES = ({"value": "pdf", "label": "PDF"}, {"value": "epub", "label": "EPUB"},
                  {"value": "cbz", "label": "CBZ"}, {"value": "zip", "label": "ZIP"},
                  {"value": IMAGES, "label": "Images"})
IMAGE_CHOICES = ({"value": "jpg", "label": "JPG"}, {"value": "png", "label": "PNG"},
                 {"value": "webp", "label": "WebP"})
BROWSE_TITLE = "Select the download directory"
DIRECTORY_HINT = "Chapters already downloaded stay in the old folder."
CONCURRENT_HINT = "Chapters downloading at once, at most {} from one source."
TITLE_BAR_HINT = "Takes effect the next time MeManga starts."
TITLE_BAR_FAILED = ("MeManga's own title bar did not work here last time. Turn this off to "
                    "try it again. " + TITLE_BAR_HINT)


def _downloads_per_source() -> int:
    from ...workers import DOWNLOADS_PER_SOURCE

    return DOWNLOADS_PER_SOURCE


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "GeneralSettings") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("GeneralSettings is provided by App.settings")
class GeneralSettings(QObject):
    """What the General panel shows beside the draft's values."""

    changed = Signal()

    def __init__(self, settings: Any, controller: Any, pickers: Any, *,
                 clock: Callable[[], date] = date.today,
                 app_settings: Any = None, platform: str = sys.platform,
                 session: str = "", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = weakref.ref(settings)
        self._controller = controller
        self._pickers = pickers
        self._clock = clock
        # The application settings that hold a recorded chrome failure.
        self._app_settings = app_settings
        # The system and its window system ("xcb", "wayland"...), which
        # decide the title bar while the config key is missing.
        self._platform = platform
        self._session = str(session or "")
        self._title_bar_row = chrome_select.has_backend(platform)
        self._image = general.IMAGE_FORMATS[0]
        self._concurrent_hint = CONCURRENT_HINT.format(_downloads_per_source())
        self._values = self._compute()
        settings.changed.connect(self._refresh)

    def attach(self) -> None:
        """Build the tab: its fields join the draft, the worker gets the
        concurrency after a save, the save toast gets the Kindle notice."""
        settings = self._settings()
        if settings is None:
            return
        general.register()
        settings.bind_field(dataclasses.replace(general.TITLE_BAR, load=self._title_bar_shown,
                                                write=self._write_title_bar))
        settings.register_tab(general.TAB)
        settings.add_effect(("max_concurrent",), self._apply_concurrency)
        settings.add_effect((general.NATIVE_TITLE_BAR,), self._title_bar_saved, edited=True)
        settings.add_notice(self._notice)

    # ── what QML reads ──────────────────────────────────────────────

    def _format_choices(self) -> list:
        return [dict(choice) for choice in FORMAT_CHOICES]

    def _image_choices(self) -> list:
        return [dict(choice) for choice in IMAGE_CHOICES]

    def _variables(self) -> list:
        return list(general.VARIABLES)

    def _get_concurrent_hint(self) -> str:
        return self._concurrent_hint

    def _get_title_bar_row(self) -> bool:
        return self._title_bar_row

    def _title_bar_hint(self) -> str:
        failed = chrome_select.recorded_failure(self._app_settings)
        return TITLE_BAR_FAILED if failed else TITLE_BAR_HINT

    formatChoices = Property("QVariantList", _format_choices, constant=True)
    imageChoices = Property("QVariantList", _image_choices, constant=True)
    variables = Property("QVariantList", _variables, constant=True)
    concurrentHint = Property(str, _get_concurrent_hint, constant=True)
    titleBarRow = Property(bool, _get_title_bar_row, constant=True)
    titleBarHint = Property(str, _value("titleBarHint"), notify=changed)
    formatChoice = Property(str, _value("formatChoice"), notify=changed)
    imageChoice = Property(str, _value("imageChoice"), notify=changed)
    showImageTypes = Property(bool, _value("showImageTypes"), notify=changed)
    formatNote = Property(str, _value("formatNote"), notify=changed)
    directoryHint = Property(str, _value("directoryHint"), notify=changed)
    namingPreview = Property(str, _value("namingPreview"), notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setFormat(self, choice: str) -> None:
        """Draft a format; "Images" drafts the image type chosen last."""
        choice = str(choice)
        value = self._image if choice == IMAGES else choice
        settings = self._settings()
        if settings is not None and value in general.FORMATS:
            settings.set("output_format", value)

    @Slot(str)
    @guarded
    def setImageType(self, value: str) -> None:
        """Draft an image type and remember it."""
        value = str(value)
        settings = self._settings()
        if settings is None or value not in general.IMAGE_FORMATS:
            return
        self._image = value
        settings.set("output_format", value)
        self._refresh()

    @Slot()
    @guarded
    def browse(self) -> None:
        """Ask for a folder; the chosen one goes into the draft."""
        settings = self._settings()
        if settings is None or self._pickers is None:
            return
        start = str(settings.draft().get("download_dir", "") or "")
        path = self._pickers.choose_folder(BROWSE_TITLE, start)
        if path:
            settings.set("download_dir", path)

    # ── internals ───────────────────────────────────────────────────

    def _config(self) -> Any:
        return getattr(self._controller, "config", None)

    def _apply_concurrency(self, values: dict) -> None:
        worker = getattr(self._controller, "worker", None)
        if worker is not None and "max_concurrent" in values:
            worker.set_max_concurrent_downloads(values["max_concurrent"])

    def _title_bar_shown(self, config: Any) -> bool:
        return chrome_select.effective_native(self._platform, self._session, config,
                                              self._app_settings)

    def _write_title_bar(self, config: Any, value: Any) -> None:
        """Written only when the user moved the switch from what it showed:
        an untouched switch leaves a missing key missing."""
        settings = self._settings()
        shown = settings.saved().get(general.NATIVE_TITLE_BAR) if settings is not None else None
        if shown is None or bool(value) != shown:
            config.set(general.TITLE_BAR.path, bool(value))

    def _title_bar_saved(self, values: dict) -> None:
        """Turned off by the user: MeManga's own title bar is tried again
        at the next start, a failure recorded by an earlier run forgotten,
        and the switch shows it off."""
        if chrome_select.config_choice(self._config()) is not False:
            return
        if not chrome_select.recorded_failure(self._app_settings):
            return
        chrome_select.clear_failure(self._app_settings)
        settings = self._settings()
        if settings is not None:
            settings.reload_from_config()
        self._refresh()

    def _notice(self, config: Any) -> str:
        return general.kindle_notice(config.delivery_mode, config.output_format)

    def _delivery_mode(self, draft: dict) -> str:
        if "delivery_mode" in draft:
            return str(draft["delivery_mode"])
        return str(getattr(self._config(), "delivery_mode", "") or "")

    def _refresh(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _compute(self) -> dict:
        settings = self._settings()
        draft = settings.draft() if settings is not None else {}
        saved = settings.saved() if settings is not None else {}
        fmt = str(draft.get("output_format", "pdf"))
        if fmt in general.IMAGE_FORMATS:
            self._image = fmt
        images = fmt in general.IMAGE_FORMATS
        folder = general.normalise_directory(draft.get("download_dir", ""))[0]
        saved_folder = general.normalise_directory(saved.get("download_dir", ""))[0]
        try:
            today = self._clock()
        except Exception:
            logger.exception("The date for the file name preview failed")
            today = date.today()
        return {
            "formatChoice": IMAGES if images else fmt,
            "imageChoice": self._image,
            "showImageTypes": images,
            "formatNote": general.kindle_notice(self._delivery_mode(draft), fmt),
            "directoryHint": DIRECTORY_HINT if folder != saved_folder else "",
            "namingPreview": general.preview(str(draft.get("naming_template", "")), fmt, today)
            if "naming_template" in draft else "",
            "titleBarHint": self._title_bar_hint(),
        }
