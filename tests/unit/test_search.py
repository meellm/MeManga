"""Unit tests for the shared search engine (memanga.search).

Everything network-shaped is faked — scrapers are stubs returning
canned Manga objects, no requests leave the process.
"""

from __future__ import annotations

import pytest

from memanga.scrapers import Manga
from memanga.search import (
    BROKEN_SEARCH_SOURCES,
    SearchResult,
    compute_search_sources,
    fetch_chapter_count,
    probe_chapter_counts,
    result_matches_query,
    sweep,
)


class FakeScraper:
    def __init__(self, results=None, chapters=0, search_error=None,
                 chapters_error=None):
        self._results = results or []
        self._chapters = chapters
        self._search_error = search_error
        self._chapters_error = chapters_error
        self.search_calls = []
        self.get_chapters_calls = []

    def search(self, query):
        self.search_calls.append(query)
        if self._search_error:
            raise self._search_error
        return self._results

    def get_chapters(self, url):
        self.get_chapters_calls.append(url)
        if self._chapters_error:
            raise self._chapters_error
        return [object()] * self._chapters


def _patch_scrapers(monkeypatch, by_domain):
    """Point memanga.search.get_scraper at a dict of fakes."""
    def _get(domain):
        if domain not in by_domain:
            raise ValueError(f"No scraper available for: {domain}")
        return by_domain[domain]
    monkeypatch.setattr("memanga.search.get_scraper", _get)


class FakeConfig:
    def __init__(self, data=None):
        self._data = data or {}

    def get(self, key, default=None):
        return self._data.get(key, default)


# ─────────────────────────────────────────────────────────────────────────
# sweep
# ─────────────────────────────────────────────────────────────────────────


class TestSweep:
    def test_results_sorted_by_source_popularity(self, monkeypatch):
        _patch_scrapers(monkeypatch, {
            "zzz-unranked.com": FakeScraper(
                [Manga(title="Blue Lock", url="https://zzz-unranked.com/bl")]),
            "mangadex.org": FakeScraper(
                [Manga(title="Blue Lock", url="https://mangadex.org/bl")]),
        })
        results, failures = sweep("Blue Lock",
                                  ["zzz-unranked.com", "mangadex.org"])
        assert not failures
        assert [r.source for r in results] == ["mangadex.org",
                                               "zzz-unranked.com"]

    def test_irrelevant_titles_filtered(self, monkeypatch):
        # Single-manga sites return their one manga for any query.
        _patch_scrapers(monkeypatch, {
            "beastars.example": FakeScraper(
                [Manga(title="Beastars", url="https://beastars.example/b")]),
            "mangadex.org": FakeScraper(
                [Manga(title="Blue Lock", url="https://mangadex.org/bl")]),
        })
        results, failures = sweep("Blue Lock",
                                  ["beastars.example", "mangadex.org"])
        assert not failures
        assert [r.title for r in results] == ["Blue Lock"]

    def test_per_source_limit(self, monkeypatch):
        many = [Manga(title=f"Blue Lock {i}", url=f"https://x.test/{i}")
                for i in range(10)]
        _patch_scrapers(monkeypatch, {"x.test": FakeScraper(many)})
        results, _ = sweep("Blue Lock", ["x.test"], limit=3)
        assert len(results) == 3

    def test_source_failure_collected_and_reported(self, monkeypatch):
        _patch_scrapers(monkeypatch, {
            "broken.test": FakeScraper(search_error=RuntimeError("HTTP 502")),
            "mangadex.org": FakeScraper(
                [Manga(title="Blue Lock", url="https://mangadex.org/bl")]),
        })
        failed_calls = []
        results, failures = sweep(
            "Blue Lock", ["broken.test", "mangadex.org"],
            on_source_failed=lambda src, err: failed_calls.append((src, err)),
        )
        assert len(results) == 1
        assert len(failures) == 1
        assert failures[0].source == "broken.test"
        assert "HTTP 502" in failures[0].error
        assert failed_calls == [("broken.test", failures[0].error)]

    def test_unknown_source_is_a_failure_not_a_crash(self, monkeypatch):
        _patch_scrapers(monkeypatch, {})
        results, failures = sweep("Blue Lock", ["nope.test"])
        assert results == []
        assert len(failures) == 1

    def test_dict_results_tolerated(self, monkeypatch):
        _patch_scrapers(monkeypatch, {
            "dicty.test": FakeScraper(
                [{"title": "Blue Lock", "url": "https://dicty.test/bl",
                  "cover_url": "https://dicty.test/c.jpg"}]),
        })
        results, _ = sweep("Blue Lock", ["dicty.test"])
        assert len(results) == 1
        assert results[0].cover_url == "https://dicty.test/c.jpg"

    def test_on_source_done_callback(self, monkeypatch):
        _patch_scrapers(monkeypatch, {
            "mangadex.org": FakeScraper(
                [Manga(title="Blue Lock", url="https://mangadex.org/bl")]),
        })
        done = []
        sweep("Blue Lock", ["mangadex.org"],
              on_source_done=lambda src, count: done.append((src, count)))
        assert done == [("mangadex.org", 1)]

    def test_empty_source_list(self):
        results, failures = sweep("Blue Lock", [])
        assert results == []
        assert failures == []


