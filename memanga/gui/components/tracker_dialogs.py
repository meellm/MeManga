"""Dialogs of Settings → Trackers: connect a tracker, disconnect it, and
wait for tracker work before an import.

Each is opened with ``open()`` (no nested event loop) and deletes itself
when it closes. Every widget is made in ``build_body`` and shown or
hidden per step. The work runs in the app's tracker service; a dialog
only sends requests and receives their results by request number, through
the Settings page. When a dialog closes (Close, Cancel, Esc, the close
button, a click outside, app close), it stops receiving and cancels its
request in its ``finished`` handler: a sign-in that had not reached its
save stores nothing.

Secrets: the pasted token or address is handed to the service and the
field is cleared in the same call; the MyAnimeList sign-in address stays
in this dialog only, and reaches the clipboard only when "Copy address"
is pressed. Nothing here reads or clears the clipboard, logs, or shows a
toast. There is no embedded browser.
"""

from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton

from .. import tracker_texts as TT
from .modal import ModalDialog
from .wrapping_label import WrappingLabel

_SECRET_HINTS = (
    Qt.InputMethodHint.ImhHiddenText
    | Qt.InputMethodHint.ImhSensitiveData
    | Qt.InputMethodHint.ImhNoPredictiveText
    | Qt.InputMethodHint.ImhNoAutoUppercase
)


def _plain(text: str = "", *, hint: bool = False) -> WrappingLabel:
    """A plain-text line whose accessible name follows its text."""
    label = WrappingLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    if hint:
        label.setProperty("role", "hint")
    _set_text(label, text)
    return label


def _set_text(label: QLabel, text: str) -> None:
    label.setText(text)
    label.setAccessibleName(text)
    label.setVisible(bool(text))


def _button(text: str, name: str) -> QPushButton:
    button = QPushButton(text)
    button.setAccessibleName(name)
    button.setMinimumHeight(34)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    # One default per step, set explicitly (see _set_default).
    button.setAutoDefault(False)
    return button


def secret_field(name: str) -> QLineEdit:
    """A masked one-line field: no echo, so no copy or drag out of it,
    and input methods are asked not to keep or predict the text."""
    field = QLineEdit()
    field.setEchoMode(QLineEdit.EchoMode.Password)
    field.setInputMethodHints(_SECRET_HINTS)
    field.setDragEnabled(False)
    field.setAccessibleName(name)
    field.setMinimumHeight(34)
    return field


class _TrackerDialog(ModalDialog):
    """Shared parts: deleted on close, one default button at a time, and
    a layout fit after a text change."""

    def __init__(self, parent, title: str):
        super().__init__(parent, title=title, width=520)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # Buttons in a dialog are auto-default; without this Qt would make
        # the first of them (the close button) what Enter presses.
        self.cancel_btn.setAutoDefault(False)
        self._close_btn.setAutoDefault(False)

    def _set_default(self, button: QPushButton) -> None:
        for other in self.findChildren(QPushButton):
            if other is not button:
                other.setDefault(False)
        button.setDefault(True)

    def _relayout(self) -> None:
        """Fit the panel to new text now (see RemoveMangaModal)."""
        if not self.isVisible():
            return
        layouts = (self.body_layout, self.panel.layout(), self.layout())
        for layout in layouts:
            layout.invalidate()
        for layout in layouts:
            layout.activate()


