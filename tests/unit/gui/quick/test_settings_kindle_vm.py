"""The Kindle & email tab's view-model (``App.settings.kindle``, S29: ST10,
ST11, ST12, ST13) over the real settings draft with the application's
fields, a fake config, background tasks run on demand and fake mail
functions: the rows that follow the mode, the password hints, the
password kept out of the published values, the two mail tests with their
labels, results, toasts and notifications. Ports the Check login and Send
test PDF tests of ``pages/test_pages.py::TestSettingsPage``."""

from __future__ import annotations

import logging
import weakref
from types import SimpleNamespace

import pytest

from memanga.config import SMTP_PASSWORD_ENV
from memanga.emailer import TEST_DELIVERY_NOTE, EmailAuthError, EmailTimeoutError
from memanga.gui.quick.core import settings_general as general
from memanga.gui.quick.core import settings_kindle as kindle
from memanga.gui.quick.core.tasks import Tasks
from memanga.gui.quick.viewmodels import settings_kindle as vm_kindle

from .test_settings_general import GeneralConfig

SECRET = "abcd efgh ijkl mnop"


class MailConfig(GeneralConfig):
    """The General fake with what the Kindle & email fields read."""

    config_path = "/srv/reader/.config/memanga/config.yaml"

    @property
    def delivery(self):
        return SimpleNamespace(
            naming_template=self.get("delivery.naming_template", general.DEFAULT_TEMPLATE),
            delete_after_send=self.get("delivery.delete_after_send", False) is True)


class Events:
    """The bus: published results wait until delivered."""

    def __init__(self):
        self.handlers = {}
        self.queue = []

    def subscribe(self, name, handler):
        self.handlers.setdefault(name, []).append(handler)

    def unsubscribe(self, name, handler):
        self.handlers.get(name, []).remove(handler)

    def publish(self, name, data):
        self.queue.append((name, data))

    def deliver(self):
        queue, self.queue = self.queue, []
        for name, data in queue:
            for handler in list(self.handlers.get(name, [])):
                handler(data)


class Worker:
    """Jobs wait until run; the concurrency the General tab sets."""

    def __init__(self):
        self.jobs = []
        self.limits = []

    def submit_task(self, job):
        self.jobs.append(job)
        return job

    def set_max_concurrent_downloads(self, value):
        self.limits.append(value)

    def run(self):
        jobs, self.jobs = self.jobs, []
        for job in jobs:
            job()


class Notifier:
    def __init__(self):
        self.errors = []

    def error(self, prefix, error, ntype="error"):
        self.errors.append((prefix, error, ntype))


class Mail:
    """The mail functions: each call recorded, the answer set per test."""

    def __init__(self):
        self.calls = []
        self.error = None

    def login(self, *args, **kwargs):
        self.calls.append(("login", args, kwargs))
        if self.error is not None:
            raise self.error

    def send(self, *args, **kwargs):
        self.calls.append(("send", args, kwargs))
        if self.error is not None:
            raise self.error
        return "MeManga test document"


def _make(qapp, *, override=None, stored="", unread=False):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    events, worker = Events(), Worker()
    toasts = []
    controller = SimpleNamespace(
        config=MailConfig(), worker=worker, tasks=Tasks(events, worker), notifier=Notifier(),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind, duration)))
    mail = Mail()
    reads = []

    def stored_of(config, **kwargs):
        reads.append((config, kwargs))
        return stored, unread

    vm = SettingsViewModel(controller, Nav(), None, pickers=FakePickers(),
                           mail={"login": mail.login, "send": mail.send,
                                 "override_of": lambda: override, "stored_of": stored_of})
    focus = []
    vm.fieldFocusRequested.connect(focus.append)

    def finish():
        worker.run()
        events.deliver()

    return SimpleNamespace(vm=vm, k=vm.kindle, config=controller.config, toasts=toasts,
                           notifier=controller.notifier, mail=mail, focus=focus,
                           finish=finish, reads=reads, worker=worker)


@pytest.fixture
def made(qapp):
    found = _make(qapp)
    found.finish()  # the stored password's background read
    yield found
    found.vm.close()


