"""Dialogs of Settings → Trackers: connect a tracker, disconnect it, wait
for tracker work before an import, and Sync now.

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

Sync now never applies anything before Apply, and Apply is never the
default button. Held rows are separate decisions: each has its own
checkbox, unticked, with its whole consequence shown above it; nothing
ticks them together and no tick outlives the dialog.
"""

import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from .. import tracker_texts as TT
from ..tracker_service import sync_counts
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

    def __init__(self, parent, title: str, width: int = 520):
        super().__init__(parent, title=title, width=width)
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


# ── Sync now ────────────────────────────────────────────────────────────

# Rows shown before a list scrolls.
LIST_ROWS = 6


def read_only_list(name: str) -> QListWidget:
    """A list the user reads and scrolls but never changes: one Tab stop,
    arrow keys inside, no selection, nothing checkable; a long line
    scrolls sideways (never elided) and its tooltip holds all of it."""
    view = QListWidget()
    view.setAccessibleName(name)
    view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    view.setUniformItemSizes(True)  # one line each
    view.setWordWrap(False)
    view.setTextElideMode(Qt.TextElideMode.ElideNone)
    view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    view.hide()
    return view


def fill_list(view: QListWidget, lines: List[str]) -> None:
    view.clear()
    for line in lines:
        item = QListWidgetItem(line)
        # Qt's default flags make an item selectable and checkable.
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setToolTip(line)
        view.addItem(item)
    if lines:
        row = max(view.sizeHintForRow(0), view.fontMetrics().height() + 4)
        bar = view.horizontalScrollBar().sizeHint().height()
        view.setFixedHeight(min(len(lines), LIST_ROWS) * row + 2 * view.frameWidth()
                            + bar + 2)
    view.setVisible(bool(lines))


