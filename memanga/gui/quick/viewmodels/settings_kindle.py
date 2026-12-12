"""The Kindle & email tab of the Settings page (``App.settings.kindle``):
the choices, the hints, and the two mail tests (Check login, Send test
PDF) run in the background with the values as typed. The values
themselves live in the settings draft; this view-model follows it.

The app password never leaves the draft: tests read it through
``settings.secret``; it is registered as a secret before a test, and no
log line, toast or notification carries it.

Lifetime: the settings view-model is the parent and is held weakly; the
draft's change signal is connected to a bound method, the notice is kept
by the draft as a weak call, and close() drops a running test's answer.
"""

from __future__ import annotations

import logging
import weakref
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ....config import app_password_override, stored_app_password
from ....emailer import TEST_DELIVERY_NOTE, send_test_document, smtp_login
from ....output import register_secret
from ..core import settings_kindle as kindle
from ..core.guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

MODE_CHOICES = ({"value": "local", "label": "Save to disk"},
                {"value": "email", "label": "Send to Kindle"})
SCOPE_CHOICES = ({"value": "selected", "label": "Only manga I choose"},
                 {"value": "all", "label": "Every manga in my library"})
TLS_CHOICES = ({"value": "auto", "label": "Auto"}, {"value": "starttls", "label": "STARTTLS"},
               {"value": "implicit", "label": "TLS"})
LOCAL_HINT = ("Chapters stay in your download directory. Choose Send to Kindle to set up email "
              "delivery.")
OVERRIDE_HINT = "{} is set, so it is used instead of this field."
STORED_HINT = ("An app password from your mail provider, not your account password. One is "
               "saved; leave this empty to keep it.")
PASSWORD_HINT = "An app password from your mail provider, not your account password."
UNREAD_HINT = ("An app password from your mail provider, not your account password. A saved one "
               "could not be read because the system keyring is locked or did not answer; "
               "unlock it, or type the password here.")
RUNNING = {"login": "Signing in…", "send": "Sending the test PDF…"}
RUNNING_WITH = {"login": "Signing in with the password from {}…",
                "send": "Sending the test PDF with the password from {}…"}