def _fill(made, **extra):
    values = {"delivery_mode": "email", "kindle_email": "me@kindle.com",
              "sender_email": "me@mail.example", "smtp_server": "smtp.mail.example",
              "smtp_port": "465", "smtp_tls": "implicit", "smtp_timeout": "15",
              "app_password": SECRET, **extra}
    for key, value in values.items():
        made.vm.set(key, value)


# 12
def test_local_delivery_hides_the_rest(made):
    assert {"value": "kindle", "label": "Kindle & email"} in made.vm.tabs
    assert (made.k.kindleOn, made.k.modeHint) == (False, vm_kindle.LOCAL_HINT)
    assert [c["value"] for c in made.k.modeChoices] == ["local", "email"]
    assert [c["value"] for c in made.k.scopeChoices] == ["selected", "all"]
    assert [c["label"] for c in made.k.tlsChoices] == ["Auto", "STARTTLS", "TLS"]
    made.vm.set("delivery_mode", "email")
    assert (made.k.kindleOn, made.k.modeHint) == (True, "")
    made.vm.set("delivery_mode", "local")
    assert made.k.kindleOn is False


# 13
def test_password_hints(qapp):
    none = _make(qapp)
    none.finish()
    assert none.k.passwordHint == vm_kindle.PASSWORD_HINT
    # Read once, in the background, never opening a keyring prompt.
    assert none.reads == [(none.config, {"prompt": False})]
    none.vm.close()
    saved = _make(qapp, stored="kept")
    assert saved.k.passwordHint == vm_kindle.PASSWORD_HINT  # not read yet
    saved.finish()
    assert saved.k.passwordHint == vm_kindle.STORED_HINT
    saved.vm.close()
    env = _make(qapp, override=(SMTP_PASSWORD_ENV, "from-env"), stored="kept")
    env.finish()
    assert env.k.passwordHint == f"{SMTP_PASSWORD_ENV} is set, so it is used instead of this field."
    env.vm.close()
    unread = _make(qapp, unread=True)
    unread.finish()
    assert unread.k.passwordHint == vm_kindle.UNREAD_HINT
    unread.vm.close()
    env_unread = _make(qapp, override=(SMTP_PASSWORD_ENV, "from-env"), unread=True)
    env_unread.finish()
    assert env_unread.k.passwordHint.startswith(f"{SMTP_PASSWORD_ENV} is set")
    env_unread.vm.close()


def test_an_unread_keyring_is_named_when_a_test_needs_the_password(qapp):
    found = _make(qapp, unread=True)
    found.finish()
    _fill(found, app_password="")
    found.k.checkLogin()
    assert (found.k.testText, found.k.testTone) == (kindle.UNREAD_PASSWORD, "red")
    assert found.focus == ["app_password"]
    assert found.worker.jobs == []
    # The button's read may prompt (the user asked for it); it is bounded.
    assert found.reads[-1] == (found.config, {})
    found.vm.set("app_password", SECRET)
    found.k.checkLogin()
    found.finish()
    assert found.k.testText == "Signed in"
    found.vm.close()


def test_a_save_after_an_unread_keyring_shows_the_saved_hint(qapp, monkeypatch):
    monkeypatch.setattr(kindle, "set_app_password", lambda config, password: "keyring")
    found = _make(qapp, unread=True)
    found.finish()
    kindle.take_answer()
    found.vm.set("app_password", SECRET)
    assert found.vm.save() is True
    assert found.k.passwordHint == vm_kindle.STORED_HINT
    found.vm.close()


# 14
def test_the_password_text_is_not_in_the_published_values(made):
    assert made.vm.values["app_password_set"] is False
    assert "app_password" not in made.vm.values
    made.vm.set("app_password", SECRET)
    assert made.vm.values["app_password_set"] is True
    assert "app_password" not in made.vm.values
    assert SECRET not in repr(made.vm.values)
    assert made.vm.dirty is True
    assert made.vm.secret("app_password") == SECRET
    assert made.vm.secret("sender_email") == ""
    made.vm.discard()
    assert (made.vm.values["app_password_set"], made.vm.secret("app_password")) == (False, "")


