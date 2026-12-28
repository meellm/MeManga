"""The Kindle & email tab's view-model (``App.settings.kindle``)
over the real settings draft with the application's
fields, a fake config, background tasks run on demand and fake mail
functions: the rows that follow the mode, the password hints, the
password kept out of the published values, the two mail tests with their
labels, results, toasts and notifications. Ports the Check login and Send
test PDF tests of ``pages/test_pages.py::TestSettingsPage``."""

from __future__ import annotations

import logging
import threading
import time
import weakref
from types import SimpleNamespace

import pytest

from memanga.config import SMTP_PASSWORD_ENV
from memanga.emailer import TEST_DELIVERY_NOTE, EmailAuthError, EmailTimeoutError
from memanga.gui.quick.core import settings_general as general
from memanga.gui.quick.core import settings_kindle as kindle
from memanga.gui.quick.core.errors import summarize_error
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
    """Jobs wait until run; the concurrency the General tab sets.
    ``submitted``: where each job went, the pool or a waiting thread."""

    def __init__(self):
        self.jobs = []
        self.submitted = []
        self.limits = []

    def submit_task(self, job):
        self.submitted.append("pool")
        self.jobs.append(job)
        return job

    def submit_waiting(self, job):
        self.submitted.append("waiting")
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


def _make(qapp, *, override=None, stored="", unread=False, fake_read=True, in_file="",
          mode="email"):
    """The page over fakes. ``fake_read=False``: the saved password is
    read through the real keyring gateway (a test replaces the keyring).
    Storing a typed password is a fake: ``answer.store`` is what the
    keyring did, ``answer.record_error`` what recording it raises;
    recording writes the config's plain-text copy as the real one does.
    ``waits`` holds the wait each store was given.
    ``in_file``: a password already in the config file (a restart).
    ``mode``: the saved delivery mode at the start."""
    from memanga.gui.quick.core.nav import Nav
    from quick_fakes import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    events, worker = Events(), Worker()
    toasts = []
    controller = SimpleNamespace(
        config=MailConfig(), worker=worker, tasks=Tasks(events, worker), notifier=Notifier(),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind, duration)))
    controller.config.set("delivery.mode", mode)
    if in_file:
        controller.config.set("email.app_password", in_file)
    mail = Mail()
    reads, stores, records, waits = [], [], [], []
    answer = SimpleNamespace(store="kept", record_error=None)

    def stored_of(config, **kwargs):
        reads.append((config, kwargs))
        return stored, unread

    def store(password, wait=None):
        stores.append((password, threading.current_thread()))
        waits.append(wait)
        return answer.store

    def record(config, password, kept):
        if answer.record_error is not None:
            raise answer.record_error
        records.append((password, kept))
        config.set("email.app_password", "" if kept else password)
        return "keyring" if kept else "config"

    functions = {"login": mail.login, "send": mail.send, "override_of": lambda: override,
                 "store": store, "record": record}
    if fake_read:
        functions["stored_of"] = stored_of
    vm = SettingsViewModel(controller, Nav(), None, pickers=FakePickers(), mail=functions)
    focus = []
    vm.fieldFocusRequested.connect(focus.append)

    def finish():
        worker.run()
        events.deliver()

    return SimpleNamespace(vm=vm, k=vm.kindle, config=controller.config, toasts=toasts,
                           notifier=controller.notifier, mail=mail, focus=focus,
                           finish=finish, reads=reads, worker=worker, events=events,
                           stores=stores, records=records, answer=answer, waits=waits)


def _run_on_a_thread(found, jobs=None):
    """Run the held jobs (or ``jobs``) on a new thread, as the pool does,
    then deliver their results here. Returns that thread."""
    if jobs is None:
        jobs, found.worker.jobs = found.worker.jobs, []
    thread = threading.Thread(target=lambda: [job() for job in jobs])
    thread.start()
    thread.join(10)
    assert not thread.is_alive()
    found.events.deliver()
    return thread


@pytest.fixture(autouse=True)
def no_typed_password():
    """The one-shot slot of a typed password is empty before and after."""
    kindle.take_typed()
    yield
    kindle.take_typed()


@pytest.fixture
def no_variable(monkeypatch):
    """No password variable: the real read goes to the keyring."""
    monkeypatch.delenv("MEMANGA_SMTP_PASSWORD", raising=False)
    monkeypatch.delenv("MEMANGA_SMTP_PASSWORD_FILE", raising=False)


