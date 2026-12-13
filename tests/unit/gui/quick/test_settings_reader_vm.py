"""The Reader tab's view-model (``App.settings.reader``, S30: ST14, ST15,
ST16, ST17) over the real settings draft with the application's fields,
the real config and controller, and an appearance on a scratch settings
file: the background drafted and stored with the theme, discarded and
reset, the online switch telling the pages, the remove hint, the rail
order, and the reader taking the dark scheme for "Always dark"."""

from __future__ import annotations

import gc
import logging
import weakref
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings

from memanga.gui.quick.core import settings_reader as reader
from memanga.gui.quick.core.appearance import Appearance
from memanga.gui.quick.viewmodels import settings_reader as vm_reader

from .conftest import FakeNav
from .test_reader_vm import FakeSession


@pytest.fixture
def appearance(tmp_path):
    return Appearance(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))


@pytest.fixture
def made(qapp, controller, appearance, event_bus):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    events = []

    def heard(data):
        events.append(data)

    event_bus.subscribe(reader.READ_ONLINE_EVENT, heard)
    vm = SettingsViewModel(controller, Nav(), None, pickers=FakePickers(), appearance=appearance,
                           mail={"override_of": lambda: None,
                                 "stored_of": lambda cfg, **_: ("", False)})
    found = SimpleNamespace(vm=vm, r=vm.reader, config=controller.config,
                            appearance=appearance, events=events, bus=event_bus)
    yield found
    vm.close()
    event_bus.unsubscribe(reader.READ_ONLINE_EVENT, heard)
    reader.register(None)


def _heard(made):
    made.bus.poll()
    return list(made.events)


# 7
def test_reader_background_is_drafted_and_stored_outside_the_config(made):
    assert made.vm.values["reader_background"] == "theme"
    made.vm.set("reader_background", "dark")
    assert made.vm.dirty is True
    assert made.appearance.readerBackground == "theme"  # not before the save
    assert made.vm.save() is True
    assert made.appearance.readerBackground == "dark"
    assert made.appearance.readerDark is True
    assert (made.vm.values["reader_background"], made.vm.dirty) == ("dark", False)
    assert made.config.get("reader.background") is None
    made.vm.set("reader_background", "sepia")  # not a choice
    assert made.vm.values["reader_background"] == "dark"


# 8
def test_discard_leaves_the_reader_background_alone(made):
    made.vm.set("reader_background", "dark")
    made.vm.discard()
    assert made.vm.values["reader_background"] == "theme"
    assert made.appearance.readerBackground == "theme"


# 9
def test_reset_sets_the_reader_background_back(made):
    made.vm.set("reader_background", "dark")
    assert made.vm.save() is True
    made.vm.resetToDefaults()
    assert made.appearance.readerBackground == "theme"
    assert made.vm.values["reader_background"] == "theme"
    assert made.vm.dirty is False


# 10
def test_read_online_saves_and_publishes_the_event_only_when_it_changed(made):
    assert made.vm.values["read_online"] is True
    made.vm.set("click_zones", False)
    assert made.vm.save() is True
    assert _heard(made) == []
    made.vm.set("read_online", False)
    assert made.vm.save() is True
    assert made.config.get(reader.READ_ONLINE) is False
    assert _heard(made) == [{}]
    made.vm.set("prefetch_next", True)
    assert made.vm.save() is True
    assert _heard(made) == [{}]


# 12
def test_the_remove_hint_names_the_trash(made, monkeypatch):
    from memanga.gui import trash

    assert made.r.removeHint == vm_reader.REMOVE_HINT.format(trash.trash_name())
    assert "progress is kept" in made.r.removeHint
    monkeypatch.setattr(vm_reader, "trash_name", lambda: "Recycle Bin")
    other = vm_reader.ReaderSettings(made.vm, None)
    assert other.removeHint.startswith("Moves the file to the Recycle Bin when")


def test_the_choices_reach_qml(made):
    assert [c["value"] for c in made.r.modeChoices] == ["continuous", "single", "double"]
    assert [c["label"] for c in made.r.directionChoices] == ["Right to left", "Left to right"]
    assert [c["value"] for c in made.r.fitChoices] == ["page", "width", "height", "original"]
    assert [c["value"] for c in made.r.stripChoices] == ["narrow", "medium", "wide", "window"]
    assert [c["value"] for c in made.r.gapChoices] == ["none", "small"]
    assert [c["label"] for c in made.r.backgroundChoices] == ["Follow theme", "Always dark"]


# 13
def test_the_reader_follows_always_dark(qapp, controller, appearance):
    from memanga.gui.quick.viewmodels.reader import ReaderViewModel

    vm = ReaderViewModel(controller, FakeNav(), session=FakeSession(), appearance=appearance)
    seen = []
    vm.changed.connect(lambda: seen.append(vm.property("forceDark")))
    assert vm.property("forceDark") is False
    appearance.setReaderBackground("dark")
    assert vm.property("forceDark") is True
    assert seen == [True]
    appearance.setReaderBackground("theme")
    assert vm.property("forceDark") is False
    vm.close()
    appearance.setReaderBackground("dark")
    assert seen == [True, False]
    plain = ReaderViewModel(controller, FakeNav(), session=FakeSession())
    assert plain.property("forceDark") is False
    plain.close()


def test_the_readers_defaults_survive_an_unrelated_settings_save(made):
    from memanga import config as cfg_mod
    from memanga.gui.quick.reader import options as reader_options

    chosen = {"mode": "double", "direction": "ltr", "fit": "width", "cover_alone": False,
              "strip_width": "wide", "page_gap": "small"}
    # The reader's "Use as default" after the Settings draft was read.
    reader_options.use_as_default(made.config, chosen)
    made.vm.activate()
    assert {option: made.vm.values[f"reader_{option}"] for option in chosen} == chosen
    assert made.vm.dirty is False
    made.vm.set("max_concurrent", 3)
    assert made.vm.save() is True
    stored = cfg_mod.Config(made.config.config_dir)  # the file read again
    assert stored.get(reader_options.GLOBAL_MODE_KEY) == "double"
    for option, (_series, key, _default, _choices) in reader_options.READER_OPTIONS.items():
        assert stored.get(key) == chosen[option], key
    assert stored.get("gui.max_concurrent_downloads") == 3


# 14
def test_the_rail_order_follows_the_design(made):
    assert [tab["value"] for tab in made.vm.tabs] == ["general", "reader", "kindle", "trackers",
                                                      "advanced", "about"]
    assert made.vm.tabs[1] == {"value": "reader", "label": "Reader"}


def test_a_closed_settings_page_and_its_reader_tab_go_with_the_last_reference(
        qapp, controller, appearance, caplog):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    gc.disable()
    try:
        vm = SettingsViewModel(controller, Nav(), None, appearance=appearance,
                               mail={"override_of": lambda: None,
                                     "stored_of": lambda cfg, **_: ("", False)})
        vm.set("read_online", False)
        vm.save()
        vm.resetToDefaults()
        vm.close()
        # A logged error keeps its traceback, and with it the view-model.
        assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []
        gone = weakref.ref(vm)
        gone_reader = weakref.ref(vm.reader)
        del vm
        assert gone() is None
        assert gone_reader() is None
    finally:
        gc.enable()
        reader.register(None)
