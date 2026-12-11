"""The QML-facing root of the Python side: the ``App`` singleton of the
``MeManga.Backend`` module.

QML reaches every service through ``App``. Importing this module registers
``App`` and the types its properties expose.
"""

from __future__ import annotations

import math

from PySide6.QtCore import Property, QObject, Slot
from PySide6.QtGui import QFont
from PySide6.QtQml import QmlElement, QmlSingleton

from . import runtime
from .core.appearance import Appearance
from .core.close import CloseFlow
from .core.covers import Covers
from .core.dialogs import Dialogs
from .core.nav import Nav
from .core.toasts import Toasts
from .platform.chrome import WindowChrome
from .platform.window_place import WindowPlace
from .viewmodels.add_manga import AddMangaViewModel
from .viewmodels.browser_install import BrowserInstallViewModel
from .viewmodels.detail import DetailViewModel
from .viewmodels.downloads import DownloadsViewModel
from .viewmodels.edit_series import EditSeriesViewModel
from .viewmodels.error_details import ErrorDetailsViewModel
from .viewmodels.first_run import FirstRunViewModel
from .viewmodels.library import LibraryViewModel
from .viewmodels.notifications import NotificationsViewModel
from .viewmodels.reader import ReaderViewModel
from .viewmodels.remove import RemoveSeriesViewModel
from .viewmodels.scraper_updates import ScraperUpdatesViewModel
from .viewmodels.search import SearchViewModel
from .viewmodels.settings import SettingsViewModel
from .viewmodels.shell import ShellViewModel
from .viewmodels.sources import SourcesViewModel
from .viewmodels.tracker_import import TrackerImportViewModel
from .viewmodels.trackers import TrackersViewModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1


def make_font(family: str, px: float, weight: int = 400,
              spacing: float = math.nan) -> QFont:
    """A font of ``px`` logical pixels, the design's CSS size.

    Qt draws a font at a whole pixel size: QFontDatabase rounds the size
    in pixels, and Text, TextInput and TextEdit first round a point size to
    half a point. A fractional ``px`` is therefore the whole size below it,
    with each advance stretched by the fraction (percentage letter
    spacing), so text keeps the designed width. ``spacing`` is an absolute
    letter spacing in pixels; NaN leaves it unset. Qt has one spacing per
    font, so with a non-zero ``spacing`` a fractional ``px`` is rounded to
    the nearest whole size instead.
    """
    font = QFont(family)
    font.setWeight(QFont.Weight(int(weight)))
    # Vertical hinting only: unhinted advances keep the widths above.
    font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    has_spacing = not math.isnan(spacing)
    if has_spacing and spacing != 0:
        font.setPixelSize(max(1, math.floor(px + 0.5)))
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
        return font
    # The tolerance keeps a size computed as 13.999999 at 14.
    size = max(1, math.floor(px + 1e-4))
    font.setPixelSize(size)
    if abs(px - size) > 1e-4:
        font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100.0 * px / size)
    elif has_spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.0)
    return font


