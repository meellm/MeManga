"""The composition root of the Qt Quick interface.

The launcher builds one :class:`Services` and installs it before QML loads;
the QML-facing singleton reads it once when an engine creates it. Later
parts of the interface add their services as fields here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .core.appearance import Appearance
    from .core.close import CloseFlow
    from .core.controller import AppController
    from .core.dialogs import Dialogs
    from .core.nav import Nav
    from .core.tasks import Tasks
    from .core.toasts import Toasts
    from .platform.chrome import WindowChrome
    from .platform.chrome_select import ChromeWatch
    from .platform.window_place import PlaceKeeper, WindowPlace
    from .seams import Seams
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


@dataclass
class Services:
    """The objects the interface runs on, owned here for the whole run."""

    config: Any  # memanga Config, or None in tests
    state: Any  # memanga State, or None in tests
    settings: Any  # QSettings
    appearance: Appearance
    chrome: WindowChrome
    toasts: Toasts
    dialogs: Dialogs
    nav: Nav
    version: str
    # The background side; None in tests that load only the QML.
    events: Any = None  # EventBus
    worker: Any = None  # BackgroundWorker
    network: Any = None  # NetworkMonitor
    trackers: Any = None  # TrackerService
    tasks: Tasks | None = None
    controller: AppController | None = None
    # What the window frame shows (status, badges, offline).
    shell: ShellViewModel | None = None
    # The cover cache (None without a backend) and the cover service.
    cover_cache: Any = None  # memanga.gui.cache.CoverCache
    covers: Any = None  # core.covers.Covers
    # The Library page's shelf.
    library: LibraryViewModel | None = None
    # The series page.
    detail: DetailViewModel | None = None
    # The reader.
    reader: ReaderViewModel | None = None
    # The Search page.
    search: SearchViewModel | None = None
    # The Downloads page (made at start: rows exist before it is opened).
    downloads: DownloadsViewModel | None = None
    # The Sources page.
    sources: SourcesViewModel | None = None
    # Scraper updates, on the Sources page.
    scraper_updates: ScraperUpdatesViewModel | None = None
    # The "Add manga" dialog's draft (made at start: every entry point opens it).
    add_manga: AddMangaViewModel | None = None
    # The "Edit series" dialog's draft and its source finder.
    edit_series: EditSeriesViewModel | None = None
    # The "Remove series" dialog.
    remove_series: RemoveSeriesViewModel | None = None
    # The Notifications page.
    notifications: NotificationsViewModel | None = None
    # The full text of an error, in its dialog.
    error_details: ErrorDetailsViewModel | None = None
    # The browser components installer, its dialog and its status.
    browser_install: BrowserInstallViewModel | None = None
    # The Settings page's draft (``settings`` is the interface's QSettings).
    settings_page: SettingsViewModel | None = None
    # Tracker accounts and the tracker dialog (``App.trackers``;
    # ``trackers`` is the tracker service).
    tracker_accounts: TrackersViewModel | None = None
    # Import from the trackers (``App.trackerImport``).
    tracker_import: TrackerImportViewModel | None = None
    # The native folder and file pickers (``platform.pickers``).
    pickers: Any = None
    # What the first run asks once the window is up (``App.firstRun``).
    first_run: FirstRunViewModel | None = None
    # Closing the window: its questions and its wait (``App.closeFlow``;
    # None without a backend, and the window then closes at once).
    close_flow: CloseFlow | None = None
    # What the core does not expose as such yet (a source's language).
    seams: Seams | None = None
    # Records a window chrome failure for the next start and tells it
    # (``platform.chrome_select``; made by ``launch.run``).
    chrome_watch: ChromeWatch | None = None
    # Where the window opens (``App.windowPlace``; None gives the design's
    # size) and what stores it for the next start; made by ``launch.run``.
    window_place: WindowPlace | None = None
    place_keeper: PlaceKeeper | None = None


_installed: Services | None = None


def install(services: Services) -> None:
    """Make ``services`` the current set. Raises RuntimeError when a set is
    already installed."""
    global _installed
    if _installed is not None:
        raise RuntimeError("MeManga services are already installed")
    _installed = services


def services() -> Services:
    """The installed set. Raises RuntimeError when none is installed."""
    if _installed is None:
        raise RuntimeError("MeManga services are not installed")
    return _installed


def stub_seams(services: Services) -> list[str]:
    """The names of the seams of ``services`` still shipped as samples
    (their real backends are due before release)."""
    seams = services.seams
    return seams.stubs() if seams is not None else []


def uninstall() -> None:
    """Drop the installed set, if any."""
    global _installed
    _installed = None
