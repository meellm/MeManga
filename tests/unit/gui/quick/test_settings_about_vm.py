"""The About tab's view-model (``App.settings.about``, S33: ST27, ST28)
with a fake owner of the shared probe, a fake clipboard, fake timers and
a recording opener: the version and the license, the diagnostics rows
before and after the checks, Copy diagnostics with its "Collecting…" and
"Copied" states, the paths kept out of the copied text, Open folder, the
download folder following a saved change and a reload, the tab without
a footer and the end of its life. Ports the About tests of
``pages/test_pages.py::TestSettingsPage``."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Property, QObject, Signal

from memanga import __version__, doctor
from memanga.gui.quick.core.tasks import Tasks
from memanga.gui.quick.viewmodels import settings_about as about

from .test_error_details_vm import Clipboard, FakeTimer
from .test_settings_advanced_vm import AdvancedConfig, Scheduler, Scrapers, Shell
from .test_settings_kindle_vm import Events, Notifier, Worker

BASICS = {"version": "9.9.9", "install_mode": "pip", "frozen": False,
          "python": "3.12.1 (CPython)", "os": "Linux-6.1-x86_64", "machine": "x86_64",
          "qt": "6.8.1 (PySide6 6.8.1)", "playwright": "1.49.0"}
CHECKS = {"keyring": {"available": True, "backend": "SecretService", "plaintext": False},
          "browsers": {"status": "ok", "installed": {"firefox": True, "chromium": False}}}
LABELS = ["MeManga", "Install", "Frozen", "Python", "OS", "Architecture", "Qt", "Playwright",
          "Browsers", "Keyring"]


class Browser(QObject):
    """The installer's view-model as the tab uses it: the shared probe."""

    changed = Signal()
    probed = Signal()

    def __init__(self):
        super().__init__()
        self.result = None
        self.asked = 0

    def _status(self):
        return ""

    statusText = Property(str, _status, notify=changed)

    def checks(self):
        return None if self.result is None else dict(self.result)

    def probe_once(self):
        self.asked += 1

    def arrive(self, result):
        self.result = result
        self.probed.emit()


class Owner(QObject):
    """The settings view-model's calls the tab makes."""

    def __init__(self):
        super().__init__()
        self.tabs = []
        self.effects = []

    def register_tab(self, value):
        self.tabs.append(value)

    def add_effect(self, keys, call):
        self.effects.append((tuple(keys), call))


