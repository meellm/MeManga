"""The Kindle & email tab of the Settings page (S29: ST10, ST11, ST12,
ST13) at 1100 x 750 in the application window, over the real draft with
the application's fields, a fake config, background tasks run on demand
and fake mail functions: the prototype's boxes, the rows that follow the
mode, the password field, a test's result in its row, a refused port and
the Tab order."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .test_library_shelf import _activate, _click, _key, _scene, _type
from .test_settings_general import (Config, _box, _bottom, _focused, _footer_stops, _in,
                                    _open_tab, _right)


class KindleConfig(Config):
    config_path = "/srv/reader/.config/memanga/config.yaml"

    @property
    def delivery(self):
        return SimpleNamespace(naming_template=self.get("delivery.naming_template", ""),
                               delete_after_send=False)


class Events:
    def __init__(self):
        self.handlers, self.queue = {}, []

    def subscribe(self, name, handler):
        self.handlers.setdefault(name, []).append(handler)

    def unsubscribe(self, name, handler):
        # As the application's bus: by identity, and a handler that is not
        # there (a view-model closed twice) is no error.
        self.handlers[name] = [h for h in self.handlers.get(name, []) if h is not handler]

    def publish(self, name, data):
        self.queue.append((name, data))

    def deliver(self):
        queue, self.queue = self.queue, []
        for name, data in queue:
            for handler in list(self.handlers.get(name, [])):
                handler(data)


class Worker:
    def __init__(self):
        self.jobs = []

    def submit_task(self, job):
        self.jobs.append(job)
        return job

    def set_max_concurrent_downloads(self, value):
        pass

    def run(self):
        jobs, self.jobs = self.jobs, []
        for job in jobs:
            job()


@pytest.fixture
def kindle(quick_services, tmp_path):
    """The draft over the application's fields with fake mail functions,
    installed before the window is built; the dark theme."""
    from memanga.emailer import EmailAuthError
    from memanga.gui.quick.core.tasks import Tasks
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    folder = tmp_path / "Manga"
    folder.mkdir()
    config = KindleConfig(folder)
    events, worker = Events(), Worker()
    toasts, calls = [], []
    answer = SimpleNamespace(error=None)

    def login(*args, **kwargs):
        calls.append(("login", args, kwargs))
        if answer.error is not None:
            raise answer.error

    controller = SimpleNamespace(
        config=config, worker=worker, tasks=Tasks(events, worker),
        notifier=SimpleNamespace(error=lambda prefix, error, ntype="error": None),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    quick_services.settings_page.close()
    vm = SettingsViewModel(controller, quick_services.nav, quick_services.dialogs,
                           pickers=FakePickers(),
                           mail={"login": login, "send": login, "override_of": lambda: None,
                                 "stored_of": lambda cfg, **_: ("", False)})
    quick_services.settings_page = vm
    quick_services.appearance.setTheme("dark")

    def finish():
        worker.run()
        events.deliver()

    finish()
    yield SimpleNamespace(vm=vm, k=vm.kindle, config=config, toasts=toasts, calls=calls,
                          finish=finish, answer=answer, auth_error=EmailAuthError)
    vm.close()


def _open(qtbot, quick_window, find):
    return _open_tab(qtbot, quick_window, find, "kindle", "kindlePanel")


def _email(qtbot, kindle, page, find):
    kindle.vm.set("delivery_mode", "email")
    row = find(page, "settingsKindleRow")
    qtbot.waitUntil(lambda: row.property("visible") is True, timeout=2000)


# 25
def test_the_tab_follows_the_prototype(qtbot, kindle, quick_window, find, named_items,
                                       assert_quiet):
    page = _open(qtbot, quick_window, find)
    _email(qtbot, kindle, page, find)
    content = find(page, "settingsContent")
    cx, cy, cw, _ch = _box(content)
    delivery = find(page, "settingsDelivery")
    qtbot.waitUntil(lambda: abs(_scene(delivery).y() - cy) <= 1, timeout=2000)
    title = _in(delivery, "settingsSectionTitle")
    assert title.property("text") == "Delivery"
    assert title.property("font").pixelSize() == 26
    right = cx + cw - 20
    fields = [_in(find(page, name), "settingField")
              for name in ("settingsKindleRow", "settingsSenderRow", "settingsPasswordRow")]
    login, send = find(page, "settingsCheckLogin"), find(page, "settingsSendTest")
    server = find(page, "settingsMailServer")

    def placed():
        # The rows and the section shown with the mode are placed on the
        # next polish.
        return (all(abs(_right(item) - right) <= 1 for item in fields + [send])
                and abs(_scene(server).y() - _bottom(delivery) - 26) <= 1)

    qtbot.waitUntil(placed, timeout=2000)
    mode = _in(find(page, "settingsModeRow"), "settingSegments")
    assert _right(mode) == pytest.approx(right, abs=1)
    assert mode.property("height") == pytest.approx(33, abs=2)
    assert [s.property("text") for s in named_items(mode, "segment")] == [
        "Save to disk", "Send to Kindle"]
    scope = _in(find(page, "settingsScopeRow"), "settingSegments")
    assert _right(scope) == pytest.approx(right, abs=1)
    scope_segments = named_items(scope, "segment")
    assert [s.property("text") for s in scope_segments] == ["Only manga I choose",
                                                            "Every manga in my library"]
    assert _scene(scope_segments[0]).y() == pytest.approx(_scene(scope_segments[1]).y(), abs=1)
    for field in fields:
        assert field.property("width") == pytest.approx(260, abs=1)
        assert field.property("height") == pytest.approx(32, abs=3)
        assert _right(field) == pytest.approx(right, abs=1)
    assert _right(send) == pytest.approx(right, abs=1)
    assert _scene(send).x() - _right(login) == pytest.approx(16, abs=1)
    assert login.property("height") == pytest.approx(30, abs=2)
    assert server.property("visible") is True
    assert _scene(server).y() - _bottom(delivery) == pytest.approx(26, abs=1)
    server_rows = [find(page, name) for name in ("settingsServerRow", "settingsPortRow",
                                                 "settingsTlsRow", "settingsTimeoutRow",
                                                 "settingsSizeRow")]
    assert [row.property("visible") for row in server_rows] == [True] * 5
    assert find(page, "settingsFooter").property("visible") is True
    assert_quiet(quick_window)


# 26
def test_send_to_kindle_shows_the_rows_and_save_to_disk_hides_them(qtbot, kindle, quick_window,
                                                                    find, named_items,
                                                                    assert_quiet):
    page = _open(qtbot, quick_window, find)
    rows = [find(page, name) for name in ("settingsScopeRow", "settingsKindleRow",
                                          "settingsSenderRow", "settingsPasswordRow",
                                          "settingsDeleteRow", "settingsTestRow")]
    server = find(page, "settingsMailServer")
    assert [row.property("visible") for row in rows] == [False] * 6
    assert server.property("visible") is False
    hint = _in(find(page, "settingsModeRow"), "settingHint")
    assert hint.property("text").startswith("Chapters stay in your download directory.")
    segments = named_items(find(page, "settingsModeRow"), "segment")
    (email,) = [s for s in segments if s.property("text") == "Send to Kindle"]
    _click(quick_window, email)
    qtbot.waitUntil(lambda: all(row.property("visible") for row in rows), timeout=2000)
    assert server.property("visible") is True
    assert hint.property("visible") is False
    (local,) = [s for s in segments if s.property("text") == "Save to disk"]
    _click(quick_window, local)
    qtbot.waitUntil(lambda: not any(row.property("visible") for row in rows), timeout=2000)
    assert server.property("visible") is False
    assert_quiet(quick_window)


# 27
def test_the_password_field_hides_its_text_and_starts_empty(qtbot, kindle, quick_window, find,
                                                           enum_value, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    _email(qtbot, kindle, page, find)
    field = _in(find(page, "settingsPasswordRow"), "settingField")
    assert field.property("text") == ""
    assert enum_value(field, "echoMode") == 2  # TextInput.Password
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _type(quick_window, "secret")
    qtbot.waitUntil(lambda: kindle.vm.values.get("app_password_set") is True, timeout=2000)
    assert "app_password" not in kindle.vm.values
    assert kindle.vm.secret("app_password") == "secret"
    kindle.vm.discard()
    qtbot.waitUntil(lambda: field.property("text") == "", timeout=2000)
    assert_quiet(quick_window)


# 28
def test_a_test_result_shows_in_the_row_in_its_tone(qtbot, kindle, quick_window, find,
                                                     reveal, tone_color, assert_quiet, qtlog):
    page = _open(qtbot, quick_window, find)
    _email(qtbot, kindle, page, find)
    for key, value in (("sender_email", "me@mail.example"), ("app_password", "abcdefgh")):
        kindle.vm.set(key, value)
    result = find(page, "settingsTestResult")
    login = find(page, "settingsCheckLogin")
    width = login.property("width")
    assert result.property("visible") is False
    reveal(login)
    _click(quick_window, login)
    qtbot.waitUntil(lambda: login.property("text") == "Signing in…", timeout=2000)
    assert login.property("width") == pytest.approx(width, abs=1)
    assert result.property("text") == "Signing in…"
    kindle.finish()
    qtbot.waitUntil(lambda: result.property("text") == "Signed in", timeout=2000)
    assert result.property("visible") is True
    assert result.property("color") == tone_color(result, "accent")
    assert result.property("font").weight() >= 600
    kindle.answer.error = kindle.auth_error("535 not accepted")
    reveal(login)
    _click(quick_window, login)
    kindle.finish()
    qtbot.waitUntil(lambda: result.property("text") == "Sign-in failed", timeout=2000)
    assert result.property("color") == tone_color(result, "red")
    # The result is announced from a handler that names its parameter (a
    # parameter only injected is a deprecation warning on every change).
    assert [r.message for r in qtlog.records if "is not declared" in r.message] == []
    assert_quiet(quick_window)


# 29
def test_a_refused_port_marks_its_row(qtbot, kindle, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    _email(qtbot, kindle, page, find)
    kindle.vm.set("smtp_port", "0")
    assert kindle.vm.save() is False
    row = find(page, "settingsPortRow")
    error = _in(row, "settingError")
    qtbot.waitUntil(lambda: error.property("visible") is True, timeout=2000)
    assert error.property("text") == "Enter a port from 1 to 65535."
    assert _in(row, "settingFieldError").property("visible") is True
    field = _in(row, "settingField")
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


# 30
def test_tab_order_of_the_kindle_tab(qtbot, kindle, quick_window, find, rail_tab,
                                     assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    _email(qtbot, kindle, page, find)
    rail_tab(page, "kindle").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = []
    for _ in range(16):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(_focused(quick_window))
    assert seen == ["segment", "segment", "settingField", "settingField", "settingField",
                    "settingToggle", "settingsCheckLogin", "settingsSendTest", "settingField",
                    "settingField", "segment", "settingField", "settingField",
                    *_footer_stops(page)]
    assert_quiet(quick_window)


def test_the_tab_walk_closes_on_the_kindle_tab(qtbot, kindle, quick_window, find, rail_tab,
                                               tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    _email(qtbot, kindle, page, find)
    names = tab_walk(quick_window, rail_tab(page, "kindle"))
    assert names[1:4] == ["segment", "segment", "settingField"]
    assert_quiet(quick_window)
