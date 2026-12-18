"""Source metadata contracts shared by search, CLI, GUI and docs."""

from memanga.scrapers import (DEFAULT_ENABLED_SOURCES, POPULAR_SOURCES,
                              SCRAPERS, list_supported_sources, scraper_key)
from memanga.scrapers.catalog import (DOMAIN_FOLLOWS, SEARCH_SKIPS,
                                      source_catalog)
from memanga.search import BROKEN_SEARCH_SOURCES


def test_search_skips_preserve_legacy_set_and_registered_domains():
    legacy = {
        "mangareader.to",
        "mangatown.com", "www.mangatown.com",
        "manhwa18.cc", "mangafreak.me", "mangafreak.ws",
        "ww2.mangafreak.me", "hiperdex.com",
        "mangago.me", "www.mangago.me", "asuracomic.net",
        "asuratoon.com", "lectormangass.net", "mangabolt.com",
        "truemanga.com", "mangamonk.com", "mangahub.us",
        "hivetoons.org", "hivetoon.com",
        "kunmanga.com", "flamecomics.xyz",
        "manhuafast.com", "manhuaus.org", "manganato.gg",
        "kagane.org", "www.kagane.org", "kagane.to", "mangapark1.com",
        "raw.senmanga.com",
    }
    assert BROKEN_SEARCH_SOURCES == set(SEARCH_SKIPS)
    assert BROKEN_SEARCH_SOURCES == legacy
    assert BROKEN_SEARCH_SOURCES <= set(SCRAPERS)
    assert SEARCH_SKIPS["asuracomic.net"].reason.value == "alias"
    assert SEARCH_SKIPS["mangago.me"].reason.value == "region-blocked"
    assert SEARCH_SKIPS["raw.senmanga.com"].reason.value == "unreliable"


def test_popularity_and_defaults_are_registered_and_ordered():
    assert len(POPULAR_SOURCES) == len(set(POPULAR_SOURCES))
    assert set(POPULAR_SOURCES) <= set(SCRAPERS)
    # The defaults are a chosen subset, kept in popularity order.
    assert len(DEFAULT_ENABLED_SOURCES) == len(set(DEFAULT_ENABLED_SOURCES))
    assert DEFAULT_ENABLED_SOURCES == [
        d for d in POPULAR_SOURCES if d in set(DEFAULT_ENABLED_SOURCES)]
    assert not set(POPULAR_SOURCES) & set(SEARCH_SKIPS)


def test_catalog_covers_supported_domains_once():
    rows = source_catalog()
    domains = [domain for row in rows for domain in (row.domain, *row.aliases)]
    assert len(domains) == len(set(domains))
    assert set(domains) == set(list_supported_sources())
    assert rows[0].domain == "mangadex.org"


def test_comix_lists_its_new_domains_under_the_ranked_one():
    rows = {row.domain: row for row in source_catalog()}
    assert set(rows["comix.to"].aliases) == {"comix.li", "comix.st",
                                             "comix.ws"}


def test_followed_domains_belong_to_the_same_scraper():
    for new, old in DOMAIN_FOLLOWS.items():
        assert scraper_key(new) is not None
        assert scraper_key(new) == scraper_key(old)


def test_declared_metadata_is_exposed():
    rows = {row.domain: row for row in source_catalog()}
    assert rows["mangadex.org"].engine == "api"
    assert rows["nhentai.net"].nsfw
    assert rows["mangadex.org"].default_enabled
    assert not rows["mangapill.com"].default_enabled
    assert not rows["mangadex.org"].search_skip
    assert (rows["asurascans.com"].to_dict()["domain_search_skips"]
            ["asuracomic.net"]["reason"] == "alias")