@pytest.fixture
def made(qapp):
    found = _make(qapp)
    found.finish()  # the stored password's background read
    yield found
    found.vm.close()


@pytest.fixture
def saves_to_disk(qapp):
    """The page of someone who does not send to Kindle."""
    found = _make(qapp, mode="local")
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
def test_local_delivery_hides_the_rest(saves_to_disk):
    made = saves_to_disk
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


def test_local_delivery_never_asks_the_keyring(qapp):
    found = _make(qapp, stored="kept", mode="local")
    found.vm.set("smtp_timeout", "20")
    assert found.vm.save() is True
    found.finish()
    assert found.reads == []
    assert found.k.password_missing is False
    found.vm.close()


def test_choosing_send_to_kindle_asks_the_keyring_once(qapp):
    found = _make(qapp, stored="kept", mode="local")
    found.vm.set("delivery_mode", "email")
    assert found.reads == []
    found.finish()
    assert found.reads == [(found.config, {"prompt": False})]
    assert found.k.passwordHint == vm_kindle.STORED_HINT
    found.vm.set("delivery_mode", "local")
    found.vm.set("delivery_mode", "email")
    found.finish()
    assert len(found.reads) == 1
    assert found.k.passwordHint == vm_kindle.STORED_HINT
    found.vm.close()


def test_an_unread_keyring_is_named_when_a_test_needs_the_password(qapp):
    found = _make(qapp, unread=True)
    found.finish()
    _fill(found, app_password="")
    found.k.checkLogin()
    # The saved password is read in the background, not on the click.
    assert len(found.worker.jobs) == 1
    assert found.k.testText == vm_kindle.READING
    assert found.reads == [(found.config, {"prompt": False})]  # the hint's read only
    found.finish()
    assert (found.k.testText, found.k.testTone, found.k.testing) == (
        kindle.UNREAD_PASSWORD, "red", "")
    assert found.focus == ["app_password"]
    assert (found.toasts, found.notifier.errors, found.mail.calls) == ([], [], [])
    # The button's read may prompt (the user asked for it) and has time for the answer.
    assert found.reads[-1] == (found.config, {"wait": kindle.ANSWER_WAIT_S})
    found.vm.set("app_password", SECRET)
    found.k.checkLogin()
    found.finish()
    assert found.k.testText == "Signed in"
    found.vm.close()


def test_a_save_after_an_unread_keyring_shows_the_saved_hint(qapp):
    found = _make(qapp, unread=True)
    found.finish()
    found.vm.set("app_password", SECRET)
    assert found.vm.save() is True
    assert found.k.passwordHint == vm_kindle.SAVING_HINT
    found.finish()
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
    assert len(made.worker.jobs) == 1
    made.finish()
    assert (made.k.testText, made.k.testTone, made.focus) == (
        kindle.NEED_PASSWORD, "red", ["app_password"])
    assert (made.toasts, made.notifier.errors, made.mail.calls) == ([], [], [])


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
    assert made.k.testText == OUTDATED
    made.k.checkLogin()
    made.finish()
    assert made.k.testText == "Signed in"
    made.vm.set("smtp_timeout", "20")
    assert (made.k.testText, made.k.testTone) == ("", "ink3")
    # A value of another tab keeps the result.
    made.k.checkLogin()
    made.finish()
    made.vm.set("data_saver", True)
    assert made.k.testText == "Signed in"


OUTDATED = "The settings changed during the test. Test again to check the new ones."


@pytest.mark.parametrize("error", [None, EmailAuthError("535 no")])
@pytest.mark.parametrize(("key", "value"), [
    ("sender_email", "other@mail.example"), ("smtp_port", "587"), ("smtp_port", "no number"),
    ("smtp_tls", "starttls"), ("app_password", "another password"), ("app_password", ""),
    ("kindle_email", "other@kindle.com")])
def test_a_result_is_not_shown_beside_values_it_is_not_about(made, key, value, error):
    _fill(made)
    made.mail.error = error
    made.k.sendTest()
    made.vm.set(key, value)
    made.finish()
    assert (made.k.testText, made.k.testTone, made.k.testing) == (OUTDATED, "ink3", "")
    assert made.toasts == [(OUTDATED, "info", None)]
    assert [entry[0] for entry in made.notifier.errors] == [
        "Email test failed" if error else "Test PDF accepted by the mail server"]
    made.vm.set("smtp_timeout", "20")
    assert made.k.testText == ""


