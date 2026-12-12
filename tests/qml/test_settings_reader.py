"""The Reader tab of the Settings page (S30: ST14, ST15, ST16, ST17) at
1100 x 750 in the application window, over the real draft with the
application's fields and a fake config: the prototype's boxes, a choice
making the footer dirty and kept by the save, and the Tab order."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .test_library_shelf import _activate, _click, _key, _scene
from .test_settings_general import (Config, _box, _bottom, _focused, _footer_stops, _in,
                                    _open_tab, _right)


class ReaderConfig(Config):
    @property
    def delivery(self):
        return SimpleNamespace(naming_template=self.get("delivery.naming_template", ""),
                               delete_after_send=False)


@pytest.fixture
def reading(quick_services, tmp_path):
    """The draft over the application's fields, installed before the
    window is built, with the window's appearance; the dark theme."""
    from memanga.gui.quick.core import settings_reader
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    folder = tmp_path / "Manga"
    folder.mkdir()
    config = ReaderConfig(folder)
    toasts = []
    controller = SimpleNamespace(
        config=config, worker=None, events=None,
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    quick_services.settings_page.close()
    vm = SettingsViewModel(controller, quick_services.nav, quick_services.dialogs,
                           pickers=FakePickers(), appearance=quick_services.appearance,
                           mail={"override_of": lambda: None,
                                 "stored_of": lambda cfg, **_: ("", False)})
    quick_services.settings_page = vm
    quick_services.appearance.setTheme("dark")
    yield SimpleNamespace(vm=vm, config=config, toasts=toasts,
                          appearance=quick_services.appearance)
    vm.close()
    quick_services.appearance.setReaderBackground("theme")
    settings_reader.register(None)


def _open(qtbot, quick_window, find):
    return _open_tab(qtbot, quick_window, find, "reader", "readerPanel")


# 15
def test_the_tab_follows_the_prototype(qtbot, reading, quick_window, find, named_items,
                                       assert_quiet):
    page = _open(qtbot, quick_window, find)
    content = find(page, "settingsContent")
    cx, cy, cw, _ch = _box(content)
    defaults = find(page, "settingsDefaults")
    title = _in(defaults, "settingsSectionTitle")
    card = _in(defaults, "settingsCard")
    # The section puts its card under the title when it is laid out.
    qtbot.waitUntil(lambda: abs(_scene(defaults).y() - cy) <= 1
                    and _scene(card).y() > _bottom(title), timeout=2000)
    assert title.property("text") == "Defaults"
    assert title.property("font").pixelSize() == 26
    assert _scene(card).y() - _bottom(title) == pytest.approx(10, abs=1)
    right = cx + cw - 20
    expected = {"settingsLayoutRow": 3, "settingsDirectionRow": 2, "settingsFitRow": 4,
                "settingsStripRow": 4, "settingsGapRow": 2, "settingsBackgroundRow": 2}
    for name, count in expected.items():
        segmented = _in(find(page, name), "settingSegments")
        assert len(named_items(segmented, "segment")) == count, name
        assert _right(segmented) == pytest.approx(right, abs=1), name
        assert segmented.property("height") == pytest.approx(33, abs=2), name
    layout = find(page, "settingsLayoutRow")
    assert _in(layout, "settingHint").property("lineCount") == 2
    assert layout.property("height") == pytest.approx(84, abs=6)
    for name in ("settingsCoverRow", "settingsOnlineRow", "settingsZonesRow",
                 "settingsPrefetchRow", "settingsRemoveRow"):
        toggle = _in(find(page, name), "settingToggle")
        assert (toggle.property("width"), toggle.property("height")) == (36, 22), name
        assert _right(toggle) == pytest.approx(right, abs=1), name
    behaviour = find(page, "settingsBehaviour")
    assert _scene(behaviour).y() - _bottom(defaults) == pytest.approx(26, abs=1)
    assert _in(behaviour, "settingsSectionTitle").property("text") == "Behaviour"
    assert _in(find(page, "settingsRemoveRow"), "settingHint").property("text").startswith(
        "Moves the file to the ")
    assert_quiet(quick_window)


# 16
def test_a_choice_makes_the_footer_dirty_and_save_keeps_it(qtbot, reading, quick_window, find,
                                                           named_items, reveal, assert_quiet):
    page = _open(qtbot, quick_window, find)
    segments = named_items(find(page, "settingsBackgroundRow"), "segment")
    (dark,) = [s for s in segments if s.property("text") == "Always dark"]
    reveal(dark)
    _click(quick_window, dark)
    qtbot.waitUntil(lambda: reading.vm.dirty is True, timeout=2000)
    assert reading.appearance.readerBackground == "theme"
    save = find(page, "settingsSave")
    reveal(save)
    _click(quick_window, save)
    qtbot.waitUntil(lambda: reading.vm.dirty is False, timeout=2000)
    assert reading.appearance.readerBackground == "dark"
    assert reading.vm.values["reader_background"] == "dark"
    assert dark.property("selected") is True
    assert_quiet(quick_window)


# 17
def test_tab_order_of_the_reader_tab(qtbot, reading, quick_window, find, rail_tab,
                                     assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    reading.vm.set("click_zones", False)  # dirty: Discard is present
    rail_tab(page, "reader").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = []
    for _ in range(14):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(_focused(quick_window))
    assert seen == ["segment", "segment", "segment", "settingToggle", "segment", "segment",
                    "segment", "settingToggle", "settingToggle", "settingToggle",
                    "settingToggle", *_footer_stops(page)]
    assert_quiet(quick_window)


def test_the_tab_walk_closes_on_the_reader_tab(qtbot, reading, quick_window, find, rail_tab,
                                               tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    names = tab_walk(quick_window, rail_tab(page, "reader"))
    assert names[1:5] == ["segment", "segment", "segment", "settingToggle"]
    assert_quiet(quick_window)
