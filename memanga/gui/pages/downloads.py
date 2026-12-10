"""
Downloads page - Active/Completed/History with tab navigation.
"""

import logging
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
from ...perf import timed
from ..workers import admission_message, check_failed_outright

logger = logging.getLogger(__name__)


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
        # A "Retry failed" check is running (the button waits for it).
        self._retry_pending = False
        # New rows, built hidden, shown together by the next refresh.
        self._pending_rows: list = []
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
        self._title_label = title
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

        # Retry failed (N): shown only while the library has failed
        # chapter records; it downloads exactly those chapters again.
        self._retry_failed_btn = QPushButton("  Retry failed")
        self._retry_failed_btn.setProperty("variant", "ghost")
        self._retry_failed_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._retry_failed_btn.setAccessibleName("Retry failed chapters")
        self._retry_failed_btn.setToolTip(
            "Download the chapters that failed again")
        self._retry_failed_btn.clicked.connect(self._retry_failed)
        self._retry_failed_btn.setVisible(False)
        # Placed in the tab row below (the title row has no room for it
        # with the widest labels and a long count).

        self._cancel_all_btn = QPushButton("  Cancel all")
        self._cancel_all_btn.setProperty("variant", "danger")
        self._cancel_all_btn.setIcon(_ic("x_close", T.tokens()["status.danger"], 14))
        self._cancel_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_all_btn.clicked.connect(self._cancel_all)
        # Issue #47: nothing to cancel until a download starts or queues.
        self._cancel_all_btn.setEnabled(False)
        top_row.addWidget(self._cancel_all_btn)
        h_layout.addLayout(top_row)
        self._title_row = top_row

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
        # Right end of the tab row; showing it moves nothing else.
        tab_bar.addWidget(self._retry_failed_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(tab_bar)
        self._tab_bar = tab_bar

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
        """One pass: new rows shown together, then row states and counts,
        meta line, stat cards (one read of the download history), tab pills
        and the header buttons."""
        with timed("downloads.show_rows"):
            self._show_new_rows()
        with timed("downloads.refresh"):
            self._refresh_once()

    def _show_new_rows(self):
        """Show the rows built since the last refresh as one group.

        Showing a widget under a visible parent makes Qt redo the parent's
        layout at once, for every row shown. With the list's layout
        disabled (and its updates off) during the group, the list is laid
        out and repainted once afterwards. Nothing runs the event loop in
        between. A row removed or replaced before this is never shown. If
        showing a row fails, it and the rows after it stay pending for the
        next refresh; the layout and updates are restored either way.
        """
        pending, self._pending_rows = self._pending_rows, []
        if not pending:
            return
        content, layout = self._active_content, self._active_layout
        updates = content.updatesEnabled()
        content.setUpdatesEnabled(False)
        layout.setEnabled(False)
        try:
            for index, item in enumerate(pending):
                if self._active_items.get(item.task_id) is not item:
                    continue
                try:
                    item.show()
                except Exception:
                    logger.exception("Could not show download row %s",
                                     item.task_id)
                    self._pending_rows = pending[index:] + self._pending_rows
                    break
        finally:
            layout.setEnabled(True)
            layout.invalidate()
            layout.activate()
            content.setUpdatesEnabled(updates)

    def _refresh_once(self):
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
        failed_records = sum(len(chapters) for chapters
                             in self._failed_records().values())
        self._retry_failed_btn.setVisible(failed_records > 0)
        self._retry_failed_btn.setText(f"  Retry failed ({failed_records})")
        self._retry_failed_btn.setEnabled(not self._retry_pending)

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
        # Hidden before it joins the list, so adding it does not show it
        # (and lay the list out) on its own; the next refresh shows it.
        item.hide()
        self._active_layout.addWidget(item)
        self._active_items[data["task_id"]] = item
        self._pending_rows.append(item)
        return item

    @staticmethod
    def _older_attempt(item, data) -> bool:
        """Whether ``data`` is an event of an attempt older than the one
        ``item`` shows (attempt ids only grow). Events without one, from
        older callers, are taken as current."""
        attempt = data.get("attempt")
        return (attempt is not None and item.attempt_id is not None
                and attempt < item.attempt_id)

    def _row_for(self, data):
        """The event's row, or None when there is none or the event is
        an older attempt's (it must not change a newer attempt's row)."""
        item = self._active_items.get(data["task_id"])
        if item is None or self._older_attempt(item, data):
            return None
        if data.get("attempt") is not None:
            item.attempt_id = data["attempt"]
        return item

    def _on_started(self, data):
        item = self._active_items.get(data["task_id"])
        if item is None:
            item = self._new_row(data)
        elif self._older_attempt(item, data):
            return
        else:
            item.attempt += 1
        if data.get("attempt") is not None:
            item.attempt_id = data["attempt"]
        # Says so before the first page arrives.
        item.set_running()
        self._schedule_refresh()

    def _on_queued(self, data):
        item = self._active_items.get(data["task_id"])
        if item is None:
            item = self._new_row(data)
        elif self._older_attempt(item, data):
            return
        else:
            # Queued again (deferred, or a failed chapter asked for again):
            # no old pages, bar or error.
            item.attempt += 1
            item.set_waiting()
        if data.get("attempt") is not None:
            item.attempt_id = data["attempt"]
        if data.get("source"):
            item.source_key = data["source"]
        self._schedule_refresh()

    def _on_progress(self, data):
        item = self._row_for(data)
        if item:
            item.update_progress(data["current"], data["total"])

    def _on_complete(self, data):
        task_id = data["task_id"]
        item = self._row_for(data)
        if item:
            item.set_complete(data.get("path"), partial=data.get("partial"))
            attempt = item.attempt
            # A timer per completion, owned by the page: deleting the page
            # deletes it, so the move never runs on a deleted page. It
            # deletes itself once it has fired.
            move = QTimer(self)
            move.setSingleShot(True)
            move.setInterval(2000)
            move.timeout.connect(
                lambda tid=task_id, d=data, row=item, n=attempt:
                self._move_to_completed(tid, d, row=row, attempt=n))
            move.timeout.connect(move.deleteLater)
            move.start()
        self._schedule_refresh()

    def _on_error(self, data):
        item = self._row_for(data)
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
        if item is not None and data.get("attempt") is not None:
            # Attempt ids decide: an older attempt's cancel leaves the row.
            if not self._older_attempt(item, data):
                self._remove_row(task_id)
        elif item is not None and self.app.worker.is_pending(task_id):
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

    def _failed_records(self) -> dict:
        """Failed chapter records of manga still in the library."""
        titles = {m.get("title") for m in self.app.config.get("manga", [])}
        try:
            records = self.app.app_state.get_all_failed_chapters()
        except Exception:
            return {}
        return {title: chapters for title, chapters in records.items()
                if title in titles and chapters}

    def _retry_failed(self):
        """List each manga with failed records once and download exactly
        those chapters again (records stay until a copy is saved)."""
        records = self._failed_records()
        manga_list = [m for m in self.app.config.get("manga", [])
                      if m.get("title") in records]
        if self._retry_pending or not manga_list:
            return
        self._retry_pending = True
        self._retry_failed_btn.setEnabled(False)
        self.app.worker.check_updates(
            manga_list, self.app.app_state, self.app.config,
            force=True, queue_all=True, only_failed=True,
        )
        Toast(self, "Checking failed chapters...", kind="info")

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
        if getattr(self.app, "_closing", False):
            # Closing: a result from before the stop queues nothing.
            return
        if data.get("request_id") is not None:
            return
        if data.get("retry_failed"):
            # The Retry failed check has ended, however it went.
            self._retry_pending = False
            self._schedule_refresh()
        if check_failed_outright(data):
            return  # its error toast already says why
        if data.get("cancelled"):
            return  # "Cancel all" came while it was listing
        results = data.get("results", [])
        # Set by an explicit "Download All" / "Download from chapter" action.
        # Such a request must queue the resolved chapters regardless of mode;
        # the background sweep only auto-queues auto-mode manga.
        queue_all = data.get("queue_all", False)
        # An explicit redownload ("Download from chapter" with "Skip
        # chapters already downloaded" off) asked for recorded chapters too;
        # so does "Retry failed" (a failed redownload keeps its old copy).
        redownload = queue_all and data.get("redownload", False)
        retry_failed = queue_all and data.get("retry_failed", False)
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
                # chapter is already on disk): say which.
                Toast(self, admission_message(
                    0,
                    saved=sum(r.get("saved", 0) for r in results),
                    listed=sum(r.get("listed", 0) for r in results),
                    not_listed=sum(r.get("not_listed", 0) for r in results),
                    retry_failed=retry_failed,
                ), kind="info")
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

        with timed("downloads.admit"):
            message = self._admit(to_queue, results, queue_all=queue_all,
                                  redownload=redownload,
                                  retry_failed=retry_failed)
        # One statement, after admission, from what really happened.
        Toast(self, message, kind="success")

    def _admit(self, to_queue, results, *, queue_all, redownload,
               retry_failed) -> str:
        """Queue the selected chapters of ``to_queue``; returns the
        admission message (counts over all ``results``: a manga with
        nothing left to queue still has saved or unlisted chapters).
        Per manga once: the downloaded set and the Kindle settings. Each
        admitted attempt joins one download batch (the app's one summary
        for this request)."""
        from ...chapter_pipeline import manga_auto_downloads
        from ...email_settings import kindle_delivery_settings
        worker = self.app.worker
        delivery = self.app.config.delivery
        naming_template = delivery.naming_template
        # The live section: turning the hook off also stops queued chapters.
        post_processing = self.app.config.get("delivery.post_processing")
        delete_after_send = delivery.delete_after_send
        skip_saved = not (redownload or retry_failed)
        # Chapters already queued or running, before this request.
        pending = {task_id for task_id, flag in worker.active_tasks.items()
                   if not flag.is_set()}

        saved_now = 0
        jobs = []
        auto_batches: dict[str, dict[str, object]] = {}
        for r in to_queue:
            manga = r["manga"]
            m_title = manga.get("title", "")
            is_auto = manga_auto_downloads(manga)
            # Read once per manga in every mode: it decides the skip and,
            # for a redownload, which admitted chapters are downloaded again.
            downloaded = set(self.app.app_state.get_downloaded_chapters(m_title))
            kindle_cfg = kindle_delivery_settings(self.app.config, manga)
            for ch in r["chapters"]:
                # Issue #15: never re-queue a chapter that's already on
                # disk (one saved since the listing included). A
                # redownload or Retry failed is the caller that asked.
                if skip_saved and str(ch.number) in downloaded:
                    saved_now += 1
                    if is_auto:
                        batch = auto_batches.setdefault(
                            m_title, {"task_ids": [], "resolved": 0}
                        )
                        batch["resolved"] += 1
                    continue

                jobs.append({
                    "manga": manga,
                    "chapter": ch,
                    "kindle_cfg": kindle_cfg,
                    "task_id": f"{m_title}:{ch.number}",
                    "saved_before": str(ch.number) in downloaded,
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

        queued = already_queued = not_queued = again = 0
        titles = []
        batch_id = self.app.begin_download_batch()
        try:
            for job in jobs:
                task_id = worker.download_chapter(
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
                if task_id:
                    queued += 1
                    if job["saved_before"]:
                        again += 1
                    title = job["manga"].get("title", "")
                    if title not in titles:
                        titles.append(title)
                    self.app.add_batch_member(
                        batch_id, task_id,
                        worker.last_admitted_attempt(task_id))
                elif job["task_id"] in pending:
                    already_queued += 1
                else:
                    not_queued += 1
        finally:
            label = titles[0] if len(titles) == 1 else f"{len(titles)} manga"
            self.app.end_download_batch(batch_id, label)
            # Once per request, after admission: counts of queued work
            # (the sidebar's Downloads badge) are read again. Their
            # check_complete refresh ran before anything was queued.
            self.app.events.publish("downloads_admitted", {"queued": queued})

        saved = saved_now
        if queue_all and skip_saved:
            saved += sum(r.get("saved", 0) for r in results)
        return admission_message(
            queued, already_queued=already_queued, saved=saved,
            not_queued=not_queued,
            selected=sum(len(r["chapters"]) for r in to_queue),
            listed=sum(r.get("listed", 0) for r in results),
            not_listed=sum(r.get("not_listed", 0) for r in results),
            explicit=queue_all, again=again,
            retry_failed=retry_failed,
        )
