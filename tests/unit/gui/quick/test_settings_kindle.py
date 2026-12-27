"""The Kindle & email tab's settings as data:
loading, the scope written only for email delivery, the refused ranges,
the app password kept or replaced, what a mail test needs and what its
outcome is called. Ports the value tests of the widget's email tab in
``pages/test_pages.py::TestSettingsPage``."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.config import SMTP_PASSWORD_ENV, AppPasswordError
from memanga.emailer import EmailAuthError, EmailConnectionError, EmailTimeoutError
from memanga.gui.quick.core import settings_fields as sf
from memanga.gui.quick.core import settings_kindle as kindle

from .test_settings_fields import DEFAULTS, Config

SECRET = "abcd efgh ijkl mnop"


class KindleConfig(Config):
    """The fake config with what the Kindle & email fields read."""

    def __init__(self, data=None, mode="local"):
        base = {**DEFAULTS, "delivery": {**DEFAULTS["delivery"], "mode": mode}}
        super().__init__(data if data is not None else base)
        self.config_path = "/srv/reader/.config/memanga/config.yaml"

    @property
    def delivery_mode(self):
        value = self.get("delivery.mode", "local")
        return value if value in ("local", "email") else "local"

    @property
    def delivery(self):
        return SimpleNamespace(delete_after_send=self.get("delivery.delete_after_send", False)
                               is True)


FIELDS = {field.key: field for field in kindle.FIELDS}


def _draft(**changes):
    draft = sf.load(KindleConfig(), FIELDS)
    draft.update(changes)
    return draft


@pytest.fixture(autouse=True)
def no_typed_password():
    """The one-shot slot of a typed password is empty before and after."""
    kindle.take_typed()
    yield
    kindle.take_typed()


@pytest.fixture
def no_keyring(monkeypatch):
    """The keyring gateway fails the test when it is used."""
    from memanga import keyring_access

    def used(*args, **kwargs):
        pytest.fail("the keyring was used")

    monkeypatch.setattr(keyring_access, "set_password", used)
    monkeypatch.setattr(keyring_access, "get_password", used)


# 1
def test_fields_load_from_the_config():
    config = KindleConfig()
    config.set("email.smtp_port", "465")
    config.set("email.kindle_email", "reader@kindle.com")
    config.set("delivery.delete_after_send", True)
    assert sf.load(config, FIELDS) == {
        "delivery_mode": "local", "kindle_scope": "selected",
        "kindle_email": "reader@kindle.com", "sender_email": "", "app_password": "",
        "delete_after_send": True, "smtp_server": "smtp.gmail.com", "smtp_port": 465,
        "smtp_tls": "auto", "smtp_timeout": 60, "max_email_mb": 25}
    # Email delivery already on and no scope chosen: what happens now.
    assert sf.load(KindleConfig(mode="email"), FIELDS)["kindle_scope"] == "all"
    config.set("email.kindle_scope", "everything")
    assert sf.load(config, FIELDS)["kindle_scope"] == "selected"
    config.set("email.smtp_tls", "ssl")
    assert sf.load(config, FIELDS)["smtp_tls"] == "auto"


def test_a_config_without_the_mode_property_still_loads():
    config = Config({**DEFAULTS, "delivery": {"mode": "email"}})
    loaded = sf.load(config, FIELDS)
    assert (loaded["delivery_mode"], loaded["kindle_scope"]) == ("email", "all")


# 2
def test_the_scope_is_written_only_for_email_delivery():
    config = KindleConfig()
    values, _notes = sf.prepare(_draft(kindle_scope="all"), FIELDS)
    sf.write(config, values, FIELDS)
    assert config.get("email.kindle_scope") is None
    values, _notes = sf.prepare(_draft(delivery_mode="email", kindle_scope="all"), FIELDS)
    sf.write(config, values, FIELDS)
    assert (config.get("delivery.mode"), config.get("email.kindle_scope")) == ("email", "all")
    assert config.saves == 2


# 3
def test_addresses_and_server_are_stripped():
    config = KindleConfig()
    values, notes = sf.prepare(_draft(kindle_email="  me@kindle.com ",
                                      sender_email=" me@mail.example ",
                                      smtp_server=" smtp.mail.example\t"), FIELDS)
    assert notes == []
    sf.write(config, values, FIELDS)
    assert (config.get("email.kindle_email"), config.get("email.sender_email"),
            config.get("email.smtp_server")) == ("me@kindle.com", "me@mail.example",
                                                  "smtp.mail.example")


# 4
@pytest.mark.parametrize(("key", "low", "high", "reason"), [
    ("smtp_port", 1, 65535, kindle.BAD_PORT),
    ("smtp_timeout", 1, 600, kindle.BAD_TIMEOUT),
    ("max_email_mb", 10, 50, kindle.BAD_SIZE),
])
def test_port_timeout_and_size_ranges_refuse_the_save(key, low, high, reason):
    assert sf.check(_draft(**{key: low}), FIELDS) == {}
    assert sf.check(_draft(**{key: str(high)}), FIELDS) == {}
    assert sf.check(_draft(**{key: low - 1}), FIELDS) == {key: reason}
    assert sf.check(_draft(**{key: str(high + 1)}), FIELDS) == {key: reason}
    assert sf.check(_draft(**{key: "twelve"}), FIELDS) == {key: sf.NOT_A_NUMBER}
    assert sf.check(_draft(**{key: ""}), FIELDS) == {key: sf.NOT_A_NUMBER}


# 5
def test_an_empty_server_is_refused_only_for_email_delivery():
    assert sf.check(_draft(smtp_server="  "), FIELDS) == {}
    assert sf.check(_draft(delivery_mode="email", smtp_server="  "), FIELDS) == {
        "smtp_server": kindle.NO_SERVER}


# 6
def test_an_empty_password_keeps_the_stored_one(no_keyring):
    config = KindleConfig()
    config.set("email.app_password", "kept-in-config")
    values, _notes = sf.prepare(_draft(app_password="   "), FIELDS)
    sf.write(config, values, FIELDS)
    assert config.get("email.app_password") == "kept-in-config"
    assert kindle.take_typed() == ""


def test_a_typed_password_is_handed_over_once(no_keyring):
    config = KindleConfig()
    values, _notes = sf.prepare(_draft(app_password=f"  {SECRET} "), FIELDS)
    sf.write(config, values, FIELDS)
    assert "" not in config.sets  # no path of its own is touched
    assert "email.app_password" not in config.sets  # nothing stored here
    assert kindle.take_typed() == SECRET
    assert kindle.take_typed() == ""


def test_a_later_save_replaces_what_a_failed_one_left(no_keyring):
    config = KindleConfig()
    config.fail = True
    values, _notes = sf.prepare(_draft(app_password=SECRET), FIELDS)
    with pytest.raises(OSError):
        sf.write(config, values, FIELDS)
    assert "" not in config.sets
    working = KindleConfig()
    values, _notes = sf.prepare(_draft(app_password=""), FIELDS)
    sf.write(working, values, FIELDS)
    assert kindle.take_typed() == ""


# 7
def test_test_inputs_order_of_problems():
    def none():
        return None

    def problem(draft, typed="", need_kindle=True):
        inputs, text, key = kindle.test_inputs(draft, typed, need_kindle=need_kindle,
                                               override_of=none)
        assert inputs is None
        return text, key

    full = _draft(kindle_email="me@kindle.com", sender_email="me@mail.example")
    assert problem({**full, "kindle_email": ""}) == (kindle.NEED_KINDLE, "kindle_email")
    assert problem({**full, "kindle_email": "", "sender_email": ""},
                   need_kindle=False) == (kindle.NEED_SENDER, "sender_email")
    assert problem({**full, "sender_email": " "}) == (kindle.NEED_SENDER, "sender_email")
    assert problem({**full, "smtp_server": ""}) == (kindle.NEED_SERVER, "smtp_server")
    assert problem({**full, "smtp_port": "0"}) == (kindle.BAD_PORT, "smtp_port")
    assert problem({**full, "smtp_port": "port"}) == (kindle.BAD_PORT, "smtp_port")
    # No password typed: the saved one is read later, in the background.
    inputs, text, key = kindle.test_inputs(full, "", need_kindle=True, override_of=none)
    assert (inputs.password, inputs.stored, text, key) == ("", True, "", "")


def test_test_inputs_take_the_values_as_typed():
    draft = _draft(kindle_email=" me@kindle.com ", sender_email="me@mail.example",
                   smtp_server="smtp.mail.example", smtp_port="465", smtp_tls="implicit",
                   smtp_timeout="12")
    inputs, text, key = kindle.test_inputs(draft, f" {SECRET} ", need_kindle=True,
                                           override_of=lambda: None)
    assert (text, key) == ("", "")
    assert inputs == kindle.TestInputs(kindle="me@kindle.com", sender="me@mail.example",
                                       server="smtp.mail.example", port=465, password=SECRET,
                                       tls="implicit", timeout=12, override="", stored=False)
    # A timeout out of range is the default; the save refuses it, a test runs.
    inputs, _text, _key = kindle.test_inputs({**draft, "smtp_timeout": "900"}, SECRET,
                                             need_kindle=False, override_of=lambda: None)
    assert inputs.timeout == 60


# 8
def test_the_environment_password_wins_and_is_named():
    draft = _draft(sender_email="me@mail.example")
    inputs, text, _key = kindle.test_inputs(
        draft, "typed", need_kindle=False,
        override_of=lambda: (SMTP_PASSWORD_ENV, "from-env"))
    assert text == ""
    assert (inputs.password, inputs.override, inputs.stored) == (
        "from-env", SMTP_PASSWORD_ENV, False)
    assert kindle.override_name(lambda: (SMTP_PASSWORD_ENV, "from-env")) == SMTP_PASSWORD_ENV
    assert kindle.override_name(lambda: None) == ""


def test_an_unusable_variable_is_a_problem():
    def broken():
        raise AppPasswordError("MEMANGA_SMTP_PASSWORD_FILE file /run/pw is empty")

    inputs, text, key = kindle.test_inputs(_draft(sender_email="me@mail.example"), "typed",
                                           need_kindle=False, override_of=broken)
    assert inputs is None
    assert text == ("The password variable cannot be used. "
                    "MEMANGA_SMTP_PASSWORD_FILE file /run/pw is empty")
    assert key == ""
    assert kindle.override_name(broken) == ""


# 9
def test_nothing_typed_asks_for_the_saved_password_without_reading(keyring_reads):
    draft = _draft(sender_email="me@mail.example")
    inputs, _text, _key = kindle.test_inputs(draft, "  ", need_kindle=False,
                                             override_of=lambda: None)
    assert (inputs.password, inputs.stored) == ("", True)
    assert keyring_reads == []
    inputs, _text, _key = kindle.test_inputs(draft, "typed", need_kindle=False,
                                             override_of=lambda: None)
    assert (inputs.password, inputs.stored) == ("typed", False)
    inputs, _text, _key = kindle.test_inputs(
        draft, "", need_kindle=False, override_of=lambda: (SMTP_PASSWORD_ENV, "from-env"))
    assert (inputs.password, inputs.stored) == ("from-env", False)
    assert keyring_reads == []


def test_read_stored():
    config = KindleConfig()
    seen = []

    def stored_of(answer):
        def read(cfg, **kwargs):
            seen.append((cfg, kwargs))
            return answer
        return read

    def problem(answer):
        with pytest.raises(kindle.PasswordProblem) as raised:
            kindle.read_stored(config, stored_of(answer))
        return str(raised.value)

    assert kindle.read_stored(config, stored_of(("kept", False))) == "kept"
    assert problem(("", True)) == kindle.UNREAD_PASSWORD
    assert problem(("", False)) == kindle.NEED_PASSWORD
    # A password the config file still holds is used: nothing is missing.
    assert kindle.read_stored(config, stored_of(("from-file", False))) == "from-file"
    # The test button's read may open the keyring's window: time to answer it.
    assert seen == [(config, {"wait": kindle.ANSWER_WAIT_S})] * 4


def test_a_password_in_the_config_file_does_not_wait_for_an_unanswered_window(monkeypatch):
    from memanga import keyring_access

    waited = []
    monkeypatch.setattr(keyring_access, "settled", waited.append)
    config = KindleConfig()

    def stored_of(cfg, **kwargs):
        return "kept", False

    kindle.read_stored(config, stored_of)
    assert waited == [kindle.ANSWER_WAIT_S]
    config.set("email.app_password", SECRET)
    kindle.read_stored(config, stored_of)
    assert waited == [kindle.ANSWER_WAIT_S]


def test_a_dismissed_unlock_prompt_is_unread(monkeypatch):
    import keyring
    from keyring.errors import KeyringLocked

    def locked(*args):
        raise KeyringLocked("Failed to unlock the collection!")

    monkeypatch.setattr(keyring, "get_password", locked)
    monkeypatch.delenv("MEMANGA_SMTP_PASSWORD", raising=False)
    monkeypatch.delenv("MEMANGA_SMTP_PASSWORD_FILE", raising=False)
    config = KindleConfig()
    with pytest.raises(kindle.PasswordProblem) as raised:
        kindle.read_stored(config)
    assert str(raised.value) == kindle.UNREAD_PASSWORD
    assert kindle.stored_state(config) == "unread"
    config.set("email.app_password", "config-pw")
    assert kindle.read_stored(config) == "config-pw"


def test_the_stored_state_never_asks_for_a_prompt():
    config = KindleConfig()
    calls = []

    def stored_of(answer):
        def read(cfg, **kwargs):
            calls.append((cfg, kwargs))
            return answer
        return read

    assert kindle.stored_state(config, stored_of(("kept", False))) == "saved"
    assert kindle.stored_state(config, stored_of(("", False))) == "none"
    assert kindle.stored_state(config, stored_of(("", True))) == "unread"
    assert calls == [(config, {"prompt": False})] * 3


def test_the_stored_state_reads_the_keyring_through_the_gateway(memory_keyring, monkeypatch):
    monkeypatch.delenv("MEMANGA_SMTP_PASSWORD", raising=False)
    monkeypatch.delenv("MEMANGA_SMTP_PASSWORD_FILE", raising=False)
    config = KindleConfig()
    assert kindle.stored_state(config) == "none"
    memory_keyring.set_password("memanga", "app_password", "kept")
    assert kindle.stored_state(config) == "saved"


# 10
def test_result_texts():
    assert kindle.result_text(None, "login") == ("Signed in", "success")
    assert kindle.result_text(None, "send") == ("Test PDF accepted; check your Kindle",
                                                "success")
    assert kindle.result_text(EmailAuthError("535 bad"), "login") == ("Sign-in failed", "error")
    assert kindle.result_text(EmailTimeoutError("slow"), "send") == ("Timed out", "error")
    text, kind = kindle.result_text(
        EmailConnectionError("The connection to smtp.mail.example was refused by the host"),
        "login")
    assert kind == "error"
    assert text.startswith("Failed: The connection")
    assert len(text) <= len("Failed: ") + 40
    assert kindle.plaintext_notice("/srv/c.yaml") == kindle.PLAINTEXT.format("c.yaml")


def test_the_locked_notice_is_its_own_text():
    locked = kindle.plaintext_notice("/srv/c.yaml", locked=True)
    assert locked == kindle.PLAINTEXT_LOCKED.format("c.yaml")
    assert locked != kindle.plaintext_notice("/srv/c.yaml")
    assert "c.yaml" in locked and "/srv" not in locked
    assert "No system keyring" not in locked


@pytest.mark.parametrize("locked", [False, True])
def test_the_plaintext_notice_names_the_file_and_fits_a_toast(locked):
    folder = "/srv/" + "a folder with spaces ä/" * 10
    notice = kindle.plaintext_notice(folder + "config.yaml", locked=locked)
    assert "config.yaml" in notice and "a folder" not in notice and "/srv" not in notice
    # A toast is cut at 200 characters (core.toasts.MAX_CHARS).
    assert len(notice) < 200
    assert kindle.plaintext_notice("", locked=locked) == notice


def test_a_password_in_the_config_file_is_found_without_a_keyring():
    config = KindleConfig()
    assert kindle.in_config_file(config) is False
    config.set("email.app_password", "  ")
    assert kindle.in_config_file(config) is False
    config.set("email.app_password", SECRET)
    assert kindle.in_config_file(config) is True
    assert kindle.in_config_file(None) is False
    assert kindle.in_config_file(SimpleNamespace()) is False


# 11
def test_no_text_built_here_contains_the_password():
    draft = _draft(kindle_email="me@kindle.com", sender_email="me@mail.example")
    texts = [kindle.test_inputs({**draft, key: ""}, SECRET, need_kindle=True,
                                override_of=lambda: None)[1]
             for key in ("kindle_email", "sender_email", "smtp_server", "smtp_port")]
    texts += [kindle.result_text(error, action)[0]
              for error in (None, EmailAuthError(SECRET), EmailTimeoutError(SECRET))
              for action in ("login", "send")]
    texts += [kindle.plaintext_notice("/srv/c.yaml"),
              kindle.plaintext_notice("/srv/c.yaml", locked=True),
              kindle.NOT_STORED.format("disk full")]
    assert all(SECRET not in text for text in texts)
    inputs, _text, _key = kindle.test_inputs(draft, SECRET, need_kindle=True,
                                             override_of=lambda: None)
    assert inputs.password == SECRET
    # The slot of a typed password gives it once, then holds nothing.
    kindle.write_password(None, SECRET)
    assert kindle.take_typed() == SECRET
    assert SECRET not in repr(kindle._typed)
    assert SECRET not in repr(kindle.take_typed())
