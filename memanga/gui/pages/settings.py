"""
Settings page - Tabbed: General, Email, Trackers, Advanced, About.

Each tab's widgets are built by a mixin in ``settings_tabs``; this page
owns the shell (header, left-rail nav, sticky save bar) and the actions:
config save/reset/reload, email tests, scheduled checks, import/export,
cache and log actions, the About checks, and the tracker dialogs.

Tracker requests go to the app's tracker service and return a request
number; the service publishes only that number, and this page takes the
results and hands them to whoever registered the number (a dialog, or
the Trackers tab's status rows). A number nobody registered any more gets
its results taken and dropped.
"""

import json
import logging
import subprocess
import threading
import time
from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QScrollArea, QWidget, QFileDialog, QDialog,
)
from PySide6.QtCore import Qt, QObject, Signal, Slot
from .base import BasePage
from .settings_tabs import (SCHEDULING_UNAVAILABLE_TEXT, AboutTabMixin,
                            AdvancedTabMixin, EmailTabMixin, GeneralTabMixin,
                            SettingsFormMixin, TrackersTabMixin)
from .. import theme as T
from .. import tracker_service as TS
from .. import tracker_texts as TT
from ... import doctor
from ..components.error_details import detail_tooltip, notify_error, summarize_error
from ..components.toast import Toast
from .._subprocess import no_window_kwargs
from ...backup import (BackupVersionError, export_payload, validate_backup,
                       validate_tracker_fields)
from ...emailer import kindle_format_error
from ...cron import (ScheduleStatus, install_schedule, parse_schedule_time,
                     remove_schedule, schedule_status,
                     scheduled_checks_supported, source_checkout_root)

logger = logging.getLogger(__name__)


def _run_scheduler(argv, **kwargs):
    """Run a crontab/schtasks command for the shared scheduler service
    without flashing a console window from the windowed release exe."""
    return subprocess.run(argv, **kwargs, **no_window_kwargs())


def _kindle_format_toast_text(config):
    """Settings-saved notice when Send to Kindle is chosen with an output
    format Kindle doesn't accept (issue #362), else None. The settings
    are still saved: the format works for local downloads."""
    if config.delivery_mode != "email":
        return None
    reason = kindle_format_error(config.output_format)
    if not reason:
        return None
    return (f"{reason}\nChapters will be saved but not sent to Kindle;\n"
            "choose PDF or EPUB to send them.")


def _plaintext_password_toast_text(config_path) -> str:
    """Settings-saved notice when the app password went to config.yaml
    because no system keyring is usable (issue #247). Names the file,
    never the password."""
    return (
        "Settings saved. No system keyring is available, so the app\n"
        "password is stored in plain text in:\n"
        f"{config_path}\n"
        "Keep this file private: only your user account should be able\n"
        "to read it (on Linux and macOS: chmod 600)."
    )


class _EmailTestSignals(QObject):
    result = Signal(str, str, str)  # text, kind, full error (may be "")


class _AboutSignals(QObject):
    checked = Signal(object)  # doctor.about_checks() result