@pytest.mark.parametrize("stored", ["", "saved before"])
def test_a_result_stays_true_through_a_save_and_a_change_undone(qapp, stored):
    found = _make(qapp, stored=stored)
    found.finish()
    _fill(found, app_password="" if stored else SECRET)
    found.k.checkLogin()
    found.vm.set("smtp_port", "587")
    found.vm.set("smtp_port", "465")
    found.vm.set("kindle_email", "other@kindle.com")
    assert found.vm.save() is True
    assert found.vm.secret("app_password") == ""
    found.finish()
    found.finish()
    assert (found.k.testText, found.k.testTone) == ("Signed in", "accent")
    found.vm.close()


@pytest.mark.parametrize("action", ["checkLogin", "sendTest"])
@pytest.mark.parametrize(("typed", "outdated"), [("", False), ("a newer one", True)])
def test_a_save_that_ends_during_a_test_changes_nothing(made, action, typed, outdated):
    _fill(made)
    assert made.vm.save() is True
    store_job = made.worker.jobs.pop()
    getattr(made.k, action)()
    test_job = made.worker.jobs.pop()
    _run_on_a_thread(made, [store_job])
    assert made.records == [(SECRET, True)]
    made.vm.set("app_password", typed)
    _run_on_a_thread(made, [test_job])
    assert (made.k.testText == OUTDATED) is outdated
    assert (made.k.testTone == "accent") is not outdated


def test_another_password_saved_during_a_test_makes_its_result_outdated(qapp):
    found = _make(qapp, stored="saved before")
    found.finish()
    _fill(found, app_password="")
    found.k.checkLogin()
    found.vm.set("app_password", "a newer one")
    assert found.vm.save() is True
    found.finish()
    found.finish()
    assert found.k.testText == OUTDATED
    found.vm.close()


@pytest.mark.parametrize("closed", [False, True])
def test_no_password_is_kept_after_a_test_or_the_page_ends(qapp, closed):
    found = _make(qapp)
    found.finish()
    _fill(found)
    found.k.checkLogin()
    assert found.vm.save() is True
    assert SECRET in repr(vars(found.k))
    if closed:
        found.vm.close()
    else:
        found.finish()
        found.finish()
        assert found.k.testText == "Signed in"
    assert SECRET not in repr(vars(found.k))
    found.vm.close()


def test_a_password_typed_while_a_missing_one_is_looked_for(made):
    _fill(made, app_password="")
    made.k.checkLogin()
    made.vm.set("app_password", SECRET)
    made.finish()
    assert (made.k.testText, made.k.testTone, made.focus) == (OUTDATED, "ink3", [])


# 22
def test_the_plaintext_notice_follows_a_config_stored_password_once(made):
    made.answer.store = "unusable"
    made.vm.set("app_password", f" {SECRET} ")
    assert made.vm.save() is True
    assert made.toasts[-1] == ("Settings saved", "success", None)
    assert made.stores == []
    made.finish()
    assert made.stores[0][0] == SECRET
    assert made.records == [(SECRET, False)]
    assert made.toasts[-1] == (kindle.plaintext_notice(made.config.config_path), "warning",
                               10_000)
    assert made.k.passwordHint == vm_kindle.FILE_HINT.format(made.config.config_path)
    assert (made.vm.values["app_password_set"], made.vm.dirty) == (False, False)
    assert all(SECRET not in toast[0] for toast in made.toasts)
    made.vm.set("sender_email", "me@mail.example")
    assert made.vm.save() is True
    assert made.toasts[-1] == ("Settings saved", "success", None)
    assert made.worker.jobs == []
    assert len(made.stores) == 1


