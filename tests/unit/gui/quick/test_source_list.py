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


# ── all supported sources ─────────────────────────────────────

class Languages:
    def __init__(self, table):
        self.table = table

    def language_of(self, domain):
        return self.table.get(domain, "")


def _info(domain, aliases=(), *, language="en", nsfw=False, searchable=True,
          default_enabled=True):
    from types import SimpleNamespace

    return SimpleNamespace(domain=domain, aliases=tuple(aliases), language=language, nsfw=nsfw,
                           searchable=searchable, default_enabled=default_enabled)


def test_entries_collapse_aliases():
    catalog = [_info("tcbscans.com", ("tcbscans.me", "tcbonepiecechapters.com"))]
    made = source_list.entries(catalog, Config({"sources.disabled": []}),
                               Languages({"tcbscans.com": "en"}), {})
    assert len(made) == 1
    assert made[0]["domain"] == "tcbscans.com"
    assert made[0]["domains"] == ["tcbscans.com", "tcbscans.me", "tcbonepiecechapters.com"]
    assert (made[0]["language"], made[0]["languageLabel"]) == ("en", "English")


def test_on_means_any_domain_enabled():
    catalog = [_info("a.com", ("b.com", "c.com"))]
    languages = Languages({})
    some = source_list.entries(catalog, Config({"sources.disabled": ["a.com", "b.com"]}),
                               languages, {})
    every = source_list.entries(catalog, Config({"sources.disabled": ["a.com", "b.com",
                                                                      "c.com"]}),
                                languages, {})
    assert some[0]["on"] is True
    assert every[0]["on"] is False


COMIX = ("comix.to", ("comix.li", "comix.st", "comix.ws"))


def test_a_source_stays_off_when_only_its_earlier_domain_is_listed():
    config = Config({"sources.disabled": ["comix.to"]})
    entry, = source_list.entries([_info(*COMIX)], config, None, ())
    assert entry["on"] is False


def test_switching_it_on_clears_every_domain():
    config = Config({"sources.disabled": ["a.com", "comix.to"]})
    entry, = source_list.entries([_info(*COMIX)], config, None, ())

    assert source_list.set_excluded(config, entry["domains"], False) is None

    assert config.values["sources.disabled"] == ["a.com"]
    entry, = source_list.entries([_info(*COMIX)], config, None, ())
    assert entry["on"] is True


def test_never_saved_selection_uses_the_default_set():
    catalog = [_info("a.com"), _info("b.com", default_enabled=False)]
    made = source_list.entries(catalog, Config({}), Languages({}), {})
    assert [e["on"] for e in made] == [True, False]


def test_entries_know_the_library_adult_and_link_only_sources():
    catalog = [_info("mangadex.org", ("mangadex.com",)), _info("adult.net", nsfw=True),
               _info("one.site", searchable=False), _info("nolang.org", language=None)]
    made = source_list.entries(catalog, Config({"sources.disabled": []}),
                               Languages({"mangadex.org": "en"}), {"www.mangadex.com": ["A"]})
    assert [e["inLibrary"] for e in made] == [True, False, False, False]
    assert [e["adult"] for e in made] == [False, True, False, False]
    assert [e["searchable"] for e in made] == [True, True, False, True]
    assert made[3]["languageLabel"] == "Unknown"


def test_matches_domain_alias_and_case():
    entry = {"domains": ["mangadex.org", "www.mangadex.com"], "language": "en"}
    assert source_list.matches(entry, "", "all")
    assert source_list.matches(entry, "  DEX.ORG ", "all")
    assert source_list.matches(entry, "mangadex.com", "all")
    assert not source_list.matches(entry, "www.", "all")
    assert not source_list.matches(entry, "comick", "all")


def test_matches_language_and_unknown():
    english = {"domains": ["a.com"], "language": "en"}
    unknown = {"domains": ["b.com"], "language": ""}
    assert source_list.matches(english, "", "en")
    assert not source_list.matches(english, "", "es")
    assert not source_list.matches(english, "", "unknown")
    assert source_list.matches(unknown, "", "unknown")
    assert not source_list.matches(unknown, "", "en")


def test_no_adult_source_is_enabled_by_default():
    from memanga.scrapers.catalog import source_catalog

    assert [info.domain for info in source_catalog()
            if info.nsfw and info.default_enabled] == []


def test_adult_sources_are_switched_off_once():
    catalog = [_info("a.com"), _info("adult.net", ("adult.org",), nsfw=True)]
    config = Config({"sources.disabled": ["z.com"]})
    made = source_list.entries(catalog, config, None, {})
    assert made[1]["on"] is True
    assert source_list.adult_off_once(config, made) is None
    assert config.values["sources.disabled"] == ["adult.net", "adult.org", "z.com"]
    assert config.values[source_list.ADULT_FLAG] is True
    # Switched on by the user afterwards: it stays on at the next start.
    source_list.set_excluded(config, ["adult.net", "adult.org"], False)
    assert source_list.adult_off_once(config, made) is None
    assert config.values["sources.disabled"] == ["z.com"]


def test_a_failed_save_leaves_the_adult_flag_unset():
    catalog = [_info("adult.net", nsfw=True)]
    config = Config({"sources.disabled": []})
    config.fail = True
    made = source_list.entries(catalog, config, None, {})
    assert isinstance(source_list.adult_off_once(config, made), OSError)
    assert config.values["sources.disabled"] == []
    assert not config.values.get(source_list.ADULT_FLAG)


def test_the_real_catalogue_builds():
    from memanga.gui.quick.seams.languages import Languages as RealLanguages
    from memanga.scrapers.catalog import source_catalog

    catalog = source_catalog()
    made = source_list.entries(catalog, Config({"sources.disabled": []}), RealLanguages(), {})
    assert len(made) == len(catalog)
    assert all(e["domain"] and e["domains"][0] == e["domain"] for e in made)
    assert len({e["domain"] for e in made}) == len(made)