class SettingsPage(GeneralTabMixin, EmailTabMixin, TrackersTabMixin,
                   AdvancedTabMixin, AboutTabMixin, SettingsFormMixin, BasePage):
    """Tabbed settings: General, Email, Trackers, Advanced, About."""

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self._current_tab = "general"
        self._shown = False
        # Tracker requests: number -> receiver of its results.
        self._tracker_receivers = {}
        self._tracker_status_rid = None
        self._tracker_facts = None  # the latest status result's data
        self._tracker_summary = None  # counts per tracker, from the service
        self._tracker_sending_since = None
        self._tracker_save_problem = {}
        # Trackers whose save outlived its closed dialog: one toast later.
        self._tracker_toast_on_change = set()
        self._tracker_dialog = None
        # Sync requests whose dialog closed while they were applied: their
        # outcome is told in Notifications when they end.
        self._tracker_sync_closed = set()
        self._import_wait = None
        self._email_test_signals = _EmailTestSignals(self)
        self._email_test_signals.result.connect(self._set_email_test_result)
        self._about_signals = _AboutSignals(self)
        self._about_signals.checked.connect(self._set_about_checks)
        self._about_info = None  # filled on the first visit to About
        self._build()
        events = getattr(app, "events", None)
        if events is not None:
            events.subscribe(TS.EVENT_REQUEST, self._on_tracker_request)
            events.subscribe(TS.EVENT_ACCOUNTS_CHANGED,
                             self._on_tracker_accounts_changed)
            events.subscribe(TS.EVENT_IDLE, self._on_tracker_idle)
            events.subscribe(TS.EVENT_STARTED, self._on_tracker_sync_started)
            events.subscribe(TS.EVENT_FINISHED, self._on_tracker_sync_finished)

    def _build(self):
        from PySide6.QtWidgets import QFrame
        from ... import __version__

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Page header (matches all other pages) ──
        header_w = QWidget()
        h_layout = QVBoxLayout(header_w)
        h_layout.setContentsMargins(32, 24, 32, 18)
        h_layout.setSpacing(4)

        top_row = QHBoxLayout()
        title = QLabel("Settings")
        title.setProperty("role", "h1")
        top_row.addWidget(title)
        top_row.addStretch(1)

        reset_btn = QPushButton("  Reset to defaults")
        reset_btn.setProperty("variant", "ghost")
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_btn = reset_btn  # icon recoloured by _refresh_icons
        reset_btn.setToolTip("Reset all settings to defaults")
        reset_btn.clicked.connect(self._reset_to_defaults)
        top_row.addWidget(reset_btn)
        h_layout.addLayout(top_row)

        # The config file this window really uses: the platform folder,
        # --config-dir or $MEMANGA_CONFIG_DIR (issue #259).
        meta = QLabel(f"MeManga v{__version__}  ·  Config: {self.app.config.config_path}")
        meta.setProperty("role", "meta")
        meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._config_path_label = meta
        h_layout.addWidget(meta)
        root.addWidget(header_w)

        sep = QFrame()
        sep.setObjectName("page_header_divider")
        sep.setFrameShape(QFrame.Shape.NoFrame)
        sep.setFixedHeight(1)
        root.addWidget(sep)

        # ── Body: 2-col layout [200px left-rail nav] [1fr content] ──
        body_w = QWidget()
        body_l = QHBoxLayout(body_w)
        body_l.setContentsMargins(32, 20, 32, 20)
        body_l.setSpacing(24)
        root.addWidget(body_w, 1)

        # Left-rail nav (replaces the old horizontal tabs).
        nav_w = QWidget()
        nav_w.setFixedWidth(200)
        nav_l = QVBoxLayout(nav_w)
        nav_l.setContentsMargins(0, 0, 0, 0)
        nav_l.setSpacing(2)
        nav_l.setAlignment(Qt.AlignmentFlag.AlignTop)

        self._tab_buttons: dict[str, QPushButton] = {}
        self._tab_icons: dict[str, str] = {}
        nav_items = [
            ("general",  "General",        "settings"),
            ("email",    "Kindle / Email", "bell"),
            ("trackers", "Trackers",       "external"),
            ("advanced", "Advanced",       "refresh"),
            ("about",    "About",          "info"),
        ]
        for key, label, icon_name in nav_items:
            btn = QPushButton("  " + label)
            # Leading spaces pad the icon only (issue #394).
            btn.setAccessibleName(label)
            btn.setProperty("variant", "nav")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            # 42 px — same as the sidebar nav buttons. The nav QSS
            # variant now uses 8/12/13/12 padding to keep descenders
            # ('g' in "General"/"Settings", 'l' in "Kindle / Email")
            # from clipping on Windows; the button needs the full
            # height to honour the padding.
            btn.setFixedHeight(42)
            self._tab_icons[key] = icon_name
            from PySide6.QtCore import QSize
            btn.setIconSize(QSize(16, 16))
            btn.clicked.connect(lambda _, t=key: self._switch_tab(t))
            nav_l.addWidget(btn)
            self._tab_buttons[key] = btn
        body_l.addWidget(nav_w)

        # Right pane: scrollable card area
        right_w = QWidget()
        right_l = QVBoxLayout(right_w)
        right_l.setContentsMargins(0, 0, 0, 0)
        right_l.setSpacing(0)
        body_l.addWidget(right_w, 1)

        # ── General tab ──
        self._general_scroll = QScrollArea()
        self._general_scroll.setWidgetResizable(True)
        self._general_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        general_content = QWidget()
        self._general_layout = QVBoxLayout(general_content)
        self._general_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._general_layout.setSpacing(T.PAD_SM)
        self._general_scroll.setWidget(general_content)
        self._build_general()

        # ── Email tab ──
        self._email_scroll = QScrollArea()
        self._email_scroll.setWidgetResizable(True)
        self._email_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        email_content = QWidget()
        self._email_layout = QVBoxLayout(email_content)
        self._email_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._email_layout.setSpacing(T.PAD_SM)
        self._email_scroll.setWidget(email_content)
        self._build_email()

        # ── Trackers tab ──
        self._trackers_scroll = QScrollArea()
        self._trackers_scroll.setWidgetResizable(True)
        self._trackers_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # Not a Tab stop (issue #396); the app also does this for every
        # page scroll area.
        self._trackers_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        trackers_content = QWidget()
        self._trackers_layout = QVBoxLayout(trackers_content)
        self._trackers_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._trackers_layout.setSpacing(T.PAD_SM)
        self._trackers_scroll.setWidget(trackers_content)
        self._build_trackers()

        # ── Advanced tab ──
        self._advanced_scroll = QScrollArea()
        self._advanced_scroll.setWidgetResizable(True)
        self._advanced_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        advanced_content = QWidget()
        self._advanced_layout = QVBoxLayout(advanced_content)
        self._advanced_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._advanced_layout.setSpacing(T.PAD_SM)
        self._advanced_scroll.setWidget(advanced_content)
        self._build_advanced()

        # ── About tab ──
        self._about_scroll = QScrollArea()
        self._about_scroll.setWidgetResizable(True)
        self._about_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        about_content = QWidget()
        self._about_layout = QVBoxLayout(about_content)
        self._about_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._about_layout.setSpacing(T.PAD_SM)
        self._about_scroll.setWidget(about_content)
        self._build_about()

        # Add all tab scrolls into the right pane
        right_l.addWidget(self._general_scroll, 1)
        right_l.addWidget(self._email_scroll, 1)
        right_l.addWidget(self._trackers_scroll, 1)
        right_l.addWidget(self._advanced_scroll, 1)
        right_l.addWidget(self._about_scroll, 1)

        # Sticky save bar pinned to the bottom of the right pane — outside
        # every scroll area so it stays visible no matter how tall the
        # content is. Matches HTML spec settings.general.sticky_save_bar.
        from ..assets.icons import icon as _ic
        from PySide6.QtCore import QSize
        self._save_bar = QFrame()
        sb_l = QHBoxLayout(self._save_bar)
        sb_l.setContentsMargins(16, 12, 16, 12)
        sb_l.setSpacing(8)
        sb_l.addStretch(1)
        self._save_bar_btn = QPushButton("Save settings")
        self._save_bar_btn.setProperty("variant", "primary")
        self._save_bar_btn.setMinimumHeight(36)
        self._save_bar_btn.setMinimumWidth(170)
        self._save_bar_btn.setIcon(_ic("check", T.tokens()["accent.on_primary"], 14))
        self._save_bar_btn.setIconSize(QSize(14, 14))
        self._save_bar_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_bar_btn.clicked.connect(self._save)
        sb_l.addWidget(self._save_bar_btn)
        right_l.addWidget(self._save_bar)

        # Theme-reactive styling — without these subscriptions the
        # bar's bg + primary button kept their light/dark snapshot from
        # construct time and never refreshed.
        self._restyle_save_bar()
        T.on_theme_change(self._restyle_save_bar)
        self._refresh_icons()
        T.on_theme_change(self._refresh_icons)

        self._switch_tab("general")

    def _restyle_save_bar(self):
        """Re-apply theme-derived inline styles to the sticky save bar.

        Bar bg + border + primary button colors all read tokens fresh,
        so flipping themes from Settings → Appearance reaches them.
        """
        from ..assets.icons import icon as _ic
        if not hasattr(self, "_save_bar"):
            return
        toks = T.tokens()
        self._save_bar.setStyleSheet(
            f"QFrame {{"
            f"  background-color: {toks['surfaces.bg_0']};"
            f"  border-top: 1px solid {toks['surfaces.border']};"
            f"}}"
        )
        # Primary button — explicit stylesheet so frameless parents
        # (when the page is reparented) still render the accent fill.
        self._save_bar_btn.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {toks['accent.primary']};"
            f"  color: {toks['accent.on_primary']};"
            f"  border: 1px solid {toks['accent.primary']};"
            f"  border-radius: 6px;"
            f"  padding: 8px 18px;"
            f"  font-weight: 600;"
            f"}}"
            f"QPushButton:hover {{"
            f"  background-color: {toks['accent.primary_2']};"
            f"  border-color: {toks['accent.primary_2']};"
            f"}}"
            # Keyboard focus ring (issue #396), as for app primary buttons.
            f"QPushButton[focusVisible=\"true\"]:focus {{"
            f"  border: 2px solid {toks['text.t_1']};"
            f"  padding: 7px 17px;"
            f"}}"
        )
        # Re-render the icon at the new on-accent color too.
        self._save_bar_btn.setIcon(_ic("check", toks["accent.on_primary"], 14))

    def _refresh_icons(self):
        """Draw the header and tab-rail icons in the current theme's
        secondary text colour. Drawn once, they kept the colour of the
        theme the page was built in after a switch from this page."""
        from ..assets.icons import icon
        colour = T.tokens()["text.t_2"]
        self._reset_btn.setIcon(icon("refresh", colour, 14))
        for key, btn in self._tab_buttons.items():
            btn.setIcon(icon(self._tab_icons[key], colour, 16))

    def _switch_tab(self, tab_name):
        self._current_tab = tab_name

        self._general_scroll.setVisible(tab_name == "general")
        self._email_scroll.setVisible(tab_name == "email")
        self._trackers_scroll.setVisible(tab_name == "trackers")
        self._advanced_scroll.setVisible(tab_name == "advanced")
        self._about_scroll.setVisible(tab_name == "about")
        if tab_name == "trackers":
            # State facts at once; the keyring facts follow from the
            # tracker thread.
            self._refresh_trackers()
            self._request_tracker_status()
        if tab_name == "about":
            self._refresh_about_download_dir()
            if self._about_info is None:
                self._start_about_checks()

        for name, btn in self._tab_buttons.items():
            is_active = (name == tab_name)
            btn.setProperty("active", "true" if is_active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    # ── About checks ──

    def _start_about_checks(self):
        self._about_info = doctor.about_basics()
        self._refresh_about_rows()
        signals = self._about_signals

        def _check():
            try:
                result = doctor.about_checks()
            except Exception:
                result = {}
            try:
                signals.checked.emit(result)
            except RuntimeError:
                pass  # page already closed and deleted

        threading.Thread(target=_check, daemon=True,
                         name="settings-about-checks").start()

    @Slot(object)
    def _set_about_checks(self, result):
        if self._about_info is None:
            return
        self._about_info.update(result or {
            "keyring": {"backend": None},
            "browsers": {"status": "error"},
        })
        self._refresh_about_rows()
        self._copy_about_btn.setEnabled(True)

    # ── Diagnostics ──

    def _clear_cache(self):
        """Delete cached cover thumbnails and reset the in-memory cache."""
        from ..components.dialogs import ConfirmDialog

        def _do_clear():
            # Files and in-memory pixmaps go together, so stale entries
            # don't linger.
            try:
                removed = self.app.cover_cache.clear()
            except Exception:
                removed = 0
            Toast(self, f"Cleared {removed} cached file(s)", kind="success")
            self._refresh_cache_size()

        ConfirmDialog(
            self, title="Clear cache?",
            message="This removes all locally-cached cover thumbnails. They'll be re-fetched next time.",
            on_confirm=_do_clear,
        )

    def _install_browsers(self):
        """Download the Playwright browsers from Settings (issue #344):
        the first-run download can be skipped, and this is how it is
        done later. Uses the same progress dialog as the first run."""
        network = getattr(self.app, "network", None)
        if network is not None and not network.is_online:
            Toast(self, "You're offline — connect to install the browser "
                        "components.", kind="warn")
            return
        from ..components.firefox_install_dialog import FirefoxInstallDialog
        ok, _error = FirefoxInstallDialog(self.window()).run_install()
        if ok:
            self.app.browsers_installed = True
            if self.app.config.get("gui.browser_install_skipped"):
                # Installed now: the next launch checks as usual again.
                self.app.config.set("gui.browser_install_skipped", False)
                self.app.config.save()
            Toast(self, "Browser components installed", kind="success")
        # A failure is shown, with its log, by the dialog itself.
        self._refresh_browser_status()

    def _open_download_dir(self):
        """Open the download folder in the OS file manager."""
        from .._subprocess import open_in_file_manager
        # Creates the folder when the first download hasn't yet.
        if not open_in_file_manager(self.app.config.download_dir):
            Toast(self, "Couldn't open the download folder", kind="error")

    def _open_logs_folder(self):
        """Open the user config dir (where state.json + logs live) in the
        OS file manager.
        """
        from .._subprocess import open_in_file_manager
        path = self.app.config.config_dir
        if open_in_file_manager(path):
            Toast(self, f"Opened {path}", kind="info")
        else:
            Toast(self, "Couldn't open the logs folder", kind="error")

    # ── Actions ──

    def _validate_time(self, time_str):
        return parse_schedule_time(time_str) is not None

    def _save(self):
        cfg = self.app.config
        # The client IDs first: with one that fails its check nothing at
        # all is saved, and the typed value is shown nowhere else.
        tracker_values, tracker_problem = self._tracker_settings()
        if tracker_problem is not None:
            provider, sentence = tracker_problem
            self._tracker_save_problem[provider] = sentence
            self._switch_tab("trackers")
            self._tracker_ui[provider]["entry"].setFocus(
                Qt.FocusReason.OtherFocusReason)
            Toast(self, TT.SAVE_REFUSED, kind="error")
            return
        auto_sync_on = (tracker_values["trackers.auto_sync"]
                        and cfg.get("trackers.auto_sync", True) is False)
        for key, value in tracker_values.items():
            cfg.set(key, value)
        mode = "email" if self._radio_email.isChecked() else "local"
        cfg.set("delivery.mode", mode)
        if mode == "email":
            cfg.set("email.kindle_scope",
                    "all" if self._radio_scope_all.isChecked() else "selected")
        cfg.set("delivery.download_dir", self._dir_entry.text().strip())
        cfg.set("delivery.output_format", self._format_combo.currentText())
        cfg.set("mangadex.data_saver", self._mangadex_quality.currentData())
        cfg.set("delivery.delete_after_send", self._delete_after_check.isChecked())
        # Concurrent downloads (slider)
        if hasattr(self, "_concurrent_slider"):
            new_concurrent = int(self._concurrent_slider.value())
            cfg.set("gui.max_concurrent_downloads", new_concurrent)
            # Push the new value into the live worker pool so it takes
            # effect immediately, without a restart.
            try:
                self.app.worker._max_concurrent_downloads = new_concurrent
            except Exception:
                pass

        template = self._naming_entry.text().strip()
        if not template or ("{title}" not in template and "{chapter}" not in template):
            template = "{title} - Chapter {chapter}"
        cfg.set("delivery.naming_template", template)

        cfg.set("email.kindle_email", self._entry_kindle_email.text().strip())
        cfg.set("email.sender_email", self._entry_sender_email.text().strip())
        cfg.set("email.smtp_server", self._entry_smtp_server.text().strip())

        port_str = self._entry_smtp_port.text().strip()
        try:
            port = int(port_str)
            if not (1 <= port <= 65535):
                raise ValueError
            cfg.set("email.smtp_port", port)
        except ValueError:
            cfg.set("email.smtp_port", 587)

        pw = self._password_entry.text().strip()
        password_in_config = False
        if pw:
            from ...config import set_app_password
            password_in_config = set_app_password(cfg, pw) == "config"

        # Where scheduling is unsupported the controls are disabled and
        # may still show a value Remove has since cleared, so they never
        # write cron settings (issue #324).
        if scheduled_checks_supported():
            cron_time = self._cron_time.text().strip()
            if not self._validate_time(cron_time):
                cron_time = "06:00"
            cfg.set("cron.enabled", self._cron_check.isChecked())
            cfg.set("cron.time", cron_time)
        cfg.set(
            "delivery.post_processing.enabled",
            self._post_processing_check.isChecked(),
        )
        cfg.set(
            "delivery.post_processing.command",
            self._post_processing_command.text().strip(),
        )
        cfg.set(
            "delivery.post_processing.fail_on_error",
            self._post_processing_fail_check.isChecked(),
        )

        # Partial-chapter tolerance (issue #86)
        if hasattr(self, "_partial_check"):
            cfg.set("partial_chapters.enabled", self._partial_check.isChecked())
            cfg.set("partial_chapters.threshold_percent", int(self._partial_threshold.value()))

        # Reader prefetch (issue #107)
        if hasattr(self, "_prefetch_check"):
            cfg.set("gui.reader_prefetch_next", self._prefetch_check.isChecked())

        # Remove chapters after reading (issue #104)
        if hasattr(self, "_remove_after_read_check"):
            cfg.set(
                "reader.remove_after_read",
                self._remove_after_read_check.isChecked(),
            )

        # Network & Privacy (issue #337). The connectivity check takes
        # effect right away; turning it off clears any offline state.
        if hasattr(self, "_network_check"):
            network_check = self._network_check.isChecked()
            cfg.set("gui.network_check", network_check)
            network = getattr(self.app, "network", None)
            if network is not None:
                network.set_enabled(network_check)
        if hasattr(self, "_mangadex_cover_check"):
            cfg.set("gui.mangadex_cover_fallback",
                    self._mangadex_cover_check.isChecked())
        if hasattr(self, "_search_chapter_counts_check"):
            cfg.set("gui.search_chapter_counts",
                    self._search_chapter_counts_check.isChecked())

        # Cover cache limit (issue #404): applied to the live cache now.
        if hasattr(self, "_cache_limit"):
            limit_mb = int(self._cache_limit.value())
            cfg.set("gui.cover_cache_max_mb", limit_mb)
            try:
                self.app.cover_cache.set_disk_limit_mb(limit_mb)
            except Exception:
                logger.exception("Could not apply the cover cache limit")
            self._refresh_cache_size()

        cfg.save()
        self._refresh_trackers()
        if auto_sync_on and getattr(self.app, "trackers", None) is not None:
            # Updates that waited while auto-sync was off.
            self.app.trackers.request_drain("connect")
        kindle_notice = _kindle_format_toast_text(cfg)
        if password_in_config:
            # Issue #247: no keyring, so say where the password went.
            text = _plaintext_password_toast_text(cfg.config_path)
            if kindle_notice:
                text += "\n\n" + kindle_notice
            Toast(self, text, kind="warning", duration=10000)
        elif kindle_notice:
            Toast(self, "Settings saved.\n" + kindle_notice,
                  kind="warning", duration=10000)
        else:
            Toast(self, "Settings saved", kind="success")

    def _reset_to_defaults(self):
        cfg = self.app.config
        defaults = cfg._default_config()
        # A reset restores preferences, not the user's group block list.
        removed_groups = list(cfg.get("mangadex.removed_group_ids", []) or [])
        had_custom_hosts = bool(cfg.get("gui.network_check_hosts", []))
        for section in ("delivery", "email", "cron", "gui", "partial_chapters",
                        "reader", "mangadex"):
            cfg.set(section, defaults[section])
        cfg.set("mangadex.removed_group_ids", removed_groups)
        cfg.save()
        network = getattr(self.app, "network", None)
        if network is not None:
            network.set_enabled(bool(cfg.get("gui.network_check", True)))
        try:
            self.app.cover_cache.set_disk_limit_mb(
                cfg.get("gui.cover_cache_max_mb"))
        except Exception:
            logger.exception("Could not apply the cover cache limit")
        self._load_config_into_widgets()
        if had_custom_hosts:
            # Issue #337: say that the user's own probe hosts are gone.
            Toast(self, "Settings reset to defaults.\nYour connection-check "
                        "hosts were cleared; the built-in hosts are used "
                        "after a restart.", kind="success", duration=10000)
        else:
            Toast(self, "Settings reset to defaults", kind="success")

    def reload_from_config(self):
        """Show the saved settings again, dropping unsaved edits. For
        code that changed the config from outside this page."""
        self._load_config_into_widgets()

    def _load_config_into_widgets(self):
        cfg = self.app.config

        if cfg.delivery_mode == "email":
            self._radio_email.setChecked(True)
        else:
            self._radio_local.setChecked(True)
        self._load_kindle_scope()

        self._dir_entry.setText(str(cfg.download_dir))
        self._format_combo.setCurrentText(cfg.output_format)
        self._mangadex_quality.setCurrentIndex(
            1 if cfg.get("mangadex.data_saver", False) else 0)
        self._concurrent_slider.setValue(
            max(1, min(8, int(cfg.get("gui.max_concurrent_downloads", 2))))
        )
        delivery = cfg.delivery
        self._naming_entry.setText(delivery.naming_template)

        # str(): a hand-edited value of another type is shown so it can
        # be corrected here, and must not stop the page from opening.
        self._entry_kindle_email.setText(str(cfg.get("email.kindle_email", "")))
        self._entry_sender_email.setText(str(cfg.get("email.sender_email", "")))
        self._entry_smtp_server.setText(str(cfg.get("email.smtp_server", "smtp.gmail.com")))
        self._entry_smtp_port.setText(str(cfg.get("email.smtp_port", 587)))
        self._password_entry.clear()
        self._delete_after_check.setChecked(delivery.delete_after_send)

        self._cron_check.setChecked(cfg.cron_enabled)
        # str(): YAML reads an unquoted 7:30 as a number.
        self._cron_time.setText(str(cfg.get("cron.time", "06:00")))

        self._post_processing_check.setChecked(delivery.post_processing.enabled)
        self._post_processing_command.setText(delivery.post_processing.command)
        self._post_processing_fail_check.setChecked(
            delivery.post_processing.fail_on_error)
        self._refresh_post_processing_enabled()

        if hasattr(self, "_partial_check"):
            self._partial_check.setChecked(cfg.partial_enabled)
            self._partial_threshold.setValue(int(round(cfg.partial_threshold)))
            self._partial_threshold.setEnabled(self._partial_check.isChecked())

        if hasattr(self, "_prefetch_check"):
            self._prefetch_check.setChecked(cfg.reader_prefetch_enabled)

        if hasattr(self, "_remove_after_read_check"):
            self._remove_after_read_check.setChecked(
                cfg.reader_remove_after_read
            )

        if hasattr(self, "_network_check"):
            self._network_check.setChecked(
                bool(cfg.get("gui.network_check", True)))
        if hasattr(self, "_mangadex_cover_check"):
            self._mangadex_cover_check.setChecked(
                bool(cfg.get("gui.mangadex_cover_fallback", True)))
        if hasattr(self, "_search_chapter_counts_check"):
            self._search_chapter_counts_check.setChecked(
                bool(cfg.get("gui.search_chapter_counts", True)))
        if hasattr(self, "_network_hint"):
            self._network_hint.setText(self._network_hint_text())
        if hasattr(self, "_cache_limit"):
            from ..cache import disk_limit_mb
            self._cache_limit.setValue(
                disk_limit_mb(cfg.get("gui.cover_cache_max_mb")))
        self._refresh_browser_status()
        self._load_trackers_into_widgets()

        self._refresh_filename_preview()

    def _email_test_inputs(self, need_kindle: bool):
        """The typed settings for an email test as ``(kindle, sender,
        server, port, password, override)``, ``override`` being
        app_password_override()'s result; or None after showing what is
        missing."""
        self._test_label.setToolTip("")
        kindle = self._entry_kindle_email.text().strip()
        sender = self._entry_sender_email.text().strip()
        smtp_server = self._entry_smtp_server.text().strip()
        smtp_port = self._entry_smtp_port.text().strip()
        pw = self._password_entry.text().strip()

        if need_kindle and not kindle:
            self._show_test_status("Fill Kindle email", T.ERROR)
            return None
        if not sender or not smtp_server:
            self._show_test_status("Fill sender + server", T.ERROR)
            return None
        # Issue #247: test the password delivery will use. An injected
        # one wins over the typed field, as it does when sending.
        from ...config import (AppPasswordError, app_password_override,
                               get_app_password)
        try:
            override = app_password_override()
        except AppPasswordError as e:
            self._show_test_status("Password variable unusable", T.ERROR)
            self._test_label.setToolTip(str(e))
            return None
        if override:
            pw = override[1]
            self._test_label.setToolTip(
                f"{override[0]} is set, so it is used instead of the "
                "password field, as when sending.")
        elif not pw:
            pw = get_app_password(self.app.config)
        if not pw:
            self._show_test_status("No password", T.ERROR)
            return None

        # Issue #342: the password must not reach the error details.
        from ...output import register_secret
        register_secret(pw)
        return kindle, sender, smtp_server, smtp_port, pw, override

    def _run_email_test(self, action, success: str, success_detail: str = ""):
        """Run ``action()`` off the UI thread and report its outcome."""
        self._set_email_tests_enabled(False)

        def _test():
            from ...emailer import EmailAuthError, EmailTimeoutError
            try:
                action()
                self._email_test_signals.result.emit(
                    success, "success", success_detail)
            except EmailAuthError as e:
                self._email_test_signals.result.emit("Auth failed", "error", str(e))
            except EmailTimeoutError as e:
                self._email_test_signals.result.emit("Timed out", "error", str(e))
            except Exception as e:
                self._email_test_signals.result.emit(
                    f"Failed: {summarize_error(e, 40)}", "error", str(e))

        threading.Thread(target=_test, daemon=True).start()

    def _test_email(self):
        """Check Login: sign in to the SMTP server; nothing is sent."""
        self._show_test_status("Testing...", T.FG_MUTED)
        inputs = self._email_test_inputs(need_kindle=False)
        if inputs is None:
            return
        _, sender, smtp_server, smtp_port, pw, override = inputs
        if override:
            self._test_label.setText(f"Testing password from {override[0]}...")

        # Issue #361: the same bounded login as delivery and doctor.
        timeout = self.app.config.get("email.smtp_timeout")
        # Issue #366: "auto" picks implicit TLS for a typed port 465.
        smtp_tls = self.app.config.get("email.smtp_tls")

        def _login():
            from ...emailer import smtp_login
            smtp_login(sender, smtp_server, int(smtp_port), pw,
                       timeout=timeout, smtp_tls=smtp_tls)
        self._run_email_test(_login, "Signed in")

    def _send_test_email(self):
        """Send Test PDF (issue #365): email a tiny PDF to the typed
        Kindle address the way delivery sends chapters."""
        self._show_test_status("Sending test PDF...", T.FG_MUTED)
        inputs = self._email_test_inputs(need_kindle=True)
        if inputs is None:
            return
        kindle, sender, smtp_server, smtp_port, pw, override = inputs
        if override:
            self._test_label.setText(
                f"Sending test PDF with password from {override[0]}...")
        timeout = self.app.config.get("email.smtp_timeout")
        smtp_tls = self.app.config.get("email.smtp_tls")

        from ...emailer import TEST_DELIVERY_NOTE

        def _send():
            from ...emailer import send_test_document
            send_test_document(kindle, sender, smtp_server, int(smtp_port),
                               pw, timeout=timeout, smtp_tls=smtp_tls)
        self._run_email_test(_send, "Test PDF accepted; check your Kindle",
                             TEST_DELIVERY_NOTE)

    @Slot(str, str, str)
    def _set_email_test_result(self, text: str, kind: str, detail: str = ""):
        self._set_email_tests_enabled(True)
        color = T.SUCCESS if kind == "success" else T.ERROR
        self._show_test_status(text, color)
        if detail and kind == "success":
            # Issue #365: what acceptance means, also in Notifications.
            self._test_label.setToolTip(detail_tooltip(detail))
            notify_error(self.app, "Test PDF accepted by the mail server",
                         detail, ntype="kindle")
        elif detail:
            # Issue #342: the server's full reply, on hover and in
            # Notifications (keyboard and screen-reader reachable).
            self._test_label.setToolTip(detail_tooltip(detail))
            notify_error(self.app, "Email test failed", detail)
            logger.error("Email test failed: %s", detail)

    def _error_toast(self, prefix: str, error) -> None:
        """Issue #342: a short toast; the full error goes to Notifications
        and the (redacted) log."""
        notify_error(self.app, prefix, error)
        logger.error("%s: %s", prefix, error)
        Toast(self, f"{prefix}: {summarize_error(error, 40) or 'Unknown error'}"
                    " (details in Notifications)", kind="error")

    # ── Cron ──

    def _apply_scheduling_capability(self):
        """Turn off installing a scheduled check where this build cannot
        run one (issues #324, #336) and say why. Remove and Status stay
        available so a check set up by an earlier version can still be
        inspected and removed."""
        supported = scheduled_checks_supported()
        reason = "" if supported else SCHEDULING_UNAVAILABLE_TEXT
        for widget in (self._cron_check, self._cron_time,
                       self._cron_install_btn):
            widget.setEnabled(supported)
            widget.setToolTip(reason)
            widget.setAccessibleDescription(reason)
        self._cron_unavailable_hint.setVisible(not supported)

    def _install_cron(self):
        if not scheduled_checks_supported():
            Toast(self, "Scheduled checks need the command-line version",
                  kind="info")
            return
        cron_time = self._cron_time.text().strip()
        parsed = parse_schedule_time(cron_time)
        if parsed is None:
            Toast(self, "Invalid time", kind="error")
            return
        hour, minute = parsed

        # Issue #232: run the current interpreter and log to the config
        # root, never into the package install directory.
        result = install_schedule(
            hour, minute, runtime_dir=self.app.config.config_dir,
            config_dir=self._explicit_config_dir(),
            source_root=source_checkout_root(), runner=_run_scheduler)
        if result.status is ScheduleStatus.UNREADABLE:
            # Issue #231: never overwrite a crontab we could not read.
            self._unreadable_scheduler_toast(result)
            return
        if not result.ok:
            self._error_toast("Task setup failed" if result.windows
                              else "Cron setup failed", result.detail)
            return

        label = "Task" if result.windows else "Cron"
        try:
            self.app.config.set("cron.enabled", True)
            self.app.config.set("cron.time", cron_time)
            self.app.config.save()
        except Exception as e:
            # The scheduled check is already in place; only remembering
            # it in config.yaml failed, so say exactly that.
            self._error_toast(f"{label} installed, but its settings could "
                              "not be saved", e)
            return
        if result.unmanaged:
            Toast(self, "Cron set; an older MeManga cron line is still "
                  "there, remove it with crontab -e", kind="warning",
                  duration=6000)
        else:
            Toast(self, f"{label}: daily at {cron_time}", kind="success")

    def _unreadable_scheduler_toast(self, result):
        """Nothing was changed because the scheduler could not be read;
        the reason goes to Notifications (issue #342)."""
        what = "scheduled tasks" if result.windows else "crontab"
        self._error_toast(f"Could not read {what}; nothing changed",
                          result.detail)

    def _explicit_config_dir(self):
        """The --config-dir / $MEMANGA_CONFIG_DIR choice the window runs
        on, pinned into the scheduled check like `memanga cron install`
        does (issue #221); None keeps the default location."""
        return getattr(self.app, "explicit_config_dir", None)

    def _remove_cron(self):
        result = remove_schedule(runner=_run_scheduler)
        if result.status is ScheduleStatus.UNREADABLE:
            self._unreadable_scheduler_toast(result)
            return
        if result.status is ScheduleStatus.FAILED:
            self._error_toast("Task removal failed" if result.windows
                              else "Cron removal failed", result.detail)
            return
        if result.status is ScheduleStatus.NOT_FOUND:
            # Nothing MeManga owns was removed: keep config as-is,
            # like `memanga cron remove`.
            Toast(self, "No scheduled task found" if result.windows
                  else "No managed cron found", kind="info")
            return

        Toast(self, "Task removed" if result.windows else "Cron removed",
              kind="success")
        self.app.config.set("cron.enabled", False)
        self.app.config.save()
        if not scheduled_checks_supported():
            # The disabled checkbox cannot be unticked by hand; show the
            # removed state (issue #324).
            self._cron_check.setChecked(False)

    def _check_cron_status(self):
        result = schedule_status(runner=_run_scheduler)
        if result.status is ScheduleStatus.INSTALLED:
            text = "Task installed" if result.windows else "Cron installed"
            color = T.SUCCESS
        elif result.status is ScheduleStatus.NOT_FOUND:
            text = "No task found" if result.windows else "No cron found"
            color = T.WARNING
        else:
            text, color = "Check failed", T.ERROR
        if result.unmanaged:
            # Issue #231: lines MeManga does not manage may still run.
            text += "; unmanaged MeManga line found, edit with crontab -e"
            color = T.WARNING
        self._cron_status_label.setText(text)
        self._cron_status_label.setStyleSheet(f"font-size: {T.FONT_SIZE_XS}pt; color: {color};")

    # ── Import/Export ──

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export", "memanga_export.json", "JSON (*.json)"
        )
        if not path:
            return
        try:
            data = export_payload(self.app.config.get("manga", []),
                                  self.app.app_state.get("manga", {}))
            with open(path, "w") as f:
                json.dump(data, f, indent=2, default=str)
            Toast(self, f"Exported {len(data['manga'])} manga", kind="success")
        except Exception as e:
            self._error_toast("Export failed", e)

    def _import(self, replace=False):
        path, _ = QFileDialog.getOpenFileName(self, "Import", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r") as f:
                data = json.load(f)
            try:
                data = validate_backup(data)
            except BackupVersionError as exc:
                Toast(self, str(exc), kind="error")
                return
            manga_list = data.get("manga", [])
            if not isinstance(manga_list, list):
                Toast(self, "Invalid file", kind="error")
                return
            # Tracker links are checked and remote snapshots dropped
            # before anything is written.
            try:
                imported_state = validate_tracker_fields(
                    manga_list, data.get("state", {}))
            except BackupVersionError as exc:
                Toast(self, str(exc), kind="error")
                return
        except json.JSONDecodeError:
            Toast(self, "Invalid JSON", kind="error")
            return
        except Exception as e:
            self._error_toast("Import failed", e)
            return
        # The writes never interleave with tracker work (a drain or an
        # account save reads and writes the same series).
        self._with_trackers_paused(
            lambda: self._import_write(replace, manga_list, imported_state))

    def _import_write(self, replace, manga_list, imported_state):
        try:
            if replace:
                self.app.config.set("manga", manga_list)
                self.app.config.save()
                self.app.app_state.set("manga", imported_state)
                Toast(self, f"Replaced with {len(manga_list)} manga", kind="success")
            else:
                existing = self.app.config.get("manga", [])
                existing_titles = {
                    m.get("title", "").lower(): m.get("title", "")
                    for m in existing
                }
                state_title_aliases = {}
                added = 0
                for m in manga_list:
                    title = m.get("title", "")
                    title_key = title.lower()
                    existing_title = existing_titles.get(title_key)
                    if existing_title is not None:
                        if title != existing_title:
                            state_title_aliases[title] = existing_title
                        continue
                    existing.append(m)
                    existing_titles[title_key] = title
                    added += 1
                self.app.config.set("manga", existing)
                self.app.config.save()
                self.app.app_state.merge_missing_manga_state(
                    imported_state,
                    merge_existing_downloaded=True,
                    title_aliases=state_title_aliases,
                )
                Toast(self, f"Imported {added} manga", kind="success")
        except Exception as e:
            self._error_toast("Import failed", e)

    def _with_trackers_paused(self, write):
        """Run ``write`` while no tracker job runs, never blocking the Qt
        thread: at once when the tracker thread is idle, else after the
        running job ends (a modal wait with Cancel keeps the user out of
        the reader meanwhile)."""
        service = getattr(self.app, "trackers", None)
        if service is None:
            write()
            return
        if service.pause():
            try:
                write()
            finally:
                service.resume()
            return
        from ..components.tracker_dialogs import TrackerWaitDialog
        dialog = TrackerWaitDialog(self)
        self._import_wait = (dialog, write)
        dialog.finished.connect(self._on_import_wait_finished)
        dialog.open()

    def _on_tracker_idle(self, _data=None):
        wait = self._import_wait
        if wait is not None:
            wait[0].accept()

    def _on_import_wait_finished(self, code):
        wait, self._import_wait = self._import_wait, None
        service = getattr(self.app, "trackers", None)
        try:
            if wait is not None and code == QDialog.DialogCode.Accepted.value:
                wait[1]()
            elif wait is not None:
                Toast(self, TT.IMPORT_CANCELLED, kind="info")
        finally:
            if service is not None:
                service.resume()

    # ── Trackers ──

    def on_show(self, **kwargs):
        self._shown = True
        if self._current_tab == "trackers":
            self._refresh_trackers()
            self._request_tracker_status()

    def on_hide(self):
        self._shown = False

    def register_tracker_request(self, rid, receiver):
        self._tracker_receivers[rid] = receiver

    def unregister_tracker_request(self, rid):
        self._tracker_receivers.pop(rid, None)

    def _on_tracker_request(self, data):
        """Take the results of one request and hand them to its
        receiver; with none registered they are dropped."""
        service = getattr(self.app, "trackers", None)
        rid = data.get("request") if isinstance(data, dict) else None
        if service is None or not isinstance(rid, int):
            return
        for result in service.take(rid):
            receiver = self._tracker_receivers.get(rid)
            if receiver is None:
                return
            receiver(result)

    def _request_tracker_status(self):
        service = getattr(self.app, "trackers", None)
        if service is None:
            return
        old = self._tracker_status_rid
        rid = service.request_status()
        if old is not None and old != rid:
            # Only the latest request's answer is applied.
            self.unregister_tracker_request(old)
        self._tracker_status_rid = rid
        self.register_tracker_request(rid, self._on_tracker_status)

    def _on_tracker_status(self, result):
        self.unregister_tracker_request(result.request)
        if result.request != self._tracker_status_rid:
            return
        self._tracker_status_rid = None
        if result.step == TS.STEP_STATUS:
            self._tracker_facts = result.data
            summary = result.data.get("summary")
            if isinstance(summary, dict):
                self._tracker_summary = summary
        self._refresh_trackers()

    def _tracker_tab_shown(self):
        return self._shown and self._current_tab == "trackers"

    def _on_tracker_accounts_changed(self, data):
        provider = data.get("provider") if isinstance(data, dict) else None
        # The keyring facts were for the old connection.
        self._tracker_facts = None
        if provider in self._tracker_toast_on_change:
            # The dialog closed while its save ran: say how it ended.
            self._tracker_toast_on_change.discard(provider)
            if data.get("change") == "failed":
                Toast(self, TT.failed_save_toast(data), kind="error")
            else:
                Toast(self, TT.changed_toast(provider, data.get("change")),
                      kind="success")
        self._refresh_trackers()
        if self._current_tab == "trackers":
            self._request_tracker_status()

    def _on_tracker_sync_started(self, _data=None):
        self._tracker_sending_since = time.time()
        self._refresh_trackers()

    def _on_tracker_sync_finished(self, data):
        self._tracker_sending_since = None
        summary = data.get("summary") if isinstance(data, dict) else None
        if isinstance(summary, dict) and summary:
            self._tracker_summary = summary
        if (isinstance(data, dict) and data.get("reason") == TS.KIND_SYNC
                and data.get("request") in self._tracker_sync_closed):
            # Its dialog was closed during the apply: the outcome is never
            # lost, it goes to Notifications.
            self._tracker_sync_closed.discard(data.get("request"))
            ntype, text, toast = TS.sync_closed_notice(data)
            self.app.app_state.add_notification(ntype, text)
            self.app.events.publish("notification_added", {})
            Toast(self, toast, kind="info")
        self._refresh_trackers()
        if self._tracker_tab_shown():
            self._request_tracker_status()

    def _on_tracker_dialog_closed(self, provider, save_pending):
        self._tracker_dialog = None
        if save_pending:
            self._tracker_toast_on_change.add(provider)
        self._refresh_trackers()

    def _open_tracker_connect(self, provider):
        service = getattr(self.app, "trackers", None)
        if service is None or self._tracker_dialog is not None:
            return
        from ..components.tracker_dialogs import TrackerConnectDialog
        client_id = self.app.config.get(f"trackers.{provider}.client_id", "")
        dialog = TrackerConnectDialog(
            self, provider=provider, service=service,
            client_id=client_id if isinstance(client_id, str) else "",
            register=self.register_tracker_request,
            unregister=self.unregister_tracker_request,
            on_closed=self._on_tracker_dialog_closed)
        self._tracker_dialog = dialog
        dialog.open()

    def _open_tracker_sync(self):
        service = getattr(self.app, "trackers", None)
        if service is None or self._tracker_dialog is not None:
            return
        state = self.app.app_state
        providers = [p for p in TT.PROVIDERS if state.trackers.get_account(p)]
        if not providers:
            return
        from ..components.tracker_dialogs import TrackerSyncDialog
        dialog = TrackerSyncDialog(
            self, service=service, providers=providers,
            register=self.register_tracker_request,
            unregister=self.unregister_tracker_request,
            get_block=state.trackers.get_account,
            on_closed=self._on_sync_dialog_closed)
        self._tracker_dialog = dialog
        self._refresh_trackers()
        dialog.open()

    def _open_tracker_import(self):
        service = getattr(self.app, "trackers", None)
        if service is None or self._tracker_dialog is not None:
            return
        state = self.app.app_state
        providers = [p for p in TT.PROVIDERS if state.trackers.get_account(p)]
        if not providers:
            return
        from ..components.tracker_import_dialog import TrackerImportDialog
        app = self.app

        def sources():
            from ...search import compute_search_sources
            return compute_search_sources(app.config)

        def online():
            network = getattr(app, "network", None)
            return network is None or bool(network.is_online)

        dialog = TrackerImportDialog(
            self, service=service, providers=providers,
            register=self.register_tracker_request,
            unregister=self.unregister_tracker_request,
            worker=app.worker, events=app.events, get_sources=sources,
            is_online=online, get_config=lambda: app.config,
            get_state=lambda: app.app_state,
            on_closed=self._on_import_dialog_closed)
        self._tracker_dialog = dialog
        self._refresh_trackers()
        dialog.open()

    def _on_import_dialog_closed(self):
        self._tracker_dialog = None
        # The counts may have changed: ask for them again.
        self._tracker_facts = None
        self._refresh_trackers()
        self._request_tracker_status()

    def _on_sync_dialog_closed(self, pending_rid):
        self._tracker_dialog = None
        if pending_rid is not None:
            self._tracker_sync_closed.add(pending_rid)
        # The counts may have changed: ask for them again.
        self._tracker_facts = None
        self._refresh_trackers()
        self._request_tracker_status()

    def _open_tracker_disconnect(self, provider):
        service = getattr(self.app, "trackers", None)
        block = self.app.app_state.trackers.get_account(provider)
        if service is None or block is None or self._tracker_dialog is not None:
            return
        from ...trackers.model import manga_bindings
        from ..components.tracker_dialogs import TrackerDisconnectDialog
        links = sum(1 for m in self.app.config.get("manga", []) or []
                    if isinstance(m, dict) and provider in manga_bindings(m))
        dialog = TrackerDisconnectDialog(
            self, provider=provider, service=service,
            name=(block.get("account") or {}).get("name"), links=links,
            register=self.register_tracker_request,
            unregister=self.unregister_tracker_request,
            on_closed=self._on_tracker_dialog_closed)
        self._tracker_dialog = dialog
        dialog.open()
