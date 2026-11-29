"""Settings > Trackers: auto-sync, Sync now, and per tracker its status, client ID,
the MyAnimeList redirect address, how to register a client, and the
Connect / Disconnect buttons.

Everything here runs on the Qt thread and reads only the config and the
state. The keyring facts (where the sign-in is kept, whether it is still
there) and the counts come from the app's tracker service; the page asks
for them and passes them in. The client IDs and auto-sync are saved by
the page's Save button; Connect uses the saved client ID only.
"""

import time

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget,
)

from ... import theme as T
from ... import tracker_import_texts as IT
from ... import tracker_texts as TT
from ...components.wrapping_label import WrappingLabel


def _saved(config, key: str) -> str:
    value = config.get(key, "")
    return value if isinstance(value, str) else ""


def _client_id_problem(provider: str, value: str):
    from ....trackers.auth import client_id_problem
    return client_id_problem(provider, value)


def _redirect_uri(config) -> str:
    from ....trackers.model import DEFAULT_MAL_REDIRECT_URI
    return _saved(config, "trackers.mal.redirect_uri") or DEFAULT_MAL_REDIRECT_URI


def _redirect_ok(config) -> bool:
    from ....trackers.model import redirect_uri_problem
    return redirect_uri_problem(_redirect_uri(config)) is None


def _plain(text: str = "", hint: bool = False) -> WrappingLabel:
    label = WrappingLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    if hint:
        label.setProperty("role", "hint")
    return label


def _show(label: QLabel, text: str) -> None:
    """A status or hint line: its accessible name follows its text."""
    label.setText(text)
    label.setAccessibleName(text)
    label.setVisible(bool(text))