class TrackerSyncDialog(_TrackerDialog):
    """Sync now: read every connected tracker, review, Apply.

    ``service`` is the app's TrackerService; ``providers`` the connected
    trackers (for the reading line); ``get_block(provider)`` reads an
    account block from state (for a back-off time); ``on_closed(rid)``
    runs when the dialog closes, with the request number when an apply
    was still running (its outcome then goes to Notifications), else
    None."""

    def __init__(
        self,
        parent,
        *,
        service: Any,
        providers: List[str],
        register: Callable[[int, Callable[[Any], None]], None],
        unregister: Callable[[int], None],
        get_block: Callable[[str], Any] = lambda provider: None,
        on_closed: Optional[Callable[[Optional[int]], None]] = None,
    ):
        self._svc = service
        self._providers = list(providers)
        self._register = register
        self._unregister = unregister
        self._get_block = get_block
        self._on_closed = on_closed
        self._rid: Optional[int] = None
        self._data: Optional[Dict[str, Any]] = None
        self._held: List[Tuple[Dict[str, Any], QCheckBox, QLabel, QLabel]] = []
        self._applying = False
        self._updating = False
        super().__init__(parent, TT.SYNC_TITLE, width=640)
        self.finished.connect(self._on_finished)
        QApplication.instance().focusChanged.connect(self._follow_focus)
        self._start()

    # ── Widgets ────────────────────────────────────────────────────────

    def build_body(self):
        bl = self.body_layout
        self._scroll = QScrollArea()
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Not a Tab stop; the dialog moves the focused control into view.
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._content = QWidget()
        cl = QVBoxLayout(self._content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(10)

        self.status = _plain()
        self.duration = _plain(hint=True)
        self.read_at = _plain(hint=True)
        self.raise_box = QCheckBox()
        self.raise_box.toggled.connect(self._update)
        self.raise_list = read_only_list("Raise the progress here")
        self.send_box = QCheckBox()
        self.send_box.toggled.connect(self._update)
        self.send_list = read_only_list("Send to the trackers")
        self.held_heading = _plain()
        self._held_area = QWidget()
        self._held_layout = QVBoxLayout(self._held_area)
        self._held_layout.setContentsMargins(0, 0, 0, 0)
        self._held_layout.setSpacing(6)
        self.notes_heading = _plain()
        self.notes_list = read_only_list("Notes")
        self.outcome = _plain()
        self.result_text = _plain()
        self.results_list = read_only_list("Results")
        for widget in (self.status, self.duration, self.read_at, self.raise_box,
                       self.raise_list, self.send_box, self.send_list,
                       self.held_heading, self._held_area, self.notes_heading,
                       self.notes_list, self.result_text, self.outcome,
                       self.results_list):
            cl.addWidget(widget)
        cl.addStretch(1)
        for widget in (self.raise_box, self.send_box, self._held_area):
            widget.hide()
        self._scroll.setWidget(self._content)
        bl.addWidget(self._scroll)
        # Above the buttons, outside the scroll area: what Apply will do.
        self.summary = _plain()
        bl.addWidget(self.summary)

        self.read_again_btn = _button("Read again", "Read the trackers again")
        self.read_again_btn.clicked.connect(self._read_again)
        self.apply_btn = _button("Apply", "Apply")
        self.apply_btn.clicked.connect(self._apply)
        self.stop_btn = _button("Stop", "Stop the sync")
        self.stop_btn.clicked.connect(self._stop)
        self.close_done_btn = _button("Close", "Close")
        self.close_done_btn.clicked.connect(self.accept)
        at = self.foot_layout.indexOf(self.cancel_btn)
        self.foot_layout.insertWidget(at, self.read_again_btn)
        self.foot_layout.insertWidget(at + 1, self.apply_btn)
        self.foot_layout.addWidget(self.stop_btn)
        self.foot_layout.addWidget(self.close_done_btn)

    def _buttons(self, shown, default: QPushButton) -> None:
        for button in (self.read_again_btn, self.apply_btn, self.stop_btn,
                       self.cancel_btn, self.close_done_btn):
            button.setVisible(button in shown)
        self._set_default(default)

    def _review_widgets(self):
        return (self.read_at, self.raise_box, self.raise_list, self.send_box,
                self.send_list, self.held_heading, self._held_area,
                self.notes_heading, self.notes_list, self.summary)

    def _clear(self) -> None:
        for widget in self._review_widgets():
            widget.hide()
        for widget in (self.status, self.duration, self.result_text, self.outcome):
            _set_text(widget, "")
        self.results_list.hide()
        for _row, box, statement, need in self._held:
            for widget in (statement, box, need):
                self._held_layout.removeWidget(widget)
                widget.deleteLater()
        self._held = []

    def _order(self) -> None:
        """Tab in visual order: the sections, each held box, the lists,
        then the buttons."""
        chain = [self._close_btn, self.raise_box, self.raise_list, self.send_box,
                 self.send_list]
        chain += [box for _row, box, _s, _n in self._held]
        chain += [self.notes_list, self.results_list]
        chain += [self.foot_layout.itemAt(i).widget()
                  for i in range(self.foot_layout.count())
                  if self.foot_layout.itemAt(i).widget() is not None]
        for first, second in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, second)

    def _fit(self) -> None:
        """The body is at most what the window leaves beside the head and
        the foot; beyond that it scrolls."""
        panel = self.panel.layout()
        head = panel.itemAt(0).widget().sizeHint().height()
        foot = panel.itemAt(panel.count() - 1).widget().sizeHint().height()
        m = self.body_layout.contentsMargins()
        summary = self.summary.sizeHint().height() if self.summary.isVisible() else 0
        room = (self.height() - 48 - head - 1 - foot - m.top() - m.bottom()
                - self.body_layout.spacing() - summary)
        room = max(160, room)
        width = max(1, self._scroll.viewport().width())
        layout = self._content.layout()
        need = (layout.totalHeightForWidth(width) if layout.hasHeightForWidth()
                else self._content.sizeHint().height())
        self._scroll.setFixedHeight(min(max(need, 1), room))
        self._relayout()

    def showEvent(self, event):
        super().showEvent(event)
        self._fit()

    def _follow_focus(self, _old, now) -> None:
        try:
            if now is not None and self._content.isAncestorOf(now):
                self._scroll.ensureWidgetVisible(now, 0, 24)
        except RuntimeError:
            pass  # the dialog is being deleted

    # ── Steps ──────────────────────────────────────────────────────────

    def _start(self) -> None:
        self._clear()
        self._data = None
        self._applying = False
        _set_text(self.status, TT.sync_reading_text(self._providers))
        self._buttons((self.cancel_btn,), self.cancel_btn)
        self.cancel_btn.setFocus()
        self._rid = self._svc.sync_preview()
        self._register(self._rid, self._on_result)
        self._order()
        self._fit()

    def _end_request(self) -> None:
        if self._rid is not None:
            self._unregister(self._rid)
        self._rid = None

    def _on_result(self, result: Any) -> None:
        step = result.step
        if step == "preview":
            self._show_read(result.data)
        elif step == "done":
            self._end_request()
            self._show_done(result.data)
        elif step == "outdated":
            self._end_request()
            self._clear()
            _set_text(self.status, TT.outdated_text(result.code))
            self._buttons((self.read_again_btn, self.cancel_btn), self.cancel_btn)
            self.read_again_btn.setFocus()
        elif step == "failed":
            self._end_request()
            self._clear()
            _set_text(self.status, TT.sync_failure_text(result.code, result.data))
            self._buttons((self.read_again_btn, self.close_done_btn),
                          self.close_done_btn)
            self.close_done_btn.setFocus()
        self._order()
        self._fit()

    def _show_read(self, data: Dict[str, Any]) -> None:
        self._data = data
        self._clear()
        pull, push, held = data.get("pull") or [], data.get("push") or [], data.get("held") or []
        notes = [TT.note_line(note, backoff_until=self._backoff(note.get("provider")))
                 for note in data.get("notes") or []]
        _set_text(self.notes_heading, TT.NOTES_HEADING if notes else "")
        fill_list(self.notes_list, notes)
        if not data.get("read") or not (pull or push or held):
            # Nothing to apply; the request has ended and stored nothing.
            self._end_request()
            _set_text(self.status, TT.EMPTY_READ if data.get("read") else TT.NOTHING_READ)
            self._buttons((self.close_done_btn,), self.close_done_btn)
            self.close_done_btn.setFocus()
            return
        _set_text(self.read_at, TT.read_at_text(data.get("fetched_at")))
        self._updating = True
        self.raise_box.setText(TT.raise_heading(len(pull)))
        self.raise_box.setAccessibleName(TT.raise_heading(len(pull)))
        self.raise_box.setChecked(True)
        self.raise_box.setVisible(bool(pull))
        fill_list(self.raise_list, [TT.pull_line(row) for row in pull])
        self.send_box.setText(TT.send_heading(len(push)))
        self.send_box.setAccessibleName(TT.send_heading(len(push)))
        self.send_box.setChecked(True)
        self.send_box.setVisible(bool(push))
        _set_text(self.held_heading, TT.HELD_HEADING if held else "")
        for row in held:
            # Made empty (so hidden) and given its text only once it is in
            # the layout: a label shown before it has a parent is a window
            # of its own, and would take the activation from this dialog.
            statement = _plain()
            box = QCheckBox(TT.held_box_text(row))
            box.setAccessibleName(TT.held_box_name(row))
            box.setAccessibleDescription(TT.held_statement(row))
            box.setChecked(False)  # every consent starts unticked
            box.toggled.connect(self._update)
            need = _plain(hint=True)
            for widget in (statement, box, need):
                self._held_layout.addWidget(widget)
            _set_text(statement, TT.held_statement(row))
            self._held.append((row, box, statement, need))
        self._held_area.setVisible(bool(held))
        self._updating = False
        self._buttons((self.read_again_btn, self.apply_btn, self.cancel_btn),
                      self.cancel_btn)  # Enter never applies
        self._update()
        first = next((w for w in (self.raise_box, self.send_box) if not w.isHidden()),
                     None)
        if first is None:
            first = next((box for _r, box, _s, _n in self._held if box.isEnabled()),
                         self.cancel_btn)
        first.setFocus()

    def _backoff(self, provider: Any) -> Any:
        try:
            return (self._get_block(provider) or {}).get("backoff_until")
        except Exception:
            return None

    def _selection(self):
        data = self._data or {}
        pull, push = data.get("pull") or [], data.get("push") or []
        pull_on = self.raise_box.isChecked()
        push_on = self.send_box.isChecked()
        sends = [r for r in push if push_on and (pull_on or not r.get("needs_pull"))]
        ticked = [row for row, box, _s, _n in self._held
                  if box.isEnabled() and box.isChecked()]
        return pull_on, push_on, (pull if pull_on else []), sends, ticked

    def _update(self, *_):
        if self._updating or self._data is None or self._applying:
            return
        self._updating = True
        pull_on, push_on, raises, sends, _ = self._selection()
        push = self._data.get("push") or []
        fill_list(self.send_list, [
            TT.push_line(r, applied=pull_on or not r.get("needs_pull")) for r in push])
        for row, box, _statement, need in self._held:
            if row.get("needs_pull") and not pull_on:
                why = TT.NEEDS_RAISE
            elif row.get("needs_push") and not push_on:
                why = TT.NEEDS_SEND
            else:
                why = ""
            if why:
                box.setChecked(False)  # a consent is never kept for later
            box.setEnabled(not why)
            _set_text(need, why)
        self._updating = False
        _pull_on, _push_on, raises, sends, ticked = self._selection()
        text = TT.sync_summary(
            len(raises), len(sends), len(ticked), len(self._held),
            has_raise=bool(self._data.get("pull")), has_send=bool(push))
        _set_text(self.summary, text)
        self.apply_btn.setEnabled(bool(raises or sends or ticked))
        self.apply_btn.setAccessibleDescription(text)
        self._fit()

    # ── Actions ────────────────────────────────────────────────────────

    def _read_again(self):
        if self._rid is not None:
            self._unregister(self._rid)
            self._svc.cancel(self._rid)
            self._rid = None
        self._start()  # every tick starts again unticked

    def _apply(self):
        if self._rid is None or self._data is None or not self.apply_btn.isEnabled():
            return
        _pull_on, _push_on, _raises, sends, ticked = self._selection()
        keys = [row["key"] for row in ticked]
        if not self._svc.sync_apply(self._rid, self.raise_box.isChecked(),
                                    self.send_box.isChecked(), keys):
            return
        seconds = sum(r.get("seconds") or 0 for r in sends + ticked)
        self._not_ticked = len(self._held) - len(ticked)
        self._applying = True
        for widget in self._review_widgets():
            widget.hide()
        for _row, box, statement, need in self._held:
            box.setEnabled(False)
        self._held_area.hide()
        _set_text(self.status, TT.APPLYING_TEXT)
        _set_text(self.duration, TT.duration_text(seconds) or "")
        self._buttons((self.stop_btn,), self.stop_btn)
        self.stop_btn.setEnabled(True)
        self.stop_btn.setFocus()
        self._fit()

    def _stop(self):
        if self._rid is not None and self._svc.sync_stop(self._rid):
            _set_text(self.status, TT.STOPPING_TEXT)
            _set_text(self.duration, "")
            self.stop_btn.setEnabled(False)

    def _show_done(self, data: Dict[str, Any]) -> None:
        self._applying = False
        self._clear()
        pairs = data.get("pairs") or []
        counts = sync_counts(pairs)
        raised = data.get("raised") or []
        summary = data.get("summary") or {}
        now = time.time()
        _set_text(self.result_text, TT.STOPPED_TEXT if data.get("stopped") else "")
        text = TT.sync_result_summary(len(raised), counts["sent"], counts["not_sent"],
                                      counts["queued"])
        extra = TT.not_ticked_line(getattr(self, "_not_ticked", 0))
        _set_text(self.outcome, f"{text} {extra}" if extra else text)
        fill_list(self.results_list, [TT.raised_line(r) for r in raised]
                  + [TT.result_line(p, summary, now) for p in pairs])
        self._buttons((self.close_done_btn,), self.close_done_btn)
        self.close_done_btn.setFocus()

    def _on_finished(self, _code: int) -> None:
        try:
            QApplication.instance().focusChanged.disconnect(self._follow_focus)
        except (RuntimeError, TypeError):
            pass
        rid, self._rid = self._rid, None
        pending = None
        if rid is not None:
            self._unregister(rid)
            if self._svc.cancel(rid) is False:
                pending = rid  # an apply was running: it stops between series
        if self._on_closed is not None:
            self._on_closed(pending)
