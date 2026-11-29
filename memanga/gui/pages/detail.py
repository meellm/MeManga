"""
Detail page - Manga info, edit, chapters, download from chapter, and actions.
"""

import html
from pathlib import Path
from urllib.parse import urlparse
from PySide6.QtWidgets import (
    QApplication, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QScrollArea, QWidget, QComboBox, QCheckBox, QLineEdit, QLayout,
)
from PySide6.QtCore import Qt, QSize, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence
from ...chapters import format_chapter_value
from .base import BasePage
from .. import theme as T
from .. import tracker_texts as TT
from ..tracker_detail import WAITING, is_auto, pair_view, pair_views, progress_facts
from ..components.toast import Toast
from ..components.dialogs import InputDialog
from ..components.remove_manga_modal import (RemoveMangaModal, remove_manga,
                                              removed_message)
from ..components.error_details import detail_tooltip
from ..components.flow import FlowFrame
from ..components.search_result import ElideLabel
from ..components.wrapping_label import WrappingLabel

# Chapter rows built per pass of the event loop. A list up to this long
# is built in one go, as before; a longer one shows its first rows at
# once and fills in the rest without holding the window.
CHAPTER_ROWS_PER_BATCH = 150

# Hero cover size, in device-independent pixels.
_COVER_SIZE = (220, 330)