def test_a_password_in_the_config_file_is_named_in_the_hint(made):
    from memanga.gui.quick.core import toasts as toast_text

    folder = "/srv/" + "very-long-folder-name/" * 8
    made.config.config_path = folder + "config.yaml"
    assert len(made.config.config_path) >= 180
    made.answer.store = "unusable"
    made.vm.set("app_password", SECRET)
    assert made.vm.save() is True
    made.finish()
    text = made.toasts[-1][0]
    assert len(text) < 200
    assert "config.yaml" in text and folder not in text and "very-long" not in text
    assert toast_text.tidy(text) == text
    hint = made.k.passwordHint
    assert hint == vm_kindle.FILE_HINT.format(made.config.config_path)
    assert hint.endswith("One is saved; leave this empty to keep it.")
    assert all(SECRET not in shown for shown in (text, hint))
    # A later save the keyring keeps clears the copy in the file.
    made.answer.store = "kept"
    made.vm.set("app_password", SECRET)
    assert made.vm.save() is True
    made.finish()
    assert made.records[-1] == (SECRET, True)
    assert made.k.passwordHint == vm_kindle.STORED_HINT


def test_a_restart_with_the_password_in_the_config_file_names_it(qapp):
    found = _make(qapp, stored="kept", in_file=SECRET)
    assert found.k.passwordHint == vm_kindle.FILE_HINT.format(found.config.config_path)
    found.finish()
    assert found.k.passwordHint == vm_kindle.FILE_HINT.format(found.config.config_path)
    assert SECRET not in found.k.passwordHint
    found.vm.close()
    env = _make(qapp, override=(SMTP_PASSWORD_ENV, "from-env"), stored="kept", in_file=SECRET)
    env.finish()
    assert env.k.passwordHint == vm_kindle.OVERRIDE_HINT.format(SMTP_PASSWORD_ENV)
    env.vm.close()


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
def test_the_format_note_of_the_general_tab_follows_the_drafted_mode(saves_to_disk):
    made = saves_to_disk
    made.vm.set("output_format", "cbz")
    assert made.vm.general.formatNote == ""
    made.vm.set("delivery_mode", "email")
    assert made.vm.general.formatNote == general.kindle_notice("email", "cbz")
    made.vm.set("delivery_mode", "local")
    assert made.vm.general.formatNote == ""


def test_save_writes_the_tab_and_the_scope_only_for_email(saves_to_disk):
    made = saves_to_disk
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


# The keyring is never waited for on the GUI thread.
@pytest.mark.parametrize(("action", "index", "text"), [
    ("checkLogin", 3, "Signed in"),
    ("sendTest", 4, "Test PDF accepted; check your Kindle"),
])
def test_a_test_click_reads_no_keyring(qapp, keyring_reads, no_variable, action, index, text):
    found = _make(qapp, fake_read=False)
    found.finish()  # the hint's read
    _fill(found, app_password="")
    before = len(keyring_reads)
    getattr(found.k, action)()
    assert len(keyring_reads) == before
    assert len(found.worker.jobs) == 1
    thread = _run_on_a_thread(found)
    assert keyring_reads[before:] == [thread]
    assert thread is not threading.main_thread()
    _run_on_a_thread(found)
    assert len(keyring_reads) == before + 1
    assert found.mail.calls[0][1][index] == "keyring-pw"
    assert found.k.testText == text
    found.vm.close()


@pytest.fixture
def slow_first_answer(memory_keyring, monkeypatch, no_variable):
    """A keyring whose first answer takes longer than a caller waits.
    ``answer`` lets it answer."""
    from memanga import keyring_access

    asked, answer = threading.Event(), threading.Event()
    read = memory_keyring.get_password

    def slow(service, name):
        asked.set()
        assert answer.wait(20)
        return read(service, name)

    monkeypatch.setattr(memory_keyring, "get_password", slow)
    keyring_access.set_default_wait(0.1)
    yield SimpleNamespace(asked=asked, answer=answer, keyring=memory_keyring)
    answer.set()
    assert keyring_access.settled(10)


def _start_on_threads(found):
    jobs, found.worker.jobs = found.worker.jobs, []
    threads = [threading.Thread(target=job) for job in jobs]
    for thread in threads:
        thread.start()
    return threads


def _choose_kindle_while_the_look_waits(qapp, slow, *, given_up=True):
    found = _make(qapp, fake_read=False, mode="local")
    found.vm.set("delivery_mode", "email")
    look = _start_on_threads(found)
    assert slow.asked.wait(10)
    if given_up:
        look[0].join(10)
    return found


