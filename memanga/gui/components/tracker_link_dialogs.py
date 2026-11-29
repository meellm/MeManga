"""Link and Unlink dialogs of a series' Detail page.

Both run offline in the app's tracker service and receive their results
by request number (registered through the app). A request can be
cancelled until its job starts; from then it is a short local save that
cannot be stopped, and the dialog stays until its result. Each dialog
ends its request once, in its ``finished`` handler, and deletes itself
when it closes.

Every widget is made in ``build_body`` with its parent, before it gets a
text. The typed id or address is handed to the service, never logged,
shown elsewhere or put on the bus.
"""

from typing import Any, Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton, QWidget

from .. import tracker_texts as TT
from .tracker_dialogs import _TrackerDialog
from .wrapping_label import WrappingLabel

Register = Callable[[int, Callable[[Any], None]], None]


def _label(parent: QWidget) -> WrappingLabel:
    label = WrappingLabel("", parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setVisible(False)
    return label


def _show_text(label: QLabel, text: str) -> None:
    label.setText(text)
    label.setAccessibleName(text)
    label.setVisible(bool(text))


def _button(parent: QWidget, text: str, name: str) -> QPushButton:
    button = QPushButton(parent)
    button.setText(text)
    button.setAccessibleName(name)
    button.setMinimumHeight(34)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoDefault(False)  # one default per step (_set_default)
    return button


class _LinkRequestDialog(_TrackerDialog):
    """Shared parts: one request at a time, cancelled until it starts."""

    def __init__(self, parent, title: str, *, series: str, provider: str, service: Any,
                 register: Register, unregister: Callable[[int], None],
                 on_closed: Optional[Callable[[Any], None]] = None):
        self._series = series
        self._provider = provider
        self._svc = service
        self._register = register
        self._unregister = unregister
        self._on_closed = on_closed
        self._rid: Optional[int] = None
        self._started = False  # the job started: it runs to its result
        self._closed = False
        self.outcome: Any = None  # (step, data) of a result that closed it
        super().__init__(parent, title)
        self.finished.connect(self._on_finished)

    def _send(self, rid: int) -> None:
        self._rid = rid
        self._started = False
        self._register(rid, self._on_result)

    def _end_request(self) -> None:
        if self._rid is not None:
            self._unregister(self._rid)
        self._rid = None
        self._started = False

    def _on_result(self, result: Any) -> None:
        if self._closed or result.request != self._rid:
            return
        if result.step == "saving":
            self._started = True
            self.cancel_btn.setEnabled(False)
            return
        self._end_request()
        self.cancel_btn.setEnabled(True)
        self._result(result)
        self._relayout()

    def _result(self, result: Any) -> None:
        raise NotImplementedError

    def reject(self):
        """Cancel, Esc, the close button and a click outside: while the
        request waits it is cancelled and the dialog closes; once its job
        started the dialog stays until the result."""
        if self._rid is not None:
            if self._started:
                return
            if not self._svc.cancel(self._rid):
                self._started = True
                self.cancel_btn.setEnabled(False)
                return
            self._end_request()
        super().reject()

    def _on_finished(self, _code: int) -> None:
        self._closed = True
        rid, self._rid = self._rid, None
        if rid is not None:
            self._unregister(rid)
            self._svc.cancel(rid)
        if self._on_closed is not None:
            self._on_closed(self.outcome)


class TrackerLinkDialog(_LinkRequestDialog):
    """Enter an id or a page address; Link. Another id on the series asks
    before it is replaced; Back changes nothing."""

    def __init__(self, parent, *, series: str, provider: str, service: Any,
                 register: Register, unregister: Callable[[int], None],
                 on_closed: Optional[Callable[[Any], None]] = None):
        self._replace_id: Optional[int] = None
        self.step = "enter"
        super().__init__(parent, TT.link_title(provider), series=series,
                         provider=provider, service=service, register=register,
                         unregister=unregister, on_closed=on_closed)

    def build_body(self):
        body, foot = self._body_w, self.foot_layout.parentWidget()
        bl = self.body_layout
        self.intro = _label(body)
        bl.addWidget(self.intro)
        self.field = QLineEdit(body)
        self.field.setMinimumHeight(34)
        bl.addWidget(self.field)
        self.message = _label(body)
        bl.addWidget(self.message)
        self.question = _label(body)
        bl.addWidget(self.question)
        self.status = _label(body)
        bl.addWidget(self.status)
        # A plain footer button, like Cancel: the footer's own style sheet
        # paints every button on its surface, so the accent variant would
        # keep only its dark text and lose its fill there.
        self.link_btn = _button(foot, "Link", TT.link_name(self._provider))
        self.foot_layout.addWidget(self.link_btn)
        self.replace_btn = _button(foot, TT.REPLACE_LABEL, TT.REPLACE_LABEL)
        self.foot_layout.addWidget(self.replace_btn)
        self.back_btn = _button(foot, "Back", "Back")
        self.foot_layout.addWidget(self.back_btn)
        # Texts and signals once everything has its parent.
        self.field.setAccessibleName(TT.link_field_name(self._provider))
        self.field.setPlaceholderText(TT.link_field_name(self._provider))
        self.field.textChanged.connect(self._update)
        # Return in the field is not connected here: the field passes the
        # key on to the dialog, which presses its default button, Link
        # (off while the field is empty). Handling it here as well would
        # submit, make Cancel the default, and then let the same key press
        # Cancel.
        self.link_btn.clicked.connect(self._link_clicked)
        self.replace_btn.clicked.connect(self._replace_clicked)
        self.back_btn.clicked.connect(self._back_clicked)
        self._show_enter("")

    def _update(self, *_):
        self.link_btn.setEnabled(bool(self.field.text().strip()))

    def _show_enter(self, message: str) -> None:
        self.step = "enter"
        self._replace_id = None
        _show_text(self.intro, TT.link_intro(self._provider))
        self.field.setVisible(True)
        _show_text(self.message, message)
        _show_text(self.question, "")
        _show_text(self.status, "")
        self.link_btn.setVisible(True)
        self.cancel_btn.setVisible(True)
        self.replace_btn.setVisible(False)
        self.back_btn.setVisible(False)
        self._update()
        self._set_default(self.link_btn)
        self.field.setFocus()

    def _show_working(self, waiting: bool) -> None:
        self.step = "working"
        for label in (self.intro, self.message, self.question):
            _show_text(label, "")
        self.field.setVisible(False)
        _show_text(self.status, TT.LINK_WAITING if waiting else TT.LINKING)
        for button in (self.link_btn, self.replace_btn, self.back_btn):
            button.setVisible(False)
        self.cancel_btn.setVisible(True)
        self._set_default(self.cancel_btn)
        self.cancel_btn.setFocus()

    def _show_replace(self, old: Any, new: Any) -> None:
        self.step = "replace"
        self._replace_id = old if isinstance(old, int) else None
        for label in (self.intro, self.message, self.status):
            _show_text(label, "")
        self.field.setVisible(False)
        _show_text(self.question, TT.replace_question(self._series, self._provider, old, new))
        self.link_btn.setVisible(False)
        self.cancel_btn.setVisible(False)
        self.replace_btn.setVisible(True)
        self.back_btn.setVisible(True)
        self._set_default(self.back_btn)
        self.back_btn.setFocus()

    def _request(self, replace_id: Optional[int]) -> None:
        text = self.field.text().strip()
        if self._rid is not None or not text:
            return
        waiting = bool(self._svc.busy)
        rid = self._svc.link(self._series, self._provider, text, replace_id=replace_id)
        self._send(rid)
        self._show_working(waiting)
        self._relayout()

    def _link_clicked(self):
        if self.step == "enter":
            self._request(None)

    def _replace_clicked(self):
        if self.step == "replace" and self._replace_id is not None:
            self._request(self._replace_id)

    def _back_clicked(self):
        if self.step == "replace":
            self._show_enter("")
            self._relayout()

    def _result(self, result: Any) -> None:
        if result.step == "linked":
            self.outcome = (result.step, dict(result.data))
            self.accept()
            return
        if result.step == "failed" and result.code == "other_id":
            self._show_replace(result.data.get("existing_id"), result.data.get("id"))
            return
        self._show_enter(TT.link_failure_text(result.code, self._provider, result.data))


class TrackerUnlinkDialog(_LinkRequestDialog):
    """Ask, then unlink. Cancel is the default."""

    def __init__(self, parent, *, series: str, provider: str, waiting: bool, service: Any,
                 register: Register, unregister: Callable[[int], None],
                 on_closed: Optional[Callable[[Any], None]] = None):
        self._waiting = bool(waiting)
        super().__init__(parent, TT.unlink_title(provider), series=series,
                         provider=provider, service=service, register=register,
                         unregister=unregister, on_closed=on_closed)

    def build_body(self):
        body, foot = self._body_w, self.foot_layout.parentWidget()
        self.question = _label(body)
        self.body_layout.addWidget(self.question)
        self.status = _label(body)
        self.body_layout.addWidget(self.status)
        self.unlink_btn = _button(foot, "Unlink", TT.unlink_name(self._provider))
        self.unlink_btn.setProperty("variant", "danger")
        self.foot_layout.addWidget(self.unlink_btn)
        self.close_done_btn = _button(foot, "Close", "Close")
        self.close_done_btn.setVisible(False)
        self.foot_layout.addWidget(self.close_done_btn)
        _show_text(self.question,
                   TT.unlink_question(self._series, self._provider, self._waiting))
        self.unlink_btn.clicked.connect(self._unlink_clicked)
        self.close_done_btn.clicked.connect(self.accept)
        # Enter must not unlink by accident.
        self._set_default(self.cancel_btn)
        self.cancel_btn.setFocus()

    def _unlink_clicked(self):
        if self._rid is not None:
            return
        waiting = bool(self._svc.busy)
        self._send(self._svc.unlink(self._series, self._provider))
        self.unlink_btn.setVisible(False)
        _show_text(self.status, TT.LINK_WAITING if waiting else TT.UNLINKING)
        self._set_default(self.cancel_btn)
        self.cancel_btn.setFocus()
        self._relayout()

    def _result(self, result: Any) -> None:
        if result.step == "unlinked":
            self.outcome = (result.step, dict(result.data))
            self.accept()
            return
        _show_text(self.status, TT.link_failure_text(result.code, self._provider, result.data))
        self.cancel_btn.setVisible(False)
        self.close_done_btn.setVisible(True)
        self._set_default(self.close_done_btn)
        self.close_done_btn.setFocus()