class TrackerConnectDialog(_TrackerDialog):
    """Connect ``provider`` with the saved ``client_id``.

    ``service`` is the app's TrackerService; ``register(rid, receiver)``
    and ``unregister(rid)`` route a request's results to this dialog;
    ``on_closed(provider, save_pending)`` runs when it closes, with
    ``save_pending`` True when a save had started that this dialog did
    not show the end of."""

    def __init__(
        self,
        parent,
        *,
        provider: str,
        service: Any,
        client_id: str,
        register: Callable[[int, Callable[[Any], None]], None],
        unregister: Callable[[int], None],
        on_closed: Optional[Callable[[str, bool], None]] = None,
    ):
        self._provider = provider
        self._svc = service
        self._client_id = client_id
        self._register = register
        self._unregister = unregister
        self._on_closed = on_closed
        self._rid: Optional[int] = None
        self._url: Optional[str] = None  # the MyAnimeList address: a secret
        self._paste_mode = provider == "anilist"
        self._done = False
        super().__init__(parent, f"Connect {TT.label(provider)}")
        self.finished.connect(self._on_finished)

    # ── Widgets ────────────────────────────────────────────────────────

    def build_body(self):
        bl = self.body_layout
        p, name = self._provider, TT.label(self._provider)
        mal = p == "mal"

        self._intro = _plain(TT.connect_intro(p))
        bl.addWidget(self._intro)

        # Two rows: three buttons do not fit the panel's width in one, and
        # Qt would squeeze them below their labels. A row whose buttons
        # are all hidden takes no height.
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.open_btn = _button("Open sign-in page", f"Open {name} sign-in page")
        self.open_btn.clicked.connect(self._open_clicked)
        actions.addWidget(self.open_btn)
        self.copy_btn = _button("Copy address", f"Copy {name} sign-in address")
        self.copy_btn.clicked.connect(self._copy_clicked)
        actions.addWidget(self.copy_btn)
        actions.addStretch(1)
        bl.addLayout(actions)
        more = QHBoxLayout()
        more.setSpacing(8)
        self.paste_btn = _button(
            "Paste the address instead", "Paste the MyAnimeList address instead"
        )
        self.paste_btn.setProperty("variant", "ghost")
        self.paste_btn.clicked.connect(self._paste_clicked)
        more.addWidget(self.paste_btn)
        more.addStretch(1)
        bl.addLayout(more)
        # The MyAnimeList address exists only once a sign-in started.
        self.copy_btn.setVisible(not mal)
        self.paste_btn.setVisible(mal)

        self.waiting = _plain()
        bl.addWidget(self.waiting)

        self.field_label = QLabel("Redirected address" if mal else "Token or address")
        self.field = secret_field(
            "MyAnimeList redirected address" if mal else "AniList token or address"
        )
        self.field_label.setBuddy(self.field)
        self.field.textChanged.connect(self._update_connect)
        self.connect_btn = _button("Connect", f"Connect {name}")
        self.connect_btn.clicked.connect(self._connect_clicked)
        bl.addWidget(self.field_label)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.field, 1)
        row.addWidget(self.connect_btn)
        bl.addLayout(row)
        self.field_hint = _plain(
            TT.MAL_PASTE_HINT if mal else TT.ANILIST_PASTE_HINT, hint=True
        )
        bl.addWidget(self.field_hint)

        self.status = _plain()
        bl.addWidget(self.status)
        self.question = _plain()
        bl.addWidget(self.question)
        self.outcome = _plain()
        bl.addWidget(self.outcome)

        self.switch_btn = _button("Switch account", f"Switch {name} account")
        self.switch_btn.clicked.connect(self._switch_clicked)
        self.switch_btn.hide()
        self.foot_layout.addWidget(self.switch_btn)
        self.close_done_btn = _button("Close", "Close")
        self.close_done_btn.clicked.connect(self.accept)
        self.close_done_btn.hide()
        self.foot_layout.addWidget(self.close_done_btn)

        self._show_paste_form(not mal)
        if mal:
            self._set_default(self.open_btn)
        self._update_connect()
        self.open_btn.setFocus()

    def _show_paste_form(self, shown: bool) -> None:
        for widget in (self.field_label, self.field, self.connect_btn, self.field_hint):
            widget.setVisible(shown)
        if shown:
            self._set_default(self.connect_btn)

    def _update_connect(self, *_):
        if self._provider == "mal":
            # A pasted address belongs to a running sign-in (its state);
            # with none, Connect would only clear the field.
            ready = self._rid is not None and self._paste_mode
        else:
            ready = self._rid is None
        self.connect_btn.setEnabled(bool(self.field.text()) and ready and not self._done)

    def _set_working(self, working: bool) -> None:
        for widget in (self.open_btn, self.paste_btn, self.field):
            widget.setEnabled(not working)
        self._update_connect()

    # ── Actions ────────────────────────────────────────────────────────

    def _anilist_url(self) -> Optional[str]:
        from ...trackers import auth

        try:
            return auth.anilist_authorize_url(self._client_id)
        except ValueError:
            return None

    def _open_clicked(self):
        if self._provider == "anilist":
            url = self._anilist_url()
            if url:
                QDesktopServices.openUrl(QUrl(url))
            return
        if self._rid is None:
            self._start_mal(listen=not self._paste_mode)
        elif self._url:
            QDesktopServices.openUrl(QUrl(self._url))

    def _copy_clicked(self):
        url = self._anilist_url() if self._provider == "anilist" else self._url
        if url:
            QGuiApplication.clipboard().setText(url)

    def _paste_clicked(self):
        self._paste_mode = True
        _set_text(self.waiting, "")
        self._show_paste_form(True)
        if self._rid is None:
            self._start_mal(listen=False)
        else:
            self._svc.stop_listening(self._rid)
        self.paste_btn.hide()
        self._update_connect()
        self._relayout()

    def _start_mal(self, *, listen: bool) -> None:
        _set_text(self.status, "")
        _set_text(self.waiting, "")
        self._track(self._svc.begin_mal(listen=listen))
        self.open_btn.setEnabled(False)
        self._update_connect()

    def _track(self, rid: int) -> None:
        self._rid = rid
        self._register(rid, self._on_result)

    def _connect_clicked(self):
        if not self.connect_btn.isEnabled():
            return
        text = self.field.text()
        # Handed over and gone from the field in the same call.
        self.field.clear()
        if not text:
            return
        _set_text(self.status, "")
        if self._provider == "anilist":
            self._track(self._svc.connect_anilist(text))
        elif self._rid is None or not self._svc.paste_mal(self._rid, text):
            del text
            return
        del text
        self._set_working(True)
        self._relayout()

    def _switch_clicked(self):
        if self._rid is not None and self._svc.confirm(self._rid):
            self.switch_btn.hide()
            _set_text(self.question, "")

    # ── Results ────────────────────────────────────────────────────────

    def _on_result(self, result: Any) -> None:
        step = result.step
        if step == "started":
            self._url = result.data.get("url")
            self.copy_btn.show()
            if result.data.get("listening"):
                _set_text(self.waiting, TT.waiting_text(result.data.get("minutes")))
            else:
                self._show_paste_form(True)
                self.paste_btn.hide()
            self.open_btn.setEnabled(True)
            if self._url:
                # The listener, when asked for, is already bound.
                QDesktopServices.openUrl(QUrl(self._url))
        elif step == "checking":
            _set_text(self.waiting, "")
            _set_text(self.status, TT.checking_text(self._provider))
            self._set_working(True)
        elif step == "confirm":
            _set_text(self.status, "")
            _set_text(self.question, TT.switch_question(self._provider, result.data))
            self.switch_btn.show()
            # The safe answer is the default.
            self._set_default(self.cancel_btn)
            self.cancel_btn.setFocus()
        elif step == "saving":
            _set_text(self.status, TT.SAVING_TEXT)
            self.switch_btn.hide()
            _set_text(self.question, "")
            self.cancel_btn.setEnabled(False)
        elif step == "connected":
            self._finish_request()
            self._done = True
            for widget in (
                self._intro, self.open_btn, self.copy_btn, self.paste_btn,
                self.waiting, self.field_label, self.field, self.connect_btn,
                self.field_hint, self.status, self.question, self.switch_btn,
                self.cancel_btn,
            ):
                widget.hide()
            _set_text(self.outcome, "\n".join(TT.connected_lines(self._provider, result.data)))
            self.close_done_btn.show()
            self._set_default(self.close_done_btn)
            self.close_done_btn.setFocus()
        elif step == "failed":
            self._finish_request()
            self._url = None
            text = TT.failure_text(result.code, self._provider, result.data)
            _set_text(self.status, text or "")
            _set_text(self.waiting, "")
            _set_text(self.question, "")
            self.switch_btn.hide()
            self.cancel_btn.setEnabled(True)
            if self._provider == "mal":
                self.copy_btn.hide()
                if result.code in ("port_in_use", "no_listener"):
                    self._paste_mode = True
                self._show_paste_form(self._paste_mode)
                self.paste_btn.setVisible(not self._paste_mode)
                if self._paste_mode:
                    # The ended sign-in cannot take a paste: say how to
                    # start a new one (Connect stays off until then).
                    _set_text(self.waiting, TT.MAL_START_AGAIN)
                self._set_default(self.open_btn)
            self._set_working(False)
            if self._provider == "mal":
                self.open_btn.setFocus()
            else:
                self.field.setFocus()
        self._relayout()

    def _finish_request(self) -> None:
        if self._rid is not None:
            self._unregister(self._rid)
        self._rid = None

    def _on_finished(self, _code: int) -> None:
        rid, self._rid = self._rid, None
        self._url = None
        self.field.clear()
        save_pending = False
        if rid is not None:
            self._unregister(rid)
            save_pending = self._svc.cancel(rid) is False
        if self._on_closed is not None:
            self._on_closed(self._provider, save_pending)