# ─────────────────────────────────────────────────────────────────────────
# chapter counts
# ─────────────────────────────────────────────────────────────────────────


class TestChapterCounts:
    def test_fetch_count(self, monkeypatch):
        _patch_scrapers(monkeypatch, {"x.test": FakeScraper(chapters=42)})
        assert fetch_chapter_count("x.test", "https://x.test/m") == 42

    def test_fetch_count_failure_is_none(self, monkeypatch):
        _patch_scrapers(monkeypatch, {
            "x.test": FakeScraper(chapters_error=RuntimeError("boom")),
        })
        assert fetch_chapter_count("x.test", "https://x.test/m") is None

    def test_probe_fills_in_place(self, monkeypatch):
        _patch_scrapers(monkeypatch, {
            "ok.test": FakeScraper(chapters=7),
            "bad.test": FakeScraper(chapters_error=RuntimeError("boom")),
        })
        results = [
            SearchResult(title="A", url="https://ok.test/a", source="ok.test"),
            SearchResult(title="B", url="https://bad.test/b", source="bad.test"),
        ]
        probe_chapter_counts(results)
        assert results[0].chapter_count == 7
        assert results[1].chapter_count is None

    def test_probe_runs_at_most_four_at_once(self, monkeypatch):
        # Issue #405: kept low so slow connections aren't flooded.
        import threading
        import time
        from memanga import search as search_mod
        lock = threading.Lock()
        state = {"now": 0, "peak": 0}

        def fake_fetch(source, url):
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.05)
            with lock:
                state["now"] -= 1
            return 1

        monkeypatch.setattr(search_mod, "fetch_chapter_count", fake_fetch)
        results = [SearchResult(title=str(i), url=f"https://x.test/{i}",
                                source="x.test") for i in range(12)]
        probe_chapter_counts(results)
        assert search_mod.CHAPTER_COUNT_WORKERS == 4
        assert 1 <= state["peak"] <= 4
        assert all(r.chapter_count == 1 for r in results)


# ─────────────────────────────────────────────────────────────────────────
# source selection
# ─────────────────────────────────────────────────────────────────────────


