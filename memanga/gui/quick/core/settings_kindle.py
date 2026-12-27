"""The Kindle & email tab's settings as data (the widget's delivery mode
and scope of ``_build_general``, ``_build_email``, the email part of
``_save`` and the inputs and results of its two mail tests): the fields
with their checks, what a test needs and what its outcome is called,
whether a saved app password could be read, and the notice when no
keyring holds it. No Qt here.

The app password is a field like the others while it is typed; loading
gives "" (the stored one is never read back), an empty field keeps the
stored one; typed text is handed to the tab, which stores it in the
background after the save."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any, Callable

from .... import keyring_access
from ....config import AppPasswordError, app_password_override, stored_app_password
from ....email_settings import proposed_kindle_scope
from ....emailer import EmailAuthError, EmailTimeoutError
from . import settings_fields
from .errors import summarize_error
from .settings_fields import Field

TAB = "kindle"
MODES = ("local", "email")
SCOPES = ("selected", "all")
TLS_MODES = ("auto", "starttls", "implicit")
DEFAULT_SERVER = "smtp.gmail.com"
PORT_LOW, PORT_HIGH, DEFAULT_PORT = 1, 65535, 587
TIMEOUT_LOW, TIMEOUT_HIGH, DEFAULT_TIMEOUT = 1, 600, 60
SIZE_LOW, SIZE_HIGH, DEFAULT_SIZE = 10, 50, 25
LOOK_WAIT_S = 10.0
LOOK_STEP_S = 0.2
SAVE_WAIT_S = keyring_access.WAIT_S

NO_SERVER = "Enter the mail server."
BAD_PORT = "Enter a port from 1 to 65535."
BAD_TIMEOUT = "Enter 1 to 600 seconds."
BAD_SIZE = "Enter 10 to 50 MB."

NEED_KINDLE = "Fill in the Kindle address."
NEED_SENDER = "Fill in the address to send from."
NEED_SERVER = "Fill in the mail server."
NEED_PASSWORD = "Enter the app password."
UNREAD_PASSWORD = ("The saved app password could not be read. Unlock your keyring and try again, "
                   "or type the password.")
BAD_VARIABLE = "The password variable cannot be used. {}"

SIGNED_IN = "Signed in"
PDF_ACCEPTED = "Test PDF accepted; check your Kindle"
SIGN_IN_FAILED = "Sign-in failed"
TIMED_OUT = "Timed out"
FAILED = "Failed: {}"
FAILURE_CHARS = 40

# The file's name only: a toast is cut at 200 characters, so the full path
# is in the hint under the password field.
PLAINTEXT = ("No system keyring is available, so the app password is stored in plain text in "
             "{}. Keep this file private; its location is shown under the password field.")
PLAINTEXT_LOCKED = ("The system keyring is locked or did not answer, so the app password is "
                    "stored in plain text in {}. To move it, unlock the keyring, then type the "
                    "password here and save again.")
NOT_STORED = "The app password could not be saved ({}). Type it again and save."

# The password typed in the last save (stripped; "" when none); the tab
# takes it once, right after that save.
_typed = {"text": ""}


def _mode(config: Any) -> str:
    value = getattr(config, "delivery_mode", None)
    if value is None:
        value = config.get("delivery.mode", "local")
    return value if value in MODES else "local"


def _scope(config: Any) -> str:
    try:
        return proposed_kindle_scope(config)
    except AttributeError:
        # A config without the delivery mode property reads it here.
        stored = config.get("email.kindle_scope")
        if stored is not None:
            return stored if stored in SCOPES else "selected"
        return "all" if _mode(config) == "email" else "selected"


def _text(path: str, default: str = "") -> Callable[[Any], str]:
    def load(config: Any) -> str:
        value = config.get(path, default)
        return default if value is None else str(value)
    return load


def _delete_after_send(config: Any) -> bool:
    value = getattr(getattr(config, "delivery", None), "delete_after_send", None)
    if isinstance(value, bool):
        return value
    return config.get("delivery.delete_after_send", False) is True


def _stripped(value: Any, draft: dict | None = None) -> tuple[str, str]:
    return str(value if value is not None else "").strip(), ""


def emailing(draft: dict) -> bool:
    """Whether the drafted mode sends chapters to Kindle."""
    return draft.get("delivery_mode") == "email"


def _server_problem(value: Any, draft: dict) -> str:
    if emailing(draft) and not str(value if value is not None else "").strip():
        return NO_SERVER
    return ""


def _number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _in_range(low: int, high: int, reason: str) -> Callable[[Any, dict], str]:
    def problem(value: Any, draft: dict) -> str:
        number = _number(value)
        return "" if number is not None and low <= number <= high else reason
    return problem


def write_password(config: Any, value: Any) -> None:
    """Keep a typed password (stripped) for the tab, which stores it
    after the save; an empty field keeps the stored one. Nothing is
    stored or read here."""
    _typed["text"] = str(value if value is not None else "").strip()


def take_typed() -> str:
    """The password typed in the last save ("" when none), once."""
    text, _typed["text"] = _typed["text"], ""
    return text


FIELDS = (
    Field("delivery_mode", TAB, "delivery.mode", "choice", default="local", choices=MODES,
          load=_mode),
    Field("kindle_scope", TAB, "email.kindle_scope", "choice", default="selected",
          choices=SCOPES, load=_scope, applies=emailing),
    Field("kindle_email", TAB, "email.kindle_email", "str", load=_text("email.kindle_email"),
          normalise=_stripped),
    Field("sender_email", TAB, "email.sender_email", "str", load=_text("email.sender_email"),
          normalise=_stripped),
    Field("app_password", TAB, "", "str", load=lambda config: "", write=write_password),
    Field("delete_after_send", TAB, "delivery.delete_after_send", "bool", default=False,
          load=_delete_after_send),
    Field("smtp_server", TAB, "email.smtp_server", "str", default=DEFAULT_SERVER,
          load=_text("email.smtp_server", DEFAULT_SERVER), normalise=_stripped,
          problem=_server_problem),
    Field("smtp_port", TAB, "email.smtp_port", "int", default=DEFAULT_PORT, low=PORT_LOW,
          high=PORT_HIGH, problem=_in_range(PORT_LOW, PORT_HIGH, BAD_PORT)),
    Field("smtp_tls", TAB, "email.smtp_tls", "choice", default="auto", choices=TLS_MODES),
    Field("smtp_timeout", TAB, "email.smtp_timeout", "int", default=DEFAULT_TIMEOUT,
          low=TIMEOUT_LOW, high=TIMEOUT_HIGH,
          problem=_in_range(TIMEOUT_LOW, TIMEOUT_HIGH, BAD_TIMEOUT)),
    Field("max_email_mb", TAB, "email.max_email_mb", "int", default=DEFAULT_SIZE,
          low=SIZE_LOW, high=SIZE_HIGH, problem=_in_range(SIZE_LOW, SIZE_HIGH, BAD_SIZE)),
)
KEYS = tuple(field.key for field in FIELDS)


def register() -> None:
    """Add the Kindle & email fields to the registry (once; a second call
    does nothing)."""
    if all(settings_fields.FIELDS.get(field.key) is field for field in FIELDS):
        return
    settings_fields.register(*FIELDS)


@dataclass(frozen=True)
class TestInputs:
    """What one mail test sends with (the values as typed)."""

    __test__ = False  # not a test class

    kindle: str
    sender: str
    server: str
    port: int
    password: str
    tls: str
    timeout: int
    override: str  # the variable the password came from, or ""
    # Use the saved password (read in the background); ``password`` is "".
    stored: bool = False


def override_name(override_of: Callable[[], Any] = app_password_override) -> str:
    """The variable whose password is used instead of the field's, or ""
    (also when it cannot be used: a test then says why)."""
    try:
        found = override_of()
    except AppPasswordError:
        return ""
    return str(found[0]) if found else ""


def _whole_in(value: Any, low: int, high: int, default: int) -> int:
    number = _number(value)
    return number if number is not None and low <= number <= high else default


def stored_state(config: Any,
                 stored_of: Callable[..., tuple[str, bool]] = stored_app_password) -> str:
    """Whether a password is saved: "saved", "none", or "unread" when the
    keyring did not answer or is locked. Never opens a keyring prompt."""
    password, unread = stored_of(config, prompt=False)
    if password:
        return "saved"
    return "unread" if unread else "none"


class KeyringLook:
    """The look for a saved password (:func:`stored_state`) as the two mail
    tests see it. While a slow keyring has not answered the look it refuses
    every other call; so :meth:`wait` comes before reading the password for
    a test."""

    def __init__(self) -> None:
        self._over = threading.Event()
        self._over.set()
        self._gave_up = False

    def begin(self) -> None:
        self._over.clear()

    def end(self) -> None:
        self._over.set()

    def wait(self) -> None:
        """Until the keyring has answered the look, at most LOOK_WAIT_S and
        only once that long. Not for the GUI thread."""
        if self._gave_up:
            return
        until = time.monotonic() + LOOK_WAIT_S
        while time.monotonic() < until:
            if self._over.wait(LOOK_STEP_S) and keyring_access.settled(LOOK_STEP_S):
                return
        self._gave_up = True


class PasswordProblem(Exception):
    """A test has no app password to use; str() is the text for the tab."""


def read_stored(config: Any,
                stored_of: Callable[..., tuple[str, bool]] = stored_app_password) -> str:
    """The saved app password for a test. May open the keyring's prompt
    and wait for it (bounded): never on the GUI thread. Raises
    PasswordProblem with UNREAD_PASSWORD when a saved one could not be
    read, with NEED_PASSWORD when there is none. ``stored_of`` gives
    ``(password, unread)`` (:func:`memanga.config.stored_app_password`)."""
    stored, unread = stored_of(config)
    if stored:
        return str(stored)
    raise PasswordProblem(UNREAD_PASSWORD if unread else NEED_PASSWORD)


def test_inputs(draft: dict, typed_password: str, *, need_kindle: bool,
                override_of: Callable[[], Any] = app_password_override,
                ) -> tuple[TestInputs | None, str, str]:
    """(inputs, "", "") for a test with the drafted values, or (None, the
    problem, the key of the field to focus or ""). Without an override and
    with nothing typed, ``stored`` is set and the caller reads the saved
    password in the background (:func:`read_stored`). Reads no keyring."""
    kindle = str(draft.get("kindle_email") or "").strip()
    sender = str(draft.get("sender_email") or "").strip()
    server = str(draft.get("smtp_server") or "").strip()
    if need_kindle and not kindle:
        return None, NEED_KINDLE, "kindle_email"
    if not sender:
        return None, NEED_SENDER, "sender_email"
    if not server:
        return None, NEED_SERVER, "smtp_server"
    port = _number(draft.get("smtp_port"))
    if port is None or not PORT_LOW <= port <= PORT_HIGH:
        return None, BAD_PORT, "smtp_port"
    try:
        override = override_of()
    except AppPasswordError as error:
        return None, BAD_VARIABLE.format(error), ""
    if override:
        name, password = str(override[0]), str(override[1])
    else:
        name, password = "", str(typed_password or "").strip()
    tls = draft.get("smtp_tls")
    return TestInputs(
        kindle=kindle, sender=sender, server=server, port=port, password=password,
        tls=tls if tls in TLS_MODES else "auto",
        timeout=_whole_in(draft.get("smtp_timeout"), TIMEOUT_LOW, TIMEOUT_HIGH,
                          DEFAULT_TIMEOUT),
        override=name, stored=not password), "", ""


test_inputs.__test__ = False  # not a test function


def result_text(error: BaseException | None, action: str) -> tuple[str, str]:
    """(text, toast kind) of a finished test; ``action`` "login" or "send"."""
    if error is None:
        return (SIGNED_IN if action == "login" else PDF_ACCEPTED), "success"
    if isinstance(error, EmailAuthError):
        return SIGN_IN_FAILED, "error"
    if isinstance(error, EmailTimeoutError):
        return TIMED_OUT, "error"
    return FAILED.format(summarize_error(error, FAILURE_CHARS)), "error"


def plaintext_notice(config_path: Any, locked: bool = False) -> str:
    """The notice when a saved password went to the config file; with
    ``locked`` there is a keyring, but it was locked, its window was
    cancelled or it did not answer. Names the file, not its directory: the
    full path is in the password field's hint."""
    name = PurePath(str(config_path or "")).name or "config.yaml"
    return (PLAINTEXT_LOCKED if locked else PLAINTEXT).format(name)


def in_config_file(config: Any) -> bool:
    """Whether a saved app password is in plain text in the config file.
    Reads the config only (no keyring); never raises."""
    try:
        return bool(str(config.get("email.app_password") or "").strip())
    except Exception:
        return False
