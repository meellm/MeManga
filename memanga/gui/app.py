"""
MeManga GUI Application - PySide6 MainWindow with sidebar + QStackedWidget.
"""

import itertools
import logging
import time
from collections import OrderedDict
from datetime import datetime

from PySide6.QtWidgets import (
    QApplication, QDialog, QLabel, QMainWindow, QMessageBox, QWidget,
    QHBoxLayout, QStackedWidget, QVBoxLayout,
)
from PySide6.QtCore import QEvent, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QShortcut, QKeySequence

from .. import __version__
from ..chapters import format_chapter_value
from ..config import Config
from ..state import State
from .events import EventBus
from ..perf import timed
from .workers import (BATCH_DETAILED_ERRORS, BackgroundWorker, batch_summary,
                      check_failed_outright, close_downloads_text,
                      closing_wait_text, source_hold_message)
from .cache import CoverCache
from .network_status import NetworkMonitor, configured_endpoints, invalid_hosts
from . import tracker_service
from . import trash
from .tracker_service import TrackerService
from . import theme as T
from .components.sidebar import Sidebar
from .components.offline_banner import OfflineBanner
from .components.error_details import notify_error
from .focus import disable_scroll_area_focus, focus_into, install_focus_marker
from .pages.base import BasePage

logger = logging.getLogger(__name__)

KEEP_OPEN_LABEL = "Keep MeManga open"
CLOSE_UNSAVED_LABEL = "Close without saving"


