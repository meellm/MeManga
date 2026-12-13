"""A search source's language (S18): the scraper's language first, the
domain rule only where a scraper names none, and the filter."""

from __future__ import annotations

from types import SimpleNamespace

from memanga.gui.quick.seams import Seams
from memanga.gui.quick.seams.languages import Languages


def _info(domain, language, aliases=()):
    return SimpleNamespace(domain=domain, language=language, aliases=aliases)


def _languages(*infos):
    return Languages(catalog=lambda: list(infos))


# 1
def test_the_scraper_language_wins():
    seam = _languages(_info("a.com", "en"), _info("b.es", "es"), _info("c.com", "pt-BR"),
                      _info("d.es", "en"), _info("e.org", "fr", aliases=("www.e2.org",)))
    assert [seam.language_of(d) for d in ("a.com", "b.es", "c.com", "d.es")] == [
        "en", "es", "pt", "en"]
    assert seam.language_of("www.a.com") == "en"
    assert seam.language_of("www.e2.org") == "fr"  # an alias listed with "www."
    assert seam.language_of("E2.org") == "fr"


# 2
def test_the_heuristic_only_fills_gaps():
    seam = _languages(_info("x.es", None), _info("mangago.me", None), _info("y.jp", None),
                      _info("mangadex.org", None), _info("comics.es.example", None))
    assert seam.language_of("x.es") == "es"
    assert seam.language_of("comics.es.example") == "es"
    assert seam.language_of("mangago.me") == "ja"
    assert seam.language_of("y.jp") == "ja"
    assert seam.language_of("mangadex.org") == ""


# 3
def test_languages_lists_only_what_the_sources_have():
    seam = _languages(_info("a.com", "en"), _info("b.com", "es"), _info("c.com", "xx"),
                      _info("d.com", None), _info("e.com", "en"))
    assert seam.languages(["e.com", "b.com", "c.com", "d.com"]) == [
        ("en", "English"), ("es", "Spanish"), ("xx", "XX")]
    assert seam.languages([]) == []


# 4
def test_filter_keeps_unknown_sources():
    seam = _languages(_info("a.com", "en"), _info("b.com", "es"), _info("c.com", None))
    assert seam.filter(["c.com", "b.com", "a.com", "z.com"], ["es"]) == [
        "c.com", "b.com", "z.com"]


def test_no_codes_keeps_everything():
    seam = _languages(_info("a.com", "en"), _info("b.com", "es"))
    assert seam.filter(["b.com", "a.com"], []) == ["b.com", "a.com"]


# 5
def test_a_failing_catalogue_leaves_everything_unknown():
    calls = []

    def broken():
        calls.append(True)
        raise RuntimeError("no catalogue")

    seam = Languages(catalog=broken)
    assert seam.language_of("a.com") == ""
    assert seam.languages(["a.com", "b.com"]) == []
    assert seam.filter(["a.com"], ["en"]) == ["a.com"]
    assert calls == [True]


# 6
def test_the_seam_is_available():
    seam = Seams().languages
    assert (seam.available, seam.reason) == (True, "")
    assert isinstance(seam, Languages)
