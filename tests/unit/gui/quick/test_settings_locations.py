"""The settings reference names the Settings tab that really shows each
key, the desktop keys `memanga config set` accepts have the app's
choices, and the app reads what `config set` stores."""

from __future__ import annotations

import pytest

from memanga import config_docs
from memanga.config import CONFIG_KEYS, Config, parse_config_value
from memanga.gui.quick.core import (settings_advanced, settings_general, settings_kindle,
                                    settings_reader, settings_trackers)
from memanga.gui.quick.reader import options as reader_options
from memanga.gui.quick.viewmodels import library
from memanga.gui.quick.viewmodels.settings import TABS

PREFIX = "Settings → "
LABELS = dict(TABS)
# Keys a tab shows without a field of their own path: the app password
# has an empty path and its own writer.
NO_FIELD = {"email.app_password": "kindle"}


def _tab_of() -> dict[str, str]:
    fields = (settings_general.FIELDS + settings_reader.FIELDS + settings_kindle.FIELDS
              + settings_trackers.FIELDS + settings_advanced.FIELDS)
    return {field.path: field.tab for field in fields if field.path}


def test_the_reference_names_the_tab_that_shows_the_key():
    tab_of = _tab_of()
    for key, doc in config_docs.KEYS.items():
        if not doc.desktop.startswith(PREFIX):
            continue
        tab = NO_FIELD.get(key) or tab_of.get(key)
        assert tab, f"{key}: no Settings field has this path; add it to NO_FIELD"
        label = LABELS[tab]
        rest = doc.desktop[len(PREFIX):]
        assert rest == label or rest.startswith(label + ","), (key, doc.desktop)


def test_every_settings_field_is_in_the_reference_under_its_tab():
    for path, tab in _tab_of().items():
        assert config_docs.KEYS[path].desktop.startswith(PREFIX + LABELS[tab]), path


def test_keys_without_a_field_have_none():
    assert not set(NO_FIELD) & set(_tab_of())


def test_config_set_offers_the_app_choices():
    assert CONFIG_KEYS["gui.reader_view_mode"]["choices"] == reader_options.VIEW_MODES
    assert CONFIG_KEYS["gui.view_mode"]["choices"] == library.VIEW_MODES


@pytest.fixture
def stored(tmp_path):
    """Store ``text`` for ``key`` as `config set` does; the config read
    back from the file."""
    def store(key, text):
        config = Config(config_dir=tmp_path)
        config.set(key, parse_config_value(key, text))
        config.save()
        return Config(config_dir=tmp_path)
    return store


def test_the_app_reads_what_config_set_stores(stored):
    read_online = {field.key: field for field in settings_reader.FIELDS}["read_online"]
    assert read_online.load(stored("reader.read_online", "off")) is False
    assert reader_options.resolve_mode(stored("gui.reader_view_mode", "double"), "") == "double"
    config = stored("gui.view_mode", "list")
    assert library.stored_choice(config, "gui.view_mode", library.VIEW_MODES, "grid") == "list"
