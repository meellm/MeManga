"""Issue #337 — the MangaDex cover lookup contacts MangaDex, so it must
respect the user's choice: never while mangadex.org is turned off in
Sources, and never with ``gui.mangadex_cover_fallback`` off. Covers the
policy and the cover lookup; tests/unit/gui/quick/COVERAGE.md names the
tests of each entry point (startup backfill, broken-cover repair, Add
Manga and the Detail refresh after a rename).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest


_FALLBACK_URL = "https://uploads.mangadex.org/covers/abc/def.512.jpg"
_SOURCE_COVER = "https://cdn.mangapill.test/cover.jpg"


def _block_mangadex(config, how):
    if how == "source_disabled":
        config.set("sources.disabled", ["mangadex.org", "other.test"])
    else:
        config.set("gui.mangadex_cover_fallback", False)


@pytest.fixture
def lookups(monkeypatch):
    """Record MangaDex lookups instead of making them."""
    import memanga.gui.cover_fallback as cf
    calls = []
    monkeypatch.setattr(cf, "fetch_mangadex_cover",
                        lambda title: calls.append(title) or _FALLBACK_URL)
    return calls


@pytest.fixture
def scraper(monkeypatch):
    """A source scraper whose cover lookup returns ``cover``."""
    stub = SimpleNamespace(cover=None, calls=[])

    def get_cover_url(url):
        stub.calls.append(url)
        return stub.cover

    monkeypatch.setattr("memanga.scrapers.get_scraper",
                        lambda domain: SimpleNamespace(get_cover_url=get_cover_url))
    return stub


# ─────────────────────────────────────────────────────────────────────
# Policy
# ─────────────────────────────────────────────────────────────────────


class TestFallbackAllowed:
    def test_default_allows(self, config):
        from memanga.gui.cover_fallback import mangadex_fallback_allowed
        assert mangadex_fallback_allowed(config) is True

    @pytest.mark.parametrize("how", ["source_disabled", "setting_off"])
    def test_blocked(self, config, how):
        from memanga.gui.cover_fallback import mangadex_fallback_allowed
        _block_mangadex(config, how)
        assert mangadex_fallback_allowed(config) is False

    def test_other_disabled_sources_do_not_block(self, config):
        from memanga.gui.cover_fallback import mangadex_fallback_allowed
        config.set("sources.disabled", ["mangapill.com"])
        assert mangadex_fallback_allowed(config) is True

    def test_no_config_blocks(self):
        from memanga.gui.cover_fallback import mangadex_fallback_allowed
        assert mangadex_fallback_allowed(None) is False


class TestFindCover:
    def test_source_cover_wins(self, config, scraper, lookups):
        from memanga.gui.cover_fallback import find_cover
        scraper.cover = _SOURCE_COVER
        assert find_cover(config, "mangapill.com", "https://u", "T") == _SOURCE_COVER
        assert lookups == []

    def test_falls_back_when_allowed(self, config, scraper, lookups):
        from memanga.gui.cover_fallback import find_cover
        assert find_cover(config, "mangapill.com", "https://u", "T") == _FALLBACK_URL
        assert lookups == ["T"]

    @pytest.mark.parametrize("how", ["source_disabled", "setting_off"])
    def test_no_fallback_when_blocked(self, config, scraper, lookups, how):
        from memanga.gui.cover_fallback import find_cover
        _block_mangadex(config, how)
        assert find_cover(config, "mangapill.com", "https://u", "T") is None
        assert scraper.calls == ["https://u"]  # the chosen source still asked
        assert lookups == []


@pytest.mark.parametrize("url, banner", [
    ("https://og.mangadex.org/og-image/manga/11111111-1111-1111-1111-111111111111", True),
    ("https://uploads.mangadex.org/covers/abc/def.512.jpg", False),
    ("https://mangadex.org/title/abc", False),
    ("https://og.mangadex.org.example/og-image/manga/x", False),
    ("", False),
    (None, False),
    ("http://[bad", False),
])
def test_the_mangadex_link_banner_is_recognised(url, banner):
    from memanga.gui.cover_fallback import is_link_banner

    assert is_link_banner(url) is banner
