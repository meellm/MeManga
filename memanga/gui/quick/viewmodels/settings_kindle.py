"""The Kindle & email tab of the Settings page (``App.settings.kindle``):
the choices, the hints, and the two mail tests (Check login, Send test
PDF) run in the background with the values as typed. The values
themselves live in the settings draft; this view-model follows it.

The app password is never published: tests read the typed one through
``settings.secret`` and the saved one in the background, before they start:
the read may wait for the person to answer the keyring's window. A typed one is
stored in the background after a save, one at a time, and may wait there
for the person to answer the keyring's window; until that has ended the
tab holds it and tests use it. No log line, toast or
notification carries it.

Lifetime: the settings view-model is the parent and is held weakly; the
draft's change signal is connected to a bound method, the notice is kept
by the draft as a weak call, and close() drops a running test's answer
and stores a password still on its way.
"""

from __future__ import annotations

import dataclasses
import logging
import weakref
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from .... import keyring_access
from ....config import (KEYRING_FAILED, KEYRING_KEPT, KEYRING_LOCKED, app_password_override,
                        record_app_password, store_in_keyring, stored_app_password)
from ....emailer import TEST_DELIVERY_NOTE, send_test_document, smtp_login
from ....output import register_secret
from ..core import settings_kindle as kindle
from ..core.errors import summarize_error
from ..core.guard import guarded
from ..core.tasks import TaskScope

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
FILE_HINT = ("An app password from your mail provider, not your account password. The saved one "
             "is in plain text in {}; keep this file private (only your user account should be "
             "able to read it). One is saved; leave this empty to keep it.")
UNREAD_HINT = ("An app password from your mail provider, not your account password. A saved one "
               "could not be read because the system keyring is locked or did not answer; "
               "unlock it, or type the password here.")
SAVING_HINT = ("Saving the app password. If the system asks about its keyring, answer that "
               "window to finish.")
READING = ("Reading the saved app password. If the system asks about its keyring, answer that "
           "window to go on.")
RUNNING = {"login": "Signing in…", "send": "Sending the test PDF…"}
RUNNING_WITH = {"login": "Signing in with the password from {}…",
                "send": "Sending the test PDF with the password from {}…"}