@QmlElement
@QmlSingleton
class App(QObject):
    """One per QML engine, bound to the services installed when the engine
    first uses it. The service objects stay owned by ``runtime.Services``."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._services = runtime.services()

    def _get_appearance(self) -> Appearance:
        return self._services.appearance

    def _get_chrome(self) -> WindowChrome:
        return self._services.chrome

    def _get_toasts(self) -> Toasts:
        return self._services.toasts

    def _get_dialogs(self) -> Dialogs:
        return self._services.dialogs

    def _get_nav(self) -> Nav:
        return self._services.nav

    def _get_shell(self) -> ShellViewModel:
        return self._services.shell

    def _get_covers(self) -> Covers:
        return self._services.covers

    def _get_library(self) -> LibraryViewModel:
        return self._services.library

    def _get_detail(self) -> DetailViewModel:
        return self._services.detail

    def _get_reader(self) -> ReaderViewModel:
        return self._services.reader

    def _get_search(self) -> SearchViewModel:
        return self._services.search

    def _get_downloads(self) -> DownloadsViewModel:
        return self._services.downloads

    def _get_sources(self) -> SourcesViewModel:
        return self._services.sources

    def _get_scraper_updates(self) -> ScraperUpdatesViewModel:
        return self._services.scraper_updates

    def _get_add_manga(self) -> AddMangaViewModel:
        return self._services.add_manga

    def _get_edit_series(self) -> EditSeriesViewModel:
        return self._services.edit_series

    def _get_remove_series(self) -> RemoveSeriesViewModel:
        return self._services.remove_series

    def _get_notifications(self) -> NotificationsViewModel:
        return self._services.notifications

    def _get_error_details(self) -> ErrorDetailsViewModel:
        return self._services.error_details

    def _get_browser_install(self) -> BrowserInstallViewModel:
        return self._services.browser_install

    def _get_settings(self) -> SettingsViewModel:
        return self._services.settings_page

    def _get_trackers(self) -> TrackersViewModel:
        return self._services.tracker_accounts

    def _get_tracker_import(self) -> TrackerImportViewModel:
        return self._services.tracker_import

    def _get_first_run(self) -> FirstRunViewModel:
        return self._services.first_run

    def _get_close_flow(self) -> CloseFlow:
        return self._services.close_flow

    def _get_window_place(self) -> WindowPlace:
        return self._services.window_place

    def _get_version(self) -> str:
        return self._services.version

    def _get_window_title(self) -> str:
        return f"MeManga v{self._services.version}"

    @Slot(str, float, int, float, result=QFont)
    def font(self, family: str, px: float, weight: int, spacing: float) -> QFont:
        """:func:`make_font` for the Theme singleton."""
        return make_font(family, px, weight, spacing)

    appearance = Property(Appearance, _get_appearance, constant=True)
    chrome = Property(WindowChrome, _get_chrome, constant=True)
    toasts = Property(Toasts, _get_toasts, constant=True)
    dialogs = Property(Dialogs, _get_dialogs, constant=True)
    nav = Property(Nav, _get_nav, constant=True)
    shell = Property(ShellViewModel, _get_shell, constant=True)
    covers = Property(Covers, _get_covers, constant=True)
    library = Property(LibraryViewModel, _get_library, constant=True)
    detail = Property(DetailViewModel, _get_detail, constant=True)
    reader = Property(ReaderViewModel, _get_reader, constant=True)
    search = Property(SearchViewModel, _get_search, constant=True)
    downloads = Property(DownloadsViewModel, _get_downloads, constant=True)
    sources = Property(SourcesViewModel, _get_sources, constant=True)
    scraperUpdates = Property(ScraperUpdatesViewModel, _get_scraper_updates, constant=True)
    addManga = Property(AddMangaViewModel, _get_add_manga, constant=True)
    editSeries = Property(EditSeriesViewModel, _get_edit_series, constant=True)
    removeSeries = Property(RemoveSeriesViewModel, _get_remove_series, constant=True)
    notifications = Property(NotificationsViewModel, _get_notifications, constant=True)
    errorDetails = Property(ErrorDetailsViewModel, _get_error_details, constant=True)
    browserInstall = Property(BrowserInstallViewModel, _get_browser_install, constant=True)
    settings = Property(SettingsViewModel, _get_settings, constant=True)
    trackers = Property(TrackersViewModel, _get_trackers, constant=True)
    trackerImport = Property(TrackerImportViewModel, _get_tracker_import, constant=True)
    firstRun = Property(FirstRunViewModel, _get_first_run, constant=True)
    closeFlow = Property(CloseFlow, _get_close_flow, constant=True)
    windowPlace = Property(WindowPlace, _get_window_place, constant=True)
    version = Property(str, _get_version, constant=True)
    windowTitle = Property(str, _get_window_title, constant=True)
