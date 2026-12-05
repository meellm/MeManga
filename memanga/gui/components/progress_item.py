"""
Download progress bar widget.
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
        title_label.setStyleSheet(f"font-size: {T.FONT_SIZE_SM}pt; font-weight: bold;")
        top.addWidget(title_label, 1)

        self._status_label = QLabel("Waiting")
        self._status_label.setTextFormat(Qt.TextFormat.PlainText)
        self._status_label.setStyleSheet(f"font-size: {T.FONT_SIZE_XS}pt; color: {T.FG_MUTED};")
        self._status_colour = T.FG_MUTED
        top.addWidget(self._status_label)

        if on_cancel:
            cancel_btn = QPushButton("x")
            cancel_btn.setFixedSize(22, 22)
            cancel_btn.setStyleSheet(
                # No padding: the app's button padding (6px 14px) is wider
                # than this 22px button and would leave the "x" no room,
                # as for the app's own icon buttons.
                f"QPushButton {{ background: transparent; border: none;"
                f" padding: 0; color: {T.FG_MUTED}; font-weight: bold; }}"
                # Keyboard focus ring (issue #396).
                f"QPushButton[focusVisible=\"true\"]:focus {{"
                f" border: 2px solid {T.tokens()['accent.primary']};"
                f" border-radius: 4px; padding: 0; }}"
            )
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

    def _show(self, state, text, colour, bar, tooltip="", description=None):
        self.state = state
        self._status_label.setText(text)
        self._status_label.setToolTip(tooltip)
        self._status_label.setAccessibleDescription(
            text if description is None else description)
        if colour != self._status_colour:
            # Restyled only on a colour change: cheap for many rows.
            self._status_label.setStyleSheet(
                f"font-size: {T.FONT_SIZE_XS}pt; color: {colour};")
            self._status_colour = colour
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
        self._show("queued", "Waiting", T.FG_MUTED, 0)

    def set_held(self, host: str):
        """Waiting because ``host`` asked us to wait; continues by itself."""
        self._held_host = host
        self._show("held", f"Waiting · {host} asked to wait", T.FG_MUTED, 0)

    def set_stopped(self, host: str):
        """Waiting until the user resumes: ``host`` kept asking us to wait."""
        self._held_host = host
        self._show("stopped", f"Stopped · {host} asked to wait", T.WARNING, 0,
                   tooltip="Press Resume all to try again.")

    def held_host(self):
        return self._held_host

    def set_running(self):
        """Started; no page fetched yet."""
        self._show("running", "Downloading", T.FG_MUTED, 0)

    def update_progress(self, current: int, total: int):
        if total > 0:
            self._show("running", f"{current}/{total} pages", T.FG_MUTED,
                       int(current / total * 100))

    def set_complete(self, path: str = None, partial=None):
        """Saved. ``partial`` (``{"failed_pages": [...], "total": n}``)
        marks a chapter kept with pages missing."""
        if partial:
            missing = len(partial.get("failed_pages") or [])
            total = partial.get("total") or 0
            of = f" of {total}" if total else ""
            self._show("partial", f"Saved · {missing}{of} page(s) missing",
                       T.WARNING, 100)
        else:
            self._show("saved", "Complete", T.SUCCESS, 100)

    def set_error(self, error: str, kept_copy: bool = False):
        # Issue #342: short label; the whole (redacted) error on hover,
        # for screen readers, and in the Notifications entry.
        text = f"Error: {summarize_error(error, 40)}"
        if kept_copy:
            text += " · existing copy kept"
        self._show("failed", text, T.ERROR, 0, tooltip=detail_tooltip(error),
                   description=redact_diagnostic(error))
