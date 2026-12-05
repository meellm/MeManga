"""
Downloads page - Active/Completed/History with tab navigation.
"""

from pathlib import Path
from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QScrollArea, QWidget,
)
from PySide6.QtCore import Qt, QTimer
from .base import BasePage
from .. import theme as T
from ..components.error_details import summarize_error
from ..components.progress_item import ProgressItem
from ..components.toast import Toast
from ..workers import check_failed_outright


class DownloadsPage(BasePage):
    """Downloads view with Active/Completed/History tabs."""

    # Counts, stats, held/stopped row text and button labels are refreshed
    # together at most this often (ms), however many events arrive.
    REFRESH_MS = 250

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self._active_items: dict[str, ProgressItem] = {}
        self._completed_widgets: list = []
        self._history_widgets: list = []
        self._current_tab = "active"
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(self.REFRESH_MS)
        self._refresh_timer.timeout.connect(self._run_refresh)
        self._build()

        self.app.events.subscribe("download_started", self._on_started)
        self.app.events.subscribe("download_progress", self._on_progress)
        self.app.events.subscribe("download_complete", self._on_complete)
        self.app.events.subscribe("download_error", self._on_error)
        self.app.events.subscribe("download_queued", self._on_queued)
        self.app.events.subscribe("download_cancelled", self._on_cancelled)
        self.app.events.subscribe("check_complete", self._on_check_complete)
        self.app.events.subscribe("check_error", self._on_check_error)
        for name in ("source_hold", "source_resumed", "downloads_paused",
                     "downloads_resumed"):
            self.app.events.subscribe(name, self._schedule_refresh)

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ── Page header w/ divider (new spec chrome) ──
        header_w = QWidget()
        h_layout = QVBoxLayout(header_w)
        h_layout.setContentsMargins(32, 24, 32, 18)
        h_layout.setSpacing(4)

        top_row = QHBoxLayout()
        title = QLabel("Downloads")
        title.setProperty("role", "h1")
        top_row.addWidget(title)
        top_row.addStretch(1)

        from ..assets.icons import icon as _ic
        open_folder_btn = QPushButton("  Open folder")
        open_folder_btn.setProperty("variant", "ghost")
        open_folder_btn.setIcon(_ic("folder", T.tokens()["text.t_2"], 14))
        open_folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_folder_btn.clicked.connect(self._open_download_folder)
        top_row.addWidget(open_folder_btn)

        # Pause all / Resume all (toggle).
        self._pause_all_btn = QPushButton("  Pause all")
        self._pause_all_btn.setProperty("variant", "ghost")
        self._pause_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pause_all_btn.clicked.connect(self._toggle_pause_all)
        top_row.addWidget(self._pause_all_btn)

        self._cancel_all_btn = QPushButton("  Cancel all")
        self._cancel_all_btn.setProperty("variant", "danger")
        self._cancel_all_btn.setIcon(_ic("x_close", T.tokens()["status.danger"], 14))
        self._cancel_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_all_btn.clicked.connect(self._cancel_all)
        # Issue #47: nothing to cancel until a download starts or queues.
        self._cancel_all_btn.setEnabled(False)
        top_row.addWidget(self._cancel_all_btn)
        h_layout.addLayout(top_row)

        # Meta line: live counts by row state (see _run_refresh).
        self._meta_label = QLabel("No active downloads")
        self._meta_label.setProperty("role", "meta")
        h_layout.addWidget(self._meta_label)

        layout.addWidget(header_w)

        sep = QFrame()
        sep.setObjectName("page_header_divider")
        sep.setFrameShape(QFrame.Shape.NoFrame)
        sep.setFixedHeight(1)
        layout.addWidget(sep)

        # Body wrapper to host the original tabs + scrolls.
        body_w = QWidget()
        body_outer = QVBoxLayout(body_w)
        body_outer.setContentsMargins(32, 20, 32, 20)
        body_outer.setSpacing(T.PAD_SM)
        layout.addWidget(body_w, 1)
        # Re-point local `layout` at the body for the rest of the original
        # build code below, which still uses `layout.addLayout/addWidget`.
        layout = body_outer

        # ── Stats strip: 4 stat cards (matches HTML spec.screens.downloads.stats_strip)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self._stat_cards = {}
        for key, label in [("in_progress","IN PROGRESS"),("today","TODAY"),
                            ("week","THIS WEEK"),("disk","LIBRARY ON DISK")]:
            card = self._make_stat_card(label, "0", "chapters")
            stats_row.addWidget(card, 1)
            self._stat_cards[key] = card
        layout.addLayout(stats_row)
        layout.addSpacing(8)

        # Tab bar with live count pills (HTML spec.components.tabs.count_pill).
        tab_bar = QHBoxLayout()
        self._tab_buttons: dict[str, QPushButton] = {}
        self._tab_labels: dict[str, str] = {}
        for tab_name in ["Active", "Completed", "History"]:
            btn = QPushButton(tab_name)
            btn.setProperty("class", "tab")
            btn.setMinimumHeight(36)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, t=tab_name.lower(): self._switch_tab(t))
            tab_bar.addWidget(btn)
            key = tab_name.lower()
            self._tab_buttons[key] = btn
            self._tab_labels[key] = tab_name
        tab_bar.addStretch()
        layout.addLayout(tab_bar)

        # ── Active tab ──
        self._active_scroll = QScrollArea()
        self._active_scroll.setWidgetResizable(True)
        self._active_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._active_content = QWidget()
        self._active_layout = QVBoxLayout(self._active_content)
        self._active_layout.setSpacing(2)
        self._active_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._active_scroll.setWidget(self._active_content)

        self._empty_label = QLabel("No active downloads")
        self._empty_label.setStyleSheet(f"font-size: {T.FONT_SIZE_SM}pt; color: {T.FG_MUTED}; padding: {T.PAD_XL}px;")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._active_layout.addWidget(self._empty_label)

        # ── Completed tab ──
        self._completed_scroll = QScrollArea()
        self._completed_scroll.setWidgetResizable(True)
        self._completed_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._completed_content = QWidget()
        self._completed_layout = QVBoxLayout(self._completed_content)
        self._completed_layout.setSpacing(2)
        self._completed_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._completed_scroll.setWidget(self._completed_content)

        # ── History tab ──
        self._history_scroll = QScrollArea()
        self._history_scroll.setWidgetResizable(True)
        self._history_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._history_content = QWidget()
        self._history_layout = QVBoxLayout(self._history_content)
        self._history_layout.setSpacing(1)
        self._history_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._history_scroll.setWidget(self._history_content)

        # Add all tab frames to layout (visibility managed by _switch_tab)
        layout.addWidget(self._active_scroll, 1)
        layout.addWidget(self._completed_scroll, 1)
        layout.addWidget(self._history_scroll, 1)

        self._switch_tab("active")

    def _switch_tab(self, tab_name):
        self._current_tab = tab_name

        self._active_scroll.setVisible(tab_name == "active")
        self._completed_scroll.setVisible(tab_name == "completed")
        self._history_scroll.setVisible(tab_name == "history")

        for name, btn in self._tab_buttons.items():
            is_active = (name == tab_name)
            btn.setProperty("active", "true" if is_active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if tab_name == "history":
            self._render_history()

    def _render_history(self):
        for w in self._history_widgets:
            try:
                w.deleteLater()
            except Exception:
                pass
        self._history_widgets.clear()

        history = self.app.app_state.get_download_history(200)

        if not history:
            lbl = QLabel("No download history yet")
            lbl.setStyleSheet(f"font-size: {T.FONT_SIZE_SM}pt; color: {T.FG_MUTED}; padding: {T.PAD_XL}px;")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._history_layout.addWidget(lbl)
            self._history_widgets.append(lbl)
            return

        for h in history:
            row = QFrame()
            row.setProperty("class", "card")
            row.setMinimumHeight(38)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(T.PAD_SM, 0, T.PAD_SM, 0)
            row_layout.setSpacing(T.PAD_SM)

            ts = h.get("timestamp", "")
            if "T" in ts:
                ts = ts.split("T")[0]

            h_title = h.get("title", "")
            if len(h_title) > 30:
                h_title = h_title[:28] + ".."

            ts_label = QLabel(ts)
            ts_label.setStyleSheet(f"font-size: {T.FONT_SIZE_XS}pt; color: {T.FG_MUTED};")
            ts_label.setFixedWidth(90)
            row_layout.addWidget(ts_label)

            title_label = QLabel(h_title)
            title_label.setStyleSheet(f"font-size: {T.FONT_SIZE_XS}pt;")
            row_layout.addWidget(title_label, 1)

            ch_label = QLabel(f"Ch.{h.get('chapter', '?')}")
            ch_label.setStyleSheet(f"font-size: {T.FONT_SIZE_XS}pt;")
            ch_label.setFixedWidth(60)
            row_layout.addWidget(ch_label)

            fmt_label = QLabel(h.get("format", ""))
            fmt_label.setStyleSheet(f"font-size: {T.FONT_SIZE_XS}pt;")
            fmt_label.setFixedWidth(40)
            row_layout.addWidget(fmt_label)

            size_label = QLabel(f"{h.get('size_mb', 0):.1f}MB")
            size_label.setStyleSheet(f"font-size: {T.FONT_SIZE_XS}pt;")
            size_label.setFixedWidth(55)
            row_layout.addWidget(size_label)

            # Issue #338: whether the chapter went to the Kindle and its
            # local copy was deleted afterwards.
            status, status_tip = self._history_delivery(h)
            status_label = QLabel(status)
            status_label.setObjectName("history_delivery")
            status_label.setStyleSheet(f"font-size: {T.FONT_SIZE_XS}pt; color: {T.FG_MUTED};")
            status_label.setFixedWidth(90)
            if status_tip:
                status_label.setToolTip(status_tip)
                status_label.setAccessibleName(status_tip)
            row_layout.addWidget(status_label)

            self._history_layout.addWidget(row)
            self._history_widgets.append(row)

    @staticmethod
    def _history_delivery(entry) -> tuple:
        """Short delivery status for a history row and its full wording."""
        if not entry.get("kindle_sent"):
            return "", ""
        if entry.get("deleted_after_send"):
            return "Sent · deleted", "Sent to Kindle; local copy deleted"
        return "Sent", "Sent to Kindle"

    def on_show(self, **kwargs):
        if self._current_tab == "history":
            self._render_history()
        self._run_refresh()

    # ── Coalesced refresh ──

    def _schedule_refresh(self, *_):
        """Refresh counts, stats, held text and buttons once, shortly:
        many download events in a row cost one refresh."""
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _row_counts(self) -> dict:
        counts = dict.fromkeys(ProgressItem.LIVE_STATES + ("saved", "partial", "failed"), 0)
        for item in self._active_items.values():
            counts[item.state] = counts.get(item.state, 0) + 1
        return counts

    def _apply_holds(self):
        """Show which waiting rows are held or stopped, from the worker's
        current holds (not from earlier events): a row changes only when
        its hold does."""
        held = self.app.worker.held_sources()
        for item in self._active_items.values():
            if item.state not in ProgressItem.WAITING_STATES:
                continue
            info = held.get(item.source_key) if item.source_key else None
            if info is None:
                if item.state != "queued":
                    item.set_waiting()
                continue
            host = info.get("host") or item.source_key
            if info.get("stopped"):
                if item.state != "stopped" or item.held_host() != host:
                    item.set_stopped(host)
            elif item.state != "held" or item.held_host() != host:
                item.set_held(host)
        return held

    def _run_refresh(self):
        """One pass: row states and counts, meta line, stat cards (one read
        of the download history), tab pills and the header buttons."""
        self._refresh_timer.stop()
        held = self._apply_holds()
        counts = self._row_counts()
        waiting = counts["queued"]
        held_n = counts["held"] + counts["stopped"]
        running = counts["running"]
        failed = counts["failed"]
        in_progress = waiting + held_n + running

        parts = [f"{n} {label}" for n, label in (
            (running, "downloading"), (waiting, "waiting"),
            (held_n, "held"), (failed, "failed")) if n]
        self._meta_label.setText("  ·  ".join(parts) if parts
                                 else "No active downloads")

        history = self._refresh_stats(in_progress)
        tab_counts = {"active": in_progress,
                      "completed": len(self._completed_widgets),
                      "history": len(history)}
        for key, btn in self._tab_buttons.items():
            base = self._tab_labels.get(key, key.title())
            n = tab_counts.get(key, 0)
            btn.setText(f"{base}  {n}" if n else base)

        try:
            self._empty_label.setVisible(not self._active_items)
        except Exception:
            pass
        # Live work: Cancel all. Only failed rows left: Clear failed.
        if in_progress or not failed:
            self._cancel_all_btn.setText("  Cancel all")
            self._cancel_all_btn.setEnabled(bool(in_progress))
        else:
            self._cancel_all_btn.setText("  Clear failed")
            self._cancel_all_btn.setEnabled(True)
        stopped = any(info.get("stopped") for info in held.values())
        resume = self.app.worker.is_paused() or stopped
        self._pause_all_btn.setText("  Resume all" if resume else "  Pause all")

    # ── Stats strip helpers ──

    def _make_stat_card(self, label: str, value: str, unit: str) -> QFrame:
        """Build a single stat card matching memanga-pyside6-spec.json
        components.stat_card."""
        card = QFrame()
        card.setProperty("role", "stat_card")
        l = QVBoxLayout(card)
        l.setContentsMargins(14, 12, 14, 12)
        l.setSpacing(4)

        lbl = QLabel(label)
        lbl.setProperty("role", "section")
        l.addWidget(lbl)

        val_row = QHBoxLayout()
        val_row.setSpacing(6)
        val_row.setContentsMargins(0, 0, 0, 0)
        val_lbl = QLabel(value)
        val_lbl.setStyleSheet("font-size: 22pt; font-weight: 600;")
        val_lbl.setObjectName("stat_value")
        val_row.addWidget(val_lbl)
        unit_lbl = QLabel(unit)
        unit_lbl.setProperty("role", "t2")
        unit_lbl.setStyleSheet(f"font-size: 11pt; padding-bottom: 4px;")
        unit_lbl.setObjectName("stat_unit")
        val_row.addWidget(unit_lbl, 0, Qt.AlignmentFlag.AlignBottom)
        val_row.addStretch(1)
        l.addLayout(val_row)
        return card

    def _refresh_stats(self, in_progress: int) -> list:
        """The 4 stat cards from one read of the download history and one
        pass over it; returns that history (for the History pill)."""
        try:
            history = self.app.app_state.get("download_history") or []
        except Exception:
            history = []
        self._set_stat("in_progress", str(in_progress), "chapters")
        try:
            from datetime import datetime
            now = datetime.now()
            today = week = 0
            today_mb = week_mb = disk_mb = 0.0
            for h in history:
                size = h.get("size_mb", 0) or 0
                disk_mb += size
                try:
                    when = datetime.fromisoformat(h["timestamp"])
                except (KeyError, TypeError, ValueError):
                    continue
                if when.date() == now.date():
                    today += 1
                    today_mb += size
                if (now - when).days < 7:
                    week += 1
                    week_mb += size
            self._set_stat("today", str(today), f"{today_mb:.1f} MB")
            self._set_stat("week", str(week), f"{week_mb / 1024:.2f} GB")
            self._set_stat("disk", f"{disk_mb / 1024:.1f}", "GB")
        except Exception:
            # Stats are non-critical — never crash the page.
            pass
        return history

    def _set_stat(self, key: str, value: str, unit: str):
        card = self._stat_cards.get(key)
        if not card:
            return
        v = card.findChild(QLabel, "stat_value")
        u = card.findChild(QLabel, "stat_unit")
        if v: v.setText(value)
        if u: u.setText(unit)

    # ── Download event handlers ──

    def _new_row(self, data) -> ProgressItem:
        item = ProgressItem(
            self._active_content, task_id=data["task_id"],
            title=data["title"], chapter=str(data["chapter"]),
            on_cancel=self._cancel_download,
        )
        self._active_layout.addWidget(item)
        self._active_items[data["task_id"]] = item
        return item

    def _on_started(self, data):
        item = self._active_items.get(data["task_id"])
        if item is None:
            item = self._new_row(data)
        else:
            item.attempt += 1
        # Says so before the first page arrives.
        item.set_running()
        self._schedule_refresh()

    def _on_queued(self, data):
        item = self._active_items.get(data["task_id"])
        if item is None:
            item = self._new_row(data)
        else:
            # Queued again (deferred, or a failed chapter asked for again):
            # no old pages, bar or error.
            item.attempt += 1
            item.set_waiting()
        if data.get("source"):
            item.source_key = data["source"]
        self._schedule_refresh()

    def _on_progress(self, data):
        item = self._active_items.get(data["task_id"])
        if item:
            item.update_progress(data["current"], data["total"])

    def _on_complete(self, data):
        task_id = data["task_id"]
        item = self._active_items.get(task_id)
        if item:
            item.set_complete(data.get("path"), partial=data.get("partial"))
            attempt = item.attempt
            QTimer.singleShot(
                2000, lambda tid=task_id, d=data, row=item, n=attempt:
                self._move_to_completed(tid, d, row=row, attempt=n))
        self._schedule_refresh()

    def _on_error(self, data):
        item = self._active_items.get(data["task_id"])
        if item:
            title = data.get("title", "")
            chapter = data.get("chapter", "")
            try:
                kept = bool(title) and self.app.app_state.is_chapter_downloaded(
                    title, str(chapter))
            except Exception:
                kept = False
            item.set_error(data.get("error", "Unknown error"), kept_copy=kept)
        self._schedule_refresh()

    def _on_cancelled(self, data):
        task_id = data["task_id"]
        item = self._active_items.get(task_id)
        if item is not None and self.app.worker.is_pending(task_id):
            # The cancel of an earlier attempt; this chapter was asked for
            # again and is still queued or running.
            if item.state not in ProgressItem.LIVE_STATES:
                item.attempt += 1
                item.set_waiting()
        else:
            self._remove_row(task_id)
        self._schedule_refresh()

    def _remove_row(self, task_id):
        item = self._active_items.pop(task_id, None)
        if item:
            try:
                item.deleteLater()
            except Exception:
                pass

    def _cancel_download(self, task_id):
        item = self._active_items.get(task_id)
        if item is not None and item.state == "failed":
            # Nothing runs: dismiss the row. Its failed record is kept.
            self._remove_row(task_id)
            self._schedule_refresh()
            return
        self.app.worker.cancel_download(task_id)

    def _toggle_pause_all(self):
        """Flip the global pause flag on the worker pool. While a source is
        stopped (it kept asking us to wait), the button resumes instead."""
        from ..components.toast import Toast
        stopped = any(info.get("stopped")
                      for info in self.app.worker.held_sources().values())
        if self.app.worker.is_paused() or stopped:
            self.app.worker.resume_all()
            self._pause_all_btn.setText("  Pause all")
            Toast(self, "Downloads resumed", kind="info")
        else:
            self.app.worker.pause_all()
            self._pause_all_btn.setText("  Resume all")
            Toast(self, "Downloads paused — in-flight jobs continue", kind="info")
        self._schedule_refresh()

    def _open_download_folder(self):
        """Open the download directory in the OS file manager."""
        from .._subprocess import open_in_file_manager
        if not open_in_file_manager(self.app.config.download_dir):
            Toast(self, "Couldn't open the download folder", kind="error")

    def _cancel_all(self):
        """Cancel all live downloads; with only failed rows left, clear
        those rows instead (their failed records are kept)."""
        live = any(item.state in ProgressItem.LIVE_STATES
                   for item in self._active_items.values())
        failed = [tid for tid, item in self._active_items.items()
                  if item.state == "failed"]
        if not live and failed:
            for task_id in failed:
                self._remove_row(task_id)
            self._run_refresh()
            Toast(self, f"Cleared {len(failed)} failed row(s). "
                        "Their records are kept.", kind="info")
            return
        # The worker cancels queued and running chapters under one lock and
        # publishes download_cancelled for the queued ones; running ones
        # publish it when they stop (issue #14: every row settles).
        queued_ids, running_ids = self.app.worker.cancel_all()
        # Issue #47: with nothing running and nothing queued there is
        # nothing to cancel — no events, no "Cancelled" confirmation.
        if not queued_ids and not running_ids:
            return
        Toast(self, "Cancelled all downloads", kind="warning")

    def _move_to_completed(self, task_id, data, row=None, attempt=None):
        item = self._active_items.get(task_id)
        if row is not None and (
                item is not row or item.attempt != attempt
                or item.state not in ("saved", "partial")):
            # Queued or started again since it was saved: not done.
            return
        self._remove_row(task_id)

        row = QFrame()
        row.setProperty("class", "card")
        row.setFixedHeight(36)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(T.PAD_MD, 0, T.PAD_MD, 0)

        label_text = f"{data.get('title', '')} - Ch. {data.get('chapter', '')}"
        label = QLabel(label_text)
        label.setStyleSheet(f"font-size: {T.FONT_SIZE_SM}pt;")
        row_layout.addWidget(label, 1)

        path = data.get("path")
        if path:
            open_btn = QPushButton("Open")
            open_btn.setFixedSize(60, 24)
            open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            open_btn.clicked.connect(lambda checked=False, p=path: self._open_folder(p))
            row_layout.addWidget(open_btn)

        self._completed_layout.addWidget(row)
        self._completed_widgets.append(row)
        self._schedule_refresh()

    def _open_folder(self, path):
        # `path` is a chapter file; reveal its containing manga folder.
        from .._subprocess import open_in_file_manager
        if not open_in_file_manager(Path(path).parent):
            Toast(self, "Couldn't open the folder", kind="error")

    # ── Check event handlers ──

    def _on_check_error(self, data):
        # Issue #107: correlated background checks (request_id set, e.g.
        # the reader prefetch fallback) fail silently -- only checks the
        # user initiated toast here.
        if data.get("request_id") is not None:
            return
        title = data.get("title", "")
        error = data.get("error", "Unknown error")
        # Issue #342: the app records the full error in Notifications.
        Toast(self, f"Error: {summarize_error(title, 40)}: "
                    f"{summarize_error(error, 50)} (details in Notifications)",
              kind="error")

    def _on_check_complete(self, data):
        if data.get("request_id") is not None:
            return
        if check_failed_outright(data):
            return  # its error toast already says why
        results = data.get("results", [])
        # Set by an explicit "Download All" / "Download from chapter" action.
        # Such a request must queue the resolved chapters regardless of mode;
        # the background sweep only auto-queues auto-mode manga.
        queue_all = data.get("queue_all", False)
        # An explicit redownload ("Download from chapter" with "Skip
        # chapters already downloaded" off) asked for recorded chapters too.
        redownload = queue_all and data.get("redownload", False)
        # One mode policy for the CLI and the app (#341).
        from ...chapter_pipeline import manga_auto_downloads

        # Manual-mode manga surface their badge + per-chapter Download buttons
        # on the Detail page and are not auto-queued by the background sweep —
        # but an explicit download request (queue_all) does queue them.
        if queue_all:
            to_queue = [r for r in results if r.get("chapters")]
        else:
            to_queue = [
                r for r in results
                if manga_auto_downloads(r["manga"]) and r.get("chapters")
            ]

        if not to_queue:
            if queue_all:
                # Explicit request resolved nothing to download (e.g. every
                # chapter is already on disk).
                Toast(self, "No chapters to download", kind="info")
                return
            # Background sweep: distinguish "nothing found" from "found, but
            # waiting for the user to download from the Detail page".
            manual_with_new = sum(
                len(r["chapters"]) for r in results
                if not manga_auto_downloads(r["manga"]) and r.get("chapters")
            )
            if manual_with_new:
                Toast(
                    self,
                    f"{manual_with_new} new chapter(s) available — open the manga to download",
                    kind="info",
                )
            else:
                Toast(self, "No new chapters found", kind="info")
            return

        total = sum(len(r["chapters"]) for r in to_queue)
        Toast(self, f"Found {total} new chapter(s), downloading...", kind="success")

        from ...email_settings import kindle_delivery_settings
        delivery = self.app.config.delivery
        naming_template = delivery.naming_template
        # The live section: turning the hook off also stops queued chapters.
        post_processing = self.app.config.get("delivery.post_processing")
        delete_after_send = delivery.delete_after_send

        skipped = 0
        jobs = []
        auto_batches: dict[str, dict[str, object]] = {}
        for r in to_queue:
            manga = r["manga"]
            m_title = manga.get("title", "")
            is_auto = manga_auto_downloads(manga)
            for ch in r["chapters"]:
                # Issue #15: never re-queue a chapter that's already on
                # disk. Belt-and-suspenders against any caller that
                # didn't filter beforehand (Library "Download All",
                # auto-check, etc.). A redownload request is the one
                # caller that asked for them.
                if not redownload and self.app.app_state.is_chapter_downloaded(
                        m_title, str(ch.number)):
                    skipped += 1
                    if is_auto:
                        batch = auto_batches.setdefault(
                            m_title, {"task_ids": [], "resolved": 0}
                        )
                        batch["resolved"] += 1
                    continue

                jobs.append({
                    "manga": manga,
                    "chapter": ch,
                    "kindle_cfg": kindle_delivery_settings(self.app.config, manga),
                    "task_id": f"{m_title}:{ch.number}",
                })

                if is_auto:
                    batch = auto_batches.setdefault(
                        m_title, {"task_ids": [], "resolved": 0}
                    )
                    batch["task_ids"].append(jobs[-1]["task_id"])

        # Worker task ids follow the title:chapter-number contract. Register
        # every expected auto task before enqueue so even an immediate terminal
        # event can settle the batch.
        for title, batch in auto_batches.items():
            self.app.register_new_chapter_batch(
                title,
                task_ids=batch["task_ids"],
                already_resolved=batch["resolved"],
            )

        for job in jobs:
            self.app.worker.download_chapter(
                manga=job["manga"], chapter=job["chapter"],
                output_dir=self.app.config.download_dir,
                output_format=self.app.config.output_format,
                state=self.app.app_state, kindle_cfg=job["kindle_cfg"],
                naming_template=naming_template,
                post_processing=post_processing,
                allow_partial=self.app.config.partial_enabled,
                partial_threshold=self.app.config.partial_threshold,
                delete_after_send=delete_after_send,
                # Download all / from chapter: the user asked for these.
                explicit=queue_all,
            )
        if skipped:
            Toast(self, f"Skipped {skipped} chapter(s) already on disk", kind="info")
