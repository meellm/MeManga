"""The settings as data: typing on load, the refused and
corrected values, one save for every field with memory restored when it
fails, and the reset of the widget page."""

from __future__ import annotations

import copy

import pytest

from memanga.gui.quick.core import settings_fields as sf
from memanga.gui.quick.core.settings_fields import Field

DEFAULTS = {
    "delivery": {"download_dir": "~/Manga", "output_format": "pdf"},
    "email": {"smtp_port": 587},
    "cron": {"enabled": False},
    "gui": {"max_concurrent_downloads": 2, "network_check": True},
    "partial_chapters": {"enabled": True},
    "reader": {"prefetch": True},
    "mangadex": {"data_saver": False, "removed_group_ids": []},
}


class Config:
    """``get`` and ``set`` with dotted paths, ``save`` counted (or failing)
    and the defaults."""

    def __init__(self, data=None):
        self.data = copy.deepcopy(data if data is not None else DEFAULTS)
        self.saves = 0
        self.fail = False
        self.sets = []

    def get(self, key, default=None):
        value = self.data
        for part in key.split("."):
            if not isinstance(value, dict):
                return default
            value = value.get(part)
            if value is None:
                return default
        return value

    def set(self, key, value):
        self.sets.append(key)
        parts = key.split(".")
        data = self.data
        for part in parts[:-1]:
            if not isinstance(data.get(part), dict):
                data[part] = {}
            data = data[part]
        data[parts[-1]] = value

    def save(self):
        if self.fail:
            raise OSError("disk full")
        self.saves += 1

    def _default_config(self):
        return copy.deepcopy(DEFAULTS)


def _fields(*fields):
    return {field.key: field for field in fields}


DIR = Field("download_dir", "general", "delivery.download_dir", "str", default="~/Manga")
FORMAT = Field("output_format", "general", "delivery.output_format", "choice", default="pdf",
               choices=("pdf", "epub", "cbz"))
WORKERS = Field("workers", "general", "gui.max_concurrent_downloads", "int", default=2,
                low=1, high=8)
PREFETCH = Field("prefetch", "reader", "reader.prefetch", "bool", default=True)


# 1
def test_load_types_values_by_kind():
    config = Config()
    config.set("delivery.download_dir", 7)
    config.set("delivery.output_format", "docx")
    config.set("gui.max_concurrent_downloads", 99)
    config.set("reader.prefetch", 0)
    fields = _fields(DIR, FORMAT, WORKERS, PREFETCH)
    assert sf.load(config, fields) == {"download_dir": "7", "output_format": "pdf",
                                       "workers": 8, "prefetch": False}
    config.set("gui.max_concurrent_downloads", "lots")
    assert sf.load(config, fields)["workers"] == 2
    config.set("gui.max_concurrent_downloads", "3")
    assert sf.load(config, fields)["workers"] == 3


# 2
def test_a_custom_load_wins():
    field = Field("dir", "general", "delivery.download_dir", "str",
                  load=lambda config: "from " + config.get("delivery.download_dir"))
    assert sf.load(Config(), _fields(field)) == {"dir": "from ~/Manga"}


# 3
def test_check_returns_the_refused_fields_only():
    empty = Field("download_dir", "general", "delivery.download_dir", "str",
                  problem=lambda value, draft: "" if value else "Choose a folder.")
    hidden = Field("hidden", "general", "x.hidden", "str",
                   problem=lambda value, draft: "always refused",
                   applies=lambda draft: False)
    fields = _fields(empty, WORKERS, hidden)
    assert sf.check({"download_dir": "~/M", "workers": 3, "hidden": ""}, fields) == {}
    assert sf.check({"download_dir": "", "workers": "x", "hidden": ""}, fields) == {
        "download_dir": "Choose a folder.", "workers": "Enter a whole number."}
    assert list(sf.check({"download_dir": "", "workers": "x"}, fields)) == [
        "download_dir", "workers"]


# 4
def test_prepare_normalises_and_collects_notes():
    trimmed = Field("download_dir", "general", "delivery.download_dir", "str",
                    normalise=lambda value, draft: (value.strip(),
                                                    "The folder's spaces were removed."
                                                    if value != value.strip() else ""))
    fields = _fields(trimmed, WORKERS, FORMAT)
    values, notes = sf.prepare({"download_dir": " ~/M ", "workers": " 12 ",
                                "output_format": "cbz"}, fields)
    assert values == {"download_dir": "~/M", "workers": 8, "output_format": "cbz"}
    assert notes == ["The folder's spaces were removed."]
    assert sf.prepare({"download_dir": "~/M"}, fields) == ({"download_dir": "~/M"}, [])


