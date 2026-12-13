"""The About tab of the Settings page (S33: ST27, ST28) at 1100 x 750 in
the application window, over the real draft with the application's
fields, a fake config, background tasks run on demand, the real
installer view-model with a stand-in probe, an injected clipboard and a
fake copy timer: the prototype's boxes and no footer, the details list,
the copy label that never moves the row, the selectable read-only paths,
the scraper row of the Advanced tab and the Tab order."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal

from .test_library_shelf import _accessible, _activate, _click, _key, _scene
from .test_settings_advanced import AdvancedConfig
from .test_settings_general import _bottom, _box, _focused, _in, _open_tab, _right, _settled
from .test_settings_kindle import Events, Worker

# A packaged build: the details list has a Build row after the version.
BASICS = {"version": "0.6.0", "build": "c9c75aa1b2c3 · 2026-12-11",
          "install_mode": "pip", "frozen": False,
          "python": "3.12.1 (CPython)", "os": "Linux-6.1-x86_64", "machine": "x86_64",
          "qt": "6.8.1 (PySide6 6.8.1)", "playwright": "1.49.0"}
CHECKS = {"keyring": {"available": True, "backend": "SecretService", "plaintext": False},
          "browsers": {"status": "ok", "installed": {"firefox": True, "chromium": True}}}


class FakeTimer(QObject):
    timeout = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False

    def setSingleShot(self, single):
        pass

    def setInterval(self, ms):
        pass

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def fire(self):
        self.active = False
        self.timeout.emit()


class Clipboard:
    def __init__(self):
        self.texts = []

    def setText(self, text):
        self.texts.append(text)


@pytest.fixture
def about(quick_services, tmp_path):
    """The draft with the About tab's pieces faked, installed before the
    window is built."""
    from memanga.gui.quick.core.tasks import Tasks
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.seams.scraper_updates import FakeScraperUpdates
    from memanga.gui.quick.viewmodels.browser_install import BrowserInstallViewModel
    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    folder = tmp_path / "Manga"
    folder.mkdir()
    config = AdvancedConfig(folder)
    events, worker = Events(), Worker()
    toasts, opened, clipboard = [], [], Clipboard()
    controller = SimpleNamespace(
        config=config, worker=worker, tasks=Tasks(events, worker), events=events,
        network=SimpleNamespace(is_online=True, set_enabled=lambda on: None),
        notifier=SimpleNamespace(error=lambda prefix, error, ntype="error": None),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    seam = FakeScraperUpdates()
    quick_services.scraper_updates.close()
    scrapers = ScraperUpdatesViewModel(None, seam, quick_services.dialogs, catalog=lambda: [])
    quick_services.scraper_updates = scrapers
    quick_services.browser_install.close()
    browser = BrowserInstallViewModel(controller, quick_services.dialogs,
                                      stream=lambda **kwargs: (True, ""),
                                      probe=lambda: dict(CHECKS))
    quick_services.browser_install = browser
    quick_services.settings_page.close()
    vm = SettingsViewModel(
        controller, quick_services.nav, quick_services.dialogs, pickers=FakePickers(),
        mail={"override_of": lambda: None, "stored_of": lambda cfg, **_: ("", False)},
        advanced={"shell": quick_services.shell, "scraper_updates": scrapers,
                  "status": lambda: None, "install": lambda *a, **k: None,
                  "remove": lambda: None, "supported": lambda: True,
                  "catalog": lambda: [1] * 246, "domain_count": lambda: 311},
        data={"browser_install": browser},
        about={"basics": lambda: dict(BASICS), "clipboard": clipboard, "timers": FakeTimer,
               "opener": lambda path: opened.append(path) or True})
    quick_services.settings_page = vm

    def finish():
        worker.run()
        events.deliver()

    finish()
    yield SimpleNamespace(vm=vm, ab=vm.about, config=config, toasts=toasts, opened=opened,
                          clipboard=clipboard, scrapers=scrapers, finish=finish)
    vm.close()
    browser.close()


def _open(qtbot, quick_window, find, about):
    page = _open_tab(qtbot, quick_window, find, "about", "aboutPanel")
    about.finish()  # the shared probe
    _settled(qtbot, find(page, "aboutPanel"))
    return page


# 12
def test_the_tab_follows_the_prototype(qtbot, about, quick_window, find, assert_quiet):
    page = _open(qtbot, quick_window, find, about)
    content = find(page, "settingsContent")
    cx, cy, cw, _ch = _box(content)
    right = cx + cw - 20
    assert (cx, cw) == (pytest.approx(231, abs=1), pytest.approx(836, abs=1))
    section = find(page, "settingsAbout")
    title = _in(section, "settingsSectionTitle")
    card = _in(section, "settingsCard")
    assert title.property("text") == "About MeManga"
    # The section puts its card under the title when it is laid out.
    qtbot.waitUntil(lambda: abs(_scene(title).y() - cy) <= 1
                    and _scene(card).y() > _bottom(title), timeout=2000)
    assert _scene(card).y() - _bottom(title) == pytest.approx(10, abs=1)
    version = find(page, "settingsVersion")
    assert version.property("value") == about.ab.versionText
    assert _right(_in(version, "settingValue")) == pytest.approx(right, abs=1)
    copy = find(page, "settingsCopyDiagnostics")
    assert copy.property("text") == "Copy diagnostics"
    assert _right(copy) == pytest.approx(right, abs=1)
    assert copy.property("height") == pytest.approx(30, abs=2)
    downloads = find(page, "settingsAboutDownloads")
    chip = _in(downloads, "settingPath")
    button = _in(downloads, "settingPathOpen")
    assert chip.property("width") <= 320
    assert _scene(button).x() - _right(chip) == pytest.approx(16, abs=1)
    assert _right(button) == pytest.approx(right, abs=1)
    assert button.property("text") == "Open folder"
    scraper = find(page, "settingsAboutScrapers")
    assert scraper.property("value") == "246 scrapers / 311 domains"
    license_row = find(page, "settingsLicense")
    assert license_row.property("value") == "MIT"
    assert _bottom(license_row) == pytest.approx(_bottom(card) - 4, abs=1)
    assert find(page, "settingsFooter").property("visible") is False
    assert_quiet(quick_window)


# 13
def test_show_details_lists_the_rows_and_hide_removes_them(qtbot, about, quick_window, find,
                                                          named_items, reveal, assert_quiet):
    page = _open(qtbot, quick_window, find, about)
    toggle = find(page, "settingsDiagnosticsToggle")
    listing = find(page, "settingsDiagnosticsList")
    assert toggle.property("text") == "Show details"
    assert listing.property("visible") is False
    reveal(toggle)
    _click(quick_window, toggle)
    qtbot.waitUntil(lambda: listing.property("visible") is True, timeout=2000)
    assert toggle.property("text") == "Hide details"

    def listed():
        # The list's column places its new lines on its next polish.
        lines = named_items(listing, "settingsDiagnosticsLine")
        return (len(lines) == 11 and len({round(_scene(line).y()) for line in lines}) == 11
                and abs(_scene(listing).y() - _bottom(toggle) - 8) <= 1)

    qtbot.waitUntil(listed, timeout=2000)
    lines = named_items(listing, "settingsDiagnosticsLine")
    tops = [_scene(line).y() for line in lines]
    assert tops == sorted(tops) and len(set(tops)) == 11
    by_top = sorted(lines, key=lambda line: _scene(line).y())
    assert [_accessible(line).property("name") for line in by_top[:2]] == [
        "MeManga: 0.6.0", "Build: c9c75aa1b2c3 · 2026-12-11"]
    assert _scene(listing).y() - _bottom(toggle) == pytest.approx(8, abs=1)
    reveal(toggle)
    _click(quick_window, toggle)
    qtbot.waitUntil(lambda: listing.property("visible") is False, timeout=2000)
    assert toggle.property("text") == "Show details"
    assert_quiet(quick_window)


# 14
def test_copy_changes_its_label_without_moving_the_row(qtbot, about, quick_window, find,
                                                       reveal, assert_quiet):
    page = _open(qtbot, quick_window, find, about)
    copy = find(page, "settingsCopyDiagnostics")
    reveal(copy)
    before = _box(copy)
    _click(quick_window, copy)
    qtbot.waitUntil(lambda: copy.property("text") == "Copied", timeout=2000)
    assert _box(copy) == pytest.approx(before, abs=0.5)
    assert len(about.clipboard.texts) == 1
    assert about.config.download_dir not in about.clipboard.texts[0]
    about.ab._copied_timer.fire()
    qtbot.waitUntil(lambda: copy.property("text") == "Copy diagnostics", timeout=2000)
    assert _box(copy) == pytest.approx(before, abs=0.5)
    assert_quiet(quick_window)


# 15
def test_the_paths_can_be_selected_and_are_read_only(qtbot, about, quick_window, find,
                                                     reveal, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find, about)
    downloads = _in(find(page, "settingsAboutDownloads"), "settingPathText")
    config = _in(find(page, "settingsAboutConfig"), "settingPathText")
    assert downloads.property("text") == about.config.download_dir
    assert config.property("text") == str(about.config.config_path)
    for path in (downloads, config):
        assert path.property("readOnly") is True
        assert path.property("selectByMouse") is True
    downloads.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: downloads.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert downloads.property("selectedText") == about.config.download_dir
    _key(quick_window, Qt.Key.Key_X)
    assert downloads.property("text") == about.config.download_dir
    for name in ("settingsAboutDownloads", "settingsAboutConfig"):
        button = _in(find(page, name), "settingPathOpen")
        reveal(button)
        _click(quick_window, button)
    # Paths compared as paths: Windows writes them with backslashes.
    assert [Path(path) for path in about.opened] == [
        Path(about.config.download_dir), Path(about.config.config_path).parent]
    assert_quiet(quick_window)


# 16
def test_the_scraper_row_is_the_same_as_in_advanced(qtbot, about, quick_window, find,
                                                    assert_quiet):
    page = _open(qtbot, quick_window, find, about)
    row = find(page, "settingsAboutScrapers")
    assert _in(row, "settingLabel").property("text") == "Scrapers"
    changes, check, update = (_in(row, name) for name in (
        "settingsScraperChanges", "settingsScraperCheck", "settingsScraperUpdate"))
    assert [b.property("visible") for b in (changes, check, update)] == [False, True, False]
    status = _in(row, "settingsScraperStatus")
    assert status.property("text") == about.scrapers.statusText
    assert_quiet(quick_window)


# 17
def test_tab_order_of_the_about_tab(qtbot, about, quick_window, find, rail_tab, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find, about)
    rail_tab(page, "about").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = []
    for _ in range(7):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(_focused(quick_window))
    assert seen == ["settingsCopyDiagnostics", "settingsDiagnosticsToggle", "settingPathText",
                    "settingPathOpen", "settingPathText", "settingPathOpen",
                    "settingsScraperCheck"]
    assert_quiet(quick_window)


def test_the_tab_walk_closes_on_the_about_tab(qtbot, about, quick_window, find, rail_tab,
                                              tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find, about)
    names = tab_walk(quick_window, rail_tab(page, "about"))
    assert names[1:3] == ["settingsCopyDiagnostics", "settingsDiagnosticsToggle"]
    assert_quiet(quick_window)
