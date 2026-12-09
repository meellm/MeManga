"""The Data section of the Advanced tab (S32: ST23, ST24, ST25, ST26) at
1100 x 750 in the application window, over the real draft with the
application's fields, a fake config, background tasks run on demand, the
real installer view-model with a stand-in installer, fake trackers and a
fake cover cache: the prototype's boxes, a running backup's status in
place of the buttons with Cancel, the installer dialog and the Tab
order."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from .test_edit_series_dialog import wait_dialog
from .test_library_shelf import _activate, _click, _key, _scene
from .test_settings_advanced import AdvancedConfig
from .test_settings_general import _bottom, _box, _focused, _in, _right
from .test_settings_kindle import Events, Worker

MB = 1024 * 1024


class Trackers:
    def __init__(self):
        self.free = True
        self.calls = []

    def pause(self):
        self.calls.append("pause")
        return self.free

    def resume(self):
        self.calls.append("resume")


class CoverCache:
    disk_limit_bytes = 500 * MB

    def disk_usage(self):
        return 182 * MB

    def clear(self):
        pass

    def set_disk_limit_mb(self, value):
        self.disk_limit_bytes = int(value) * MB


@pytest.fixture
def data(quick_services, tmp_path):
    """The draft with the Data section's pieces faked, installed before
    the window is built."""
    from memanga.gui.quick.core.tasks import Tasks
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.seams.read_online import FakeReadOnline
    from memanga.gui.quick.viewmodels.browser_install import BrowserInstallViewModel
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    folder = tmp_path / "Manga"
    folder.mkdir()
    config = AdvancedConfig(folder)
    events, worker = Events(), Worker()
    toasts = []
    controller = SimpleNamespace(
        config=config, worker=worker, tasks=Tasks(events, worker), events=events,
        network=SimpleNamespace(is_online=True, set_enabled=lambda on: None),
        notifier=SimpleNamespace(error=lambda prefix, error, ntype="error": None),
        trackers=Trackers(), cover_cache=CoverCache(), covers=None,
        reload=lambda reason="": 0,
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    quick_services.browser_install.close()
    browser = BrowserInstallViewModel(controller, quick_services.dialogs,
                                      stream=lambda **kwargs: (True, ""), probe=lambda: {})
    quick_services.browser_install = browser
    pickers = FakePickers()
    quick_services.settings_page.close()
    vm = SettingsViewModel(
        controller, quick_services.nav, quick_services.dialogs, pickers=pickers,
        mail={"override_of": lambda: None, "stored_of": lambda cfg: ""},
        advanced={"shell": quick_services.shell, "scraper_updates": quick_services.scraper_updates,
                  "status": lambda: None, "install": lambda *a, **k: None,
                  "remove": lambda: None, "supported": lambda: True,
                  "catalog": lambda: [], "domain_count": lambda: 0},
        data={"browser_install": browser, "read_online": FakeReadOnline(tmp_path / "online")})
    quick_services.settings_page = vm

    def finish():
        worker.run()
        events.deliver()

    finish()
    yield SimpleNamespace(vm=vm, d=vm.data, config=config, toasts=toasts, pickers=pickers,
                          trackers=controller.trackers, browser=browser, worker=worker,
                          finish=finish, folder=tmp_path)
    vm.close()
    browser.close()


def _open(qtbot, quick_window, find):
    quick_window.services.nav.openSettings("advanced")
    page = find(quick_window.window, "page_settings")
    section = find(page, "settingsData")
    qtbot.waitUntil(lambda: section.property("width") > 0 and section.property("height") > 0,
                    timeout=2000)
    return page


def _backup(path):
    path.write_text(json.dumps({"version": 1, "manga": [
        {"title": "Berserk", "source": "mangadex.org", "url": "https://mangadex.org/b"}],
        "state": {}}), encoding="utf-8")
    return str(path)


# 34
def test_the_section_follows_the_prototype(qtbot, data, quick_window, find, assert_quiet):
    page = _open(qtbot, quick_window, find)
    data.finish()
    content = find(page, "settingsContent")
    cx, _cy, cw, _ch = _box(content)
    right = cx + cw - 20
    assert right == pytest.approx(1047, abs=1)
    section = find(page, "settingsData")
    downloads = _in(find(page, "settingsDownloadsAdvanced"), "settingsCard")
    title = _in(section, "settingsSectionTitle")
    buttons = [find(page, name) for name in ("settingsExport", "settingsImportMerge",
                                             "settingsImportReplace")]

    def placed():
        # The panel's column and the rows place their items on the next
        # polish.
        return (abs(_scene(title).y() - _bottom(downloads) - 26) <= 1
                and abs(_right(buttons[-1]) - right) <= 1
                and _scene(buttons[1]).x() > _right(buttons[0]))

    qtbot.waitUntil(placed, timeout=2000)
    assert title.property("text") == "Data"
    assert _scene(title).y() - _bottom(downloads) == pytest.approx(26, abs=1)
    assert [b.property("text") for b in buttons] == ["Export", "Import (merge)",
                                                     "Import (replace)"]
    assert len({round(_scene(b).y()) for b in buttons}) == 1
    assert _right(buttons[-1]) == pytest.approx(right, abs=1)
    for left, following in zip(buttons, buttons[1:]):
        assert _scene(following).x() - _right(left) == pytest.approx(16, abs=1)
    cache = find(page, "settingsCacheRow")
    qtbot.waitUntil(lambda: cache.property("value") == "182 MB of 500 MB", timeout=2000)
    chip = _in(cache, "settingValue")
    clear = find(page, "settingsClearCache")
    # The new value resizes the chip: the row places it again.
    qtbot.waitUntil(lambda: abs(_scene(clear).x() - _right(chip) - 16) <= 1, timeout=2000)
    assert _right(clear) == pytest.approx(right, abs=1)
    assert _scene(clear).x() - _right(chip) == pytest.approx(16, abs=1)
    limit = _in(find(page, "settingsCacheLimitRow"), "settingField")
    assert limit.property("width") == pytest.approx(90, abs=1)
    assert _right(limit) == pytest.approx(right, abs=1)
    install = find(page, "settingsInstallBrowsers")
    assert install.property("text") == "Install browser components"
    assert _right(install) == pytest.approx(right, abs=1)
    hint = _in(find(page, "settingsBrowserRow"), "settingHint")
    assert _right(hint) <= _scene(install).x()
    logs = find(page, "settingsOpenLogs")
    assert logs.property("text") == "Open logs folder"
    assert _right(logs) == pytest.approx(right, abs=1)
    assert_quiet(quick_window)


# 35
def test_a_running_backup_shows_its_status_in_place_of_the_buttons(qtbot, data, quick_window,
                                                                   find, reveal, assert_quiet):
    page = _open(qtbot, quick_window, find)
    export, status, cancel = (find(page, name) for name in (
        "settingsExport", "settingsBackupStatus", "settingsBackupCancel"))
    assert (export.property("visible"), status.property("visible"),
            cancel.property("visible")) == (True, False, False)
    data.pickers.answers = [str(data.folder / "backup.json")]
    reveal(export)
    _click(quick_window, export)
    qtbot.waitUntil(lambda: status.property("visible") is True, timeout=2000)
    assert status.property("text") == "Exporting…"
    assert (export.property("visible"), cancel.property("visible")) == (False, False)
    data.finish()
    qtbot.waitUntil(lambda: export.property("visible") is True, timeout=2000)

    # A merge waiting for the trackers: the status and Cancel.
    data.trackers.free = False
    data.pickers.answers = [_backup(data.folder / "in.json")]
    merge = find(page, "settingsImportMerge")
    reveal(merge)
    _click(quick_window, merge)
    data.finish()
    qtbot.waitUntil(lambda: cancel.property("visible") is True, timeout=2000)
    assert status.property("text") == "Waiting for the tracker sync to finish…"
    cx, _cy, cw, _ch = _box(find(page, "settingsContent"))
    qtbot.waitUntil(lambda: abs(_right(cancel) - (cx + cw - 20)) <= 1, timeout=2000)
    reveal(cancel)
    _click(quick_window, cancel)
    qtbot.waitUntil(lambda: export.property("visible") is True, timeout=2000)
    assert data.trackers.calls == ["pause", "resume"]
    assert data.toasts[-1] == ("Import cancelled. Nothing was changed.", "info")
    assert_quiet(quick_window)


# 36
def test_install_opens_the_dialog(qtbot, data, quick_window, find, reveal, assert_quiet):
    page = _open(qtbot, quick_window, find)
    install = find(page, "settingsInstallBrowsers")
    reveal(install)
    _click(quick_window, install)
    dialog = wait_dialog(qtbot, quick_window, find, "browserInstallLoader",
                         "browserInstallDialog")
    assert dialog is not None
    assert data.browser.running is True
    assert_quiet(quick_window)


# 37
def test_tab_order_of_the_data_section(qtbot, data, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    find(page, "settingsExport").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = []
    for _ in range(7):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(_focused(quick_window))
    assert seen == ["settingsImportMerge", "settingsImportReplace", "settingsClearCache",
                    "settingField", "settingsInstallBrowsers", "settingsOpenLogs",
                    "settingsReset"]
    assert_quiet(quick_window)