class TrackerDisconnectDialog(_TrackerDialog):
    """Confirm and run a disconnect. Cancel is the default."""

    def __init__(
        self,
        parent,
        *,
        provider: str,
        service: Any,
        name: Any,
        links: int,
        register: Callable[[int, Callable[[Any], None]], None],
        unregister: Callable[[int], None],
        on_closed: Optional[Callable[[str, bool], None]] = None,
    ):
        self._provider = provider
        self._svc = service
        self._name = name
        self._links = links
        self._register = register
        self._unregister = unregister
        self._on_closed = on_closed
        self._rid: Optional[int] = None
        super().__init__(parent, f"Disconnect {TT.label(provider)}")
        self.finished.connect(self._on_finished)

    def build_body(self):
        bl = self.body_layout
        name = TT.label(self._provider)
        self.question = _plain(TT.disconnect_question(self._provider, self._name))
        bl.addWidget(self.question)
        self.forget_check = QCheckBox(TT.forget_links_label(self._links))
        self.forget_check.setAccessibleName(TT.forget_links_label(self._links))
        self.forget_check.setChecked(False)
        self.forget_check.setVisible(self._links > 0)
        bl.addWidget(self.forget_check)
        self.status = _plain()
        bl.addWidget(self.status)
        self.outcome = _plain()
        bl.addWidget(self.outcome)

        self.disconnect_btn = _button("Disconnect", f"Disconnect {name}")
        self.disconnect_btn.setProperty("variant", "danger")
        self.disconnect_btn.clicked.connect(self._disconnect_clicked)
        self.foot_layout.addWidget(self.disconnect_btn)
        self.close_done_btn = _button("Close", "Close")
        self.close_done_btn.clicked.connect(self.accept)
        self.close_done_btn.hide()
        self.foot_layout.addWidget(self.close_done_btn)
        # Enter must not disconnect by accident.
        self._set_default(self.cancel_btn)
        self.cancel_btn.setFocus()

    def _disconnect_clicked(self):
        if self._rid is not None:
            return
        self.disconnect_btn.setEnabled(False)
        self.forget_check.setEnabled(False)
        _set_text(self.status, "")
        rid = self._svc.disconnect(self._provider, self.forget_check.isChecked())
        self._rid = rid
        self._register(rid, self._on_result)

    def _on_result(self, result: Any) -> None:
        if result.step == "saving":
            _set_text(self.status, TT.REMOVING_TEXT)
            self.cancel_btn.setEnabled(False)
        elif result.step == "disconnected":
            self._finish_request()
            for widget in (self.question, self.forget_check, self.status,
                           self.disconnect_btn, self.cancel_btn):
                widget.hide()
            _set_text(
                self.outcome,
                "\n".join(TT.disconnected_lines(self._provider, result.data)),
            )
            self.close_done_btn.show()
            self._set_default(self.close_done_btn)
            self.close_done_btn.setFocus()
        elif result.step == "failed":
            self._finish_request()
            _set_text(
                self.status,
                TT.failure_text(result.code, self._provider, result.data) or "",
            )
            self.cancel_btn.setEnabled(True)
            self.disconnect_btn.setEnabled(True)
            self.forget_check.setEnabled(True)
            self._set_default(self.cancel_btn)
        self._relayout()

    def _finish_request(self) -> None:
        if self._rid is not None:
            self._unregister(self._rid)
        self._rid = None

    def _on_finished(self, _code: int) -> None:
        rid, self._rid = self._rid, None
        save_pending = False
        if rid is not None:
            self._unregister(rid)
            save_pending = self._svc.cancel(rid) is False
        if self._on_closed is not None:
            self._on_closed(self._provider, save_pending)


class TrackerWaitDialog(_TrackerDialog):
    """Shown while an import waits for a running tracker job. The page
    accepts it when the job has ended; Cancel or Esc rejects it."""

    def __init__(self, parent):
        super().__init__(parent, "Import")

    def build_body(self):
        self.text = _plain(TT.IMPORT_WAIT)
        self.body_layout.addWidget(self.text)
        self._set_default(self.cancel_btn)
        self.cancel_btn.setFocus()