class TrackersTabMixin:
    """Builds the Trackers tab into ``self._trackers_layout``. The page
    supplies ``_tracker_facts`` (the latest status result), and
    ``_tracker_summary``, ``_tracker_sending_since`` and
    ``_tracker_save_problem``, and opens the dialogs
    (``_open_tracker_connect``, ``_open_tracker_disconnect``,
    ``_open_tracker_sync``, ``_open_tracker_import``)."""

    def _build_trackers(self):
        f = self._trackers_layout
        self._section(f, "Trackers")

        self._tracker_auto_sync = QCheckBox(TT.AUTO_SYNC_LABEL)
        self._tracker_auto_sync.setAccessibleName(TT.AUTO_SYNC_LABEL)
        self._tracker_auto_sync.setAccessibleDescription(TT.AUTO_SYNC_HINT)
        f.addWidget(self._tracker_auto_sync)
        self._tracker_auto_sync_hint = _plain(TT.AUTO_SYNC_HINT, hint=True)
        f.addWidget(self._tracker_auto_sync_hint)

        sync_row = QHBoxLayout()
        self._tracker_sync_btn = QPushButton(TT.SYNC_NOW_LABEL)
        self._tracker_sync_btn.setAccessibleName(TT.SYNC_NOW_NAME)
        self._tracker_sync_btn.setMinimumHeight(36)
        self._tracker_sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tracker_sync_btn.clicked.connect(lambda _=False: self._open_tracker_sync())
        sync_row.addWidget(self._tracker_sync_btn)
        self._tracker_import_btn = QPushButton(IT.IMPORT_LABEL)
        self._tracker_import_btn.setAccessibleName(IT.IMPORT_NAME)
        self._tracker_import_btn.setMinimumHeight(36)
        self._tracker_import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tracker_import_btn.clicked.connect(
            lambda _=False: self._open_tracker_import())
        sync_row.addWidget(self._tracker_import_btn)
        sync_row.addStretch(1)
        f.addLayout(sync_row)
        self._tracker_sync_hint = _plain(hint=True)
        f.addWidget(self._tracker_sync_hint)
        self._tracker_import_hint = _plain(hint=True)
        f.addWidget(self._tracker_import_hint)

        self._tracker_ui = {}
        for provider in TT.PROVIDERS:
            self._tracker_ui[provider] = self._build_tracker_block(f, provider)
        self._order_tracker_tabs()
        self._load_trackers_into_widgets()

    def _build_tracker_block(self, f, provider):
        name = TT.label(provider)
        ui = {}
        self._section(f, name)

        ui["status"] = _plain()
        f.addWidget(ui["status"])

        row = QHBoxLayout()
        id_label = QLabel(f"{name} client ID")
        id_label.setStyleSheet(f"font-size: {T.FONT_SIZE_SM}pt;")
        id_label.setFixedWidth(160)
        entry = QLineEdit()
        entry.setMinimumWidth(160)
        entry.setAccessibleName(f"{name} client ID")
        entry.setValidator(QRegularExpressionValidator(
            QRegularExpression(TT.ID_PATTERNS[provider]), entry))
        id_label.setBuddy(entry)
        entry.textChanged.connect(
            lambda _text, p=provider: self._tracker_id_edited(p))
        row.addWidget(id_label)
        row.addWidget(entry, 1)
        f.addLayout(row)
        ui["entry"] = entry
        ui["id_hint"] = _plain(TT.ID_HINTS[provider], hint=True)
        f.addWidget(ui["id_hint"])
        ui["id_note"] = _plain(hint=True)
        f.addWidget(ui["id_note"])

        if provider == "mal":
            redirect_row = QHBoxLayout()
            redirect_label = QLabel(TT.REDIRECT_LABEL)
            redirect_label.setStyleSheet(f"font-size: {T.FONT_SIZE_SM}pt;")
            redirect_label.setFixedWidth(160)
            value = QLabel("")
            value.setTextFormat(Qt.TextFormat.PlainText)
            # Selectable by mouse only: not a Tab stop; Copy is the
            # keyboard path.
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            copy = QPushButton("Copy")
            copy.setAccessibleName("Copy MyAnimeList redirect address")
            copy.setCursor(Qt.CursorShape.PointingHandCursor)
            copy.clicked.connect(self._copy_tracker_redirect)
            redirect_label.setBuddy(copy)
            redirect_row.addWidget(redirect_label)
            redirect_row.addWidget(value, 1)
            redirect_row.addWidget(copy)
            f.addLayout(redirect_row)
            ui["redirect"] = value
            ui["copy"] = copy
            ui["redirect_problem"] = _plain(hint=True)
            f.addWidget(ui["redirect_problem"])

        how_label = QLabel(TT.HOW_TO)
        how_label.setStyleSheet("font-weight: 600;")
        f.addWidget(how_label)
        ui["steps"] = _plain(hint=True)
        f.addWidget(ui["steps"])

        buttons = QHBoxLayout()
        connect = QPushButton("Connect…")
        connect.setCursor(Qt.CursorShape.PointingHandCursor)
        connect.clicked.connect(
            lambda _=False, p=provider: self._open_tracker_connect(p))
        disconnect = QPushButton("Disconnect…")
        disconnect.setAccessibleName(f"Disconnect {name}")
        disconnect.setCursor(Qt.CursorShape.PointingHandCursor)
        disconnect.clicked.connect(
            lambda _=False, p=provider: self._open_tracker_disconnect(p))
        for button in (connect, disconnect):
            button.setMinimumHeight(36)
            buttons.addWidget(button)
        buttons.addStretch(1)
        f.addLayout(buttons)
        ui["connect"] = connect
        ui["disconnect"] = disconnect
        ui["connect_hint"] = _plain(hint=True)
        f.addWidget(ui["connect_hint"])
        return ui

    def _order_tracker_tabs(self):
        """Tab follows the visual order, top to bottom."""
        chain = [self._tracker_auto_sync, self._tracker_sync_btn, self._tracker_import_btn]
        for provider in TT.PROVIDERS:
            ui = self._tracker_ui[provider]
            chain.append(ui["entry"])
            if "copy" in ui:
                chain.append(ui["copy"])
            chain += [ui["connect"], ui["disconnect"]]
        for first, second in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, second)
        self._tracker_tab_chain = chain

    # ── Config ─────────────────────────────────────────────────────────

    def _load_trackers_into_widgets(self):
        """Show the saved values, dropping unsaved edits. A saved client
        ID that fails the check is not shown."""
        cfg = self.app.config
        self._tracker_auto_sync.setChecked(cfg.get("trackers.auto_sync", True) is not False)
        self._tracker_save_problem.clear()
        for provider, ui in self._tracker_ui.items():
            saved = _saved(cfg, f"trackers.{provider}.client_id")
            usable = bool(saved) and _client_id_problem(provider, saved) is None
            ui["entry"].setText(saved if usable else "")
        self._refresh_trackers()

    def _tracker_settings(self):
        """``(values, problem)`` for Save: the keys to set, or the first
        ``(provider, sentence)`` that stops the save. A field left empty
        under a saved value that fails the check keeps that value."""
        cfg = self.app.config
        values = {"trackers.auto_sync": self._tracker_auto_sync.isChecked()}
        for provider, ui in self._tracker_ui.items():
            text = ui["entry"].text().strip()
            if text:
                problem = _client_id_problem(provider, text)
                if problem is not None:
                    return values, (provider, problem)
            saved = _saved(cfg, f"trackers.{provider}.client_id")
            if not text and saved and _client_id_problem(provider, saved) is not None:
                continue
            values[f"trackers.{provider}.client_id"] = text
        return values, None

    def _tracker_id_edited(self, provider):
        # A Save problem is shown until the field is edited.
        self._tracker_save_problem.pop(provider, None)
        self._refresh_trackers()

    def _copy_tracker_redirect(self):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(_redirect_uri(self.app.config))

    # ── State ──────────────────────────────────────────────────────────

    def _refresh_trackers(self):
        """Status lines and button states, from state, config and the
        latest facts the service sent."""
        if not hasattr(self, "_tracker_ui"):
            return
        from ....trackers.auth import registration_steps

        cfg, state = self.app.config, self.app.app_state
        now = time.time()
        service = getattr(self.app, "trackers", None)
        busy = bool(service is not None and service.account_active)
        facts = self._tracker_facts or {}
        rows = facts.get("rows") or {}
        summary = self._tracker_summary or {}
        redirect = _redirect_uri(cfg)
        connected = any(state.trackers.get_account(p) for p in TT.PROVIDERS)
        dialog_open = getattr(self, "_tracker_dialog", None) is not None
        if not connected:
            sync_hint = TT.SYNC_NEEDS_CONNECTION
        elif busy or dialog_open:
            sync_hint = TT.BUSY_TEXT
        else:
            sync_hint = ""
        self._tracker_sync_btn.setEnabled(not sync_hint)
        self._tracker_sync_btn.setAccessibleDescription(sync_hint)
        _show(self._tracker_sync_hint, sync_hint)
        # Import from trackers: on, off and hint by the rule of Sync now.
        self._tracker_import_btn.setEnabled(not sync_hint)
        self._tracker_import_btn.setAccessibleDescription(sync_hint)
        _show(self._tracker_import_hint, sync_hint)
        for provider, ui in self._tracker_ui.items():
            name = TT.label(provider)
            block = state.trackers.get_account(provider)
            lines = TT.status_lines(
                provider, block, rows.get(provider), summary.get(provider),
                facts.get("token_file"), now, self._tracker_sending_since)
            _show(ui["status"], "\n".join(lines))

            saved = _saved(cfg, f"trackers.{provider}.client_id")
            saved_ok = bool(saved) and _client_id_problem(provider, saved) is None
            typed = ui["entry"].text().strip()
            note = self._tracker_save_problem.get(provider)
            if note is None and saved and not saved_ok:
                note = TT.INVALID_SAVED_ID
            if note is None and block is not None:
                note = TT.CONNECTED_ID_NOTE
            _show(ui["id_note"], note or "")

            redirect_ok = True
            if provider == "mal":
                ui["redirect"].setText(redirect)
                ui["redirect"].setAccessibleName(f"{TT.REDIRECT_LABEL}: {redirect}")
                redirect_ok = _redirect_ok(cfg)
                _show(ui["redirect_problem"], "" if redirect_ok else TT.BAD_REDIRECT)
            ui["steps"].setText(TT.how_to_lines(
                registration_steps(provider, redirect if provider == "mal" else "")))

            if busy:
                hint = TT.BUSY_TEXT
            elif typed != (saved if saved_ok else ""):
                hint = TT.NEEDS_SAVE
            elif not saved_ok:
                hint = TT.NEEDS_ID
            elif not redirect_ok:
                hint = TT.BAD_REDIRECT
            else:
                hint = ""
            verb = "Reconnect" if block is not None else "Connect"
            ui["connect"].setText(f"{verb}…")
            ui["connect"].setAccessibleName(f"{verb} {name}")
            ui["connect"].setEnabled(not hint)
            ui["connect"].setAccessibleDescription(hint)
            _show(ui["connect_hint"], hint)
            ui["disconnect"].setEnabled(block is not None and not busy)
