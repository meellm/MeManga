"""The Reader tab's settings as data (S30: ST14, ST15, ST16, ST17) over the
real config: the defaults shown as what applies today, saved to the keys
the reader's "Use as default" writes, a series' own values kept, the
choices, the background stored with the appearance and the behaviour
switches. Ports the prefetch and remove-after-reading tests of
``pages/test_pages.py::TestSettingsPage``."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSettings

from memanga.gui.quick.core import settings_fields as sf
from memanga.gui.quick.core import settings_reader as reader
from memanga.gui.quick.core.appearance import Appearance
from memanga.gui.quick.reader import options as reader_options
from memanga.gui.quick.reader.strip import STRIP_GAPS, STRIP_WIDTHS

FIELDS = {field.key: field for field in reader.FIELDS}


@pytest.fixture
def appearance(tmp_path):
    made = Appearance(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))
    reader.register(made)
    yield made
    reader.register(None)


def _save(config, **changes):
    draft = sf.load(config, FIELDS)
    draft.update(changes)
    values, notes = sf.prepare(draft, FIELDS)
    assert sf.check(draft, FIELDS) == {}
    sf.write(config, values, FIELDS)
    return notes


# 3
def test_defaults_show_what_applies_today(config, appearance):
    loaded = sf.load(config, FIELDS)
    assert {key: loaded[key] for key in ("reader_mode", "reader_direction", "reader_fit",
                                         "reader_cover_alone", "reader_strip_width",
                                         "reader_page_gap")} == {
        "reader_mode": "continuous", "reader_direction": "rtl", "reader_fit": "page",
        "reader_cover_alone": True, "reader_strip_width": "medium", "reader_page_gap": "none"}
    config.set("gui.reader_dual_page", True)
    assert sf.load(config, FIELDS)["reader_mode"] == "double"
    config.set("gui.reader_view_mode", "single")
    config.set("reader.fit", "width")
    config.set("reader.strip_width", "huge")  # not a choice: the built-in
    loaded = sf.load(config, FIELDS)
    assert (loaded["reader_mode"], loaded["reader_fit"], loaded["reader_strip_width"]) == (
        "single", "width", "medium")


# 4
def test_saving_writes_the_keys_use_as_default_writes(config, appearance):
    _save(config, reader_mode="double", reader_direction="ltr", reader_fit="height",
          reader_cover_alone=False, reader_strip_width="wide", reader_page_gap="small")
    assert reader_options.resolve(config, "") == {
        "mode": "double", "direction": "ltr", "fit": "height", "cover_alone": False,
        "strip_width": "wide", "page_gap": "small"}
    assert config.get(reader_options.GLOBAL_MODE_KEY) == "double"
    for option, (_series, key, _default, _choices) in reader_options.READER_OPTIONS.items():
        assert FIELDS[f"reader_{option}"].path == key


# 5
def test_a_series_with_its_own_values_keeps_them(config, appearance):
    config.set("manga", [{"title": "Own", "reader_mode": "single", "reader_fit": "original"},
                         {"title": "Plain"}])
    before = reader_options.resolve(config, "Own")
    _save(config, reader_mode="double", reader_fit="width", reader_direction="ltr")
    after = reader_options.resolve(config, "Own")
    assert (after["mode"], after["fit"]) == (before["mode"], before["fit"])
    assert after["direction"] == "ltr"
    plain = reader_options.resolve(config, "Plain")
    assert (plain["mode"], plain["fit"]) == ("double", "width")


# 6
def test_choices_and_labels():
    assert reader.choices(reader.MODE_LABELS) == [
        {"value": "continuous", "label": "Continuous scroll"},
        {"value": "single", "label": "Single page"},
        {"value": "double", "label": "Two-page spread"}]
    assert [label for _value, label in reader.DIRECTION_LABELS] == ["Right to left",
                                                                    "Left to right"]
    assert [label for _value, label in reader.FIT_LABELS] == ["Page", "Width", "Height",
                                                              "Original"]
    assert [label for _value, label in reader.STRIP_LABELS] == ["Narrow", "Medium", "Wide",
                                                                "Window"]
    assert [label for _value, label in reader.GAP_LABELS] == ["None", "Small"]
    assert [label for _value, label in reader.BACKGROUND_LABELS] == ["Follow theme",
                                                                     "Always dark"]
    # Every choice the reader knows has a label, in the reader's order.
    assert tuple(v for v, _l in reader.MODE_LABELS) == reader_options.VIEW_MODES
    assert tuple(v for v, _l in reader.STRIP_LABELS) == tuple(STRIP_WIDTHS)
    assert tuple(v for v, _l in reader.GAP_LABELS) == tuple(STRIP_GAPS)
    assert tuple(v for v, _l in reader.FIT_LABELS) == FIELDS["reader_fit"].choices


def test_the_background_goes_to_the_appearance_not_the_config(config, appearance):
    assert sf.load(config, FIELDS)["reader_background"] == "theme"
    _save(config, reader_background="dark")
    assert appearance.readerBackground == "dark"
    assert config.get("reader.background") is None
    assert "background" not in str(config.get("reader"))
    assert sf.load(config, FIELDS)["reader_background"] == "dark"
    reader.register(None)
    assert sf.load(config, FIELDS)["reader_background"] == "theme"


# 11
def test_click_zones_prefetch_and_remove_write_their_keys(config, appearance):
    loaded = sf.load(config, FIELDS)
    assert (loaded["click_zones"], loaded["prefetch_next"], loaded["remove_after_read"],
            loaded["read_online"]) == (True, False, False, True)
    _save(config, click_zones=False, prefetch_next=True, remove_after_read=True,
          read_online=False)
    assert (config.get("reader.click_zones"), config.get("gui.reader_prefetch_next"),
            config.get("reader.remove_after_read"), config.get("reader.read_online")) == (
        False, True, True, False)
    assert (config.reader_click_zones, config.reader_prefetch_enabled,
            config.reader_remove_after_read) == (False, True, True)
    # Text where a switch belongs reads as the default (#293).
    config.set("reader.remove_after_read", "no")
    config.set("reader.read_online", "yes")
    loaded = sf.load(config, FIELDS)
    assert (loaded["remove_after_read"], loaded["read_online"]) == (False, True)