# 5
def test_write_sets_every_field_then_saves_once():
    config = Config()
    custom = []
    special = Field("special", "general", "gui.special", "str",
                    write=lambda cfg, value: custom.append(value))
    fields = _fields(DIR, WORKERS, special)
    sf.write(config, {"download_dir": "~/Comics", "workers": 4, "special": "x"}, fields)
    assert config.get("delivery.download_dir") == "~/Comics"
    assert config.get("gui.max_concurrent_downloads") == 4
    assert custom == ["x"]
    assert config.saves == 1


# 6
def test_a_field_that_does_not_apply_is_not_written():
    config = Config()
    hidden = Field("hidden", "general", "gui.hidden", "str",
                   applies=lambda draft: draft.get("workers") == 3)
    fields = _fields(WORKERS, hidden)
    sf.write(config, {"workers": 4, "hidden": "kept out"}, fields)
    assert config.get("gui.hidden") is None
    sf.write(config, {"workers": 3, "hidden": "now in"}, fields)
    assert config.get("gui.hidden") == "now in"


# 7
def test_a_failed_save_restores_memory_and_raises():
    config = Config()
    config.fail = True
    with pytest.raises(OSError):
        sf.write(config, {"download_dir": "~/Comics", "workers": 4}, _fields(DIR, WORKERS))
    assert config.get("delivery.download_dir") == "~/Manga"
    assert config.get("gui.max_concurrent_downloads") == 2


# 8
def test_registering_a_key_twice_raises(monkeypatch):
    monkeypatch.setattr(sf, "FIELDS", {})
    sf.register(DIR)
    with pytest.raises(ValueError):
        sf.register(Field("download_dir", "general", "other.path", "str"))
    with pytest.raises(ValueError):
        sf.register(WORKERS, WORKERS)
    assert list(sf.FIELDS) == ["download_dir"]
    assert sf.tabs_with_fields() == {"general"}
    with pytest.raises(ValueError):
        Field("odd", "general", "x", "float")


# 9
def test_reset_replaces_the_sections_and_keeps_the_blocked_groups():
    config = Config()
    config.set("delivery.download_dir", "~/Comics")
    config.set("gui.max_concurrent_downloads", 6)
    config.set("mangadex.data_saver", True)
    config.set("mangadex.removed_group_ids", ["g1", "g2"])
    config.set("manga", [{"title": "Berserk"}])
    assert sf.reset(config) is False
    assert config.get("delivery.download_dir") == "~/Comics"
    assert config.get("gui.max_concurrent_downloads") == 2
    assert config.get("mangadex.data_saver") is False
    assert config.get("mangadex.removed_group_ids") == ["g1", "g2"]
    assert config.get("manga") == [{"title": "Berserk"}]
    assert config.saves == 1


# 10
@pytest.mark.parametrize("damaged, kept", [
    (42, []),
    ("1e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b", ["1e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b"]),
    ({"1e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b": "A name"}, ["1e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b"]),
])
def test_reset_works_over_a_damaged_list_of_blocked_groups(config, damaged, kept):
    config.set(sf.BLOCKED_GROUPS, damaged)
    sf.reset(config)
    assert config.get(sf.BLOCKED_GROUPS) == kept


def test_reset_reports_cleared_probe_hosts():
    config = Config()
    config.set("gui.network_check_hosts", ["1.1.1.1"])
    assert sf.reset(config) is True
    assert config.get("gui.network_check_hosts") is None


def test_reset_keeps_the_download_folder_and_its_first_run_answer():
    config = Config()
    config.set("delivery.download_dir", "~/Comics")
    config.set("delivery.output_format", "cbz")
    config.set("gui.download_dir_confirmed", True)
    config.set("gui.max_concurrent_downloads", 6)
    sf.reset(config)
    assert config.get("delivery.download_dir") == "~/Comics"
    assert config.get("delivery.output_format") == "pdf"
    assert config.get("gui.download_dir_confirmed") is True
    assert config.get("gui.max_concurrent_downloads") == 2


def test_reset_keeps_a_password_in_the_config_file():
    config = Config()
    config.set("email.app_password", "file-pw")
    config.set("email.smtp_port", 25)
    sf.reset(config)
    assert config.get("email.app_password") == "file-pw"
    assert config.get("email.smtp_port") == 587


def test_reset_without_a_folder_or_an_answer_takes_the_defaults():
    config = Config()
    del config.data["delivery"]["download_dir"]
    sf.reset(config)
    assert config.get("delivery.download_dir") == "~/Manga"
    assert config.get("gui.download_dir_confirmed") is None


def test_a_failed_reset_restores_the_sections():
    config = Config()
    config.set("delivery.download_dir", "~/Comics")
    config.set("delivery.output_format", "epub")
    config.set("gui.download_dir_confirmed", True)
    config.set("mangadex.removed_group_ids", ["g1"])
    config.fail = True
    with pytest.raises(OSError):
        sf.reset(config)
    assert config.get("delivery.download_dir") == "~/Comics"
    assert config.get("delivery.output_format") == "epub"
    assert config.get("gui.download_dir_confirmed") is True
    assert config.get("mangadex.removed_group_ids") == ["g1"]