LOGIN, LOGGING_IN = "Check login", "Signing in…"
SEND, SENDING = "Send test PDF", "Sending…"
DETAILS = " (details in Notifications)"
OUTDATED = "The settings changed during the test. Test again to check the new ones."
ACCEPTED = "Test PDF accepted by the mail server"
TEST_FAILED = "Email test failed"
TONES = {"success": "accent", "error": "red", "info": "ink3"}
NOTICE_MS = 10_000  # the settings page's long toast


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "KindleSettings") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("KindleSettings is provided by App.settings")
class KindleSettings(QObject):
    """What the Kindle & email panel shows beside the draft's values."""

    changed = Signal()

    _testing = ""
    _tested: kindle.TestInputs | None = None
    _saved_meanwhile = ""

    def __init__(self, settings: Any, controller: Any, *,
                 login: Callable[..., Any] = smtp_login,
                 send: Callable[..., Any] = send_test_document,
                 override_of: Callable[[], Any] = app_password_override,
                 stored_of: Callable[..., tuple[str, bool]] = stored_app_password,
                 store: Callable[..., str] = store_in_keyring,
                 record: Callable[[Any, str, bool], str] = record_app_password,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = weakref.ref(settings)
        self._controller = controller
        self._login = login
        self._send = send
        self._override_of = override_of
        self._stored_of = stored_of
        self._store = store
        self._record = record
        self._storing: str | None = None  # a typed password on its way to the keyring
        self._store_next: str | None = None  # a newer one, saved meanwhile
        tasks = getattr(controller, "tasks", None)
        self._scope = tasks.scope() if tasks is not None else None
        self._result = ("", "ink3")
        self._override = ""
        self._stored = ""  # kindle.stored_state, "" until the first answer
        self._attached = self._asked = False
        self._tab_values: dict = {}
        self._values = self._compute()
        settings.changed.connect(self._refresh)

    def attach(self) -> None:
        """Build the tab: its fields join the draft, the save hands a typed
        password over. The password hint reads the environment here, and
        the stored password once Send to Kindle is chosen."""
        settings = self._settings()
        if settings is None:
            return
        kindle.register()
        self._override = kindle.override_name(self._override_of)
        settings.register_tab(kindle.TAB)
        settings.add_notice(self._notice)
        self._attached = True
        self._refresh()

    def close(self) -> None:
        """Drop a running test's answer. A typed password still on its way to
        the keyring is stored now: the window is gone, so this may wait for
        the keyring (bounded)."""
        if self._scope is not None:
            self._scope.reset()
        password = self._store_next if self._store_next is not None else self._storing
        self._storing = self._store_next = None
        self._forget_test()
        kindle.take_typed()
        if password is None:
            return
        try:
            where = self._record(self._config(), password,
                                 self._store(password) == KEYRING_KEPT)
        except Exception as error:
            # The type only: a message could carry what was written.
            logger.error("The app password could not be saved while closing (%s)",
                         type(error).__name__)
            return
        if where == "config":
            logger.warning("The app password is stored in plain text in the config file")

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

    @property
    def password_missing(self) -> bool:
        """Whether nothing could sign in to send a chapter: known only once
        the saved password was looked for, and not while a typed one is on
        its way to the keyring. Reads no keyring."""
        return (self._stored == "none" and not self._override
                and self._storing is None and self._store_next is None
                and not kindle.in_config_file(self._config()))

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
        """Look for the saved password once, in the background (a keyring
        can be slow to answer) and without opening a keyring prompt."""
        config = self._config()
        if self._asked or config is None or self._scope is None:
            return
        self._asked = True
        stored_of = self._stored_of
        self._scope.run(lambda: kindle.stored_state(config, stored_of), self._stored_read)

    def _stored_read(self, state: Any) -> None:
        # "saved" since then, by a save or a mail test's own read, stays.
        if self._stored != "saved":
            self._stored = str(state)
        self._refresh()

    def _start(self, action: str) -> None:
        settings, scope = self._settings(), self._scope
        if self._testing or settings is None or scope is None:
            return
        inputs, problem, key = self._inputs(settings, action)
        if inputs is None:
            self._result = (problem, "red")
            self._refresh()
            if key:
                settings.fieldFocusRequested.emit(key)
            return
        self._testing, self._tested = action, inputs
        self._saved_meanwhile = self._store_next or self._storing or ""
        if inputs.stored:
            self._read_for_test(scope, action, inputs)
        else:
            register_secret(inputs.password)
            self._run_test(scope, action, inputs)

    def _inputs(self, settings: Any, action: str) -> tuple[kindle.TestInputs | None, str, str]:
        """What a test started now would use (:func:`kindle.test_inputs`). A
        save empties the password field; what it saved still counts."""
        typed = settings.secret("app_password")
        if not typed.strip():
            # Saved a moment ago and still on its way to the keyring.
            typed = self._store_next or self._storing or self._saved_meanwhile
        return kindle.test_inputs(settings.draft(), typed, need_kindle=action == "send",
                                  override_of=self._override_of)

    def _outdated(self, action: str) -> bool:
        """Whether the test that just ended was about other values than the
        present ones."""
        settings, tested = self._settings(), self._tested
        return (settings is not None and tested is not None
                and not kindle.same_test(tested, self._inputs(settings, action)[0], action))

    def _forget_test(self) -> None:
        """No test runs: nothing it used is kept, a password least of all."""
        self._testing = ""
        self._tested = None
        self._saved_meanwhile = ""

    def _read_for_test(self, scope: TaskScope, action: str,
                       inputs: kindle.TestInputs) -> None:
        """Read the saved password first, with time for the person to answer
        the keyring's window; the test goes on with it, unless the tab was
        closed meanwhile."""
        config, stored_of = self._config(), self._stored_of

        def work() -> str:
            found = kindle.read_stored(config, stored_of)
            register_secret(found)
            return found

        def go_on(password: str) -> None:
            self._stored = "saved"
            self._tested = dataclasses.replace(inputs, password=password)
            self._run_test(scope, action, self._tested)

        self._result = (READING, "ink3")
        self._refresh()
        failed = self._login_failed if action == "login" else self._send_failed
        if not scope.run(work, go_on, failed, expected=(kindle.PasswordProblem,), waits=True):
            self._not_started()

    def _run_test(self, scope: TaskScope, action: str, inputs: kindle.TestInputs) -> None:
        """Sign in or send on the pool, which closing the app waits for."""
        login, send = self._login, self._send
        if action == "login":
            def work() -> Any:
                return login(inputs.sender, inputs.server, inputs.port, inputs.password,
                             timeout=inputs.timeout, smtp_tls=inputs.tls)
            done, failed = self._login_done, self._login_failed
        else:
            def work() -> Any:
                return send(inputs.kindle, inputs.sender, inputs.server, inputs.port,
                            inputs.password, timeout=inputs.timeout, smtp_tls=inputs.tls)
            done, failed = self._send_done, self._send_failed
        running = (RUNNING_WITH[action].format(inputs.override) if inputs.override
                   else RUNNING[action])
        self._result = (running, "ink3")
        self._refresh()
        if not scope.run(work, done, failed):
            self._not_started()

    def _not_started(self) -> None:
        """The background worker has stopped: no answer will come."""
        self._forget_test()
        self._result = ("", "ink3")
        self._refresh()

    def _login_done(self, _value: Any) -> None:
        self._finish("login", None)

    def _login_failed(self, error: BaseException) -> None:
        self._finish("login", error)

    def _send_done(self, _value: Any) -> None:
        self._finish("send", None)

    def _send_failed(self, error: BaseException) -> None:
        self._finish("send", error)

    def _finish(self, action: str, error: BaseException | None) -> None:
        outdated = self._outdated(action)
        self._forget_test()
        if isinstance(error, kindle.PasswordProblem):
            # No saved password to test with: said under the buttons only.
            self._show_ended(*((OUTDATED, "ink3") if outdated else (str(error), "red")))
            settings = self._settings()
            if settings is not None and not outdated:
                settings.fieldFocusRequested.emit("app_password")
            return
        text, kind = (OUTDATED, "info") if outdated else kindle.result_text(error, action)
        self._show_ended(text, TONES[kind])
        controller = self._controller
        notifier = getattr(controller, "notifier", None)
        if error is None:
            controller.toast(text, kind)
            if action == "send" and notifier is not None:
                notifier.error(ACCEPTED, TEST_DELIVERY_NOTE, ntype="kindle")
            return
        # The type only: the server's reply is in the notification.
        logger.warning("The email test failed (%s)", type(error).__name__)
        controller.toast(text if outdated else text + DETAILS, kind)
        if notifier is not None:
            notifier.error(TEST_FAILED, error)

    def _show_ended(self, text: str, tone: str) -> None:
        """The text under the buttons once a test has ended, until a value changes."""
        self._result = (text, tone)
        self._tab_values = self._drafted()
        self._refresh()

    def _notice(self, config: Any) -> str:
        """After a save: a typed password starts its way to the keyring.
        Nothing for the save's own toast."""
        typed = kindle.take_typed()
        if typed:
            self._store_typed(typed)
        return ""

    def _store_typed(self, password: str) -> None:
        """Store it in the background, with time for the person to answer the
        keyring's window. An earlier call still unanswered would refuse it at
        once, so that one's end comes first. Stored on the GUI thread instead,
        it gets the short default wait only."""
        if self._testing:
            self._saved_meanwhile = password
        if self._storing is not None:
            # One at a time, in the order saved: the newer one replaces it.
            self._store_next = password
            return
        self._storing = password
        self._refresh()
        store = self._store

        def work() -> str:
            keyring_access.settled(kindle.ANSWER_WAIT_S)
            return store(password, wait=kindle.ANSWER_WAIT_S)

        started = (self._scope.run(work, self._store_done, self._store_failed, waits=True)
                   if self._scope is not None else 0)
        if not started:
            # No background worker, or it has stopped: at once, as before.
            self._store_done(store(password))

    def _store_failed(self, _error: BaseException) -> None:
        self._store_done("")

    def _store_done(self, answer: Any) -> None:
        password, self._storing = self._storing, None
        if self._store_next is not None:
            newer, self._store_next = self._store_next, None
            self._store_typed(newer)
            return
        if password is not None:
            self._record_stored(password, str(answer or ""))

    def _record_stored(self, password: str, answer: str) -> None:
        """On the GUI thread: the config follows where the password went."""
        config, controller = self._config(), self._controller
        try:
            where = self._record(config, password, answer == KEYRING_KEPT)
        except Exception as error:
            # The type only: the text goes to the toast.
            logger.error("The app password could not be saved (%s)", type(error).__name__)
            controller.toast(kindle.NOT_STORED.format(summarize_error(error)), "error",
                             duration=NOTICE_MS)
            self._refresh()
            return
        self._stored = "saved"
        self._refresh()
        if where == "config":
            logger.warning("The app password is stored in plain text in the config file")
            controller.toast(
                kindle.plaintext_notice(getattr(config, "config_path", ""),
                                        locked=answer in (KEYRING_LOCKED, KEYRING_FAILED)),
                "warning", duration=NOTICE_MS)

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
        if self._attached and kindle.emailing(drafted):
            self._read_stored()
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _compute(self) -> dict:
        settings = self._settings()
        draft = settings.draft() if settings is not None else {}
        email = kindle.emailing(draft)
        config = self._config()
        # Where a password in the config file is, also after a restart:
        # the warning toast is gone by then.
        config_path = str(getattr(config, "config_path", "") or "")
        if self._storing is not None:
            password_hint = SAVING_HINT
        elif self._override:
            password_hint = OVERRIDE_HINT.format(self._override)
        elif config_path and kindle.in_config_file(config):
            password_hint = FILE_HINT.format(config_path)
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
            "passwordMissing": self.password_missing,
            "testText": self._result[0],
            "testTone": self._result[1],
            "testing": self._testing,
            "loginLabel": LOGGING_IN if self._testing == "login" else LOGIN,
            "sendLabel": SENDING if self._testing == "send" else SEND,
        }
