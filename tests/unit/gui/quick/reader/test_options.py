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


# ── S54: the View menu's storing ────────────────────────────────────

# 1
def test_a_choice_writes_only_that_series_key(config, writes):
    before = dict(_entry(config))
    options.store_option(config, TITLE, "fit", "width")
    assert _entry(config) == {**before, "reader_fit": "width"}
    assert writes == ["later"]
    assert config.get("reader.fit") == "page"  # the global stays
    options.store_option(config, "Removed meanwhile", "fit", "height")
    options.store_option(config, TITLE, "zoom", 2)
    assert _entry(config) == {**before, "reader_fit": "width"}
    assert writes == ["later"]


# 2
def test_use_as_default_writes_the_six_globals_in_one_save(config, writes):
    config.set("manga", [_entry(config), {"title": "Akira", "reader_fit": "height"}])
    chosen = {"mode": "double", "direction": "ltr", "fit": "width", "cover_alone": False,
              "strip_width": "wide", "page_gap": "small"}
    options.use_as_default(config, chosen)
    assert writes == ["save"]
    assert config.get("gui.reader_view_mode") == "double"
    for option, (_series, global_key, _default, _choices) in options.READER_OPTIONS.items():
        assert config.get(global_key) == chosen[option]
    assert config.get("manga")[1]["reader_fit"] == "height"
    assert options.resolve(config, "Akira")["fit"] == "height"
    assert options.resolve(config, TITLE) == chosen


def test_a_failed_default_save_raises(config, writes, monkeypatch):
    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(config, "save", broken)
    with pytest.raises(OSError):
        options.use_as_default(config, dict(options.BUILT_INS))


# 3
def test_reset_removes_exactly_the_series_keys(config, writes):
    assert options.series_has_options(config, TITLE) is False
    for key in options.SERIES_KEYS:
        _entry(config)[key] = "kept?"
    _entry(config)["status"] = "reading"
    assert options.series_has_options(config, TITLE) is True
    options.reset_series(config, TITLE)
    assert not set(options.SERIES_KEYS) & set(_entry(config))
    assert _entry(config)["status"] == "reading"
    assert options.series_has_options(config, TITLE) is False
    assert writes == ["later"]
    options.reset_series(config, "Removed meanwhile")
    assert writes == ["later"]
    assert options.series_has_options(config, "") is False
    assert options.SERIES_KEYS == ("reader_mode", "reader_direction", "reader_fit",
                                   "reader_cover_alone", "reader_strip_width",
                                   "reader_page_gap")