@pytest.fixture
def made(qapp):
    toasts, opened, reads = [], [], []
    answers = SimpleNamespace(opens=True)
    config = AdvancedConfig()
    config.set("delivery.download_dir", "~/Manga")
    controller = SimpleNamespace(
        config=config, toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    browser, clipboard, owner = Browser(), Clipboard(), Owner()

    def basics():
        reads.append(1)
        return dict(BASICS)

    def opener(path):
        opened.append(path)
        return answers.opens

    tab = about.AboutSettings(owner, controller, browser, basics=basics, opener=opener,
                              clipboard=clipboard, timers=FakeTimer)
    announced = []
    tab.announced.connect(announced.append)
    tab.attach()
    yield SimpleNamespace(tab=tab, browser=browser, clipboard=clipboard, owner=owner,
                          config=config, toasts=toasts, opened=opened, answers=answers,
                          reads=reads, announced=announced)
    tab.close()


def _rows(tab):
    return {row["label"]: row["value"] for row in tab.rows}


# 1
def test_version_text_and_license(made):
    assert made.tab.versionText == f"MeManga {__version__}"
    assert made.tab.license == "MIT"
    assert made.owner.tabs == ["about"]


# 2
def test_rows_say_checking_until_the_probe_is_in(made):
    assert [row["label"] for row in made.tab.rows] == LABELS
    made.tab.shown()

    rows = _rows(made.tab)
    assert [row["label"] for row in made.tab.rows] == LABELS
    assert rows["MeManga"] == "9.9.9" and rows["Python"] == "3.12.1 (CPython)"
    assert (rows["Browsers"], rows["Keyring"]) == (doctor.CHECKING, doctor.CHECKING)

    made.browser.arrive(CHECKS)

    rows = _rows(made.tab)
    assert rows == dict(doctor.about_rows({**BASICS, **CHECKS}))
    assert doctor.CHECKING not in rows.values()


# 3
@pytest.mark.parametrize("result", [{}, None])
def test_a_failed_probe_reads_as_no_keyring_and_a_browser_error(made, result):
    made.tab.shown()
    made.browser.result = result
    made.browser.probed.emit()

    rows = _rows(made.tab)
    assert rows["Keyring"] == "none (unavailable)"
    assert rows["Browsers"] == "could not be checked"


# 4
def test_copy_after_the_checks_copies_the_formatted_text_and_says_copied_for_a_while(made):
    made.tab.shown()
    made.browser.arrive(CHECKS)
    timer = made.tab._copied_timer

    made.tab.copy()

    assert made.clipboard.texts == [doctor.format_about({**BASICS, **CHECKS})]
    assert made.tab.copyLabel == about.COPIED
    assert made.announced == [about.COPIED]
    assert timer.isActive() and timer.interval() == 1500
    made.tab.copy()
    assert len(made.clipboard.texts) == 2 and timer.isActive()
    timer.fire()
    assert made.tab.copyLabel == about.COPY


# 5
def test_copy_before_the_checks_collects_then_copies_once(made):
    made.tab.copy()

    assert made.tab.copyLabel == about.COLLECTING
    assert made.clipboard.texts == [] and made.browser.asked == 1
    # A second press while collecting does nothing.
    made.tab.copy()
    assert made.clipboard.texts == [] and made.browser.asked == 1

    made.browser.arrive(CHECKS)

    assert made.clipboard.texts == [doctor.format_about({**BASICS, **CHECKS})]
    assert made.tab.copyLabel == about.COPIED
    assert made.announced == [about.COPIED]
    made.browser.probed.emit()
    assert len(made.clipboard.texts) == 1


# 6
def test_the_copied_text_holds_no_folder_path(qapp, tmp_path):
    config = AdvancedConfig(home=str(tmp_path / "home" / "reader"))
    config.set("delivery.download_dir", str(tmp_path / "home" / "reader" / "Manga"))
    controller = SimpleNamespace(config=config, toast=lambda *args, **kwargs: None)
    browser, clipboard = Browser(), Clipboard()
    tab = about.AboutSettings(Owner(), controller, browser, clipboard=clipboard,
                              timers=FakeTimer)
    try:
        tab.shown()
        browser.arrive(CHECKS)
        tab.copy()
        text = clipboard.texts[-1]
        assert text.startswith("MeManga: ")
        assert tab.downloadDir and tab.downloadDir not in text
        assert tab.configPath and tab.configPath not in text
        assert str(tmp_path) not in text and "reader" not in text
    finally:
        tab.close()


# 7
def test_open_downloads_and_open_config_folder(made):
    made.tab.openDownloads()
    made.tab.openConfigFolder()
    assert made.opened == [made.config.download_dir, Path(made.config.config_path).parent]
    assert made.toasts == []

    made.answers.opens = False
    made.tab.openDownloads()
    made.tab.openConfigFolder()
    assert made.toasts == [(about.DOWNLOADS_FAILED, "error"), (about.CONFIG_FAILED, "error")]


def _settings(qapp, browser):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    events, worker = Events(), Worker()
    controller = SimpleNamespace(
        config=AdvancedConfig(), worker=worker, tasks=Tasks(events, worker),
        notifier=Notifier(), network=SimpleNamespace(set_enabled=lambda on: None),
        toast=lambda text, kind="info", duration=None: None)
    scheduler = Scheduler()
    vm = SettingsViewModel(
        controller, Nav(), None, pickers=FakePickers(),
        mail={"override_of": lambda: None, "stored_of": lambda cfg, **_: ("", False)},
        advanced={"shell": Shell(), "scraper_updates": Scrapers(),
                  "daily_check": SimpleNamespace(reschedule=lambda: None),
                  "install": scheduler.install, "remove": scheduler.remove,
                  "status": scheduler.status, "supported": lambda: True,
                  "explicit_config_dir": None, "catalog": lambda: [],
                  "domain_count": lambda: 0},
        data={"browser_install": browser},
        about={"basics": lambda: dict(BASICS), "clipboard": Clipboard(), "timers": FakeTimer})

    def finish():
        worker.run()
        events.deliver()

    finish()
    return vm, controller.config, finish


# 8
def test_the_download_folder_follows_a_saved_change_and_a_reload(qapp, tmp_path):
    vm, config, finish = _settings(qapp, Browser())
    try:
        assert vm.about.downloadDir == config.download_dir
        first = tmp_path / "Comics"
        first.mkdir()
        vm.set("download_dir", str(first))
        assert vm.about.downloadDir != str(first)  # a draft is not saved

        assert vm.save() is True
        finish()
        assert vm.about.downloadDir == str(first)

        second = tmp_path / "Restored"
        config.set("delivery.download_dir", str(second))
        vm.reload()
        assert vm.about.downloadDir == str(second)
    finally:
        vm.close()


# 9
def test_shown_reads_the_basics_once_and_asks_for_the_probe_once(made):
    made.tab.shown()
    made.tab.shown()
    made.tab.copy()

    assert made.reads == [1] and made.browser.asked == 1


def test_checks_already_in_are_taken_without_asking(made):
    made.browser.result = dict(CHECKS)

    made.tab.shown()

    assert made.browser.asked == 0
    assert _rows(made.tab)["Keyring"] == "SecretService (available)"


def test_the_paths_are_read_again_when_shown(made):
    assert made.tab.downloadDir == made.config.download_dir
    assert made.tab.configPath == str(made.config.config_path)
    made.config.set("delivery.download_dir", "/srv/elsewhere")
    made.tab.shown()
    assert made.tab.downloadDir == "/srv/elsewhere"


def test_details_toggle(made):
    assert (made.tab.detailsShown, made.tab.detailsLabel) == (False, about.SHOW_DETAILS)
    made.tab.toggleDetails()
    assert (made.tab.detailsShown, made.tab.detailsLabel) == (True, about.HIDE_DETAILS)
    made.tab.toggleDetails()
    assert made.tab.detailsShown is False


# 10
def test_about_is_a_tab_without_a_footer(qapp):
    vm, _config, _finish = _settings(qapp, Browser())
    try:
        vm.setTab("advanced")
        assert vm.hasFooter is True
        vm.setTab("about")
        assert (vm.tab, vm.hasFooter) == ("about", False)
        assert vm.tabs[-1] == {"value": "about", "label": "About"}
    finally:
        vm.close()


def test_the_rail_order_ends_with_about(qapp):
    vm, _config, _finish = _settings(qapp, Browser())
    try:
        assert [tab["value"] for tab in vm.tabs] == ["general", "reader", "kindle", "trackers",
                                                     "advanced", "about"]
    finally:
        vm.close()


# 11
def test_close_stops_the_timer_and_drops_a_late_probe(made):
    made.tab.copy()  # collecting
    made.tab.close()
    made.browser.arrive(CHECKS)

    assert made.clipboard.texts == []
    assert _rows(made.tab)["Keyring"] == doctor.CHECKING
    made.tab.shown()
    made.tab.copy()
    assert made.clipboard.texts == [] and made.browser.asked == 1


def test_close_stops_a_running_copied_timer(made):
    made.tab.shown()
    made.browser.arrive(CHECKS)
    made.tab.copy()
    timer = made.tab._copied_timer
    assert timer.isActive()

    made.tab.close()

    assert not timer.isActive()