class DetailPage(BasePage):
    """Manga detail view with info, edit, chapters, and actions."""

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self._manga = None
        self._editing = False
        # Container for the merged chapter list — rebuilt independently of the
        # rest of the page when a single download completes.
        self._chapters_container = None
        # Hero "Downloaded: N chapters" line, refreshed in place when the
        # reader removes a chapter after reading (issue #389).
        self._stats_label = None
        # task_ids of in-flight per-chapter Download buttons → button widget,
        # so we can flip them to "Read" when their download completes.
        self._pending_downloads: dict = {}
        # (title, chapter) pairs being sent to Kindle again (issue #360).
        self._sending: set = set()
        # Chapter filter state (HTML chip row: All/Downloaded/Not downloaded/Unread)
        self._chapter_filter = "all"
        self._chapter_chips: dict = {}
        self._chapter_sort = "Newest first"
        # Chapter list bookkeeping: row widget per chapter number, the
        # numbers of a long list still to be built, and a counter that
        # tells a queued batch its list has been replaced.
        self._chapter_rows: dict = {}
        self._rows_to_build: list = []
        self._row_build_gen = 0
        self._chapter_list_layout = None
        self._chapters_summary = None
        self._first_chapter_row = None
        # One rebuild for a burst of finished downloads.
        self._chapter_refresh_pending = False
        # The Trackers block (made again at each rebuild, refreshed in
        # place between rebuilds), the hero lines it shares facts with,
        # and the dialogs opened from the page, kept until they close.
        self._tracker_block = None
        self._mode_hint = None
        self._choose_source_btn = None
        self._edit_btn = None
        self._tracker_dialog = None
        self._chooser = None
        self._focus_after_chooser = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        # The rows wrap to fit; should something still be wider than the
        # window, it scrolls sideways instead of being cut off unseen.
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        root.addWidget(self._scroll)

        self._scroll_content = QWidget()
        self._layout = QVBoxLayout(self._scroll_content)
        self._layout.setContentsMargins(T.PAD_XL, T.PAD_LG, T.PAD_XL, T.PAD_XL)
        self._layout.setSpacing(0)
        # The chapter list grows in batches after the page is shown. Under
        # the default constraint each nested layout lays its rows out in
        # its widget's old, smaller size and only then asks its parent for
        # more room, one event-loop pass per level, so rows were squashed
        # until the scroll area caught up. With SetMinimumSize a layout
        # first raises its widget's minimum (which resizes the widget at
        # once) and the scroll area sees the content resize directly; see
        # "Size Hints and Layouts" in the QScrollArea documentation.
        self._layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self._scroll.setWidget(self._scroll_content)

        # Alt+Left (Cmd+[ on macOS) → back to Library, like the
        # "‹ Library" button (issue #396).
        self.add_shortcut(QKeySequence.StandardKey.Back,
                          lambda: self.app.show_page("library"))

        # Refresh the chapter list when a single download completes for the
        # currently displayed manga (manual-mode per-chapter Download flow).
        self.app.events.subscribe("download_complete", self._on_any_download_complete)
        # Also refresh after a check completes — newly discovered chapters
        # surface as Download rows immediately, no navigation needed.
        self.app.events.subscribe("check_complete", self._on_any_check_complete)
        # A chapter sent to Kindle again leaves (or stays on) the list.
        self.app.events.subscribe("kindle_resend_done", self._on_kindle_resend_done)
        # Issue #389: remove-after-read can finish while this page is
        # already showing — the row flips back to Download in place.
        self.app.events.subscribe("chapter_removed", self._on_chapter_removed)
        # The hero cover can still be downloading when the page opens.
        self.app.events.subscribe("cover_loaded", self._on_cover_loaded)
        # What is stored about the trackers changed (a link, an import, a
        # sync, a connection): the block and the hero lines are read
        # again in place. Nothing here asks a tracker or queues a job.
        from ..tracker_service import EVENT_ACCOUNTS_CHANGED, EVENT_FINISHED
        for event in ("library_updated", EVENT_FINISHED, EVENT_ACCOUNTS_CHANGED):
            self.app.events.subscribe(event, self._on_tracker_facts_changed)

    def on_show(self, **kwargs):
        manga = kwargs.get("manga")
        if manga:
            self._manga = manga
        self._editing = False
        if self._manga:
            self._rebuild()

    def _get_source_display(self, manga):
        """Extract primary and backup source domains from manga config."""
        sources = manga.get("sources", [])
        if sources:
            primary = sources[0].get("source", sources[0].get("url", ""))
            backup = sources[1].get("source", "") if len(sources) > 1 else ""
            primary_url = sources[0].get("url", "")
            backup_url = sources[1].get("url", "") if len(sources) > 1 else ""
        else:
            primary = manga.get("source", "")
            primary_url = manga.get("url", "")
            backup = ""
            backup_url = ""
        return primary, primary_url, backup, backup_url

    def _clear_layout(self):
        # Widgets are hidden before deleteLater: until control returns to
        # the event loop they would otherwise stay on screen and
        # focusable, overlapping their replacements (issue #396).
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.deleteLater()
            elif item.layout():
                self._clear_child_layout(item.layout())

    def _clear_child_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.deleteLater()
            elif item.layout():
                self._clear_child_layout(item.layout())

    def _entry_now(self):
        """This series' entry in the library as it is now, or None. A
        tracker link or an import replaces the library's entries with
        copies, so the dict this page holds may be an old one."""
        title = (self._manga or {}).get("title")
        for entry in self.app.config.get("manga", []) or []:
            if isinstance(entry, dict) and entry.get("title") == title:
                return entry
        return None

    def _rebuild(self):
        self._clear_layout()
        current = self._entry_now()
        if current is not None:
            self._manga = current
        self._tracker_block = None
        self._choose_source_btn = None

        manga = self._manga
        title = manga.get("title", "Unknown")
        state_data = self.app.app_state.get_manga_state(title)
        primary, primary_url, backup, backup_url = self._get_source_display(manga)

        # ── Back button (matches HTML "< Library" ghost) ──
        back_row = QHBoxLayout()
        back_btn = QPushButton("‹  Library")
        back_btn.setProperty("variant", "ghost")
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.clicked.connect(lambda: self.app.show_page("library"))
        back_row.addWidget(back_btn)
        back_row.addStretch(1)
        self._layout.addLayout(back_row)
        self._layout.addSpacing(T.PAD_MD)

        # ── Main row: cover left + info right (matches HTML spec.screens.manga_detail.hero)
        main_row = QHBoxLayout()
        main_row.setSpacing(28)

        # Cover — 220x330 per spec
        cover_url = manga.get("cover_url")
        cover_pixmap = self.app.cover_cache.get_cover(cover_url, size=_COVER_SIZE)
        cover_label = QLabel()
        cover_label.setFixedSize(*_COVER_SIZE)
        # Already at this size, and at the screen's pixel density.
        cover_label.setPixmap(cover_pixmap)
        self._cover_label = cover_label
        cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cover_label.setStyleSheet(
            f"border-radius: 8px; border: 1px solid {T.tokens()['surfaces.border']};"
            f"background-color: {T.tokens()['surfaces.bg_2']};"
        )
        main_row.addWidget(cover_label, alignment=Qt.AlignmentFlag.AlignTop)

        # Info column
        info_layout = QVBoxLayout()
        info_layout.setSpacing(6)
        info_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # "By Author" line above title — matches HTML
        author = manga.get("author", "")
        if author:
            # The author comes from a source site: escaped, so it can't
            # add markup of its own to this rich-text label.
            by_label = QLabel(f"By  <span style='color:{T.tokens()['text.t_1']};font-weight:500'>{html.escape(str(author))}</span>")
            by_label.setProperty("role", "t2")
            by_label.setStyleSheet(f"color: {T.tokens()['text.t_2']}; font-size: 12pt;")
            info_layout.addWidget(by_label)

        # Title — use the new detail_title typography role.
        # Wrapped titles report their height (see WrappingLabel): the
        # column is top-aligned, and a title of two lines otherwise took
        # its second line out of the controls card.
        title_label = WrappingLabel(title)
        # Titles come from source sites; show them literally.
        title_label.setTextFormat(Qt.TextFormat.PlainText)
        title_label.setProperty("role", "detail_title")
        info_layout.addWidget(title_label)
        info_layout.addSpacing(6)

        # Source pill row (green dot + name) + URL link in mono
        src_row = QHBoxLayout()
        src_row.setSpacing(8)
        src_row.setContentsMargins(0, 0, 0, 0)
        if primary:
            pill = QLabel(f"●  {primary}")
            accent = T.tokens()["accent.primary"]
            soft = T.tokens()["accent.soft_10"]
            pill.setStyleSheet(
                f"background-color: {soft}; color: {accent};"
                f"padding: 4px 10px; border-radius: 999px;"
                f"font-size: 11pt; font-weight: 500;"
            )
            src_row.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            from ...downloader.sources import manga_has_source
            if not manga_has_source(manga):
                no_source = QLabel("No source")
                no_source.setProperty("role", "hint")
                src_row.addWidget(no_source, 0, Qt.AlignmentFlag.AlignVCenter)
                # Its text and names are set once the hero has its parent.
                choose = QPushButton()
                choose.setProperty("size", "sm")
                choose.setCursor(Qt.CursorShape.PointingHandCursor)
                choose.clicked.connect(self._choose_source)
                src_row.addWidget(choose, 0, Qt.AlignmentFlag.AlignVCenter)
                self._choose_source_btn = choose

        if primary_url:
            # Elided to the room left, full URL in the tooltip and the
            # accessible text: a long source URL (often 70+ characters)
            # would otherwise set the width of the whole page.
            url_lbl = ElideLabel(primary_url)
            url_lbl.setProperty("role", "mono_meta")
            url_lbl.setStyleSheet(
                f"font-family: 'Geist Mono', monospace; color: {T.tokens()['text.t_3']};"
                f"font-size: 10pt;"
            )
            # Takes the rest of the row (its text stays left-aligned), so
            # it is only shortened when the row really is too narrow.
            src_row.addWidget(url_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        else:
            src_row.addStretch(1)
        info_layout.addLayout(src_row)

        if backup:
            backup_row = QHBoxLayout()
            backup_row.setSpacing(8)
            bpill = QLabel(f"●  {backup}")
            warn = T.tokens()["status.warn"]
            wsoft = T.tokens()["status.warn_soft"]
            bpill.setStyleSheet(
                f"background-color: {wsoft}; color: {warn};"
                f"padding: 3px 9px; border-radius: 999px; font-size: 10pt;"
            )
            backup_row.addWidget(bpill, 0, Qt.AlignmentFlag.AlignVCenter)
            backup_row.addWidget(QLabel("backup"), 0, Qt.AlignmentFlag.AlignVCenter)
            delay = manga.get("fallback_delay_days", 2)
            delay_lbl = QLabel(f"· {delay}-day fallback")
            delay_lbl.setProperty("role", "hint")
            backup_row.addWidget(delay_lbl)
            backup_row.addStretch(1)
            info_layout.addLayout(backup_row)

        info_layout.addSpacing(12)

        # ── Controls card (matches HTML spec.screens.manga_detail.controls_card)
        # Two left-aligned columns inside a bg_1 card. Each column has a
        # tiny uppercase label sitting directly above its dropdown — the
        # dropdown sizes to a natural width instead of stretching to the
        # full column, which had been making the layout look "ugly" with
        # huge empty space around "Reading" / "Manual".
        # The columns wrap onto another line when the info column is
        # narrower than all three (it is at the default window size);
        # in one line they could not shrink and were cut off on the right.
        controls_card = FlowFrame(h_spacing=28, v_spacing=12)
        controls_card.setProperty("role", "card")
        controls_card.flow().setContentsMargins(16, 12, 16, 12)
        self._controls_card = controls_card

        from ..components.status_dropdown import StatusDropdown
        from ..components.mode_dropdown import ModeDropdown
        from ..components.layout_dropdown import LayoutDropdown

        def _control_column(label_text: str, widget: QWidget) -> QWidget:
            column = QWidget()
            col = QVBoxLayout(column)
            col.setSpacing(6)
            col.setContentsMargins(0, 0, 0, 0)
            lbl = QLabel(label_text)
            lbl.setProperty("role", "section")
            col.addWidget(lbl, 0, Qt.AlignmentFlag.AlignLeft)
            # Cap dropdown width so it doesn't float in a sea of whitespace.
            widget.setMaximumWidth(200)
            widget.setMinimumWidth(160)
            col.addWidget(widget, 0, Qt.AlignmentFlag.AlignLeft)
            return column

        self._status_combo = StatusDropdown(initial=manga.get("status", "reading"))
        self._status_combo.value_changed.connect(self._on_status_change)
        controls_card.addWidget(_control_column("STATUS", self._status_combo))

        current_mode = manga.get("mode", "auto")
        self._mode_combo = ModeDropdown(initial=current_mode)
        self._mode_combo.value_changed.connect(self._on_mode_change)
        controls_card.addWidget(_control_column("MODE", self._mode_combo))

        # Reader layout (issue #32) — same fallback chain the reader
        # uses: per-manga value, then the global default, then the
        # legacy dual-page boolean (issue #24).
        current_layout = (
            manga.get("reader_mode")
            or self.app.config.get("gui.reader_view_mode")
            or ("double" if self.app.config.get("gui.reader_dual_page", False)
                else "continuous")
        )
        self._layout_combo = LayoutDropdown(initial=current_layout)
        self._layout_combo.value_changed.connect(self._on_layout_change)
        controls_card.addWidget(
            _control_column("READER LAYOUT", self._layout_combo))

        info_layout.addWidget(controls_card)

        # Mode hint label (below controls card); its text says what the
        # next check downloads, and is set once the hero has its parent.
        mode_hint = WrappingLabel()
        mode_hint.setProperty("role", "hint")
        self._mode_hint = mode_hint
        info_layout.addWidget(mode_hint)

        # Kindle toggle (below controls card)
        from ...email_settings import kindle_scope, manga_sends_to_kindle
        global_email_on = (self.app.config.delivery_mode == "email" and self.app.config.email_enabled)
        # Issue #345: a manga without its own choice follows the
        # Settings choice of which manga to send.
        manga_kindle = manga_sends_to_kindle(manga, kindle_scope(self.app.config))
        # The hint moves under the check box when the two do not fit on
        # one line, instead of widening the page past a narrow window.
        kindle_row = FlowFrame(h_spacing=T.PAD_SM, v_spacing=2)
        kindle_row.flow().setContentsMargins(0, 0, 0, 0)
        self._kindle_row = kindle_row
        self._kindle_check = QCheckBox("Send to Kindle after download")
        self._kindle_check.setChecked(bool(manga_kindle and global_email_on))
        self._kindle_check.stateChanged.connect(self._on_kindle_toggle)
        kindle_row.addWidget(self._kindle_check)
        if not global_email_on:
            self._kindle_check.setEnabled(False)
            hint = QLabel("— enable email in Settings first")
            hint.setProperty("role", "hint")
            kindle_row.addWidget(hint)
        info_layout.addWidget(kindle_row)

        info_layout.addSpacing(12)

        # Stats (text set with the mode hint, below)
        stats_label = WrappingLabel()
        stats_label.setStyleSheet(f"font-size: {T.FONT_SIZE_SM}pt; color: {T.FG_SECONDARY};")
        info_layout.addWidget(stats_label)
        self._stats_label = stats_label

        info_layout.addSpacing(T.PAD_MD)

        # Action row: primary "Check updates" + default "Download from…" +
        # default "Download all" + spacer + ghost "Edit" + danger "Remove"
        # Wraps onto a second line when the info column is too narrow for
        # all five buttons, which it is at the default window size. Edit
        # and Remove stay together at the right end, as with the stretch
        # they used to follow.
        from ..assets.icons import icon as _ic
        actions = FlowFrame(h_spacing=T.PAD_SM, v_spacing=T.PAD_SM,
                            last_right=True)
        actions.flow().setContentsMargins(0, 0, 0, 0)
        self._actions_row = actions

        check_btn = QPushButton("  Check updates")
        check_btn.setProperty("variant", "primary")
        check_btn.setIcon(_ic("refresh", T.tokens()["accent.on_primary"], 14))
        check_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        check_btn.clicked.connect(self._check_updates)
        actions.addWidget(check_btn)

        dl_from_btn = QPushButton("  Download from…")
        dl_from_btn.setIcon(_ic("download", T.tokens()["text.t_2"], 14))
        dl_from_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dl_from_btn.clicked.connect(self._download_from_chapter)
        actions.addWidget(dl_from_btn)

        dl_all_btn = QPushButton("  Download all")
        dl_all_btn.setIcon(_ic("download", T.tokens()["text.t_2"], 14))
        dl_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dl_all_btn.clicked.connect(self._download_all)
        actions.addWidget(dl_all_btn)

        manage = QWidget()
        manage_l = QHBoxLayout(manage)
        manage_l.setContentsMargins(0, 0, 0, 0)
        manage_l.setSpacing(T.PAD_SM)

        edit_btn = QPushButton("Edit")
        edit_btn.setProperty("variant", "ghost")
        edit_btn.setProperty("size", "sm")
        edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        edit_btn.clicked.connect(self._show_edit_form)
        manage_l.addWidget(edit_btn)
        self._edit_btn = edit_btn

        remove_btn = QPushButton("Remove")
        remove_btn.setProperty("variant", "danger")
        remove_btn.setProperty("size", "sm")
        remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        remove_btn.clicked.connect(self._confirm_remove)
        remove_btn.setAccessibleDescription(
            f"Remove {title} from the library (asks first)")
        manage_l.addWidget(remove_btn)
        actions.addWidget(manage)

        info_layout.addWidget(actions)

        main_row.addLayout(info_layout, 1)

        main_wrapper = QWidget()
        main_wrapper.setLayout(main_row)
        self._layout.addWidget(main_wrapper)
        if self._choose_source_btn is not None:
            self._choose_source_btn.setText(TT.CHOOSE_SOURCE)
            self._choose_source_btn.setAccessibleName(TT.CHOOSE_SOURCE_NAME)
        self._refresh_facts()

        # ── Edit form (hidden by default) ──
        self._edit_frame = QFrame()
        self._edit_frame.setProperty("class", "card")
        edit_inner = QVBoxLayout(self._edit_frame)
        edit_inner.setContentsMargins(T.PAD_LG, T.PAD_LG, T.PAD_LG, T.PAD_LG)
        edit_inner.setSpacing(T.PAD_SM)

        edit_title_lbl = QLabel("Edit Manga")
        edit_title_lbl.setStyleSheet(f"font-size: {T.FONT_SIZE_LG}pt; font-weight: bold;")
        edit_inner.addWidget(edit_title_lbl)

        edit_inner.addWidget(QLabel("Title:"))
        self._edit_title = QLineEdit(title)
        self._edit_title.setMinimumHeight(38)
        edit_inner.addWidget(self._edit_title)

        edit_inner.addWidget(QLabel("Primary URL:"))
        self._edit_url = QLineEdit(primary_url)
        self._edit_url.setMinimumHeight(38)
        edit_inner.addWidget(self._edit_url)

        edit_inner.addWidget(QLabel("Backup URL (leave empty to remove):"))
        self._edit_backup = QLineEdit(backup_url)
        self._edit_backup.setMinimumHeight(38)
        edit_inner.addWidget(self._edit_backup)

        # Fallback delay — only meaningful with a backup source, but always
        # rendered so users can fill it in alongside adding a backup. Saved
        # only when a backup URL is present (matches Add Manga behavior).
        delay_row = QHBoxLayout()
        delay_lbl = QLabel("Fallback delay (days):")
        delay_lbl.setStyleSheet(f"font-size: {T.FONT_SIZE_SM}pt;")
        delay_row.addWidget(delay_lbl)
        self._edit_delay = QLineEdit(str(manga.get("fallback_delay_days", 2)))
        self._edit_delay.setFixedWidth(60)
        self._edit_delay.setMinimumHeight(36)
        delay_row.addWidget(self._edit_delay)
        delay_row.addStretch()
        edit_inner.addLayout(delay_row)

        edit_btns = QHBoxLayout()
        save_edit_btn = QPushButton("Save Changes")
        save_edit_btn.setProperty("class", "accent")
        save_edit_btn.setFixedHeight(34)
        save_edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_edit_btn.clicked.connect(self._save_edit)
        edit_btns.addWidget(save_edit_btn)

        cancel_edit_btn = QPushButton("Cancel")
        cancel_edit_btn.setFixedHeight(34)
        cancel_edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_edit_btn.clicked.connect(self._hide_edit_form)
        edit_btns.addWidget(cancel_edit_btn)

        edit_btns.addStretch()
        edit_inner.addLayout(edit_btns)

        self._edit_frame.setVisible(False)
        self._layout.addWidget(self._edit_frame)

        # ── Trackers: full width, between the edit form and the chapters.
        # Made with its parent; its own widgets are made inside it.
        from ..components.tracker_block import TrackerBlock
        self._layout.addSpacing(T.PAD_MD)
        self._tracker_block = TrackerBlock(self._scroll_content,
                                           on_action=self._tracker_action)
        self._layout.addWidget(self._tracker_block)
        self._refresh_tracker_block()

        # ── Chapter list section ──
        # Wrapped in a refreshable container so individual per-chapter
        # downloads (manual mode) can flip a row from Download → Read
        # without rebuilding the whole detail page.
        self._layout.addSpacing(T.PAD_MD)
        self._chapters_container = QWidget()
        chapters_layout = QVBoxLayout(self._chapters_container)
        chapters_layout.setContentsMargins(0, 0, 0, 0)
        chapters_layout.setSpacing(0)
        # Grows with the list at once; see the page layout above.
        chapters_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self._layout.addWidget(self._chapters_container)
        self._build_chapter_list()

        self._layout.addStretch()

    def _chapter_context(self) -> dict:
        """Everything the chapter list is built from, read once: the
        merged chapters (available, downloaded, read elsewhere) and the
        per-chapter records the rows show."""
        title = self._manga.get("title", "")
        state = self.app.app_state
        downloaded = state.get_downloaded_chapters(title)
        available = state.get_available_chapters(title)
        external = state.get_external_chapters(title)

        # Build the merged set, keyed by chapter number string.
        # Available entries provide source/url metadata; downloaded entries
        # without metadata are still rendered (just no Download button is
        # needed because they're already on disk).
        merged: dict = {}
        # Hide cached MangaDex entries from groups that asked for removal.
        from ...scrapers.mangadex import removed_group_ids
        removed_groups = removed_group_ids(self.app.config)
        for entry in available:
            num = str(entry.get("number", ""))
            if num and not (removed_groups & set(entry.get("group_ids", []))):
                merged[num] = entry
        for ch_num in downloaded:
            num = str(ch_num)
            if num and num not in merged:
                merged[num] = {"number": num}
        # External-only entries (marked as "read elsewhere" before the
        # chapter list has been fetched) — render them too so the recorded
        # state is visible. They get proper source metadata once a check
        # populates available_chapters.
        for ch_num in external:
            num = str(ch_num)
            if num and num not in merged:
                merged[num] = {"number": num}

        # Real per-chapter read tracking (issue #18). "Unread" means
        # actually-not-opened-in-Reader, not the "new since last check" badge.
        read_set = set(state.get_read_chapters(title))
        partials = state.get_partial_chapters(title)
        n_total = len(merged)
        n_dl = len(downloaded)
        return {
            "title": title,
            "merged": merged,
            "partials": partials,
            "undelivered": state.failures.get_undelivered(title),
            "removed_groups": removed_groups,
            "read_set": read_set,
            "counts": {
                "all": n_total,
                "downloaded": n_dl,
                "partial": len(partials),
                "not_downloaded": n_total - n_dl,
                "unread": n_total - sum(1 for num in merged if num in read_set),
                "new": state.get_new_chapters(title) or 0,
            },
        }

    _CHAPTER_CHIPS = (
        ("all", "All"),
        ("downloaded", "Downloaded"),
        ("partial", "Partial"),
        ("not_downloaded", "Not downloaded"),
        ("unread", "Unread"),
    )

    def _show_chapter_counts(self, counts: dict):
        """Write the counts into the section's summary line and chips."""
        try:
            if self._chapters_summary is not None:
                self._chapters_summary.setText(
                    f"{counts['downloaded']} downloaded  ·  {counts['partial']} partial"
                    f"  ·  {counts['all']} total  ·  {counts['new']} new")
            for key, label in self._CHAPTER_CHIPS:
                chip = (self._chapter_chips or {}).get(key)
                if chip is not None:
                    chip.setText(f"{label}  {counts[key]}")
        except RuntimeError:
            pass  # deleted by a rebuild

    def _chapter_row_visible(self, ctx: dict, num: str) -> bool:
        """Whether the current filter chip shows chapter ``num``."""
        f = self._chapter_filter
        if f == "all":
            return True
        title = ctx["title"]
        is_dl = self.app.app_state.is_chapter_downloaded(title, num)
        if f == "downloaded":
            return is_dl
        if f == "partial":
            return bool(is_dl and ctx["partials"].get(num))
        if f == "not_downloaded":
            return not is_dl
        if f == "unread":
            # Issue #18: Unread = actually not opened in Reader (read_set
            # is the canonical source). "Read elsewhere" chapters are
            # excluded from Unread too.
            if num in ctx["read_set"]:
                return False
            return is_dl or not self.app.app_state.is_external_chapter(title, num)
        return True

    def _build_chapter_list(self):
        """Render the merged chapter list (downloaded + available).

        - Each row: "Chapter N" + Read button (if downloaded) OR Download button.
        - Sorted descending by numeric chapter number.
        - Falls back to a downloaded-only render when no available_chapters
          are cached yet (e.g. legacy auto manga that haven't been re-checked).

        A long series is built in batches: the first rows now, the rest
        from the event loop, so opening a manga with a thousand chapters
        doesn't hold the window while every row is created.
        """
        if not self._chapters_container or not self._manga:
            return

        # Any batch still queued belongs to the list being replaced.
        self._row_build_gen += 1
        self._rows_to_build = []
        self._chapter_rows = {}
        self._chapter_list_layout = None
        self._chapters_summary = None
        self._chapter_refresh_pending = False

        # Reset the container layout
        layout = self._chapters_container.layout()
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w:
                # Hidden first: a deleted widget stays on screen and
                # focusable until control returns to the event loop.
                w.hide()
                w.deleteLater()
            elif item.layout():
                self._clear_child_layout(item.layout())
        # Forget any stale download-button references
        self._pending_downloads.clear()

        ctx = self._chapter_context()
        merged = ctx["merged"]

        if not merged:
            from ...downloader.sources import manga_has_source
            empty = QLabel()
            empty.setProperty("role", "meta")
            layout.addWidget(empty)
            empty.setText(
                "No chapters yet. Use 'Check Updates' to see what's available."
                if manga_has_source(self._manga) else TT.NO_SOURCE_CHAPTERS
            )
            return

        # Section header: "Chapters" h3 + "{dl} downloaded · {total} total · {new} new"
        head_row = QHBoxLayout()
        h_lbl = QLabel("Chapters")
        h_lbl.setProperty("role", "card_title")
        head_row.addWidget(h_lbl)
        head_row.addStretch(1)
        sub = QLabel("")
        sub.setProperty("role", "mono_meta")
        head_row.addWidget(sub)
        self._chapters_summary = sub
        layout.addLayout(head_row)
        layout.addSpacing(8)

        # Filter chip row + sort dropdown (matches HTML)
        # The chips wrap inside their frame when the page is too narrow
        # for them and the sort box on one line (it is at the default
        # window size once the counts have three digits).
        filter_row = QHBoxLayout()
        chips_wrap = FlowFrame(h_spacing=0, v_spacing=0)
        chips_wrap.setProperty("role", "card_2")
        chips_wrap.flow().setContentsMargins(3, 3, 3, 3)
        self._chapter_chips_wrap = chips_wrap
        # Preserve the user's chip choice across rebuilds — _build_chapter_list
        # runs on every chip click via _set_chapter_filter, so resetting to
        # "all" here would clobber the click before the new chips paint.
        valid_filters = {key for key, _label in self._CHAPTER_CHIPS}
        current_filter = getattr(self, "_chapter_filter", "all")
        if current_filter not in valid_filters:
            current_filter = "all"
        self._chapter_filter = current_filter
        self._chapter_chips = {}
        for key, _label in self._CHAPTER_CHIPS:
            chip = QPushButton("")
            chip.setProperty("variant", "chip")
            chip.setProperty("active", "true" if key == self._chapter_filter else "false")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _, k=key: self._set_chapter_filter(k))
            chips_wrap.addWidget(chip)
            self._chapter_chips[key] = chip
        self._show_chapter_counts(ctx["counts"])
        filter_row.addWidget(chips_wrap)
        filter_row.addStretch(1)
        sort_combo = QComboBox()
        sort_combo.addItems(["Newest first", "Oldest first"])
        sort_combo.setAccessibleName("Sort chapters")
        sort_combo.setAccessibleDescription("Order of the chapter list")
        # Was 150 — the QSS adds 28px right padding for the caret, so
        # "Newest first" wrapped/clipped the trailing 't'. 180 fits.
        sort_combo.setMinimumWidth(180)
        # Preserve the current sort across rebuilds — _build_chapter_list
        # runs whenever the chapter list refreshes (status flip, download
        # complete, sort change). If we hard-reset to "Newest first"
        # here, clicking "Oldest first" would flip back immediately.
        current_sort = getattr(self, "_chapter_sort", "Newest first")
        if current_sort not in ("Newest first", "Oldest first"):
            current_sort = "Newest first"
        sort_combo.setCurrentText(current_sort)
        self._chapter_sort = current_sort
        sort_combo.currentTextChanged.connect(self._on_chapter_sort_change)
        filter_row.addWidget(sort_combo)
        layout.addLayout(filter_row)
        layout.addSpacing(6)

        def _sort_key(num: str) -> float:
            try:
                return float(num)
            except (ValueError, TypeError):
                return 0.0

        sort_desc = (self._chapter_sort == "Newest first")
        visible = [num for num in sorted(merged.keys(), key=_sort_key,
                                         reverse=sort_desc)
                   if self._chapter_row_visible(ctx, num)]

        # Single card holds all rows separated by 1px borders.
        list_card = QFrame()
        list_card.setProperty("role", "card")
        list_l = QVBoxLayout(list_card)
        list_l.setContentsMargins(0, 0, 0, 0)
        list_l.setSpacing(0)
        # Rows added by a batch never get less than their own height: the
        # card grows first; see the page layout in __init__.
        list_l.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self._chapter_list_layout = list_l
        self._first_chapter_row = visible[0] if visible else None

        # Batches only while the page is at its top. Scrolled down (a
        # filter or sort changed from further down the page), a list
        # that is short for a moment would pull the view back up.
        at_top = self._scroll.verticalScrollBar().value() == 0
        first = visible[:CHAPTER_ROWS_PER_BATCH] if at_top else visible
        self._rows_to_build = visible[len(first):]
        for num in first:
            self._add_chapter_row(ctx, num)

        layout.addWidget(list_card)
        if self._rows_to_build:
            self._queue_row_batch(ctx)

    def _queue_row_batch(self, ctx: dict):
        generation = self._row_build_gen
        QTimer.singleShot(
            0, lambda: self._build_row_batch(generation, ctx))

    def _build_row_batch(self, generation: int, ctx: dict):
        """Add the next batch of rows of a long list, unless the list
        was rebuilt (or the page left) since this batch was queued."""
        if generation != self._row_build_gen or not self._rows_to_build:
            return
        batch = self._rows_to_build[:CHAPTER_ROWS_PER_BATCH]
        self._rows_to_build = self._rows_to_build[CHAPTER_ROWS_PER_BATCH:]
        try:
            for num in batch:
                self._add_chapter_row(ctx, num)
        except RuntimeError:
            self._rows_to_build = []  # the list was deleted meanwhile
            return
        if self._rows_to_build:
            self._queue_row_batch(ctx)

    def _add_chapter_row(self, ctx: dict, num: str):
        row = self._make_chapter_row(ctx, num)
        self._chapter_list_layout.addWidget(row)
        self._chapter_rows[num] = row

    def _make_chapter_row(self, ctx: dict, num: str) -> QFrame:
        """One chapter's row: status box, number, title and state, date
        and its action buttons. Colours and sizes come from style roles
        (theme/qss_builder.py), not from a style sheet per widget."""
        from ..assets.icons import icon as _ic
        title = ctx["title"]
        entry = ctx["merged"].get(num) or {"number": num}
        state = self.app.app_state
        is_dl = state.is_chapter_downloaded(title, num)
        partial_info = ctx["partials"].get(num) if is_dl else None
        undelivered_info = ctx["undelivered"].get(num) if is_dl else None
        is_external = (not is_dl and state.is_external_chapter(title, num))
        is_read = state.is_chapter_read(title, num)

        ch_frame = QFrame()
        ch_frame.setProperty("role", "chapter_row")
        ch_frame.setProperty(
            "first", "true" if num == self._first_chapter_row else "false")
        ch_row = QHBoxLayout(ch_frame)
        ch_row.setContentsMargins(16, 10, 16, 10)
        ch_row.setSpacing(12)

        # Status icon column (28x28). Distinct visual states so the user
        # can scan chapter status at a glance:
        #   * Partial    → warn.soft bg + warn triangle
        #   * Read       → filled accent bg + on_accent check
        #   * Downloaded → accent.soft bg + accent check-circle
        #   * External   → warn.soft bg + warn external-link
        #   * Not yet    → bg_2 + t_3 download-tray arrow
        status_box = QLabel()
        status_box.setFixedSize(28, 28)
        status_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status_box.setProperty("role", "chapter_state")
        toks = T.tokens()
        if partial_info:
            box_state, glyph, colour, size = (
                "partial", "alert_triangle", toks["status.warn"], 15)
        elif is_read:
            # Filled bright accent — strongest visual weight.
            box_state, glyph, colour, size = (
                "read", "check", toks["accent.on_primary"], 14)
        elif is_dl:
            # Subtle accent — file on disk, not opened yet.
            box_state, glyph, colour, size = (
                "downloaded", "check_circle", toks["accent.primary"], 16)
        elif is_external:
            box_state, glyph, colour, size = (
                "external", "external", toks["status.warn"], 14)
        else:
            box_state, glyph, colour, size = (
                "none", "download_tray", toks["text.t_3"], 14)
        status_box.setProperty("state", box_state)
        status_box.setPixmap(_ic(glyph, colour, size).pixmap(QSize(size, size)))
        ch_row.addWidget(status_box, 0, Qt.AlignmentFlag.AlignVCenter)

        # Vol / Ch column (mono)
        vol_lbl = QLabel(f"Ch.{num}")
        vol_lbl.setProperty("role", "mono_meta")
        vol_lbl.setFixedWidth(64)
        ch_row.addWidget(vol_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        # Title block — issue #18: distinguish "actually read in the
        # Reader" from "just downloaded". Read chapters' titles are
        # dimmed so they visually fade like read mail.
        ch_title_text = (entry.get("title") or "").strip()
        title_l = QVBoxLayout()
        title_l.setSpacing(2)
        # One line, shortened with "…" when long (full title in the
        # tooltip and the label text): a long title from a source would
        # otherwise set the width of the whole list. Not wrapped, so a
        # row's height never depends on its width: with wrapped titles
        # rows were seen squashed after the list was rebuilt (sorted)
        # without the window being resized.
        main_title = ElideLabel(ch_title_text or f"Chapter {num}")
        # Chapter titles come from source sites; show them literally.
        main_title.setTextFormat(Qt.TextFormat.PlainText)
        main_title.setProperty("role", "row_title")
        main_title.setProperty("read", "true" if is_read else "false")
        title_l.addWidget(main_title)
        if partial_info:
            missing = partial_info.get("failed_pages", [])
            total = partial_info.get("total_pages", 0)
            sub_state = (
                f"Partial - {len(missing)}/{total} page(s) missing"
                if total else "Partial - missing pages"
            )
        elif is_dl and ctx["removed_groups"] & set(
                state.get_chapter_groups(title, num).get("group_ids", [])):
            sub_state = "Unavailable at the group's request"
        elif is_read:
            sub_state = "Read"
        elif is_dl:
            sub_state = "Downloaded"
        elif is_external:
            sub_state = "Read elsewhere"
        else:
            sub_state = "Not downloaded"
        if undelivered_info:
            # Issue #360: saved, but the Kindle never got it.
            sub_state = (f"{sub_state} · Not sent to Kindle"
                         if partial_info else "Not sent to Kindle")
        sub_lbl = QLabel(sub_state)
        sub_lbl.setProperty("role", "hint")
        if undelivered_info and undelivered_info.get("error"):
            sub_lbl.setToolTip(detail_tooltip(undelivered_info["error"]))
        title_l.addWidget(sub_lbl)
        ch_row.addLayout(title_l, 1)

        # Date column (mono, t_3)
        date_str = entry.get("date") or ""
        if date_str:
            date_lbl = QLabel(str(date_str).split("T")[0])
            date_lbl.setProperty("role", "mono_meta")
            date_lbl.setFixedWidth(100)
            ch_row.addWidget(date_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        # Action column. Every row repeats the same button labels,
        # so each one says which chapter it acts on (issue #394).
        ch_context = f"Chapter {num}"
        if partial_info or undelivered_info:
            actions = QHBoxLayout()
            actions.setSpacing(8)
            if partial_info:
                retry_btn = QPushButton("Retry")
                retry_btn.setProperty("size", "sm")
                retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                retry_btn.setAccessibleDescription(ch_context)
                retry_btn.clicked.connect(
                    lambda _, e=entry, b=retry_btn: self._download_chapter(
                        e, b, retry_partial=True
                    )
                )
                actions.addWidget(retry_btn, 0, Qt.AlignmentFlag.AlignVCenter)
            if undelivered_info:
                send_btn = QPushButton("Send")
                send_btn.setProperty("size", "sm")
                send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                send_btn.setToolTip("Send this chapter to Kindle again")
                send_btn.setAccessibleDescription(
                    f"Send {ch_context} to Kindle again")
                if (title, num) in self._sending:
                    send_btn.setEnabled(False)
                    send_btn.setText("Sending…")
                send_btn.clicked.connect(
                    lambda _, c=num, b=send_btn: self._send_pending(c, b)
                )
                actions.addWidget(send_btn, 0, Qt.AlignmentFlag.AlignVCenter)

            read_btn = QPushButton("Read")
            read_btn.setProperty("variant", "primary")
            read_btn.setProperty("size", "sm")
            read_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            read_btn.setAccessibleDescription(ch_context)
            read_btn.clicked.connect(lambda _, c=num: self._read_chapter(c))
            actions.addWidget(read_btn, 0, Qt.AlignmentFlag.AlignVCenter)
            ch_row.addLayout(actions)
        elif is_dl:
            btn = QPushButton("Read")
            btn.setProperty("variant", "primary")
            btn.setProperty("size", "sm")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setAccessibleDescription(ch_context)
            btn.clicked.connect(lambda _, c=num: self._read_chapter(c))
            ch_row.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            btn = QPushButton("Download")
            btn.setProperty("size", "sm")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setAccessibleDescription(ch_context)
            btn.clicked.connect(
                lambda _, e=entry, b=btn: self._download_chapter(e, b)
            )
            ch_row.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)

        return ch_frame

    def _update_chapter_row(self, num: str) -> bool:
        """Replace one chapter's row after its download finished, and
        bring the counts up to date, without rebuilding the list.

        Returns False when that isn't possible (a filter is on, so the
        row may have to appear or disappear; the chapter has no row yet),
        and the caller rebuilds instead."""
        if self._chapter_filter != "all" or self._chapter_list_layout is None:
            return False
        ctx = self._chapter_context()
        if num not in ctx["merged"]:
            return False
        old = self._chapter_rows.get(num)
        if old is None:
            if num not in self._rows_to_build:
                return False
            # Still waiting in a batch: it is built from current state.
            self._show_chapter_counts(ctx["counts"])
            return True
        try:
            focused = QApplication.focusWidget()
            had_focus = focused is not None and old.isAncestorOf(focused)
            new = self._make_chapter_row(ctx, num)
            self._chapter_list_layout.replaceWidget(old, new)
            old.hide()
            old.deleteLater()
            self._chapter_rows[num] = new
            if had_focus:
                # The button that had focus is gone with the old row;
                # its replacement (Read, where Download was) takes it.
                button = new.findChild(QPushButton)
                if button is not None:
                    button.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:
            return False  # the list was deleted by a rebuild
        self._show_chapter_counts(ctx["counts"])
        return True

    def _set_chapter_filter(self, key: str):
        self._chapter_filter = key
        for k, btn in (self._chapter_chips or {}).items():
            btn.setProperty("active", "true" if k == key else "false")
            btn.style().unpolish(btn); btn.style().polish(btn)
        self._build_chapter_list()

    def _on_chapter_sort_change(self, val: str):
        self._chapter_sort = val
        self._build_chapter_list()

    def _refresh_chapter_list(self):
        """Public helper to rebuild the chapter list (used after mode change /
        download completion)."""
        self._build_chapter_list()

    # ── Status ──

    def _on_kindle_toggle(self, state):
        if not self._manga:
            return
        val = self._kindle_check.isChecked()
        manga_list = self.app.config.get("manga", [])
        for m in manga_list:
            if m.get("title") == self._manga.get("title"):
                m["send_to_kindle"] = val
                self._manga = m
                break
        self.app.config.save()
        kind = "info" if val else "warning"
        msg = "Kindle delivery enabled" if val else "Kindle delivery disabled"
        Toast(self, msg, kind=kind)

    def _on_status_change(self, new_status):
        if not self._manga:
            return
        manga_list = self.app.config.get("manga", [])
        for m in manga_list:
            if m.get("title") == self._manga.get("title"):
                m["status"] = new_status
                self._manga = m
                break
        self.app.config.save()
        Toast(self, f"Status: {new_status}", kind="info")

    # ── Mode (Auto / Manual) ──

    def _on_mode_change(self, label: str):
        """Persist the new mode for the current manga.

        Accepts either a label ("Auto"/"Manual") or the internal key
        ("auto"/"manual") — the new ModeDropdown emits the latter,
        but the old QComboBox emitted the former.

        Switching to Auto first records where automatic downloads start
        (``LibraryStore.ensure_download_baseline``, the state saved), then
        writes the mode: a series is never saved as Auto without that
        starting point. A failed save changes nothing and says so.
        """
        if not self._manga:
            return
        norm = (label or "").strip().lower()
        new_mode = "manual" if norm == "manual" else "auto"
        entry = self._entry_now()
        if entry is None:
            return
        self._manga = entry
        title = entry.get("title", "")
        if new_mode == "auto" and progress_facts(entry, self.app.app_state).baseline:
            try:
                self.app.app_state.library.ensure_download_baseline(title)
            except Exception as error:
                self._mode_not_changed(error)
                return
        error = self._write_entry(title, {"mode": new_mode})
        if error is not None:
            self._mode_not_changed(error)
            return
        facts = self._refresh_facts()
        Toast(self, TT.mode_toast(facts) if facts else TT.MANUAL_TOAST, kind="info")

    def _mode_not_changed(self, error: BaseException):
        """The dropdown goes back to the saved mode; nothing was changed."""
        try:
            self._mode_combo.set_value("auto" if is_auto(self._manga) else "manual")
        except RuntimeError:
            pass  # deleted by a rebuild
        self._refresh_facts()
        Toast(self, TT.mode_not_changed(type(error).__name__), kind="error")

    def _write_entry(self, title: str, values: dict):
        """Set ``values`` on the series' config entry and save. On a failed
        save the old values are put back in memory (not saved again), so
        the library never shows what was not saved. Returns the error, or
        None."""
        missing = object()
        before: dict = {}

        def _set(entry):
            for key, value in values.items():
                before[key] = entry.get(key, missing)
                entry[key] = value

        def _put_back(entry):
            for key, old in before.items():
                if old is missing:
                    entry.pop(key, None)
                else:
                    entry[key] = old
            return False  # no save

        try:
            found = self.app.config.update_manga(title, _set)
        except Exception as error:
            try:
                self.app.config.update_manga(title, _put_back)
            except Exception:
                pass
            return error
        return None if found else LookupError("not in the library")

    # ── Reader layout (Continuous / Single page / Two-up) ──

    def _on_layout_change(self, new_layout: str):
        """Persist this manga's reader layout (issue #32)."""
        if not self._manga:
            return
        from ..components.layout_dropdown import LAYOUT_OPTIONS
        if new_layout not in {k for k, _, _ in LAYOUT_OPTIONS}:
            return
        manga_list = self.app.config.get("manga", [])
        for m in manga_list:
            if m.get("title") == self._manga.get("title"):
                m["reader_mode"] = new_layout
                self._manga = m
                break
        self.app.config.save()
        label = next((lbl for k, lbl, _ in LAYOUT_OPTIONS if k == new_layout),
                     new_layout)
        Toast(self, f"Reader layout: {label}", kind="info")

    # ── Edit ──

    def _show_edit_form(self):
        """Slide the edit panel down with an animated maximumHeight transition."""
        if self._editing:
            return
        self._editing = True
        self._edit_frame.setVisible(True)
        # Measure target height (use sizeHint to capture the natural height).
        target_h = self._edit_frame.sizeHint().height()
        self._edit_frame.setMaximumHeight(0)
        self._animate_edit_height(0, target_h)

    def _hide_edit_form(self):
        """Slide the edit panel up. Hides the frame when the animation finishes."""
        if not self._editing:
            self._edit_frame.setVisible(False)
            return
        self._editing = False
        current_h = self._edit_frame.maximumHeight()
        if current_h <= 0:
            current_h = self._edit_frame.height() or self._edit_frame.sizeHint().height()
        anim = self._animate_edit_height(current_h, 0)
        # Hide the frame after the slide-up completes so it doesn't linger.
        if anim is not None:
            anim.finished.connect(lambda: self._edit_frame.setVisible(False))

    def _animate_edit_height(self, start: int, end: int):
        """Run a QPropertyAnimation on `_edit_frame.maximumHeight`. Returns
        the animation so callers can attach finished handlers.
        """
        from PySide6.QtCore import QPropertyAnimation, QEasingCurve
        anim = QPropertyAnimation(self._edit_frame, b"maximumHeight", self)
        anim.setDuration(200)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(int(start))
        anim.setEndValue(int(end))
        anim.start()
        # Keep a reference so it isn't GC'd mid-animation.
        self._edit_anim = anim
        return anim

    def _refetch_cover(self, title: str, url: str, domain: str):
        """Spawn a background cover lookup (scraper → MangaDex fallback).

        Called after a manga is renamed so the corrected title gets
        another chance to resolve to a cover image. Same chain as
        Add Manga (``cover_fallback.find_cover``).
        """
        import threading

        def _task():
            from ..cover_fallback import find_cover
            cover = find_cover(self.app.config, domain, url, title)
            if cover:
                def _mutate(entry, _cover=cover):
                    entry["cover_url"] = _cover
                    entry.pop("cover_lookup_failed", None)
                    return True
                if self.app.config.update_manga(title, _mutate):
                    self.app.events.publish(
                        "library_updated", {"title": title, "action": "cover"}
                    )

        threading.Thread(target=_task, daemon=True).start()

    def _save_edit(self):
        if not self._manga:
            return

        new_title = self._edit_title.text().strip()
        new_url = self._edit_url.text().strip()
        new_backup = self._edit_backup.text().strip()
        old_title = self._manga.get("title", "")

        if not new_title:
            Toast(self, "Title cannot be empty", kind="error")
            return

        # Issue #392: a rename must not merge this manga's history with
        # another manga's: a tracked one, or one whose history was kept.
        if new_title != old_title:
            if any(m.get("title", "").lower() == new_title.lower()
                   and m.get("title") != old_title
                   for m in self.app.config.get("manga", [])):
                Toast(self, f"'{new_title}' is already in your library", kind="error")
                return
            if self.app.app_state.has_manga_history(new_title):
                Toast(self, f"'{new_title}' still has history from an earlier manga",
                      kind="error")
                return

        # The first source of an Auto series: where automatic downloads
        # start is recorded (state saved) before the form's own save.
        from ...downloader.sources import manga_has_source
        current = self._entry_now()
        if (new_url and current is not None and not manga_has_source(current)
                and is_auto(current)
                and progress_facts(current, self.app.app_state).baseline):
            try:
                self.app.app_state.library.ensure_download_baseline(old_title)
            except Exception as error:
                Toast(self, TT.baseline_not_saved(type(error).__name__),
                      kind="error")
                return

        # Fallback delay — only meaningful with a backup source. Drop the
        # field entirely when the user removes the backup so config stays clean.
        try:
            new_delay = int(self._edit_delay.text().strip())
            if new_delay < 0:
                new_delay = 2
        except (ValueError, AttributeError):
            new_delay = 2

        manga_list = self.app.config.get("manga", [])
        for m in manga_list:
            if m.get("title") == old_title:
                m["title"] = new_title

                if new_url:
                    new_domain = urlparse(new_url).netloc.replace("www.", "")
                    if new_backup:
                        backup_domain = urlparse(new_backup).netloc.replace("www.", "")
                        m.pop("source", None)
                        m.pop("url", None)
                        m["sources"] = [
                            {"url": new_url, "source": new_domain},
                            {"url": new_backup, "source": backup_domain},
                        ]
                    elif "sources" in m and not m["sources"]:
                        # Saved without a source: this URL becomes the first.
                        m["sources"] = [{"url": new_url, "source": new_domain}]
                    elif "sources" in m:
                        m["sources"][0] = {"url": new_url, "source": new_domain}
                        if not new_backup and len(m.get("sources", [])) > 1:
                            m["sources"] = [m["sources"][0]]
                    else:
                        m["source"] = new_domain
                        m["url"] = new_url

                if new_backup:
                    m["fallback_delay_days"] = new_delay
                else:
                    m.pop("fallback_delay_days", None)

                if new_title != old_title:
                    self.app.app_state.rename_manga(old_title, new_title)
                    # Move already-downloaded files to the new title so the
                    # reader can still find them (state migrates above, but
                    # the on-disk folder/filenames are keyed by title too).
                    from ...downloader import rename_manga_downloads
                    try:
                        rename_manga_downloads(
                            self.app.config.download_dir, old_title, new_title,
                        )
                    except Exception:
                        pass

                self._manga = m
                break

        self.app.config.save()
        self._editing = False
        Toast(self, "Manga updated", kind="success")

        # Title rename + missing cover → take another shot at finding one.
        # The MangaDex fallback may now succeed if the prior failure was
        # due to a typo. Clear the negative-lookup flag first so the
        # backfill loop won't skip it on the next launch either.
        if (
            new_title
            and new_title != old_title
            and not self._manga.get("cover_url")
        ):
            primary_url = ""
            primary_domain = ""
            srcs = self._manga.get("sources") or []
            if srcs:
                primary_url = srcs[0].get("url", "")
                primary_domain = srcs[0].get("source", "")
            else:
                primary_url = self._manga.get("url", "")
                primary_domain = self._manga.get("source", "")
            # Pop the failed-flag eagerly so backfill won't skip it.
            self._manga.pop("cover_lookup_failed", None)
            self._refetch_cover(new_title, primary_url, primary_domain)

        # Notify other pages (Library card label, Sources Active list).
        self.app.events.publish(
            "library_updated", {"title": new_title, "action": "edit"}
        )

        self._rebuild()

    # ── Downloads ──

    def _check_updates(self):
        if not self._manga:
            return
        self.app.worker.check_updates(
            [self._manga], self.app.app_state, self.app.config, force=True,
        )
        # For auto-mode manga we follow the user to the Downloads page since
        # something will start queueing. For manual mode we stay put — the
        # Detail page will refresh its chapter list when check_complete fires.
        mode = self._manga.get("mode", "auto")
        if mode == "auto":
            self.app.show_page("downloads")
        Toast(self, "Checking for updates...", kind="info")

    def _download_from_chapter(self):
        if not self._manga:
            return
        # New modal chrome — replaces the old plain InputDialog.
        from ..components.download_from_modal import DownloadFromModal

        def _on_confirm(start: float, skip_existing: bool):
            self._do_download_from(str(start), skip_existing=skip_existing)

        DownloadFromModal(self, self._manga, on_confirm=_on_confirm).exec()

    def _do_download_from_skip(self, value, skip_existing=False):
        """Same as _do_download_from but honors a skip-existing flag.

        When ``skip_existing`` is True we don't reset progress for chapters
        already in the downloaded set, so the worker re-issues just the
        gaps. (Backend doesn't yet expose a per-chapter skip flag — for
        now the value is propagated and ignored downstream, so wiring is
        unblocked once the downloader grows that knob.)
        """
        return self._do_download_from(value)

    def _do_download_from(self, value, skip_existing=False):
        if not value:
            return
        try:
            from_ch = float(value)
        except ValueError:
            Toast(self, "Invalid chapter number", kind="error")
            return

        title = self._manga.get("title", "")

        if from_ch <= 0:
            # "Download all" — preserve `downloaded` (issue #15) and let
            # check_for_updates return every chapter from the source.
            self.app.app_state.set_last_chapter(title, None)
        else:
            if not skip_existing:
                self.app.app_state.reset_manga_progress(title, from_ch)
            # Issue #20: tell check_for_updates to only return chapters
            # >= from_ch. It treats `last_chapter` as a `>` cursor, so
            # subtract 0.001 to make from_ch itself qualify.
            self.app.app_state.set_last_chapter(title, str(from_ch - 0.001))

        self.app.worker.check_updates(
            [self._manga], self.app.app_state, self.app.config,
            force=True, queue_all=True,
        )
        self.app.show_page("downloads")
        Toast(self, f"Downloading from chapter {format_chapter_value(from_ch)}...", kind="info")

    def _download_all(self):
        self._do_download_from("0")

    # ── Remove ──

    def _confirm_remove(self):
        if not self._manga:
            return
        RemoveMangaModal(
            self, self._manga.get("title", ""),
            on_confirm=lambda purge: self._do_remove(purge_history=purge),
        ).exec()

    def _do_remove(self, purge_history=False):
        title = self._manga.get("title", "")
        remove_manga(self.app, title, purge_history=purge_history)
        self.app.show_page("library")
        # This page is hidden now; show the toast on the window.
        Toast(self.app, removed_message(title, purge_history), kind="success")

    # ── Reader ──

    def _read_chapter(self, chapter_num):
        self.app.show_page("reader", manga=self._manga, chapter=chapter_num)

    # ── Per-chapter manual download ──

    def _download_chapter(self, ch_dict: dict, button=None, retry_partial=False):
        """Queue a single chapter for download (manual-mode flow).

        Reconstructs a ``ChapterWithSource`` from the cached entry and routes
        through the existing ``BackgroundWorker.download_chapter`` API — same
        2-concurrent queue, same Kindle delivery, same progress events.
        """
        if not self._manga:
            return

        try:
            from ...downloader import ChapterWithSource
            from ...scrapers.base import Chapter
        except Exception as e:
            Toast(self, f"Download unavailable: {e}", kind="error")
            return

        number = str(ch_dict.get("number", ""))
        if not number:
            Toast(self, "Chapter number missing", kind="error")
            return

        url = ch_dict.get("url") or ch_dict.get("source_url") or ""
        source = ch_dict.get("source", "")
        source_url = ch_dict.get("source_url") or url
        is_backup = bool(ch_dict.get("is_backup", False))
        ch_title = ch_dict.get("title") or ""

        if not url:
            Toast(self, "Chapter URL missing — re-run Check Updates", kind="error")
            return

        # Build a Chapter (then promote to ChapterWithSource for source routing)
        base = Chapter(number=number, title=ch_title, url=url, date=None)
        chapter = ChapterWithSource(base, source, source_url, is_backup=is_backup)
        chapter.group_ids = ch_dict.get("group_ids", [])
        chapter.group_names = ch_dict.get("group_names", [])

        # Optional Kindle delivery, same gating as the auto-queue path
        from ...email_settings import kindle_delivery_settings
        kindle_cfg = kindle_delivery_settings(self.app.config, self._manga)

        naming_template = self.app.config.delivery.naming_template
        # The live section: turning the hook off also stops queued chapters.
        post_processing = self.app.config.get("delivery.post_processing")

        self.app.worker.download_chapter(
            manga=self._manga, chapter=chapter,
            output_dir=self.app.config.download_dir,
            output_format=self.app.config.output_format,
            state=self.app.app_state, kindle_cfg=kindle_cfg,
            naming_template=naming_template,
            post_processing=post_processing,
            allow_partial=self.app.config.partial_enabled,
            partial_threshold=self.app.config.partial_threshold,
            delete_after_send=self.app.config.delivery.delete_after_send,
        )

        # Visual feedback: disable the button and relabel until completion
        if button is not None:
            button.setEnabled(False)
            button.setText("Queued")
            self._pending_downloads[f"{self._manga['title']}:{number}"] = button

        Toast(
            self,
            f"Retrying partial Chapter {number}" if retry_partial else f"Queued Chapter {number}",
            kind="info",
        )

    def _kindle_settings(self):
        """Kindle email settings when email delivery is on, else None.
        Ignores this manga's own choice; callers check it first."""
        from ...email_settings import kindle_delivery_settings
        return kindle_delivery_settings(self.app.config)

    def _send_pending(self, number: str, button=None):
        """Send a chapter whose Kindle delivery failed again (issue #360),
        the same way `memanga send --pending` does."""
        if not self._manga:
            return
        from ...email_settings import kindle_scope, manga_sends_to_kindle
        if not manga_sends_to_kindle(self._manga,
                                     kindle_scope(self.app.config)):
            Toast(self, "Kindle delivery is off for this manga", kind="error")
            return
        kindle_cfg = self._kindle_settings()
        if kindle_cfg is None:
            Toast(self, "Turn on Kindle email delivery in Settings first", kind="error")
            return
        title = self._manga["title"]
        self._sending.add((title, number))
        if button is not None:
            button.setEnabled(False)
            button.setText("Sending…")
        self.app.worker.send_pending(
            self._manga, number, self.app.app_state, kindle_cfg,
            delete_after_send=self.app.config.delivery.delete_after_send,
        )
        Toast(self, f"Sending Chapter {number} to Kindle", kind="info")

    def _on_kindle_resend_done(self, data):
        """Refresh the row once a resend finished; the app has already
        noted the result in Notifications."""
        key = (data.get("title"), str(data.get("chapter", "")))
        if key not in self._sending:
            return
        self._sending.discard(key)
        if (not self._manga or key[0] != self._manga.get("title")
                or not self.isVisible()):
            return
        if data.get("sent"):
            Toast(self, f"Sent Chapter {key[1]} to Kindle", kind="success")
        else:
            Toast(self, f"Chapter {key[1]} was not sent — see Notifications",
                  kind="error")
        self._refresh_chapter_list()

    def _on_any_download_complete(self, data):
        """Refresh the chapter list when a download for the current manga
        finishes — flips the matching row from Download → Read."""
        if not self._manga:
            return
        if data.get("title") != self._manga.get("title"):
            return
        # Drop the pending button reference (the row will be rebuilt anyway)
        self._pending_downloads.pop(data.get("task_id", ""), None)
        # Only refresh if this page is currently visible to avoid wasted work
        if not self.isVisible():
            return
        self._refresh_stats()
        # Only that chapter's row changes. Rebuilding the whole list for
        # every finished chapter stalled the window through a batch
        # download of a long series, and lost the scroll position.
        chapter = data.get("chapter")
        if chapter is not None and self._update_chapter_row(str(chapter)):
            return
        self._schedule_chapter_refresh()

    def _schedule_chapter_refresh(self):
        """One rebuild shortly, for however many downloads finish until
        then."""
        if self._chapter_refresh_pending:
            return
        self._chapter_refresh_pending = True
        generation = self._row_build_gen
        QTimer.singleShot(
            200, lambda: self._run_chapter_refresh(generation))

    def _run_chapter_refresh(self, generation: int):
        if not self._chapter_refresh_pending:
            return
        self._chapter_refresh_pending = False
        # Rebuilt for another reason in the meantime: already current.
        if generation == self._row_build_gen and self.isVisible():
            self._refresh_chapter_list()

    def _on_cover_loaded(self, data):
        """Show the hero cover once its download finishes."""
        data = data or {}
        if (not self._manga or data.get("error") or not self.isVisible()
                or data.get("url") != self._manga.get("cover_url")):
            return
        label = getattr(self, "_cover_label", None)
        if label is None:
            return
        try:
            label.setPixmap(self.app.cover_cache.get_cover(
                data["url"], size=_COVER_SIZE))
        except RuntimeError:
            self._cover_label = None  # deleted by a rebuild

    @staticmethod
    def _stats_text(state_data, progress=None) -> str:
        """Downloads as before. With nothing downloaded, a recorded start
        reads "New chapters start after Ch. X" and read progress "Read to
        chapter N": neither claims a file."""
        downloaded = state_data.get("downloaded", []) or []
        last_ch = state_data.get("last_chapter")
        last_updated = state_data.get("last_updated") or "Never"
        if last_updated != "Never" and "T" in last_updated:
            last_updated = last_updated.split("T")[0]
        if downloaded or not last_ch:
            middle = f"Last: Ch. {last_ch or '-'}"
        else:
            middle = f"New chapters start after Ch. {last_ch}"
        line = (f"Downloaded: {len(downloaded)} chapters  |  {middle}"
                f"  |  Updated: {last_updated}")
        if not downloaded and isinstance(progress, int) and progress >= 1:
            line += f"  |  Read to chapter {progress}"
        return line

    def _refresh_stats(self):
        """Re-read the hero stats line from state without a rebuild."""
        self._refresh_facts()

    def _refresh_facts(self):
        """Re-read the stats line, the mode hint and what Choose source
        says, in place. Returns the facts, or None."""
        if not self._manga:
            return None
        title = self._manga.get("title", "")
        state = self.app.app_state
        facts = progress_facts(self._manga, state)
        try:
            if self._stats_label is not None:
                self._stats_label.setText(
                    self._stats_text(state.get_manga_state(title), facts.progress))
        except RuntimeError:
            self._stats_label = None  # deleted by a rebuild
        try:
            if self._mode_hint is not None:
                self._mode_hint.setText(TT.mode_hint(facts))
        except RuntimeError:
            self._mode_hint = None
        try:
            if self._choose_source_btn is not None:
                self._choose_source_btn.setAccessibleDescription(
                    TT.choose_source_description(title, facts))
        except RuntimeError:
            self._choose_source_btn = None
        return facts

    # ── Trackers ──

    def _refresh_tracker_block(self):
        block = self._tracker_block
        if block is None or not self._manga:
            return
        try:
            block.refresh(self._manga.get("title", ""),
                          pair_views(self._manga, self.app.app_state))
        except RuntimeError:
            self._tracker_block = None  # deleted by a rebuild

    def _on_tracker_facts_changed(self, _data=None):
        """Read the block and the hero lines again, in place, while this
        page shows a series. State and config reads only."""
        if not self._manga or not self.isVisible():
            return
        entry = self._entry_now()
        if entry is None:
            return
        self._manga = entry
        self._refresh_tracker_block()
        self._refresh_facts()

    def _tracker_action(self, action: str, provider: str):
        if not self._manga or self._tracker_dialog is not None:
            return
        entry = self._entry_now()
        if entry is None:
            return
        self._manga = entry
        title = entry.get("title", "")
        view = pair_view(entry, self.app.app_state, provider)
        if action == "open":
            if view.url:
                QDesktopServices.openUrl(QUrl(view.url))
            return
        service = getattr(self.app, "trackers", None)
        if service is None:
            return
        from ..components.tracker_link_dialogs import (TrackerLinkDialog,
                                                       TrackerUnlinkDialog)
        common = dict(series=title, provider=provider, service=service,
                      register=self.app.register_tracker_request,
                      unregister=self.app.unregister_tracker_request,
                      on_closed=lambda outcome, p=provider, a=action:
                      self._tracker_dialog_closed(p, a, outcome))
        if action == "link" and not view.linked:
            dialog = TrackerLinkDialog(self, **common)
        elif action == "unlink" and view.linked:
            dialog = TrackerUnlinkDialog(self, waiting=view.sync in WAITING,
                                         **common)
        else:
            return
        self._tracker_dialog = dialog
        dialog.open()

    def _tracker_dialog_closed(self, provider: str, action: str, outcome):
        """Back from Link or Unlink: the block is read again in place (the
        same buttons), and the focus returns to the button that opened the
        dialog, or to that row's first button when it is now hidden."""
        self._tracker_dialog = None
        if not self._manga:
            return
        entry = self._entry_now()
        if entry is not None:
            self._manga = entry
        self._refresh_tracker_block()
        self._refresh_facts()
        if outcome:
            step, data = outcome
            text = (TT.link_toast(provider, data) if step == "linked"
                    else TT.unlink_toast(provider, data.get("removed")))
            Toast(self, text, kind="success")
        block = self._tracker_block
        if block is None:
            return
        try:
            button = block.button(provider, action)
            if button.isHidden():
                button = block.first_shown(provider)
            button.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:
            self._tracker_block = None

    # ── Choose source (a series without one) ──

    def _choose_source(self):
        """The source chooser, unchanged: nothing searched on open, one
        sweep per press of Search, nothing selected for the user."""
        if (not self._manga or self._chooser is not None
                or self._tracker_dialog is not None):
            return
        from ..components.source_chooser import SourceChooserDialog
        app = self.app

        def sources():
            from ...search import compute_search_sources
            return compute_search_sources(app.config)

        def online():
            network = getattr(app, "network", None)
            return network is None or bool(network.is_online)

        title = self._manga.get("title", "")
        self._focus_after_chooser = self._choose_source_btn
        chooser = SourceChooserDialog(
            self, title=title, titles=[], worker=app.worker, events=app.events,
            get_sources=sources, is_online=online,
            on_done=lambda url, t=title: self._source_chosen(t, url))
        self._chooser = chooser
        # After the chooser's own handler, which answers on_done.
        chooser.finished.connect(self._chooser_closed)
        chooser.open()

    def _source_chosen(self, title: str, url):
        """Write ``sources`` and nothing else; on an Auto series the
        starting point for automatic downloads is saved first. No mode or
        status change, no check, no download."""
        if url is None or not self._manga or self._manga.get("title") != title:
            return
        from ...downloader.sources import (manga_has_source, source_host,
                                           source_url_issue)
        issue = source_url_issue(url)
        if issue is not None:
            Toast(self, TT.source_refused(issue[1]), kind="error")
            return
        entry = self._entry_now()
        if entry is None or manga_has_source(entry):
            return
        self._manga = entry
        state = self.app.app_state
        facts = progress_facts(entry, state)
        if facts.auto and facts.baseline:
            try:
                state.library.ensure_download_baseline(title)
            except Exception as error:
                Toast(self, TT.source_not_set(type(error).__name__), kind="error")
                return
        error = self._write_entry(
            title, {"sources": [{"url": url, "source": source_host(url) or ""}]})
        if error is not None:
            self._refresh_facts()
            Toast(self, TT.source_not_set(type(error).__name__), kind="error")
            return
        self.app.events.publish("library_updated", {"title": title, "action": "edit"})
        self._rebuild()
        self._focus_after_chooser = self._edit_btn
        Toast(self, TT.source_set_text(progress_facts(self._manga, state)),
              kind="success")

    def _chooser_closed(self, _code: int = 0):
        self._chooser = None
        target, self._focus_after_chooser = self._focus_after_chooser, None
        if target is None:
            return
        try:
            target.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:
            pass  # deleted by a rebuild

    def _on_chapter_removed(self, data):
        """The reader removed a finished chapter's file after reading;
        refresh the hero stats and the list so its row no longer opens a
        missing file."""
        if not self._manga or data.get("title") != self._manga.get("title"):
            return
        if self.isVisible():
            self._refresh_stats()
            self._refresh_chapter_list()

    def _on_any_check_complete(self, data):
        """Refresh the chapter list after a check completes — newly discovered
        chapters appear as Download rows without requiring navigation."""
        if not self._manga or not self.isVisible():
            return
        my_title = self._manga.get("title", "")
        for r in data.get("results", []):
            if r.get("manga", {}).get("title") == my_title:
                self._refresh_chapter_list()
                return