def test_a_password_saved_during_a_slow_look_goes_to_the_keyring(qapp, slow_first_answer):
    from memanga.config import store_in_keyring

    found = _choose_kindle_while_the_look_waits(qapp, slow_first_answer)
    outcomes = []

    def store(password, **kwargs):
        outcomes.append(store_in_keyring(password, **kwargs))
        return outcomes[-1]

    found.k._store = store
    found.vm.set("app_password", SECRET)
    assert found.vm.save() is True
    saving = _start_on_threads(found)
    saving[0].join(0.5)
    assert outcomes == []
    slow_first_answer.answer.set()
    saving[0].join(10)
    found.events.deliver()
    assert outcomes == ["kept"]
    assert found.records == [(SECRET, True)]
    assert found.k.passwordHint == vm_kindle.STORED_HINT
    found.vm.close()


def test_a_password_saved_while_the_look_still_runs_waits_for_it(qapp, slow_first_answer):
    from memanga import keyring_access
    from memanga.config import store_in_keyring

    keyring_access.set_default_wait(20)
    found = _choose_kindle_while_the_look_waits(qapp, slow_first_answer, given_up=False)
    found.k._store = store_in_keyring
    found.vm.set("app_password", SECRET)
    assert found.vm.save() is True
    saving = _start_on_threads(found)
    saving[0].join(0.5)
    assert saving[0].is_alive()
    assert not found.config.get("email.app_password")
    slow_first_answer.answer.set()
    saving[0].join(10)
    found.events.deliver()
    assert found.records == [(SECRET, True)]
    assert slow_first_answer.keyring.get_password("memanga", "app_password") == SECRET
    found.vm.close()


def _save_over_the_real_store(qapp, slow):
    """A password saved while the keyring's window is open: the store is
    the real one, past the short wait of the other calls."""
    from memanga.config import store_in_keyring

    found = _make(qapp)
    found.finish()
    found.k._store = store_in_keyring
    found.vm.set("app_password", SECRET)
    assert found.vm.save() is True
    saving = _start_on_threads(found)
    assert slow.asked.wait(10)
    saving[0].join(0.5)
    return found, saving[0]


def test_a_save_outlasts_the_short_wait_of_other_calls(qapp, slow_first_answer):
    found, saving = _save_over_the_real_store(qapp, slow_first_answer)
    found.events.deliver()
    assert saving.is_alive()
    assert found.records == []
    assert not found.config.get("email.app_password")
    assert found.k.passwordHint == vm_kindle.SAVING_HINT
    slow_first_answer.answer.set()
    saving.join(10)
    found.events.deliver()
    assert found.records == [(SECRET, True)]
    assert found.toasts == [("Settings saved", "success", None)]
    assert found.k.passwordHint == vm_kindle.STORED_HINT
    found.vm.close()


def test_a_save_nobody_answers_goes_to_the_config_file(qapp, slow_first_answer, monkeypatch):
    monkeypatch.setattr(kindle, "ANSWER_WAIT_S", 0.3)
    found, saving = _save_over_the_real_store(qapp, slow_first_answer)
    saving.join(10)
    found.events.deliver()
    assert found.records == [(SECRET, False)]
    assert found.toasts[-1] == (kindle.plaintext_notice(found.config.config_path, locked=True),
                                "warning", 10_000)
    found.vm.close()


def test_closing_during_a_save_waits_only_the_short_time(qapp, slow_first_answer):
    found, saving = _save_over_the_real_store(qapp, slow_first_answer)
    started = time.monotonic()
    found.vm.close()
    assert time.monotonic() - started < 5
    assert saving.is_alive()
    assert found.records == [(SECRET, False)]
    assert found.config.get("email.app_password") == SECRET


def test_a_mail_test_during_a_slow_look_uses_the_saved_password(qapp, slow_first_answer):
    slow_first_answer.keyring.set_password("memanga", "app_password", "keyring-pw")
    found = _choose_kindle_while_the_look_waits(qapp, slow_first_answer)
    _fill(found, app_password="")
    found.k.checkLogin()
    reading = _start_on_threads(found)
    slow_first_answer.answer.set()
    reading[0].join(10)
    found.events.deliver()
    _run_on_a_thread(found)
    assert found.mail.calls[0][1][3] == "keyring-pw"
    assert found.k.testText == "Signed in"
    found.vm.close()