LOGIN, LOGGING_IN = "Check login", "Signing in…"
SEND, SENDING = "Send test PDF", "Sending…"
DETAILS = " (details in Notifications)"
ACCEPTED = "Test PDF accepted by the mail server"
TEST_FAILED = "Email test failed"
TONES = {"success": "accent", "error": "red"}


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "KindleSettings") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("KindleSettings is provided by App.settings")
class KindleSettings(QObject):
    """What the Kindle & email panel shows beside the draft's values."""

    changed = Signal()

    def __init__(self, settings: Any, controller: Any, *,
                 login: Callable[..., Any] = smtp_login,
                 send: Callable[..., Any] = send_test_document,
                 override_of: Callable[[], Any] = app_password_override,
                 stored_of: Callable[..., tuple[str, bool]] = stored_app_password,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = weakref.ref(settings)
        self._controller = controller
        self._login = login
        self._send = send
        self._override_of = override_of
        self._stored_of = stored_of
        tasks = getattr(controller, "tasks", None)
        self._scope = tasks.scope() if tasks is not None else None
        self._testing = ""
        self._result = ("", "ink3")
        self._override = ""
        self._stored = "none"  # kindle.stored_state: "saved", "none" or "unread"
        self._tab_values: dict = {}
        self._values = self._compute()
        settings.changed.connect(self._refresh)

    def attach(self) -> None:
        """Build the tab: its fields join the draft, the save toast gets
        the plain-text notice. The password hint reads the environment
        here and the stored password in the background (a keyring can be
        slow to answer), without opening a keyring prompt."""
        settings = self._settings()
        if settings is None:
            return
        kindle.register()
        self._override = kindle.override_name(self._override_of)
        settings.register_tab(kindle.TAB)
        settings.add_notice(self._notice)
        self._read_stored()
        self._refresh()

    def close(self) -> None:
        """Drop a running test's answer."""
        if self._scope is not None:
            self._scope.reset()

    # ── what QML reads ──────────────────────────────────────────────

    def _mode_choices(self) -> list:
        return [dict(choice) for choice in MODE_CHOICES]

    def _scope_choices(self) -> list:
        return [dict(choice) for choice in SCOPE_CHOICES]

    def _tls_choices(self) -> list:
        return [dict(choice) for choice in TLS_CHOICES]

    def _login_texts(self) -> list:
        return [LOGIN, LOGGING_IN]

    def _send_texts(self) -> list:
        return [SEND, SENDING]

    modeChoices = Property("QVariantList", _mode_choices, constant=True)
    # Both texts of each test button: the button keeps the wider one's width.
    loginTexts = Property("QVariantList", _login_texts, constant=True)
    sendTexts = Property("QVariantList", _send_texts, constant=True)
    scopeChoices = Property("QVariantList", _scope_choices, constant=True)
    tlsChoices = Property("QVariantList", _tls_choices, constant=True)
    kindleOn = Property(bool, _value("kindleOn"), notify=changed)
    modeHint = Property(str, _value("modeHint"), notify=changed)
    passwordHint = Property(str, _value("passwordHint"), notify=changed)
    testText = Property(str, _value("testText"), notify=changed)
    testTone = Property(str, _value("testTone"), notify=changed)
    testing = Property(str, _value("testing"), notify=changed)
    loginLabel = Property(str, _value("loginLabel"), notify=changed)
    sendLabel = Property(str, _value("sendLabel"), notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def checkLogin(self) -> None:
        """Sign in to the mail server with the typed values; nothing is
        sent."""
        self._start("login")

    @Slot()
    @guarded
    def sendTest(self) -> None:
        """Email the one-page test PDF to the typed Kindle address."""
        self._start("send")

    # ── internals ───────────────────────────────────────────────────

    def _config(self) -> Any:
        return getattr(self._controller, "config", None)

    def _read_stored(self) -> None:
        config = self._config()
        if config is None or self._scope is None:
            return
        stored_of = self._stored_of

        def work() -> str:
            return kindle.stored_state(config, stored_of)

        self._scope.run(work, self._stored_read)

    def _stored_read(self, state: Any) -> None:
        # A save that stored a typed password meanwhile stays "saved".
        if self._stored != "saved":
            self._stored = str(state)
        self._refresh()

    def _start(self, action: str) -> None:
        settings = self._settings()
        if self._testing or settings is None or self._scope is None:
            return
        inputs, problem, key = kindle.test_inputs(
            settings.draft(), settings.secret("app_password"), self._config(),
            need_kindle=action == "send", override_of=self._override_of,
            stored_of=self._stored_of)
        if inputs is None:
            self._result = (problem, "red")
            self._refresh()
            if key:
                settings.fieldFocusRequested.emit(key)
            return
        register_secret(inputs.password)
        login, send = self._login, self._send
        if action == "login":
            def work() -> Any:
                return login(inputs.sender, inputs.server, inputs.port, inputs.password,
                             timeout=inputs.timeout, smtp_tls=inputs.tls)
        else:
            def work() -> Any:
                return send(inputs.kindle, inputs.sender, inputs.server, inputs.port,
                            inputs.password, timeout=inputs.timeout, smtp_tls=inputs.tls)
        self._testing = action
        running = (RUNNING_WITH[action].format(inputs.override) if inputs.override
                   else RUNNING[action])
        self._result = (running, "ink3")
        self._refresh()
        if action == "login":
            self._scope.run(work, self._login_done, self._login_failed)
        else:
            self._scope.run(work, self._send_done, self._send_failed)

    def _login_done(self, _value: Any) -> None:
        self._finish("login", None)

    def _login_failed(self, error: BaseException) -> None:
        self._finish("login", error)

    def _send_done(self, _value: Any) -> None:
        self._finish("send", None)

    def _send_failed(self, error: BaseException) -> None:
        self._finish("send", error)

    def _finish(self, action: str, error: BaseException | None) -> None:
        self._testing = ""
        text, kind = kindle.result_text(error, action)
        self._result = (text, TONES[kind])
        self._tab_values = self._drafted()
        self._refresh()
        controller = self._controller
        notifier = getattr(controller, "notifier", None)
        if error is None:
            controller.toast(text, kind)
            if action == "send" and notifier is not None:
                notifier.error(ACCEPTED, TEST_DELIVERY_NOTE, ntype="kindle")
            return
        # The type only: the server's reply is in the notification.
        logger.warning("The email test failed (%s)", type(error).__name__)
        controller.toast(text + DETAILS, kind)
        if notifier is not None:
            notifier.error(TEST_FAILED, error)

    def _notice(self, config: Any) -> str:
        where = kindle.take_answer()
        if where:
            self._stored = "saved"
            self._refresh()
        if where == "config":
            return kindle.plaintext_notice(getattr(config, "config_path", ""))
        return ""

    def _drafted(self) -> dict:
        settings = self._settings()
        draft = settings.draft() if settings is not None else {}
        return {key: draft.get(key) for key in kindle.KEYS}

    def _refresh(self) -> None:
        drafted = self._drafted()
        if drafted != self._tab_values:
            self._tab_values = drafted
            # A shown result is about other values now; a running text stays.
            if not self._testing:
                self._result = ("", "ink3")
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _compute(self) -> dict:
        settings = self._settings()
        draft = settings.draft() if settings is not None else {}
        email = kindle.emailing(draft)
        if self._override:
            password_hint = OVERRIDE_HINT.format(self._override)
        elif self._stored == "saved":
            password_hint = STORED_HINT
        elif self._stored == "unread":
            password_hint = UNREAD_HINT
        else:
            password_hint = PASSWORD_HINT
        return {
            "kindleOn": email,
            "modeHint": "" if email else LOCAL_HINT,
            "passwordHint": password_hint,
            "testText": self._result[0],
            "testTone": self._result[1],
            "testing": self._testing,
            "loginLabel": LOGGING_IN if self._testing == "login" else LOGIN,
            "sendLabel": SENDING if self._testing == "send" else SEND,
        }