def ask_close_without_saving(parent, heading: str, text: str) -> bool:
    """Ask whether to close although changes could not be saved. True
    only when the user picks "Close without saving"; "Keep MeManga open"
    is the default, and Esc or closing the box keeps MeManga open too."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(heading)
    box.setText(text)
    keep = box.addButton(KEEP_OPEN_LABEL, QMessageBox.ButtonRole.RejectRole)
    close = box.addButton(CLOSE_UNSAVED_LABEL,
                          QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(keep)
    box.setEscapeButton(keep)
    box.exec()
    return box.clickedButton() is close


KEEP_DOWNLOADING_LABEL = "Keep downloading"
STOP_AND_CLOSE_LABEL = "Stop and close"


def ask_stop_downloads(parent, text: str) -> bool:
    """Ask whether to stop the downloads and close. True only when the
    user picks "Stop and close"; "Keep downloading" is the default, and
    Esc or closing the box keeps downloading too."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("MeManga")
    box.setText(text)
    keep = box.addButton(KEEP_DOWNLOADING_LABEL,
                         QMessageBox.ButtonRole.RejectRole)
    stop = box.addButton(STOP_AND_CLOSE_LABEL,
                         QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(keep)
    box.setEscapeButton(keep)
    box.exec()
    return box.clickedButton() is stop


class ClosingWaitDialog(QDialog):
    """Shown while closing waits for running work to end. It has no
    button, and Esc and its own close do not end it (both go through
    :meth:`reject`); it accepts itself once ``settled()`` holds, and
    meanwhile shows ``text(*status())``. A quit request can still end its
    event loop; the caller then keeps waiting without it."""

    TICK_MS = 100

    def __init__(self, parent, settled, status, text):
        super().__init__(parent)
        self._settled = settled
        self._status = status
        self._text = text
        self.setWindowTitle("MeManga")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        layout = QVBoxLayout(self)
        self._label = QLabel(self)
        self._label.setWordWrap(True)
        layout.addWidget(self._label)
        self._label.setText(self._text(*self._status()))
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(self.TICK_MS)

    def _tick(self):
        if self._settled():
            self._timer.stop()
            self.accept()
            return
        self._label.setText(self._text(*self._status()))

    def reject(self):
        """Nothing ends the wait but the work ending."""


class MeMangaApp(QMainWindow):
    """Main application window."""

    # Carries a page's keyboard focus handoff through Qt's posted-event
    # queue (issue #396); connected queued in __init__, see show_page.
    _focus_handoff_due = Signal(object)

    def __init__(self, config=None, app_state=None, explicit_config_dir=None):
        super().__init__()

        # Directory chosen with --config-dir or $MEMANGA_CONFIG_DIR, or
        # None for the default; the daily check set up in Settings keeps
        # it (issues #221, #249).
        self.explicit_config_dir = explicit_config_dir

        # Shared state. launch_gui() passes the objects it already loaded
        # and checked (issue #243).
        self.config = config if config is not None else Config(explicit_config_dir)
        self.app_state = (app_state if app_state is not None
                          else State(self.config.config_dir))
        # Order matters: the repair only applies to configs that were
        # already seeded on an earlier launch, so it has to read the
        # flag before seeding sets it.
        self._recurate_fixed_sources()
        self._seed_default_sources_if_first_launch()
        self.events = EventBus()
        self.worker = BackgroundWorker(self.events)
        # Honor the persisted concurrency setting on startup so the slider
        # in Settings → General actually takes effect across launches.
        self.worker.set_max_concurrent_downloads(
            self.config.get("gui.max_concurrent_downloads", 2))
        self.cover_cache = CoverCache(
            self.config.config_dir, self.events,
            max_disk_mb=self.config.get("gui.cover_cache_max_mb"))
        # Whether the Playwright browsers are installed: True/False from
        # the launch check, None when nothing checked (issue #344).
        # Settings → Advanced shows it and offers the install.
        self.browsers_installed = None
        # Cover URLs we already tried to replace after a failed fetch —
        # once per URL per session, see _on_cover_load_failed.
        self._cover_fallback_attempted: set = set()
        self._new_chapter_batches: dict[str, dict[str, set[str]]] = {}
        # Download batches (one per request that admitted chapters), each
        # owning its admitted attempts: (task id, attempt id) -> batch id.
        # Independent of the new-chapter badge tracker above.
        self._download_batches: dict[int, dict] = {}
        self._batch_of: dict[tuple, int] = {}
        self._batch_ids = itertools.count(1)
        # Newest attempt id per chapter (from admission and its events): a
        # terminal event of an older attempt (one cancelled and asked for
        # again) settles only its own batch.
        self._attempt_seen: dict[str, int] = {}
        # Attempts already ended (bounded; see _download_ended).
        self._ended_attempts: "OrderedDict[tuple, None]" = OrderedDict()
        # Admissions in progress, and ends of attempts not yet added to
        # one: their notification waits for the admission to end.
        self._open_batch_count = 0
        self._early_terminals: dict[tuple, tuple] = {}
        # Closing: set once the close can no longer be refused (downloads
        # stopped, waiting for running work); `_close_running` while the
        # close handler runs. Attempts saved while closing, once each.
        self._closing = False
        self._close_running = False
        self._saved_while_closing: set = set()

        # Centralised network status — probes connectivity in a daemon
        # thread, publishes `network_online` / `network_offline` events.
        # Workers and pages subscribe to short-circuit / disable
        # network-bound actions while offline. Settings → Advanced can
        # turn the probes off or pick the hosts (issue #337); when off
        # the monitor never runs and the app assumes it is online.
        self.network = NetworkMonitor(
            self.events, endpoints=configured_endpoints(self.config))
        # Hand the same monitor to the worker so its entry points
        # (search, check, download, cover fetch) can bail fast when
        # offline instead of timing out per-source.
        self.worker.network = self.network
        bad_hosts = invalid_hosts(self.config)
        if bad_hosts:
            logger.warning("gui.network_check_hosts: ignoring entries that "
                           "are not host:port: %r", bad_hosts)
        if self.config.get("gui.network_check", True):
            self.network.start()  # no-op when no valid host is left

        # Tracker updates: one background thread for every
        # tracker request and keyring call; nothing of it runs on the Qt
        # thread. It reads the current config and state at each job.
        self.trackers = TrackerService(
            self.events, lambda: self.config, lambda: self.app_state,
            network=lambda: getattr(self, "network", None))
        # Said once per session: a new sign-in needed, an internal error.
        self._tracker_seen: set = set()
        self._tracker_timer = QTimer(self)
        self._tracker_timer.setSingleShot(True)
        self._tracker_timer.timeout.connect(
            lambda: self.trackers.request_drain("timer"))

        # Wire up event handlers
        self.events.subscribe("cover_fetch_request", self._on_cover_fetch_request)
        self.events.subscribe("cover_loaded", self._on_cover_load_failed)
        self.events.subscribe("download_queued", self._note_attempt)
        self.events.subscribe("download_started", self._note_attempt)
        self.events.subscribe("download_complete", self._on_download_complete)
        self.events.subscribe("download_error", self._on_download_error)
        self.events.subscribe("download_cancelled", self._on_download_cancelled)
        self.events.subscribe("source_hold", self._on_source_hold)
        self.events.subscribe("source_resumed", self._on_source_resumed)
        self.events.subscribe("check_complete", self._on_check_complete)
        self.events.subscribe("check_error", self._on_check_error)
        self.events.subscribe("kindle_sent", self._on_kindle_sent)
        self.events.subscribe("kindle_skipped", self._on_kindle_skipped)
        self.events.subscribe("kindle_error", self._on_kindle_error)
        self.events.subscribe(tracker_service.EVENT_FINISHED,
                              self._on_tracker_sync_finished)
        self.events.subscribe(tracker_service.EVENT_ACCOUNTS_CHANGED,
                              self._on_tracker_accounts_changed)

        # The reader's fullscreen (set_reader_fullscreen): on or off, and
        # what to give back when it ends. Memory only.
        self._reader_fullscreen = False
        self._fs_was_maximized = False
        self._fs_sidebar_was_hidden = False

        # Window setup
        self.setWindowTitle(f"MeManga v{__version__}")
        self.resize(1100, 750)
        self.setMinimumSize(900, 600)

        # Explicit window icon — QApplication.setWindowIcon is the
        # global default but on Windows individual top-level windows
        # sometimes don't inherit it (Qt quirk around HICON vs
        # taskbar icon), so set it on this window directly too.
        try:
            from . import _load_app_icon
            _icon = _load_app_icon()
            if _icon is not None:
                self.setWindowIcon(_icon)
        except Exception:
            pass

        # Central widget
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)

        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Sidebar
        self._sidebar = Sidebar(central, app=self)
        main_layout.addWidget(self._sidebar)

        # Main column = offline banner (top, hidden when online) +
        # page stack. We wrap them in a vertical QWidget so the banner
        # can sit above the stack without disturbing the sidebar.
        from PySide6.QtWidgets import QVBoxLayout
        main_col = QWidget()
        main_col.setObjectName("main_area")
        col_layout = QVBoxLayout(main_col)
        col_layout.setContentsMargins(0, 0, 0, 0)
        col_layout.setSpacing(0)

        self._offline_banner = OfflineBanner(
            main_col, events=self.events,
            on_retry=self.network.force_recheck,
        )
        col_layout.addWidget(self._offline_banner)

        # Page stack (instant page switching — no destroy/rebuild)
        self._stack = QStackedWidget()
        col_layout.addWidget(self._stack, 1)
        main_layout.addWidget(main_col, 1)

        # Pages registry
        self._pages: dict[str, BasePage] = {}
        self._current_page: str = ""
        # Page whose keyboard focus handoff is still waiting for the
        # event loop (issue #396); see show_page.
        self._focus_handoff = None
        self._focus_handoff_due.connect(
            self._finish_focus_handoff, Qt.ConnectionType.QueuedConnection)
        self._register_pages()

        # Library is home
        self.show_page("library")

        # Event polling via QTimer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.events.poll)
        self._timer.start(100)

        # Periodic state flush, written on a background thread; each tick
        # looks up the current State (reload_data replaces it).
        self._flush_timer = QTimer(self)
        self._flush_timer.timeout.connect(self._flush_state_later)
        self._flush_timer.start(5000)

        # Auto-check on open
        if self.config.get("gui.auto_check", True):
            QTimer.singleShot(3000, self._auto_check)

        # Queued tracker updates that are due go out shortly after start.
        QTimer.singleShot(tracker_service.START_DELAY_MS,
                          lambda: self.trackers.request_drain("startup"))

        # Backfill missing covers a few seconds after launch. Many older
        # entries were added before the MangaDex fallback existed and still
        # show blank cards; this pass populates them quietly in the
        # background.
        QTimer.singleShot(5000, self._backfill_missing_covers)

        # When connectivity returns after a drop, retry the things we
        # would have done on startup — silently kick off another
        # auto-check + cover backfill so the library catches up.
        self.events.subscribe("network_online",
                                lambda _d: self._on_network_recovered())

        # ── Global shortcuts ──
        # Ctrl/Cmd+K from anywhere → focus the Search input.
        # QKeySequence("Ctrl+K") maps to ⌘K on macOS automatically.
        self._search_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self._search_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._search_shortcut.activated.connect(self._focus_search)
        # Ctrl/Cmd+, → Settings, the usual preferences shortcut
        # (issue #396).
        self._settings_shortcut = QShortcut(QKeySequence("Ctrl+,"), self)
        self._settings_shortcut.activated.connect(self._open_settings)

        # Focus rings show for keyboard focus only (issue #396).
        install_focus_marker(QApplication.instance())

    def _open_settings(self):
        self.show_page("settings")
        focus_into(self._pages["settings"])

    def _focus_search(self):
        """Jump to the Search page and put focus in its input."""
        self.show_page("search")
        page = self._pages.get("search")
        if page and hasattr(page, "_search_entry"):
            page._search_entry.setFocus()
            page._search_entry.selectAll()

    def _register_pages(self):
        from .pages.library import LibraryPage
        from .pages.search import SearchPage
        from .pages.downloads import DownloadsPage
        from .pages.settings import SettingsPage
        from .pages.detail import DetailPage
        from .pages.reader import ReaderPage
        from .pages.sources import SourcesPage
        from .pages.notifications import NotificationsPage

        page_classes = {
            "library":       LibraryPage,
            "search":        SearchPage,
            "downloads":     DownloadsPage,
            "notifications": NotificationsPage,
            "sources":       SourcesPage,
            "settings":      SettingsPage,
            "detail":        DetailPage,
            "reader":        ReaderPage,
        }
        for name, cls in page_classes.items():
            page = cls(self._stack, app=self)
            self._stack.addWidget(page)
            self._pages[name] = page
            # No invisible Tab stops on page scroll areas (issue #396).
            disable_scroll_area_focus(page)

    def register_tracker_request(self, rid, receiver):
        """Hand the results of tracker request ``rid`` to ``receiver``. The
        Settings page takes every request's mailbox; pages other than it
        register through here."""
        self._pages["settings"].register_tracker_request(rid, receiver)

    def unregister_tracker_request(self, rid):
        self._pages["settings"].unregister_tracker_request(rid)

    # ── Reader fullscreen ─────────────────────────────────────────────

    def set_reader_fullscreen(self, on: bool):
        """The window part of the reader's fullscreen: the fullscreen
        bit, the sidebar and the offline banner. Leaving gives back the
        maximized state and the sidebar as they were. The flag is set
        after the state change on entering and cleared before it on
        leaving, so the window's own change never reaches changeEvent's
        leave path. The same value twice does nothing."""
        on = bool(on)
        if on == self._reader_fullscreen:
            return
        full = Qt.WindowState.WindowFullScreen
        if on:
            self._fs_was_maximized = bool(
                self.windowState() & Qt.WindowState.WindowMaximized)
            self._fs_sidebar_was_hidden = self._sidebar.isHidden()
            self._sidebar.hide()
            self._offline_banner.set_suppressed(True)
            self.setWindowState(self.windowState() | full)
            self._reader_fullscreen = True
            return
        self._reader_fullscreen = False
        state = self.windowState()
        if state & full:
            # Only this call clears the bit; then maximized comes back.
            # Left from outside, the window manager's state stands.
            state &= ~full
            if self._fs_was_maximized:
                state |= Qt.WindowState.WindowMaximized
            self.setWindowState(state)
        if not self._fs_sidebar_was_hidden:
            self._sidebar.show()
        self._offline_banner.set_suppressed(False)

    def changeEvent(self, event):
        super().changeEvent(event)
        # Fullscreen ended from outside (the window manager or its key)
        # while the reader had it: the reader leaves through its own one
        # path. Minimizing keeps the bit and changes nothing.
        if (event.type() == QEvent.Type.WindowStateChange
                and getattr(self, "_reader_fullscreen", False)):
            state = self.windowState()
            if not (state & Qt.WindowState.WindowFullScreen
                    or state & Qt.WindowState.WindowMinimized):
                reader = self._pages.get("reader")
                if reader is not None:
                    reader._leave_fullscreen()

    def show_page(self, name: str, **kwargs):
        if name == self._current_page and not kwargs:
            return

        # Issue #396: when focus is on the page being left (a card opened
        # with Enter, a Back button), it follows into the new page, onto
        # its first control. Focus is dropped first: otherwise the page
        # stack hands it to a widget of the new page that on_show is about
        # to replace, and it is lost when that widget is deleted. The
        # handoff runs from the event loop (_finish_focus_handoff). A
        # second page change before then (keys typed quickly, Enter then
        # Alt+Left) finds no focus anywhere; the pending handoff moves on
        # to the newer page instead of being lost.
        old = self._pages.get(self._current_page)
        focused = QApplication.focusWidget()
        follow_focus = old is not None and focused is not None and (
            focused is old or old.isAncestorOf(focused))
        if follow_focus:
            focused.clearFocus()
        elif self._focus_handoff is not None and focused is None:
            follow_focus = True

        if self._current_page and self._current_page in self._pages:
            self._pages[self._current_page].on_hide()

        page = self._pages.get(name)
        if page:
            self._stack.setCurrentWidget(page)
            page.on_show(**kwargs)
            self._current_page = name
            self._sidebar.set_active(name)
            if follow_focus:
                # Queued, not a timer: on_show's rebuilt widgets are shown
                # and laid out by events it has just posted, and posted
                # events run in order, so the handoff sees them. A 0 ms
                # timer's place relative to those depends on the event
                # dispatcher (live, it could run first and miss the new
                # "‹ Library").
                self._focus_handoff = page
                self._focus_handoff_due.emit(page)

    @Slot(object)
    def _finish_focus_handoff(self, page):
        """Focus the first control of ``page`` once its rebuilt widgets
        are shown, unless a later page change took over the handoff."""
        if self._focus_handoff is not page:
            return
        self._focus_handoff = None
        focus_into(page)

    def reload_data(self) -> bool:
        """Load config and state again from the same directory. Returns
        False and keeps both objects when the config's waiting save
        (Config.save_later) or the state's changes could not be written:
        their writers could otherwise still write after the new files
        were loaded, or the changes would be lost. A state that could not
        be loaded is never written; reloading is the way out of it."""
        if not self.config.flush_pending():
            logger.warning("Settings not reloaded: a waiting save failed")
            return False
        state = self.app_state
        if not state.load_error and not state.flush_pending():
            logger.warning("Settings not reloaded: the state could not be "
                           "saved")
            return False
        # Same directory, never the default again (issue #249).
        root = self.config.config_dir
        self.config = Config(root)
        self.app_state = State(root)
        return True

    def _flush_state_later(self):
        """The periodic state save: on a background thread, for the State
        in use now. Never waits on the GUI thread."""
        self.app_state.flush_later()

    # ---- Event Handlers ----

    def _on_cover_fetch_request(self, data):
        self.worker.fetch_cover(data["url"], data.get("size", (170, 210)), self.cover_cache)

    def _on_cover_load_failed(self, data):
        """A stored cover URL no longer downloads (dead CDN link,
        hotlink block we can't satisfy, non-image response). Try to
        replace it via the MangaDex fallback so the card doesn't keep
        a permanent placeholder — `_backfill_missing_covers` only
        handles entries with no URL at all. Tried at most once per
        URL per session; repeated paints of the same broken cover
        shouldn't re-query MangaDex. Skipped entirely when the lookup
        isn't allowed (issue #337), so allowing it later still works.
        """
        if not data.get("error") or data.get("offline"):
            return
        from .cover_fallback import mangadex_fallback_allowed
        if not mangadex_fallback_allowed(self.config):
            return
        url = data.get("url") or ""
        if not url or url in self._cover_fallback_attempted:
            return
        self._cover_fallback_attempted.add(url)
        titles = [
            m.get("title") for m in self.config.get("manga", [])
            if m.get("title") and m.get("cover_url") == url
        ]
        if not titles:
            return  # transient cover (search result) — nothing to repair

        def _task():
            from .cover_fallback import fetch_mangadex_cover
            for t in titles:
                if getattr(self, "_closing", False):
                    return
                # Re-check per title: MangaDex may have been turned off
                # since this task was queued (issue #337). Forget the
                # attempt so allowing it again can still repair the URL.
                if not mangadex_fallback_allowed(self.config):
                    self._cover_fallback_attempted.discard(url)
                    return
                try:
                    cover = fetch_mangadex_cover(t)
                except Exception:
                    cover = None
                if not cover or cover == url:
                    continue

                def _mutate(entry, _cover=cover):
                    if entry.get("cover_url") != url:
                        return False  # someone else already replaced it
                    entry["cover_url"] = _cover
                    return True

                if self.config.update_manga(t, _mutate):
                    self.events.publish(
                        "library_updated", {"title": t, "action": "cover"}
                    )

        self.worker.submit_task(_task)

    def _on_download_complete(self, data):
        # The worker's chapter pipeline has already recorded the chapter
        # (downloaded, partial or failed records, the partial warning and
        # the download history), the same way `memanga check` does
        # (issues #295, #240).
        self._download_ended(
            data, "partial" if data.get("partial") else "saved")

    # ── Attempts and download batches ──

    # Ended attempts remembered so a repeated terminal event does nothing,
    # even after its batch is gone. Repeats come right after the first;
    # the bound only keeps a long session's memory flat.
    _ENDED_ATTEMPTS_KEPT = 4096

    def _download_ended(self, data, kind):
        """One terminal event (``kind``: saved, partial, failed or
        cancelled) of one attempt, handled once.

        The attempt's own batch, if any, settles whatever came later: a
        batch owns its attempts for good. Only the newest attempt of a
        chapter reaches its badge and its own notification; an older one
        (cancelled, then asked for again) leaves both to the newer one.
        While a request is still admitting its chapters, the notification
        of an attempt not yet added waits for the end of that admission:
        it is a member's (no per-chapter entry) or a lone download's.
        Events without an attempt (older callers) are handled as before.
        """
        task_id, attempt = data.get("task_id"), data.get("attempt")
        key = (task_id, attempt)
        if attempt is not None:
            if key in self._ended_attempts:
                return
            self._ended_attempts[key] = None
            while len(self._ended_attempts) > self._ENDED_ATTEMPTS_KEPT:
                self._ended_attempts.popitem(last=False)
        if getattr(self, "_closing", False) and kind in ("saved", "partial"):
            # Its file is written and its record is in memory; the final
            # save must still keep it (see closeEvent).
            self._saved_while_closing.add(key)
        stale = (attempt is not None
                 and attempt < self._attempt_seen.get(task_id, attempt))
        if not stale:
            self._note_attempt(data)
        owned = self._settle_batch_member(data, kind)
        if stale:
            return
        if not owned:
            if self._open_batch_count:
                self._early_terminals[key] = (kind, data)
            else:
                self._notify_nonmember(kind, data)
        title = data.get("title", "")
        if not title and ":" in (task_id or ""):
            title = task_id.rsplit(":", 1)[0]
        self._settle_new_chapter_download(
            title, task_id, failed=kind in ("failed", "cancelled"))

    def _notify_nonmember(self, kind, data):
        """The per-chapter notification of a download in no batch."""
        title = data.get("title", "")
        if kind == "saved":
            self.app_state.add_notification(
                "download", f"Downloaded {title} Ch. {data.get('chapter', '')}")
            self.events.publish("notification_added", {})
        elif kind == "partial":
            # The pipeline added the partial warning itself.
            self.events.publish("notification_added", {})
        elif kind == "failed":
            notify_error(self, f"Failed: {title}", data.get("error", "Unknown"))

    def _note_attempt(self, data):
        task_id, attempt = data.get("task_id"), data.get("attempt")
        if task_id and attempt is not None and \
                attempt > self._attempt_seen.get(task_id, -1):
            self._attempt_seen[task_id] = attempt

    def begin_download_batch(self) -> int:
        """Open a batch for one request's admission; members are added
        with :meth:`add_batch_member`, then :meth:`end_download_batch`."""
        batch_id = next(self._batch_ids)
        self._download_batches[batch_id] = {
            "label": "", "open": True, "members": set(), "pending": set(),
            "saved": 0, "partial": 0, "failed": 0, "cancelled": 0,
            "detailed": 0, "last": None,
        }
        self._open_batch_count += 1
        return batch_id

    def add_batch_member(self, batch_id, task_id, attempt):
        """``attempt`` of ``task_id`` was admitted for this batch. An
        attempt has one owner: one already in a batch stays there. The
        admission also makes it the chapter's newest attempt, whatever
        order its own events arrive in."""
        self._note_attempt({"task_id": task_id, "attempt": attempt})
        batch = self._download_batches.get(batch_id)
        key = (task_id, attempt)
        if batch is None or key in self._batch_of:
            return
        self._batch_of[key] = batch_id
        batch["members"].add(key)
        batch["pending"].add(key)
        # Ended before it was added: settle it now, as a member.
        early = self._early_terminals.pop(key, None)
        if early is not None:
            self._settle_batch_member(early[1], early[0])

    def end_download_batch(self, batch_id, label=""):
        batch = self._download_batches.get(batch_id)
        if batch is not None:
            batch["label"] = label
            batch["open"] = False
        self._open_batch_count = max(0, self._open_batch_count - 1)
        if not self._open_batch_count:
            # Ends no admission claimed were lone downloads after all.
            early, self._early_terminals = self._early_terminals, {}
            for kind, data in early.values():
                self._notify_nonmember(kind, data)
        if batch is None:
            return
        if not batch["members"]:
            self._download_batches.pop(batch_id, None)
            return
        self._finish_batch_if_done(batch_id)

    def _settle_batch_member(self, data, kind) -> bool:
        """Settle the batch member this terminal event belongs to, once,
        with its batch's own notifications (the first failures keep a
        detailed entry). Returns whether the attempt belongs to a batch."""
        task_id, attempt = data.get("task_id"), data.get("attempt")
        key = (task_id, attempt)
        batch_id = self._batch_of.get(key)
        if batch_id is None and attempt is not None:
            # Registered by a caller that could not name the attempt.
            batch_id = self._batch_of.get((task_id, None))
            key = (task_id, None) if batch_id is not None else key
        if batch_id is None:
            return False
        batch = self._download_batches.get(batch_id)
        if batch is None or key not in batch["pending"]:
            return True   # already settled: terminal once
        batch["pending"].discard(key)
        batch[kind] += 1
        batch["last"] = (kind, data)
        if kind == "failed" and batch["detailed"] < BATCH_DETAILED_ERRORS:
            batch["detailed"] += 1
            notify_error(self, f"Failed: {data.get('title', '')}",
                         data.get("error", "Unknown"))
        self._finish_batch_if_done(batch_id)
        return True

    def _finish_batch_if_done(self, batch_id):
        """When a closed batch has nothing pending: one summary (a lone
        chapter keeps its ordinary wording; all cancelled says nothing)."""
        batch = self._download_batches.get(batch_id)
        if batch is None or batch["open"] or batch["pending"]:
            return
        self._download_batches.pop(batch_id, None)
        for key in batch["members"]:
            self._batch_of.pop(key, None)
        if getattr(self, "_closing", False):
            return
        saved, partial, failed = batch["saved"], batch["partial"], batch["failed"]
        if not (saved or partial or failed):
            return
        if len(batch["members"]) == 1:
            kind, data = batch["last"]
            if kind == "saved":
                self.app_state.add_notification(
                    "download", f"Downloaded {data.get('title', '')} "
                                f"Ch. {data.get('chapter', '')}")
            # A failure already has its detailed notification; a partial
            # its warning from the pipeline.
            self.events.publish("notification_added", {})
            return
        message = batch_summary(
            batch["label"] or "Downloads", saved, partial, failed,
            unlisted_failures=failed - batch["detailed"])
        self.app_state.add_notification("warn" if failed else "download",
                                        message)
        self.events.publish("notification_added", {})
        self._toast_current_page(message, "warning" if failed else "success")

    def register_new_chapter_batch(
        self,
        title: str,
        task_ids,
        already_resolved: int = 0,
    ):
        """Track an auto-mode batch so badges clear only after it settles."""
        if not title or self._get_manga_mode(title) != "auto":
            return

        if already_resolved > 0:
            current = self.app_state.get_new_chapters(title)
            remaining = max(0, current - int(already_resolved))
            if remaining:
                self.app_state.set_new_chapters(title, remaining)
            else:
                self.app_state.clear_new_chapters(title)

        accepted = set(task_ids)
        if not accepted:
            return

        batch = self._new_chapter_batches.setdefault(
            title, {"pending": set(), "failed": set()}
        )
        batch["pending"].update(accepted)

    def _settle_new_chapter_download(
        self, title: str, task_id: str | None, failed: bool
    ):
        """Update new-chapter badges when a queued chapter reaches terminal state."""
        if not title:
            return

        batch = self._new_chapter_batches.get(title)
        if batch:
            if not task_id or task_id not in batch["pending"]:
                return
            batch["pending"].remove(task_id)
            if failed:
                batch["failed"].add(task_id)
            else:
                self.app_state.decrement_new_chapters(title)
            if batch["pending"]:
                return

            self._new_chapter_batches.pop(title, None)
            if not self.app_state.get_new_chapters(title):
                self.app_state.clear_new_chapters(title)
            return

        # Non-batch fallback: manual downloads are one-offs; legacy auto
        # paths that bypass DownloadsPage keep the old clear-on-success behavior.
        if self._get_manga_mode(title) == "manual" and not failed:
            self.app_state.decrement_new_chapters(title)
        elif not failed:
            self.app_state.clear_new_chapters(title)

    def _resolve_external_threshold(self, manga, threshold_raw, all_chapters) -> bool:
        """Walk cached chapters and mark anything below the user's stated
        "I'm on chapter N" as external (read elsewhere). Bumps last_chapter
        so future check_for_updates calls don't surface the same chapters as
        new. Returns True if config was mutated (sentinel popped).
        """
        title = manga.get("title", "")
        try:
            threshold = float(str(threshold_raw))
        except (ValueError, TypeError):
            # Unparseable sentinel — drop it so we don't keep retrying.
            self._pop_external_threshold(title)
            return True

        marked_max = None
        for c in all_chapters:
            try:
                num_f = float(c.number)
            except (ValueError, TypeError):
                continue
            if num_f < threshold:
                self.app_state.mark_external_chapter(title, c.number)
                if marked_max is None or num_f > marked_max:
                    marked_max = num_f

        # Bump last_chapter so subsequent checks treat these as already-seen.
        # Format as int when whole-numbered ("47" not "47.0") to match how
        # chapter numbers come back from scrapers.
        if marked_max is not None:
            self.app_state.set_last_chapter(title, format_chapter_value(marked_max))

        # One-shot: pop the sentinel from config so we don't redo this on
        # every subsequent check.
        return self._pop_external_threshold(title)

    def _pop_external_threshold(self, title: str) -> bool:
        manga_list = self.config.get("manga", [])
        mutated = False
        for entry in manga_list:
            if entry.get("title") == title and "external_threshold" in entry:
                entry.pop("external_threshold", None)
                entry.pop("external_threshold_attempts", None)
                mutated = True
        return mutated

    def _increment_threshold_attempts(self, title: str) -> bool:
        """Bump the attempt counter for the external_threshold sentinel.

        Returns True if the config was mutated (caller should save).
        After 2 failed attempts (i.e. checks where the scraper returned
        no chapters), pops the sentinel so we don't keep retrying a
        permanently-broken source.
        """
        if not title:
            return False
        manga_list = self.config.get("manga", [])
        for entry in manga_list:
            if entry.get("title") != title or "external_threshold" not in entry:
                continue
            attempts = int(entry.get("external_threshold_attempts", 0)) + 1
            if attempts >= 2:
                entry.pop("external_threshold", None)
                entry.pop("external_threshold_attempts", None)
            else:
                entry["external_threshold_attempts"] = attempts
            return True
        return False

    def _get_manga_mode(self, title: str) -> str:
        """Look up a manga's mode from config. Defaults to 'auto' for legacy entries."""
        for m in self.config.get("manga", []):
            if m.get("title") == title:
                return m.get("mode", "auto")
        return "auto"

    def _on_check_error(self, data):
        # Issue #107: a request_id marks a correlated background check
        # (the reader's prefetch fallback). Its initiator handles the
        # outcome, so no notification for a lookup the user never made.
        if data.get("request_id") is not None:
            return
        title = data.get("title", "")
        error = data.get("error", "Unknown")
        # Issue #342: a short line in the list, the full error behind
        # its Details button.
        notify_error(self, f"Check failed: {title}", error)
        logger.error("Check failed: %s: %s", title, error)

    def _on_download_error(self, data):
        # In a batch, only its first failures get their own notification.
        self._download_ended(data, "failed")

    def _toast_current_page(self, text, kind):
        if getattr(self, "_closing", False):
            return
        try:
            from .components.toast import Toast
            page = self._stack.currentWidget() if hasattr(self, "_stack") else None
            if page is not None:
                Toast(page, text, kind=kind)
        except Exception:
            pass

    def _on_source_hold(self, data):
        """A source asked us to wait: one notification per hold, saying
        how many chapters wait and how they continue."""
        if getattr(self, "_closing", False):
            # Its chapters were just dropped: none of them waits.
            return
        message = source_hold_message(data)
        self.app_state.add_notification("warn", message)
        self.events.publish("notification_added", {})
        self._toast_current_page(message, "warning")

    def _on_source_resumed(self, data):
        waiting = int(data.get("waiting") or 0)
        if waiting:
            self._toast_current_page(
                f"{data.get('host') or data.get('source')}: continuing "
                f"{waiting} waiting chapter(s)", "info")

    def _on_download_cancelled(self, data):
        self._download_ended(data, "cancelled")

    def _on_check_complete(self, data):
        with timed("gui.check_complete"):
            self._handle_check_complete(data)

    def _handle_check_complete(self, data):
        if getattr(self, "_closing", False):
            # A result left over from before the stop: nothing is queued,
            # cached or recorded from it (the next check finds it again).
            return
        results = data.get("results", [])
        correlated = data.get("request_id") is not None
        total_new = sum(len(r["chapters"]) for r in results)
        config_dirty = False

        for r in results:
            manga = r["manga"]
            title = manga.get("title", "")
            count = len(r["chapters"])
            if count > 0 and not correlated:
                self.app_state.set_new_chapters(title, count)

            # Cache the full chapter list from the primary source so the
            # Detail page can render every chapter as Read/Download without
            # re-scraping. Done for BOTH modes — lets users freely toggle
            # auto↔manual without losing visibility.
            all_chapters = r.get("all_chapters") or []
            if all_chapters:
                cached = [
                    {
                        "number": c.number,
                        "title": getattr(c, "title", "") or "",
                        "source": getattr(c, "source", ""),
                        "source_url": getattr(c, "source_url", ""),
                        "is_backup": getattr(c, "is_backup", False),
                        "url": c.url,
                        "group_ids": getattr(c, "group_ids", []),
                        "group_names": getattr(c, "group_names", []),
                    }
                    for c in all_chapters
                ]
                self.app_state.set_available_chapters(title, cached)
                # Progress a tracker reported ("read up to N") becomes
                # per-chapter "read elsewhere" marks now that the chapter
                # list is known. Adds only; marks nothing downloaded and
                # queues no tracker update.
                if self.app_state.library.get_read_elsewhere_upto(title) is not None:
                    self.app_state.library.resolve_read_elsewhere(title)

            # Resolve "I'm on chapter N" onboarding sentinel. Done after
            # caching available_chapters so we always have something to walk.
            # One-shot: pop the sentinel and re-save config.
            threshold_raw = manga.get("external_threshold")
            if threshold_raw is not None and not correlated:
                if all_chapters:
                    if self._resolve_external_threshold(manga, threshold_raw, all_chapters):
                        config_dirty = True
                else:
                    # No chapters returned (scrape failure or empty source).
                    # Track attempt count so a permanently-broken scraper
                    # doesn't leave the sentinel forever; pop after the
                    # second failure to keep config clean.
                    if self._increment_threshold_attempts(manga.get("title", "")):
                        config_dirty = True

        if correlated:
            return

        if config_dirty:
            # Persist the popped sentinels and the freshly-set last_chapter.
            self.config.set("manga", self.config.get("manga", []))
            self.config.save()

        if check_failed_outright(data):
            # Nothing was checked; the error is already reported. Keep
            # the last check (and "Synced …") as it was.
            return

        if total_new > 0 and not data.get("queue_all"):
            # An explicit download request's chapters are not "new"; its
            # admission and batch say what happened.
            self.app_state.add_notification("check", f"Found {total_new} new chapter(s)")
            self.events.publish("notification_added", {})
        # No-news checks are silent — adding a "No new chapters found"
        # notification on every auto-check makes the sidebar bell badge
        # bounce back to "1" right after Mark all read.
        self.app_state.update_last_check(new_chapters=total_new)
        # Still nudge the sidebar so the "Synced just now" timestamp
        # refreshes even when there's nothing new.
        self.events.publish("check_complete_silent", {})
        # Tracker updates that are due go out after a library check.
        self.trackers.request_drain("check")

    def _on_tracker_sync_finished(self, data):
        """A tracker job ended: show what needs the user (see
        tracker_service.notices) and arm the retry timer. Runs on the Qt
        thread; the payload holds no secrets."""
        notes, toast = tracker_service.notices(data, self._tracker_seen)
        for ntype, message in notes:
            self.app_state.add_notification(ntype, message)
        if notes:
            self.events.publish("notification_added", {})
        if toast:
            try:
                from .components.toast import Toast
                page = self._stack.currentWidget()
                if page is not None:
                    Toast(page, toast, kind="warning")
            except Exception:
                pass
        delay = tracker_service.timer_delay(data, datetime.now().timestamp())
        if delay is None:
            self._tracker_timer.stop()
        else:
            self._tracker_timer.start(int(delay * 1000))

    def _on_tracker_accounts_changed(self, data):
        """A tracker was connected or disconnected in Settings. A new
        connection gets its own sign-in notice when it later needs one,
        and updates waiting for it go out (when auto-sync is on and
        something is due)."""
        if not isinstance(data, dict):
            return
        change = data.get("change")
        if change not in ("connected", "disconnected"):
            return  # a failed save changed no connection
        self._tracker_seen.discard(f"signin:{data.get('provider')}")
        if change == "connected":
            self.trackers.request_drain("connect")

    def _on_kindle_sent(self, data):
        # Issue #338: with delete-after-send on, say what happened to the
        # local copy. A copy that couldn't be deleted is a warning with
        # the reason behind Details; the chapter was still sent.
        local_copy = data.get("local_copy")
        if local_copy == "kept":
            # Title and chapter, like the send-failure notification: the
            # short prefix leaves no room for a long file name.
            label = f"{data.get('title', '')} Ch. {data.get('chapter', '')}"
            notify_error(self, f"Sent to Kindle; local copy not deleted: {label}",
                         data.get("delete_error") or "Unknown error",
                         ntype="warn")
            return
        message = f"Sent to Kindle: {data.get('path', '').split('/')[-1]}"
        if local_copy == "deleted":
            message += " — local copy deleted"
        self.app_state.add_notification("kindle", message)
        self.events.publish("notification_added", {})

    def _on_kindle_error(self, data):
        # The chapter is saved but the e-mail failed (SMTP, auth, size);
        # without this the failure was only in the log.
        task_id = data.get("task_id", "")
        title, _, chapter = task_id.rpartition(":")
        label = f"{title} Ch. {chapter}" if title else task_id
        error = data.get("error", "Unknown")
        notify_error(self, f"Not sent to Kindle: {label}", error)
        logger.error("Not sent to Kindle: %s: %s", label, error)

    def _on_kindle_skipped(self, data):
        # Issues #340, #362: Kindle doesn't accept the saved format (an
        # image folder, CBZ or ZIP). The chapter is still downloaded;
        # say why no book reaches the Kindle.
        reason = data.get("reason") or "Its format can't be sent to Kindle."
        self.app_state.add_notification(
            "warn",
            f"Not sent to Kindle: {data.get('title', '')} Ch. {data.get('chapter', '')} "
            f"— {reason} Choose PDF or EPUB in Settings to send to Kindle.",
        )
        self.events.publish("notification_added", {})

    # ---- First-launch source seeding ----

    # Sources that were curated back in after shipping disabled. Adding
    # a domain to DEFAULT_ENABLED_SOURCES only helps fresh installs:
    # everyone seeded on an earlier launch already has it written into
    # `sources.disabled`, so it stays unticked forever without a repair.
    # Asura Scans was skipped while its search was broken and curated
    # again once it was fixed (issue #177).
    _RECURATED_SOURCES = ("asurascans.com",)

    # Bump the suffix if another source ever needs the same treatment;
    # the old key stays set so an earlier repair never runs twice.
    _RECURATION_FLAG = "sources.recurated_asura"

    def _recurate_fixed_sources(self):
        """Drop newly re-curated sources from an existing config's
        `sources.disabled` list, once.

        Runs only for configs already marked `sources.first_run_seeded`
        — a fresh install gets the current curated set from seeding and
        needs no repair. Guarded by its own durable key so a user who
        deliberately unticks the source again keeps it unticked.
        """
        if self.config.get(self._RECURATION_FLAG):
            return

        if self.config.get("sources.first_run_seeded"):
            disabled = self.config.get("sources.disabled", []) or []
            kept = [d for d in disabled if d not in self._RECURATED_SOURCES]
            if len(kept) != len(disabled):
                self.config.set("sources.disabled", kept)

        # Set the flag even when there was nothing to remove, so the
        # repair is genuinely one-shot.
        self.config.set(self._RECURATION_FLAG, True)
        self.config.save()

    def _seed_default_sources_if_first_launch(self):
        """Pre-tick only the curated `DEFAULT_ENABLED_SOURCES` set on a
        fresh install.

        Without this, a brand-new user opens the app and every supported
        source is enabled — so the first multi-source search probes
        100+ sites and takes minutes. Seeding ships with a curated
        working subset enabled and leaves the long tail disabled but
        toggleable from the Sources tab.

        Guarded by `sources.first_run_seeded` so we ONLY run once,
        ever. Existing users with their own selection (or veteran
        users who liked the everything-on default) never get their
        config overwritten by a future re-launch. A `sources.disabled`
        list saved before the first launch is a selection too, so it
        is kept and only the flag is set.
        """
        if self.config.get("sources.first_run_seeded"):
            return
        if self.config.get("sources.disabled") is not None:
            self.config.set("sources.first_run_seeded", True)
            self.config.save()
            return
        try:
            from ..scrapers import (
                SCRAPERS, DEFAULT_ENABLED_SOURCES,
            )
            from ..scrapers.registry import TEMPLATE_SCRAPERS
        except Exception:
            # If anything goes wrong loading the curated list, just
            # mark seeded so we don't keep retrying forever — the
            # app stays in the "everything enabled" legacy mode.
            self.config.set("sources.first_run_seeded", True)
            self.config.save()
            return

        # We disable everything that isn't in DEFAULT_ENABLED_SOURCES,
        # but we also keep TEMPLATE single-manga sites enabled. Those
        # are excluded from the multi-source search sweep anyway and
        # users add them by URL — disabling them would only show
        # confusing red dots all over the Sources tab for sources
        # the user never sees in search.
        enabled = set(DEFAULT_ENABLED_SOURCES)
        template_domains = set(TEMPLATE_SCRAPERS.keys())
        disabled = sorted(
            d for d in SCRAPERS.keys()
            if d not in enabled and d not in template_domains
        )
        self.config.set("sources.disabled", disabled)
        self.config.set("sources.first_run_seeded", True)
        self.config.save()

    # ---- Auto-Check ----

    def _backfill_missing_covers(self):
        """Walk the library and try to populate covers for entries that
        don't have one yet, via the MangaDex fallback. One worker thread
        polls titles serially with a small sleep between requests so we
        don't hammer the API.

        Skips entries previously marked ``cover_lookup_failed`` so we
        don't re-query MangaDex on every launch for titles it doesn't
        carry. The flag clears on title rename (Detail → Edit).
        """
        if getattr(self, "_closing", False):
            return
        # Bail when offline — we'd just mark every title as failed,
        # which the on-recovery hook then has to clean up. The
        # `network_online` subscriber re-runs this when we come back.
        if hasattr(self, "network") and not self.network.is_online:
            return
        # MangaDex off in Sources or the lookup off in Settings (issue
        # #337): don't contact MangaDex and don't mark anything failed.
        from .cover_fallback import mangadex_fallback_allowed
        if not mangadex_fallback_allowed(self.config):
            return
        manga_list = self.config.get("manga", [])
        # Skip entries that have a cover OR that we already tried and missed.
        missing = [
            m for m in manga_list
            if not m.get("cover_url") and not m.get("cover_lookup_failed")
        ]
        if not missing:
            return

        titles = [m.get("title", "") for m in missing if m.get("title")]
        if not titles:
            return

        def _task():
            import time
            from .cover_fallback import fetch_mangadex_cover

            for t in titles:
                # Re-check per title: MangaDex may have been turned off
                # while this pass runs (issue #337). Stop without marking
                # the remaining titles failed. Closing stops it too.
                if (getattr(self, "_closing", False)
                        or not mangadex_fallback_allowed(self.config)):
                    return
                try:
                    cover = fetch_mangadex_cover(t)
                except Exception:
                    cover = None

                # Mutate + save under the config lock so we don't race
                # with the UI thread editing the same entry.
                def _mutate(entry, _cover=cover):
                    if _cover:
                        if entry.get("cover_url"):
                            return False  # someone else already filled it
                        entry["cover_url"] = _cover
                        entry.pop("cover_lookup_failed", None)
                        return True
                    # Negative result — remember so we don't re-query
                    # this title on every future launch.
                    entry["cover_lookup_failed"] = True
                    return True

                updated = self.config.update_manga(t, _mutate)
                if updated and cover:
                    # Tell the Library page to repaint — otherwise the new
                    # cover URL just sits in config until the user navigates
                    # away and back.
                    self.events.publish("library_updated", {"title": t})

                # Small throttle between API calls.
                time.sleep(1.0)

        self.worker.submit_task(_task)

    def _on_network_recovered(self):
        """Connectivity came back — silently retry the startup-time
        actions the user would otherwise have to trigger manually.

        Notifies the rest of the app via existing events so library /
        sources pages re-render.
        """
        if getattr(self, "_closing", False):
            return
        # Toast so the user knows the app picked up the recovery.
        try:
            from .components.toast import Toast
            page = self._stack.currentWidget() if hasattr(self, "_stack") else None
            if page is not None:
                Toast(page, "Back online", kind="success")
        except Exception:
            pass
        # Re-run the deferred startup actions.
        QTimer.singleShot(500, self._backfill_missing_covers)
        if self.config.get("gui.auto_check", True):
            QTimer.singleShot(800, self._auto_check)
        QTimer.singleShot(tracker_service.ONLINE_DELAY_MS,
                          lambda: self.trackers.request_drain("online"))

    def _auto_check(self):
        if getattr(self, "_closing", False):
            return
        # Network gate — the worker would also short-circuit, but
        # bailing here avoids advancing last_check and creating an
        # empty "0 new chapters" event.
        if hasattr(self, "network") and not self.network.is_online:
            return
        interval = self.config.get("gui.auto_check_interval", 3600)
        last_check = self.app_state.get("last_check")

        should_check = True
        if last_check:
            try:
                last_dt = datetime.fromisoformat(last_check)
                elapsed = (datetime.now() - last_dt).total_seconds()
                if elapsed < interval:
                    should_check = False
            except (ValueError, TypeError):
                pass

        if should_check:
            manga_list = self.config.get("manga", [])
            if manga_list:
                self.worker.check_updates(manga_list, self.app_state, self.config)

    def closeEvent(self, event):
        # A close asked for while this one runs (its question, a prompt
        # or the wait below run a nested event loop) is refused.
        if getattr(self, "_close_running", False):
            event.ignore()
            return
        self._close_running = True
        try:
            self._close_window(event)
        finally:
            self._close_running = False

    # Polls per round while looking for finished download requests.
    _CLOSE_POLLS = 20

    def _download_work(self) -> dict:
        """The download work to ask about, after handling every event
        already published: a download request whose listing has finished
        has queued its chapters by then, so they are counted."""
        counts = self.worker.download_counts()
        while True:
            before = counts["listing"]
            for _ in range(self._CLOSE_POLLS):
                if self.events.poll() < EventBus.POLL_CAP:
                    break
            counts = self.worker.download_counts()
            # Listings are added on this thread only: a handler that
            # added one during the polls keeps it counted.
            if counts["listing"] >= before:
                return counts

    def _owned_work_settled(self) -> bool:
        """No chapter and no counted job left (read first), then every
        event they published handled: a poll that handled fewer than its
        cap found the queue empty."""
        if sum(self.worker.owned_jobs()):
            return False
        return self.events.poll() < EventBus.POLL_CAP

    def _drain_owned_work(self):
        """Wait, without a way out, until downloads and counted jobs have
        ended and their events are handled.

        Normally the wait runs in the dialog's own event loop: the window
        and the dialog keep repainting and the poll timer keeps handling
        events. If that loop is ended from outside (for example by a quit
        request, which ends it), the wait goes on in a plain blocking loop
        on this thread instead: events are still handled, but nothing
        repaints and no Qt timer runs until the work has ended."""
        if self._owned_work_settled():
            return
        dialog = ClosingWaitDialog(self, self._owned_work_settled,
                                   self.worker.owned_jobs, closing_wait_text)
        dialog.exec()
        dialog.deleteLater()
        # The loop above can be ended from outside (the application
        # quitting): wait here then, without an event loop (blocking; no
        # repaint and no Qt timer until the work has ended).
        while not self._owned_work_settled():
            self.events.poll()
            time.sleep(0.05)

    def _close_window(self, event):
        # Download work is asked about first, before anything is saved or
        # stopped: keeping it (the default) leaves everything as it was.
        # A worker already shut down starts nothing more: nothing to keep.
        counts = self._download_work()
        if not counts["stopped"] and (counts["running"] or counts["waiting"]
                                      or counts["listing"]):
            if not ask_stop_downloads(self, close_downloads_text(counts)):
                event.ignore()
                return
        # Reader layout and option choices are written a moment after
        # the click (Config.save_later). Written here before anything is
        # stopped: when that fails the user is asked. Keeping MeManga open
        # (the default) leaves it open and working, and closing again
        # retries; closing without saving goes on with the close below,
        # without asking about the settings again.
        if not self.config.flush_pending():
            event.ignore()
            if not ask_close_without_saving(
                    self, "MeManga",
                    "Your latest reader settings could not be saved to "
                    f"{self.config.config_path}.\n\nMeManga stays open so "
                    "they are not lost. Check that the disk has space and "
                    "the folder can be written to, then close MeManga again "
                    "to retry.\n\nIf you close without saving, MeManga "
                    "closes now and those settings may be lost."):
                return
            event.accept()
        # Issue #106: closing the app doesn't route through show_page, so
        # the reader never gets its on_hide save point — ask the current
        # page to persist its reading position before the final flush.
        page = self._pages.get(self._current_page)
        if page is not None and hasattr(page, "save_reading_position"):
            page.save_reading_position()
        # The state is written here too, before anything is stopped: when
        # that fails or does not finish in time, the user is asked, as for
        # the settings above.
        state = self.app_state
        state_left_unsaved = False
        if not state.load_error and not state.flush_pending():
            event.ignore()
            if not ask_close_without_saving(
                    self, "MeManga",
                    "MeManga could not finish saving your latest library and "
                    f"reading changes to {state.state_path}: another task "
                    "was still using them, or the save failed.\n\nMeManga "
                    "stays open so they are not lost. Wait a moment, then "
                    "close MeManga again to retry. If this keeps happening, "
                    "check that the disk has space and the folder can be "
                    "written to.\n\nIf you close without saving, MeManga "
                    "closes now and those changes may be lost."):
                return
            event.accept()
            state_left_unsaved = True
        # From here the close goes on. Downloads stop: nothing new starts
        # and the waiting list is dropped. Running chapters and jobs that
        # may write the state or settings are waited for, with their
        # events handled, so the final save below keeps what they wrote.
        self._closing = True
        self.worker.stop_downloads()
        self._drain_owned_work()
        # No event is handled after this point.
        self._timer.stop()
        # Issue #389: stop the reader's page workers and finish a deferred
        # remove-after-read before the final flush records it.
        reader = self._pages.get("reader")
        if reader is not None:
            # Closing without saving the state moves no finished chapter
            # to the trash: its removal would be recorded only in the
            # state that could not be saved.
            reader.shutdown_page_loader(
                remove_finished=not state_left_unsaved)
            # Fullscreen ends after the saves and the shutdown (a refused
            # close above leaves it on and working). The relayout this
            # resize may start finds the loader closed: harmless.
            reader._leave_fullscreen()
        # Tracker work stops between series; a request still running after
        # the grace is abandoned with its daemon thread (its mark stays,
        # so the next start sends at most once). Completions marked from
        # here on are saved by the flush below.
        self._tracker_timer.stop()
        self.trackers.shutdown()
        # The final save, for what the close itself changed. No periodic
        # writer starts after it. Past this point the close always goes
        # on: a failure here is reported, and those last changes may be
        # lost (the state was saved moments earlier, above).
        self._flush_timer.stop()
        state = self.app_state
        if not state.load_error and not state.flush_pending():
            logger.error("The last changes could not be saved to %s",
                         state.state_path.name)
            if state_left_unsaved:
                # Asked above and chosen: nothing was saved since.
                text = ("Your latest library and reading changes could not "
                        f"be saved to {state.state_path}. MeManga closes "
                        "now, as you chose; those changes may be lost.")
            else:
                text = ("The last changes could not be saved to "
                        f"{state.state_path}. MeManga closes now; the "
                        "library and reading changes made before closing "
                        "were saved, but not those made while closing.")
                if self.config.reader_remove_after_read:
                    # The reader's shutdown above may have moved a
                    # finished chapter; its removal is in the unsaved
                    # part. Nothing is moved back.
                    text += (
                        " A finished chapter may already have been moved "
                        f"to the {trash.trash_name()} while closing "
                        "although that could not be recorded, so MeManga "
                        "may still list it as downloaded.")
            late = len(self._saved_while_closing)
            if late:
                # Their records were in the changes that were not saved.
                text += (f" {late} chapter(s) finished downloading while "
                         "closing; their files are saved, but that could "
                         "not be recorded, so MeManga may download them "
                         "again.")
            QMessageBox.warning(self, "MeManga", text)
        self.worker.shutdown()
        if hasattr(self, "network"):
            self.network.stop()
        super().closeEvent(event)
