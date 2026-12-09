"""The reader's layout and reading options of a series (the widget
reader's ``TestOptionResolution`` and the layout parts of
``TestStorage``): series value, then global, then built-in, and a choice
set at once and written later."""

from __future__ import annotations

import pytest

from memanga.gui.quick.reader import options

TITLE = "Berserk"


@pytest.fixture
def writes(config, monkeypatch):
    """The configuration with one series; ``save`` / ``save_later`` calls
    are recorded instead of written."""
    calls = []
    monkeypatch.setattr(config, "save", lambda: calls.append("save"))
    monkeypatch.setattr(config, "save_later", lambda: calls.append("later"))
    config.set("manga", [{"title": TITLE, "url": "https://mock.test/m/1"}])
    return calls


def _entry(config):
    return config.get("manga")[0]


# 1
def test_the_layout_follows_series_global_then_the_old_boolean(config, writes):
    assert options.resolve_mode(config, TITLE) == "continuous"
    config.set("gui.reader_dual_page", True)
    assert options.resolve_mode(config, TITLE) == "double"
    config.set("gui.reader_view_mode", "single")
    assert options.resolve_mode(config, TITLE) == "single"
    _entry(config)["reader_mode"] = "continuous"
    assert options.resolve_mode(config, TITLE) == "continuous"
    # An invalid value at one level falls through to the next.
    _entry(config)["reader_mode"] = "sideways"
    assert options.resolve_mode(config, TITLE) == "single"
    config.set("gui.reader_view_mode", 3)
    assert options.resolve_mode(config, TITLE) == "double"
    # A series not in the configuration reads the global keys.
    config.set("gui.reader_view_mode", "single")
    assert options.resolve_mode(config, "Unknown") == "single"


# 2
@pytest.mark.parametrize("option, series_value, global_value", [
    ("direction", "ltr", "ltr"),
    ("fit", "width", "height"),
    ("cover_alone", False, False),
    ("strip_width", "wide", "narrow"),
    ("page_gap", "small", "small"),
])
def test_each_option_follows_series_global_then_built_in(config, writes, option,
                                                         series_value, global_value):
    series_key, global_key, built_in, _choices = options.READER_OPTIONS[option]
    assert options.resolve_option(config, TITLE, option) == built_in
    config.set(global_key, global_value)
    assert options.resolve_option(config, TITLE, option) == global_value
    _entry(config)[series_key] = series_value
    assert options.resolve_option(config, TITLE, option) == series_value
    _entry(config)[series_key] = "unknown choice"
    assert options.resolve_option(config, TITLE, option) == global_value


def test_a_bool_option_takes_only_a_bool(config, writes):
    _entry(config)["reader_cover_alone"] = "false"
    assert options.resolve_option(config, TITLE, "cover_alone") is True
    assert options.valid("cover_alone", False) is True
    assert options.valid("cover_alone", 0) is False
    assert options.valid("fit", "page") is True
    assert options.valid("fit", "zoom") is False
    assert options.valid("nothing", "page") is False


def test_resolve_gives_the_layout_and_every_option(config, writes):
    _entry(config)["reader_mode"] = "double"
    _entry(config)["reader_fit"] = "width"
    assert options.resolve(config, TITLE) == {
        "mode": "double", "direction": "rtl", "fit": "width", "cover_alone": True,
        "strip_width": "medium", "page_gap": "none"}
    assert options.BUILT_INS == {
        "mode": "continuous", "direction": "rtl", "fit": "page", "cover_alone": True,
        "strip_width": "medium", "page_gap": "none"}


# 3
def test_a_choice_is_set_at_once_and_written_off_the_gui_thread(config, writes):
    options.store_mode(config, TITLE, "single")
    assert _entry(config)["reader_mode"] == "single"
    assert writes == ["later"]
    assert config.get("gui.reader_view_mode") is None


def test_a_series_not_in_the_config_writes_the_global_layout_later(config, writes):
    options.store_mode(config, "Removed meanwhile", "double")
    assert config.get("gui.reader_view_mode") == "double"
    assert "reader_mode" not in _entry(config)
    assert writes == ["later"]