# 15
def test_check_login_uses_the_typed_values_and_reports(made):
    _fill(made)
    made.k.checkLogin()
    made.finish()
    assert made.mail.calls == [("login", ("me@mail.example", "smtp.mail.example", 465, SECRET),
                                {"timeout": 15, "smtp_tls": "implicit"})]
    assert (made.k.testText, made.k.testTone, made.k.testing) == ("Signed in", "accent", "")
    assert made.toasts[-1] == ("Signed in", "success", None)
    assert made.notifier.errors == []
    # Nothing was saved: the test used the draft.
    assert made.config.get("email.smtp_server") is None


# 16
def test_send_test_needs_the_kindle_address_and_asks_for_focus(made):
    _fill(made, kindle_email="")
    made.k.sendTest()
    assert made.worker.jobs == []
    assert (made.k.testText, made.k.testTone) == (kindle.NEED_KINDLE, "red")
    assert made.focus == ["kindle_email"]
    made.vm.set("kindle_email", "me@kindle.com")
    made.k.sendTest()
    made.finish()
    assert made.mail.calls == [("send", ("me@kindle.com", "me@mail.example",
                                         "smtp.mail.example", 465, SECRET),
                                {"timeout": 15, "smtp_tls": "implicit"})]


def test_a_missing_password_asks_for_its_field(made):
    _fill(made, app_password="")
    made.k.checkLogin()
    assert (made.k.testText, made.focus) == (kindle.NEED_PASSWORD, ["app_password"])
    assert made.worker.jobs == []


# 17
def test_one_test_at_a_time(made):
    _fill(made)
    made.k.checkLogin()
    made.k.checkLogin()
    made.k.sendTest()
    assert len(made.worker.jobs) == 1
    made.finish()
    assert [call[0] for call in made.mail.calls] == ["login"]
    made.k.sendTest()
    assert len(made.worker.jobs) == 1


# 18
def test_labels_while_running(made, qapp):
    _fill(made)
    assert (made.k.loginLabel, made.k.sendLabel) == ("Check login", "Send test PDF")
    assert made.k.loginTexts == ["Check login", "Signing in…"]
    assert made.k.sendTexts == ["Send test PDF", "Sending…"]
    made.k.checkLogin()
    assert (made.k.testing, made.k.loginLabel, made.k.sendLabel) == (
        "login", "Signing in…", "Send test PDF")
    assert (made.k.testText, made.k.testTone) == ("Signing in…", "ink3")
    made.finish()
    made.k.sendTest()
    assert (made.k.testing, made.k.loginLabel, made.k.sendLabel) == (
        "send", "Check login", "Sending…")
    assert made.k.testText == "Sending the test PDF…"
    made.finish()
    env = _make(qapp, override=(SMTP_PASSWORD_ENV, "from-env"))
    env.finish()
    _fill(env)
    env.k.checkLogin()
    assert env.k.testText == f"Signing in with the password from {SMTP_PASSWORD_ENV}…"
    env.finish()
    assert env.mail.calls[0][1][3] == "from-env"
    env.vm.close()


# 19
def test_an_accepted_test_pdf_adds_the_kindle_notification(made):
    _fill(made)
    made.k.sendTest()
    made.finish()
    assert made.k.testText == "Test PDF accepted; check your Kindle"
    assert made.toasts[-1] == ("Test PDF accepted; check your Kindle", "success", None)
    assert made.notifier.errors == [("Test PDF accepted by the mail server", TEST_DELIVERY_NOTE,
                                     "kindle")]


# 20
@pytest.mark.parametrize(("error", "text"), [
    (EmailAuthError("535 5.7.8 Username and Password not accepted"), "Sign-in failed"),
    (EmailTimeoutError("The mail server did not answer in 15 s"), "Timed out"),
])
def test_a_failure_toasts_shortly_and_notifies_in_full(made, caplog, error, text):
    _fill(made)
    made.mail.error = error
    with caplog.at_level(logging.DEBUG, logger="memanga"):
        made.k.checkLogin()
        made.finish()
    assert (made.k.testText, made.k.testTone, made.k.testing) == (text, "red", "")
    assert made.toasts[-1] == (text + " (details in Notifications)", "error", None)
    assert made.notifier.errors == [("Email test failed", error, "error")]
    assert SECRET not in caplog.text
    assert [r.getMessage() for r in caplog.records if "email test" in r.getMessage()] == [
        f"The email test failed ({type(error).__name__})"]