class TestComputeSearchSources:
    def test_includes_aggregators_excludes_broken(self):
        sources = compute_search_sources(FakeConfig({"sources.disabled": []}))
        assert "mangadex.org" in sources
        assert "mangapill.com" in sources
        # Known-dead sites never make the sweep list.
        assert "mangareader.to" not in sources

    def test_region_blocked_mangago_excluded(self):
        # mangago.me is reachable globally but DNS/SNI-blocked in some
        # regions, where every request stalls in connect() and hangs the
        # sweep slot (issue #151). Both aliases must stay out of the sweep;
        # the www one used to win the canonical de-dup and get probed.
        sources = compute_search_sources(FakeConfig())
        assert "mangago.me" not in sources
        assert "www.mangago.me" not in sources

    def test_mgeko_back_in_the_sweep(self):
        # mgeko.cc was parked as NEEDS_JS_API, but its plain-HTML search,
        # chapters, pages and image download pass the live probe again
        # (issue #178), so it must reach the sweep when enabled.
        assert "mgeko.cc" not in BROKEN_SEARCH_SOURCES
        assert "mgeko.cc" in compute_search_sources(
            FakeConfig({"sources.disabled": []}))

    def test_disabled_mgeko_still_removed(self):
        sources = compute_search_sources(FakeConfig({
            "sources.disabled": ["mgeko.cc"],
        }))
        assert "mgeko.cc" not in sources

    def test_a_saved_list_with_comix_to_keeps_comix_out_of_search(self):
        # A list saved before Comix got its new domains holds only the
        # earlier one; the update must not switch the source on.
        sources = compute_search_sources(FakeConfig({
            "sources.disabled": ["comix.to"],
        }))
        assert [d for d in sources if d.startswith("comix.")] == []

    def test_comix_is_searched_once_when_nothing_is_listed(self):
        sources = compute_search_sources(FakeConfig({"sources.disabled": []}))
        assert [d for d in sources if d.startswith("comix.")] == ["comix.to"]

    def test_unreachable_hiperdex_excluded(self):
        # hiperdex.com is blocked/unreachable from the audit network
        # (self-signed cert, regional access-block page), with no verified
        # replacement domain (issue #180). It stays registered so saved
        # entries resolve, but must never reach the sweep - not even when
        # it's in the library.
        from memanga.scrapers import get_scraper
        assert "hiperdex.com" in BROKEN_SEARCH_SOURCES
        assert get_scraper("hiperdex.com") is not None
        assert "hiperdex.com" not in compute_search_sources(FakeConfig())
        assert "hiperdex.com" not in compute_search_sources(FakeConfig({
            "manga": [{"title": "X", "source": "hiperdex.com"}],
        }))

    def test_lector_manga_old_host_is_an_alias(self):
        # lectormangass.net 301-redirects to lector-mangas.lat (issue #186).
        # Both resolve to the same scraper, but only the current host is
        # searched - even when the library still points at the old one.
        from memanga.scrapers import get_scraper
        from memanga.scrapers.lectormanga import LectorMangaScraper
        assert isinstance(get_scraper("lectormangass.net"), LectorMangaScraper)
        assert "lectormangass.net" in BROKEN_SEARCH_SOURCES
        sources = compute_search_sources(FakeConfig({
            "sources.disabled": [],
            "manga": [{"title": "X", "source": "lectormangass.net"}],
        }))
        assert "lector-mangas.lat" in sources
        assert "lectormangass.net" not in sources

    def test_challenged_kagane_excluded(self):
        # kagane.org redirects to kagane.to and both answer with a
        # Cloudflare 403/challenge (issue #182). Every host resolves to the
        # same scraper so saved entries keep working, but none of them may
        # reach the sweep - not even when the library still points there.
        from memanga.scrapers import get_scraper
        from memanga.scrapers.kagane import KaganeScraper
        hosts = ("kagane.org", "www.kagane.org", "kagane.to")
        for host in hosts:
            assert isinstance(get_scraper(host), KaganeScraper)
            assert host in BROKEN_SEARCH_SOURCES
        sources = compute_search_sources(FakeConfig({
            "manga": [
                {"title": "X", "source": "kagane.org"},
                {"title": "Y", "sources": [
                    {"url": "https://kagane.to/series/abc"},
                ]},
            ],
        }))
        assert not set(hosts) & set(sources)

    def test_default_enabled_sources_pinned(self):
        # Pinned so a curation change is deliberate and the README's
        # default-source list gets updated with it. The set is small and
        # chosen by measured search time and relevance, not by rank.
        from memanga.scrapers import DEFAULT_ENABLED_SOURCES
        assert DEFAULT_ENABLED_SOURCES == [
            "mangadex.org", "mangapark.cc", "mangafire.to",
            "mangabuddy.com", "weebcentral.com",
        ]

    def test_no_saved_selection_sweeps_the_default_selection(self):
        # `sources.disabled` is missing until a selection is saved. The
        # command line then sweeps what a fresh desktop install ticks,
        # not every aggregator.
        from memanga.scrapers import DEFAULT_ENABLED_SOURCES
        sources = compute_search_sources(FakeConfig())
        assert sorted(sources) == sorted(DEFAULT_ENABLED_SOURCES)
        assert len(sources) == 5

    def test_no_saved_selection_still_sweeps_library_sources(self):
        from memanga.scrapers import DEFAULT_ENABLED_SOURCES
        sources = compute_search_sources(FakeConfig({
            "manga": [{"title": "X", "source": "mangapill.com"}],
        }))
        assert sorted(sources) == sorted(
            DEFAULT_ENABLED_SOURCES + ["mangapill.com"])

    def test_saved_empty_selection_enables_every_aggregator(self):
        # An empty list is a saved choice (everything ticked), not a
        # missing one, so it must not fall back to the defaults.
        from memanga.scrapers import DEFAULT_ENABLED_SOURCES
        sources = compute_search_sources(FakeConfig({"sources.disabled": []}))
        assert set(DEFAULT_ENABLED_SOURCES) < set(sources)
        assert "mangapill.com" in sources
        assert "mangakatana.com" in sources

    def test_saved_selection_is_not_widened_to_the_defaults(self):
        # A default source the user unticked stays out, and one outside
        # the defaults that they left ticked stays in.
        from memanga.scrapers import SCRAPERS
        disabled = sorted(set(SCRAPERS) - {"mangakatana.com"})
        sources = compute_search_sources(
            FakeConfig({"sources.disabled": disabled}))
        assert sources == ["mangakatana.com"]

    def test_everything_disabled_sweeps_nothing(self):
        from memanga.scrapers import SCRAPERS
        sources = compute_search_sources(FakeConfig({
            "sources.disabled": sorted(SCRAPERS),
            "manga": [{"title": "X", "source": "mangadex.org"}],
        }))
        assert sources == []

    def test_disabled_sources_removed(self):
        sources = compute_search_sources(FakeConfig({
            "sources.disabled": ["mangadex.org"],
        }))
        assert "mangadex.org" not in sources
        assert "mangapill.com" in sources

    def test_template_single_manga_sites_excluded_by_default(self):
        from memanga.scrapers.registry import TEMPLATE_SCRAPERS
        sources = set(compute_search_sources(FakeConfig()))
        overlap = sources & set(TEMPLATE_SCRAPERS.keys())
        assert not overlap

    def test_library_string_sources_do_not_crash(self):
        # Legacy configs can store plain URL strings under "sources".
        sources = compute_search_sources(FakeConfig({
            "manga": [{"title": "X",
                       "sources": ["https://mangadex.org/title/abc"]}],
        }))
        assert "mangadex.org" in sources


# ─────────────────────────────────────────────────────────────────────────
# relevance filter (canonical home; GUI re-exports it)
# ─────────────────────────────────────────────────────────────────────────


class TestRelevanceFilter:
    def test_exact_and_superset_match(self):
        assert result_matches_query("Blue Lock", "blue lock")
        assert result_matches_query("Blue Lock - Episode Nagi", "blue lock")

    def test_unrelated_title_dropped(self):
        assert not result_matches_query("Beastars", "blue lock")
        assert not result_matches_query("Tokyo Ghoul", "blue lock")

    def test_empty_query_passes_everything(self):
        assert result_matches_query("Anything", "")
