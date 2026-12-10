"""The Advanced tab of the Settings page (S31: ST18, ST19, ST20, ST21,
ST22, ST28) at 1100 x 750 in the application window, over the real draft
with the application's fields, a fake config, background tasks run on
demand, injected scheduler functions and the scraper row's fake seam:
the prototype's boxes, the child rows, the scraper buttons by state, the
schedule row, a refused time and the Tab order."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .test_library_shelf import _activate, _click, _key, _scene
from .test_settings_general import _box, _focused, _in, _open_tab, _right
from .test_settings_kindle import Events, KindleConfig, Worker


class AdvancedConfig(KindleConfig):
    config_dir = "/srv/reader/.config/memanga"


@pytest.fixture
def tuning(quick_services, tmp_path):
    """The draft with the Advanced tab's pieces faked, installed before
    the window is built; the dark theme."""
    from memanga.cron import ScheduleResult, ScheduleStatus
    from memanga.gui.quick.core.tasks import Tasks
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.seams.scraper_updates import FakeScraperUpdates
    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    folder = tmp_path / "Manga"
    folder.mkdir()
    config = AdvancedConfig(folder)
    events, worker = Events(), Worker()
    toasts = []
    answers = {"status": ScheduleResult(ScheduleStatus.INSTALLED, False)}
    controller = SimpleNamespace(
        config=config, worker=worker, tasks=Tasks(events, worker),
        notifier=SimpleNamespace(error=lambda prefix, error, ntype="error": None),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    seam = FakeScraperUpdates()
    quick_services.scraper_updates.close()
    scrapers = ScraperUpdatesViewModel(None, seam, quick_services.dialogs, catalog=lambda: [])
    quick_services.scraper_updates = scrapers
    quick_services.settings_page.close()
    vm = SettingsViewModel(
        controller, quick_services.nav, quick_services.dialogs, pickers=FakePickers(),
        mail={"override_of": lambda: None, "stored_of": lambda cfg: ""},
        advanced={"shell": quick_services.shell, "scraper_updates": scrapers,
                  "status": lambda: answers["status"], "install": lambda *a, **k: None,
                  "remove": lambda: answers["status"], "supported": lambda: True,
                  "catalog": lambda: [1] * 246, "domain_count": lambda: 311})
    quick_services.settings_page = vm
    quick_services.appearance.setTheme("dark")

    def finish():
        worker.run()
        events.deliver()

    finish()
    yield SimpleNamespace(vm=vm, a=vm.advanced, config=config, toasts=toasts, seam=seam,
                          scrapers=scrapers, finish=finish)
    vm.close()


def _open(qtbot, quick_window, find):
    return _open_tab(qtbot, quick_window, find, "advanced", "advancedPanel")


# 28
def test_the_tab_follows_the_prototype(qtbot, tuning, quick_window, find, assert_quiet):
    page = _open(qtbot, quick_window, find)
    tuning.vm.set("cron_enabled", True)
    tuning.vm.set("partial_enabled", True)
    tuning.vm.set("post_enabled", True)
    content = find(page, "settingsContent")
    cx, cy, cw, _ch = _box(content)
    scrapers = find(page, "settingsScrapers")
    qtbot.waitUntil(lambda: abs(_scene(scrapers).y() - cy) <= 1, timeout=2000)
    right = cx + cw - 20
    row = find(page, "settingsScraperRow")
    chip = _in(row, "settingValue")
    assert row.property("value") == "246 scrapers / 311 domains"
    assert chip.property("visible") is True
    check = find(page, "settingsScraperCheck")
    assert check.property("visible") is True
    # The row places its controls on its next polish.
    qtbot.waitUntil(lambda: _right(chip) <= _scene(check).x() - 15, timeout=2000)
    assert _right(check) == pytest.approx(right, abs=1)
    assert _scene(check).x() - _right(chip) == pytest.approx(16, abs=1)
    time_row = find(page, "settingsTimeRow")
    qtbot.waitUntil(lambda: time_row.property("visible") is True, timeout=2000)
    time_field = _in(time_row, "settingField")
    check_now = find(page, "settingsCheckNow")
    command = _in(find(page, "settingsCommandRow"), "settingField")
    # Rows just shown place their controls on their next polish.
    qtbot.waitUntil(lambda: all(abs(_right(item) - right) <= 1
                                for item in (time_field, check_now, command)), timeout=2000)
    assert _scene(_in(time_row, "settingLabel")).x() == pytest.approx(cx + 20 + 22, abs=1)
    assert time_field.property("width") == pytest.approx(90, abs=1)
    assert _right(time_field) == pytest.approx(right, abs=1)
    assert check_now.property("text") == "Check now"
    assert _right(check_now) == pytest.approx(right, abs=1)
    assert check_now.property("height") == pytest.approx(30, abs=2)
    threshold = _in(find(page, "settingsThresholdRow"), "settingField")
    assert threshold.property("width") == pytest.approx(70, abs=1)
    assert command.property("width") == pytest.approx(340, abs=1)
    assert _right(command) == pytest.approx(right, abs=1)
    assert_quiet(quick_window)


# 29
def test_child_rows_follow_their_switches(qtbot, tuning, quick_window, find, reveal,
                                          assert_quiet):
    page = _open(qtbot, quick_window, find)
    rows = {name: find(page, name) for name in ("settingsTimeRow", "settingsThresholdRow",
                                                 "settingsCommandRow", "settingsPostFailRow")}
    assert [row.property("visible") for row in rows.values()] == [False] * 4
    for key in ("cron_enabled", "partial_enabled", "post_enabled"):
        tuning.vm.set(key, True)
    qtbot.waitUntil(lambda: all(row.property("visible") for row in rows.values()), timeout=2000)
    toggle = _in(find(page, "settingsPostRow"), "settingToggle")
    reveal(toggle)
    _click(quick_window, toggle)
    qtbot.waitUntil(lambda: not rows["settingsCommandRow"].property("visible"), timeout=2000)
    assert rows["settingsPostFailRow"].property("visible") is False
    assert rows["settingsTimeRow"].property("visible") is True
    assert_quiet(quick_window)


# 30
def test_the_scraper_row_shows_the_buttons_of_its_state(qtbot, tuning, quick_window, find,
                                                        tone_color, assert_quiet):
    page = _open(qtbot, quick_window, find)
    changes, check, update = (find(page, name) for name in (
        "settingsScraperChanges", "settingsScraperCheck", "settingsScraperUpdate"))
    assert [b.property("visible") for b in (changes, check, update)] == [False, True, False]
    status = find(page, "settingsScraperStatus")
    assert status.property("text") == tuning.scrapers.statusText
    tuning.seam.state = "available"
    tuning.scrapers.refresh()
    qtbot.waitUntil(lambda: update.property("visible") is True, timeout=2000)
    # A newer release: Update now opens its page; Check stays.
    assert check.property("visible") is True
    assert changes.property("visible") is False
    assert update.property("text") == "Update now"
    assert status.property("color") == tone_color(status, "amber")
    assert_quiet(quick_window)


# 31
def test_the_schedule_row_shows_a_result_and_remove(qtbot, tuning, quick_window, find,
                                                    reveal, tone_color, assert_quiet):
    page = _open(qtbot, quick_window, find)
    result = find(page, "settingsScheduleResult")
    remove = find(page, "settingsScheduleRemove")
    assert result.property("text").startswith("Shows whether your system's scheduler")
    assert remove.property("visible") is False
    status = find(page, "settingsScheduleStatus")
    reveal(status)
    _click(quick_window, status)
    qtbot.waitUntil(lambda: status.property("text") == "Checking…", timeout=2000)
    tuning.finish()
    qtbot.waitUntil(lambda: result.property("text") == "Cron installed", timeout=2000)
    assert result.property("color") == tone_color(result, "accent")
    assert remove.property("visible") is True
    assert status.property("text") == "Status"
    assert_quiet(quick_window)


# 32
def test_a_bad_time_marks_its_row(qtbot, tuning, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    tuning.vm.set("cron_enabled", True)
    tuning.vm.set("cron_time", "25:00")
    assert tuning.vm.save() is False
    row = find(page, "settingsTimeRow")
    error = _in(row, "settingError")
    qtbot.waitUntil(lambda: error.property("visible") is True, timeout=2000)
    assert error.property("text") == "Enter a time as HH:MM, for example 18:00."
    field = _in(row, "settingField")
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


# 33
def test_tab_order_of_the_advanced_tab(qtbot, tuning, quick_window, find, rail_tab,
                                       assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    tuning.vm.set("cron_enabled", True)
    rail_tab(page, "advanced").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = []
    for _ in range(20):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(_focused(quick_window))
    assert seen == ["settingsScraperCheck", "settingToggle", "settingField",
                    "settingsScheduleStatus", "settingsCheckNow", "settingToggle",
                    "settingToggle", "settingToggle", "settingToggle", "settingToggle",
                    "settingsExport", "settingsImportMerge", "settingsImportReplace",
                    "settingsClearCache", "settingField", "settingsInstallBrowsers",
                    "settingsOpenLogs", "settingsReset", "settingsDiscard", "settingsSave"]
    assert_quiet(quick_window)


def test_the_tab_walk_closes_on_the_advanced_tab(qtbot, tuning, quick_window, find, rail_tab,
                                                 tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    names = tab_walk(quick_window, rail_tab(page, "advanced"))
    assert names[1:3] == ["settingsScraperCheck", "settingToggle"]
    assert_quiet(quick_window)