def _click_with_the_window_open(qapp, slow, action="checkLogin"):
    """A mail test with a saved password in a locked keyring: its own read
    opened the window, and the short wait of other calls is over."""
    slow.keyring.set_password("memanga", "app_password", "keyring-pw")
    found = _make(qapp, fake_read=False, mode="local")
    _fill(found, app_password="", delivery_mode="local")
    getattr(found.k, action)()
    reading = _start_on_threads(found)
    assert slow.asked.wait(10)
    reading[0].join(0.5)
    found.events.deliver()
    return found, reading[0]


@pytest.mark.parametrize(("action", "running", "index", "result"), [
    ("checkLogin", "Signing in…", 3, "Signed in"),
    ("sendTest", "Sending the test PDF…", 4, "Test PDF accepted; check your Kindle"),
])
def test_a_mail_test_goes_on_once_the_window_is_answered(qapp, slow_first_answer, action,
                                                         running, index, result):
    found, reading = _click_with_the_window_open(qapp, slow_first_answer, action)
    assert reading.is_alive()
    assert found.worker.submitted == ["waiting"]
    assert (found.k.testText, found.k.testTone) == (vm_kindle.READING, "ink3")
    label = found.k.loginLabel if action == "checkLogin" else found.k.sendLabel
    assert label == ("Signing in…" if action == "checkLogin" else "Sending…")
    getattr(found.k, action)()
    assert found.worker.jobs == []
    slow_first_answer.answer.set()
    reading.join(10)
    found.events.deliver()
    assert found.worker.submitted == ["waiting", "pool"]
    assert (found.k.testText, found.mail.calls) == (running, [])
    _run_on_a_thread(found)
    assert found.mail.calls[0][1][index] == "keyring-pw"
    assert (found.k.testText, found.k.testing) == (result, "")
    assert found.k.passwordHint == vm_kindle.STORED_HINT
    found.vm.close()


def test_a_mail_test_nobody_answers_says_the_password_could_not_be_read(
        qapp, slow_first_answer, monkeypatch):
    monkeypatch.setattr(kindle, "ANSWER_WAIT_S", 0.3)
    found, reading = _click_with_the_window_open(qapp, slow_first_answer)
    reading.join(10)
    found.events.deliver()
    assert (found.k.testText, found.k.testTone, found.k.testing) == (
        kindle.UNREAD_PASSWORD, "red", "")
    assert found.focus == ["app_password"]
    assert (found.toasts, found.mail.calls, found.worker.jobs) == ([], [], [])
    found.vm.close()


def test_an_answer_after_closing_starts_no_sign_in(qapp, slow_first_answer):
    found, reading = _click_with_the_window_open(qapp, slow_first_answer)
    started = time.monotonic()
    found.vm.close()
    assert time.monotonic() - started < 5
    assert reading.is_alive()
    slow_first_answer.answer.set()
    reading.join(10)
    found.events.deliver()
    assert (found.worker.jobs, found.mail.calls, found.toasts) == ([], [], [])


@pytest.mark.parametrize("refused", ["submit_waiting", "submit_task"])
def test_a_stopped_worker_ends_the_test_quietly(qapp, refused):
    found = _make(qapp, stored="kept")
    found.finish()
    _fill(found, app_password="")
    setattr(found.worker, refused, lambda job: None)
    found.k.checkLogin()
    found.finish()
    assert (found.k.testing, found.k.testText, found.k.loginLabel) == ("", "", "Check login")
    assert (found.toasts, found.mail.calls) == ([], [])
    found.vm.close()


def test_a_password_saved_while_a_mail_test_reads_is_kept_for_the_next(qapp, slow_first_answer):
    from memanga.config import store_in_keyring

    found, reading = _click_with_the_window_open(qapp, slow_first_answer)
    found.k._store = store_in_keyring
    found.vm.set("app_password", SECRET)
    assert found.vm.save() is True
    saving = _start_on_threads(found)
    saving[0].join(0.5)
    assert saving[0].is_alive()
    assert not found.config.get("email.app_password")
    slow_first_answer.answer.set()
    reading.join(10)
    saving[0].join(10)
    found.events.deliver()
    _run_on_a_thread(found)
    assert found.mail.calls[0][1][3] == "keyring-pw"
    assert slow_first_answer.keyring.get_password("memanga", "app_password") == SECRET
    assert found.records == [(SECRET, True)]
    assert found.k.passwordHint == vm_kindle.STORED_HINT
    found.vm.close()