# 21
def test_changing_a_value_clears_the_result_but_not_a_running_text(made):
    _fill(made)
    made.k.checkLogin()
    made.vm.set("smtp_server", "smtp.other.example")
    assert made.k.testText == "Signing in…"
    made.finish()
    assert made.k.testText == "Signed in"
    made.vm.set("smtp_timeout", "20")
    assert (made.k.testText, made.k.testTone) == ("", "ink3")
    # A value of another tab keeps the result.
    made.k.checkLogin()
    made.finish()
    made.vm.set("data_saver", True)
    assert made.k.testText == "Signed in"


# 22
def test_the_plaintext_notice_follows_a_config_stored_password_once(made, monkeypatch):
    stored = []

    def store(config, password):
        stored.append(password)
        return "config"

    monkeypatch.setattr(kindle, "set_app_password", store)
    kindle.take_answer()
    made.vm.set("app_password", f" {SECRET} ")
    assert made.vm.save() is True
    assert stored == [SECRET]
    assert made.toasts[-1] == ("Settings saved. " + kindle.plaintext_notice(made.config.config_path),
                               "warning", 10_000)
    assert made.k.passwordHint == vm_kindle.STORED_HINT
    assert (made.vm.values["app_password_set"], made.vm.dirty) == (False, False)
    assert SECRET not in made.toasts[-1][0]
    made.vm.set("sender_email", "me@mail.example")
    assert made.vm.save() is True
    assert made.toasts[-1] == ("Settings saved", "success", None)


# 23
def test_a_late_answer_after_close_is_dropped(qapp):
    found = _make(qapp)
    found.finish()
    _fill(found)
    found.k.checkLogin()
    found.vm.close()
    found.finish()
    assert [call[0] for call in found.mail.calls] == ["login"]  # the work ran to its end
    assert found.toasts == []
    assert found.notifier.errors == []
    assert found.k.testing == "login"


# 24
def test_the_format_note_of_the_general_tab_follows_the_drafted_mode(made):
    made.vm.set("output_format", "cbz")
    assert made.vm.general.formatNote == ""
    made.vm.set("delivery_mode", "email")
    assert made.vm.general.formatNote == general.kindle_notice("email", "cbz")
    made.vm.set("delivery_mode", "local")
    assert made.vm.general.formatNote == ""


def test_save_writes_the_tab_and_the_scope_only_for_email(made, monkeypatch):
    monkeypatch.setattr(kindle, "set_app_password", lambda config, password: "keyring")
    made.vm.set("kindle_scope", "all")
    made.vm.set("kindle_email", " me@kindle.com ")
    assert made.vm.save() is True
    assert made.config.get("email.kindle_scope") is None
    assert made.config.get("email.kindle_email") == "me@kindle.com"
    made.vm.set("delivery_mode", "email")
    made.vm.set("kindle_scope", "all")
    made.vm.set("smtp_port", "70000")
    assert made.vm.save() is False
    assert made.vm.errors == {"smtp_port": kindle.BAD_PORT}
    assert made.focus == ["smtp_port"]
    made.vm.set("smtp_port", "2525")
    assert made.vm.save() is True
    assert (made.config.get("delivery.mode"), made.config.get("email.kindle_scope"),
            made.config.get("email.smtp_port")) == ("email", "all", 2525)


def test_a_closed_settings_page_and_its_kindle_tab_go_with_the_last_reference(qapp):
    import gc

    gc.disable()
    try:
        found = _make(qapp)
        found.finish()
        _fill(found)
        found.k.checkLogin()
        found.finish()
        found.vm.close()
        gone = weakref.ref(found.vm)
        gone_kindle = weakref.ref(found.k)
        del found
        assert gone() is None
        assert gone_kindle() is None
    finally:
        gc.enable()
