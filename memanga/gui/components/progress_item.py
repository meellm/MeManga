"""
Download progress bar widget.

Styled by role in the app style sheet (``dl_row_title``, ``dl_row_status``
with a ``tone``, ``variant="row_x"``), like the Detail chapter rows: no
style sheet per row widget, and rows follow a theme switch.
"""

from PySide6.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QProgressBar
from PySide6.QtCore import Qt
from ...output import redact_diagnostic
from .. import theme as T
from .error_details import detail_tooltip, summarize_error


class ProgressItem(QFrame):
    """A single download progress entry.

    The row is always in one ``state``: ``queued``, ``held`` or
    ``stopped`` (waiting; the source asked us to wait), ``running``,
    ``saved``, ``partial`` or ``failed``. Each setter below sets the text,
    colour, tooltip, bar and the meaning of the "x" button together; the
    bar is above 0 only while running or once saved.
    """

    WAITING_STATES = ("queued", "held", "stopped")
    LIVE_STATES = WAITING_STATES + ("running",)

    def __init__(self, parent, task_id: str, title: str, chapter: str, on_cancel=None):
        super().__init__(parent)
        self.setProperty("class", "card")
        self.task_id = task_id
        self.state = "queued"
        # Bumped by the page each time this chapter is queued or started
        # again, so a timer set for an earlier attempt can tell.
        self.attempt = 0
        # The worker's attempt id this row shows (None until an event
        # carries one); events of an older attempt are ignored.
        self.attempt_id = None
        # The worker's source key, from the queued event; None until known.
        self.source_key = None
        self._held_host = None
        self._cancel_btn = None
        self._row_label = f"{title} - Ch. {chapter}"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(T.PAD_MD, T.PAD_SM, T.PAD_MD, T.PAD_SM)
        layout.setSpacing(T.PAD_XS)

        top = QHBoxLayout()
        title_label = QLabel(f"{title} - Ch. {chapter}")
        title_label.setProperty("role", "dl_row_title")
        top.addWidget(title_label, 1)

        self._status_label = QLabel("Waiting")
        self._status_label.setTextFormat(Qt.TextFormat.PlainText)
        self._status_label.setProperty("role", "dl_row_status")
        self._status_label.setProperty("tone", "muted")
        self._tone = "muted"
        top.addWidget(self._status_label)

        if on_cancel:
            cancel_btn = QPushButton("x")
            cancel_btn.setFixedSize(22, 22)
            # Transparent, no padding (the app's 6px 14px would leave the
            # "x" no room in 22px) and its own focus ring (issue #396):
            # QPushButton[variant="row_x"] in the app style sheet.
            cancel_btn.setProperty("variant", "row_x")
            cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            # "x" is a glyph, not a label (issue #394).
            cancel_btn.setToolTip("Cancel download")
            cancel_btn.setAccessibleName("Cancel download")
            cancel_btn.setAccessibleDescription(f"{title} - Ch. {chapter}")
            cancel_btn.clicked.connect(lambda: on_cancel(task_id))
            top.addWidget(cancel_btn)
            self._cancel_btn = cancel_btn

        layout.addLayout(top)

        self._progress = QProgressBar()
        self._progress.setMaximum(100)
        self._progress.setValue(0)
        self._progress.setFixedHeight(6)
        self._progress.setTextVisible(False)
        self._progress.setAccessibleName("Download progress")
        self._progress.setAccessibleDescription(f"{title} - Ch. {chapter}")
        layout.addWidget(self._progress)

    # ── State setters ────────────────────────────────────────────────

    def _show(self, state, text, tone, bar, tooltip="", description=None):
        """``tone``: muted, warn, ok or error (the status colour)."""
        self.state = state
        self._status_label.setText(text)
        self._status_label.setToolTip(tooltip)
        self._status_label.setAccessibleDescription(
            text if description is None else description)
        if tone != self._tone:
            # Repolished only on a tone change: cheap for many rows. The
            # style sheet reads the property when the widget is polished.
            label = self._status_label
            label.setProperty("tone", tone)
            label.style().unpolish(label)
            label.style().polish(label)
            self._tone = tone
        self._progress.setValue(bar)
        if self._cancel_btn is not None:
            # A failed row has nothing left to cancel: "x" dismisses it.
            name = "Dismiss" if state == "failed" else "Cancel download"
            self._cancel_btn.setToolTip(name)
            self._cancel_btn.setAccessibleName(name)
        if state not in ("held", "stopped"):
            self._held_host = None

    def set_waiting(self):
        """Queued, not started: no pages, no earlier error."""
        self._show("queued", "Waiting", "muted", 0)

    def set_held(self, host: str):
        """Waiting because ``host`` asked us to wait; continues by itself."""
        self._held_host = host
        self._show("held", f"Waiting · {host} asked to wait", "muted", 0)

    def set_stopped(self, host: str):
        """Waiting until the user resumes: ``host`` kept asking us to wait."""
        self._held_host = host
        self._show("stopped", f"Stopped · {host} asked to wait", "warn", 0,
                   tooltip="Press Resume all to try again.")

    def held_host(self):
        return self._held_host

    def set_running(self):
        """Started; no page fetched yet."""
        self._show("running", "Downloading", "muted", 0)

    def update_progress(self, current: int, total: int):
        if total > 0:
            self._show("running", f"{current}/{total} pages", "muted",
                       int(current / total * 100))

    def set_complete(self, path: str = None, partial=None):
        """Saved. ``partial`` (``{"failed_pages": [...], "total": n}``)
        marks a chapter kept with pages missing."""
        if partial:
            missing = len(partial.get("failed_pages") or [])
            total = partial.get("total") or 0
            of = f" of {total}" if total else ""
            self._show("partial", f"Saved · {missing}{of} page(s) missing",
                       "warn", 100)
        else:
            self._show("saved", "Complete", "ok", 100)

    def set_error(self, error: str, kept_copy: bool = False):
        # Issue #342: short label; the whole (redacted) error on hover,
        # for screen readers, and in the Notifications entry.
        text = f"Error: {summarize_error(error, 40)}"
        if kept_copy:
            text += " · existing copy kept"
        self._show("failed", text, "error", 0, tooltip=detail_tooltip(error),
                   description=redact_diagnostic(error))