def test_a_read_that_worked_corrects_the_unread_hint(qapp):
    found = _make(qapp, stored="kept")
    found.finish()
    found.k._stored = "unread"
    _fill(found, app_password="")
    assert found.k.passwordHint == vm_kindle.UNREAD_HINT
    found.k.checkLogin()
    found.finish()
    assert found.k.passwordHint == vm_kindle.STORED_HINT
    found.finish()
    assert found.k.testText == "Signed in"
    found.vm.close()


@pytest.mark.parametrize("action", ["checkLogin", "sendTest"])
def test_a_dismissed_prompt_names_the_keyring_and_fails_nothing(qapp, monkeypatch, caplog,
                                                                no_variable, action):
    import keyring
    from keyring.errors import KeyringLocked

    def locked(*args):
        raise KeyringLocked("Failed to unlock the collection!")

    monkeypatch.setattr(keyring, "get_password", locked)
    found = _make(qapp, fake_read=False)
    found.finish()
    assert found.k.passwordHint == vm_kindle.UNREAD_HINT
    _fill(found, app_password="")
    with caplog.at_level(logging.DEBUG, logger="memanga"):
        getattr(found.k, action)()
        _run_on_a_thread(found)
    assert (found.k.testText, found.k.testTone, found.k.testing) == (
        kindle.UNREAD_PASSWORD, "red", "")
    assert found.focus == ["app_password"]
    assert (found.toasts, found.notifier.errors, found.mail.calls) == ([], [], [])
    assert not [r for r in caplog.records if "email test failed" in r.getMessage().lower()]
    assert not [r for r in caplog.records
                if r.name.startswith("memanga.gui.quick") and r.levelno >= logging.WARNING]
    found.vm.close()


def test_save_returns_before_the_password_is_stored(made):
    made.vm.set("app_password", SECRET)
    assert made.vm.save() is True
    assert (made.stores, made.records) == ([], [])
    assert len(made.worker.jobs) == 1
    assert made.toasts == [("Settings saved", "success", None)]
    thread = _run_on_a_thread(made)
    assert made.stores == [(SECRET, thread)]
    assert made.waits == [kindle.ANSWER_WAIT_S]
    assert thread is not threading.main_thread()
    assert made.records == [(SECRET, True)]
    assert made.k.passwordHint == vm_kindle.STORED_HINT
    assert made.toasts == [("Settings saved", "success", None)]


@pytest.mark.parametrize(("store", "locked"), [
    ("locked", True), ("failed", True), ("unusable", False)])
def test_the_notice_tells_a_refusing_keyring_from_none(made, store, locked):
    # A cancelled window of a keyring without a store comes back as "failed".
    made.answer.store = store
    made.vm.set("app_password", SECRET)
    assert made.vm.save() is True
    made.finish()
    assert made.records == [(SECRET, False)]
    assert made.toasts[-1] == (kindle.plaintext_notice(made.config.config_path, locked=locked),
                               "warning", 10_000)
    assert all(SECRET not in toast[0] for toast in made.toasts)


@pytest.mark.parametrize("given", [
    {}, {"stored": "old"}, {"in_file": "file-pw"}, {"override": (SMTP_PASSWORD_ENV, "pw")}])
def test_the_hint_names_the_window_only_while_a_save_runs(qapp, given):
    found = _make(qapp, **given)
    found.finish()
    found.vm.set("app_password", SECRET)
    assert found.k.passwordHint != vm_kindle.SAVING_HINT
    assert found.vm.save() is True
    assert found.k.passwordHint == vm_kindle.SAVING_HINT
    found.finish()
    assert found.k.passwordHint == (
        vm_kindle.OVERRIDE_HINT.format(SMTP_PASSWORD_ENV) if "override" in given
        else vm_kindle.STORED_HINT)
    found.vm.close()


def test_a_failed_record_says_so(made, caplog):
    error = OSError("disk full")
    made.answer.record_error = error
    with caplog.at_level(logging.DEBUG, logger="memanga"):
        made.vm.set("app_password", SECRET)
        assert made.vm.save() is True
        made.finish()
    assert made.toasts[-1] == (kindle.NOT_STORED.format(summarize_error(error)), "error",
                               10_000)
    assert made.k.passwordHint == vm_kindle.PASSWORD_HINT
    assert all(SECRET not in toast[0] for toast in made.toasts)
    assert SECRET not in caplog.text


