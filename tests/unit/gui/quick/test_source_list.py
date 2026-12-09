"""The Sources page's facts without Qt (``core/source_list.py``): the
sources the library uses, the count line and excluding a source from
search."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core import source_list


class Config:
    """``get``/``set``/``save``; ``fail`` makes saves raise."""

    def __init__(self, values):
        self.values = values
        self.saves = 0
        self.fail = False

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def save(self):
        if self.fail:
            raise OSError("disk full")
        self.saves += 1


def test_library_sources_reads_both_entry_forms():
    config = Config({"manga": [
        {"title": "Berserk", "sources": [
            {"source": "mangadex.org", "url": "https://mangadex.org/title/1"},
            {"url": "https://mangapill.com/manga/2/berserk"}]},
        {"title": "Akira", "source": "mangadex.org"},
        {"title": "Twice", "sources": [
            {"source": "mangadex.org", "url": "https://mangadex.org/title/3"},
            {"source": "mangadex.org", "url": "https://mangadex.org/title/4"}]},
        {"title": "Bare", "sources": []},
        {"title": "Old", "sources": [], "source": "mangapill.com"},
        {"title": "Nothing"},
        "not a series",
    ]})
    assert source_list.library_sources(config) == {
        "mangadex.org": ["Berserk", "Akira", "Twice"],
        "mangapill.com": ["Berserk", "Old"],
    }


def test_library_sources_is_sorted_by_domain():
    config = Config({"manga": [{"title": "A", "source": "zeta.com"},
                               {"title": "B", "source": "alpha.net"}]})
    assert list(source_list.library_sources(config)) == ["alpha.net", "zeta.com"]


def test_counts(monkeypatch):
    import memanga.downloader.sources as sources
    import memanga.search as search

    monkeypatch.setattr(sources, "get_supported_sources", lambda: ["a", "b", "c", "d"])
    monkeypatch.setattr(search, "compute_search_sources", lambda config: ["a", "b"])
    config = Config({})
    assert source_list.counts(config, [object()] * 3) == (3, 4, 2)
    assert source_list.count_line(config, [object()] * 3) \
        == "3 scrapers / 4 domains · 2 included in search"


def test_disabled_reads_only_a_list():
    assert source_list.disabled(Config({"sources.disabled": ["a.com"]})) == {"a.com"}
    assert source_list.disabled(Config({"sources.disabled": None})) == set()
    assert source_list.disabled(Config({"sources.disabled": "a.com"})) == set()


def test_set_excluded_adds_and_removes_sorted():
    config = Config({"sources.disabled": ["m.com"]})
    assert source_list.set_excluded(config, ["z.com", "a.com"], True) is None
    assert config.values["sources.disabled"] == ["a.com", "m.com", "z.com"]
    assert source_list.set_excluded(config, ["m.com"], False) is None
    assert config.values["sources.disabled"] == ["a.com", "z.com"]
    assert config.saves == 2


def test_the_first_change_seeds_the_default_selection_first(monkeypatch):
    from memanga.gui.quick.core import source_defaults

    seen = []

    def seed(config):
        seen.append(config.get("sources.disabled"))
        config.set("sources.disabled", ["b.com", "c.com"])
        config.set("sources.first_run_seeded", True)
        config.save()

    monkeypatch.setattr(source_defaults, "seed_default_sources_if_first_launch", seed)
    config = Config({})
    assert source_list.set_excluded(config, ["a.com"], True) is None
    assert seen == [None]
    assert config.values["sources.disabled"] == ["a.com", "b.com", "c.com"]
    # Once saved, nothing is seeded again.
    assert source_list.set_excluded(config, ["b.com"], False) is None
    assert seen == [None]
    assert config.values["sources.disabled"] == ["a.com", "c.com"]


def test_a_failed_save_puts_the_list_back():
    config = Config({"sources.disabled": ["m.com"]})
    config.fail = True
    error = source_list.set_excluded(config, ["a.com"], True)
    assert isinstance(error, OSError)
    assert config.values["sources.disabled"] == ["m.com"]


@pytest.mark.parametrize("excluded", [True, False])
def test_an_unknown_domain_to_include_changes_nothing_but_saves(excluded):
    config = Config({"sources.disabled": ["m.com"]})
    assert source_list.set_excluded(config, ["m.com" if excluded else "x.com"],
                                    excluded) is None
    assert config.values["sources.disabled"] == ["m.com"]