def _missing_after(found):
    """``password_missing`` and how often ``changed`` told of a new value."""
    seen = []
    found.k.changed.connect(lambda: seen.append(found.k.password_missing))
    return seen


@pytest.mark.parametrize("given, missing", [
    ({}, True),
    ({"stored": "old"}, False),
    ({"unread": True}, False),
    ({"override": ("MEMANGA_SMTP_PASSWORD", "pw")}, False),
    ({"in_file": "file-pw"}, False),
])
def test_a_missing_password_is_told_once_the_look_has_ended(qapp, given, missing):
    found = _make(qapp, **given)
    seen = _missing_after(found)
    assert found.k.password_missing is False
    found.finish()
    assert found.k.password_missing is missing
    assert (True in seen) is missing
    found.vm.close()


@pytest.mark.parametrize("store", ["kept", "unusable"])
def test_a_password_on_its_way_is_not_missing(made, store):
    assert made.k.password_missing is True
    seen = _missing_after(made)
    made.answer.store = store
    made.vm.set("app_password", SECRET)
    assert made.vm.save() is True
    assert (made.k.password_missing, seen[-1]) == (False, False)
    made.finish()
    assert made.k.password_missing is False
    assert True not in seen[seen.index(False):]


def test_a_password_that_could_not_be_recorded_is_missing_again(made):
    made.answer.record_error = OSError("disk full")
    made.vm.set("app_password", SECRET)
    assert made.vm.save() is True
    seen = _missing_after(made)
    made.finish()
    assert (made.k.password_missing, seen[-1:]) == (True, [True])


def test_a_test_right_after_save_uses_the_new_password(qapp):
    found = _make(qapp, stored="old")
    found.finish()
    _fill(found)
    assert found.vm.save() is True
    assert found.vm.secret("app_password") == ""
    assert len(found.worker.jobs) == 1
    store_job = found.worker.jobs.pop()  # still on its way to the keyring
    found.k.checkLogin()
    _run_on_a_thread(found)
    assert found.mail.calls[0][1][3] == SECRET
    assert found.k.testText == "Signed in"
    # Only the hint's read: the test did not read the saved password.
    assert all(kwargs == {"prompt": False} for _config, kwargs in found.reads)
    _run_on_a_thread(found, [store_job])
    assert found.records == [(SECRET, True)]
    found.vm.close()


def test_two_saves_store_in_order_and_the_newer_wins(made):
    made.vm.set("app_password", "first-pw")
    assert made.vm.save() is True
    made.vm.set("app_password", "second-pw")
    assert made.vm.save() is True
    assert len(made.worker.jobs) == 1
    _run_on_a_thread(made)
    assert len(made.worker.jobs) == 1  # the newer one starts after it
    assert made.records == []
    _run_on_a_thread(made)
    assert [store[0] for store in made.stores] == ["first-pw", "second-pw"]
    assert made.records == [("second-pw", True)]


def test_close_stores_a_password_still_pending(qapp):
    found = _make(qapp)
    found.finish()
    found.vm.set("app_password", SECRET)
    assert found.vm.save() is True
    assert len(found.worker.jobs) == 1
    found.vm.close()
    assert found.stores == [(SECRET, threading.current_thread())]
    assert found.waits == [None]
    assert found.records == [(SECRET, True)]
    # The job dropped by the close records nothing a second time.
    _run_on_a_thread(found)
    assert found.records == [(SECRET, True)]


def test_a_stopped_worker_stores_inside_the_save(qapp):
    found = _make(qapp)
    found.finish()
    found.worker.submit_waiting = lambda job: None
    found.vm.set("app_password", SECRET)
    assert found.vm.save() is True
    assert found.stores == [(SECRET, threading.current_thread())]
    assert found.waits == [None]
    assert found.records == [(SECRET, True)]
    assert found.k.passwordHint == vm_kindle.STORED_HINT
    found.vm.close()
    assert len(found.records) == 1


def test_a_failed_save_stores_nothing_later(made):
    made.vm.set("app_password", SECRET)
    made.config.fail = True
    assert made.vm.save() is False
    assert made.worker.jobs == []
    made.config.fail = False
    made.vm.discard()
    made.vm.set("sender_email", "me@mail.example")
    assert made.vm.save() is True
    made.finish()
    assert (made.stores, made.records) == ([], [])
    assert kindle.take_typed() == ""
