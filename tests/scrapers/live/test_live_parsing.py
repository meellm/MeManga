"""End-to-end pipeline health checks against live sites.

Reachability alone isn't enough — a site can be up while its HTML
changed in a way that breaks the parser. Each probe here walks the
same stages a real download does, in order, against the live site:

    reachability → search → chapters → pages → image

and fails on the FIRST broken stage, so the pytest output (and the
--health-report JSON) tells you *which part* of the scraper is broken,
e.g. `[STALE:pages] mangapill.com: get_pages(...) returned 0 page
URLs` — not just a generic STALE.

We can't maintain a known-good URL per domain forever, so this file
is deliberately curated — it tests a focused set of high-traffic
sources + every scraper template family (one representative per
template). Broad one-request-per-domain coverage lives in
test_live_reachability.py.

Skipped by default. Opt in with:
    pytest -m live tests/scrapers/live/test_live_parsing.py -v

Single source:
    pytest -m live tests/scrapers/live/test_live_parsing.py \
        -k mangadex.org -v
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

import pytest

from memanga.scrapers import get_scraper

from _helpers import (  # injected onto sys.path by conftest.py
    HealthResult, StageResult, StageFailure, ScraperPipeline,
    STATUS_OK, STATUS_STALE, STATUS_PROTECTED, STATUS_DEAD, STATUS_HTTP_ERROR,
    STAGE_REACHABILITY,
    probe_url, scraper_base_url,
)


# ─────────────────────────────────────────────────────────────────────
# Per-source probe specs.
#
# query=None means a single-manga template site: skip search and get
# chapters straight from the configured base URL.
#
# Keep these LIGHT — the full pipeline is ~4 requests per source
# (search, chapters, pages, one image). Disable later stages where a
# site makes them too slow/brittle (e.g. check_pages=False for
# Playwright-rendered readers).
# ─────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ProbeSpec:
    description: str
    query: str | None = None      # None → single-manga template site
    check_chapters: bool = True
    check_pages: bool = True
    check_image: bool = True
    min_chapters: int = 1         # fewer listed chapters → STALE:chapters
    chapter: str | None = None    # probe pages of this chapter, not the newest


PARSING_PROBES = {
    # ── Aggregators (full pipeline) ──
    # "one piece" is fully external on MangaDex (MangaPlus) → 0 readable
    # chapters, so probe a title that is actually hosted there.
    "mangadex.org": ProbeSpec("API client", query="chainsaw man"),
    "mangapill.com": ProbeSpec("Simple HTTP aggregator", query="one piece"),
    # Signs every API call with a locally computed vrf token
    # (issue #142). This probe is what catches MangaFire changing that
    # scheme again — without a valid token every stage 403s at once.
    # The routes later moved to /api/v2, with a time-based token and
    # encrypted answers.
    "mangafire.to": ProbeSpec("MangaFire (vrf-signed JSON API)",
                                query="one piece"),
    # Loaded in the browser as HTMX fragments: search is /search/data,
    # the chapter list /series/{id}/full-chapter-list, and pages the
    # reader's /chapters/{id}/images. Saved excerpts of each page live
    # in fixtures/playwright_html/weebcentral_*.html; this probe catches
    # the live markup drifting away from them.
    "weebcentral.com": ProbeSpec("WeebCentral (browser-rendered HTML)",
                                  query="blue lock"),
    "mangapark.cc": ProbeSpec("MangaPark", query="one piece"),
    "tcbonepiecechapters.com": ProbeSpec("TCB Scans (project list)",
                                           query="one piece"),
    "mangahub.io": ProbeSpec("MangaHub", query="one piece"),
    # dm5 reader: page URLs are only reachable through chapterfun.ashx,
    # and the CDN hotlink-checks the Referer (issue #174). This probe
    # catches either side changing - the image stage is what fails when
    # the reader starts handing back HTML again.
    "mangahere.cc": ProbeSpec("MangaHere (dm5 reader)", query="one piece"),
    # Chapters come from a list paged 20 rows at a time that must come
    # back whole (Kubera lists over 1,100 entries), and pages from chapter
    # 671, a long chapter whose reader loads each page lazily.
    "comix.to": ProbeSpec("Comix.to", query="kubera",
                          min_chapters=1000, chapter="671"),
    # Pages come from a JSON API keyed by the chapter id in the URL
    # (issue #152) - this probe catches that endpoint/host changing.
    "mangataro.org": ProbeSpec("MangaTaro (JSON page API)",
                                query="koi to yobu"),
    # Search is a Typesense collection endpoint; chapters and pages come
    # from separate REST APIs keyed by the ids in the manga/read URLs.
    # This probe catches any of those three endpoints changing shape.
    "atsu.moe": ProbeSpec("Atsumaru (Typesense search + REST API)",
                           query="one piece"),
    # Asura hosts manhwa only, so probe a title it actually carries
    # (issue #177). Search goes through api.asurascans.com/api/series
    # with ?search=; ?name= is accepted but ignored, which is how the
    # old scraper silently returned nothing.
    "asurascans.com": ProbeSpec("Asura Scans (JSON API)",
                                 query="nano machine"),
    # Plain-HTML search + /all-chapters/ listing + reader <img> pages.
    # Re-enabled in the search sweep after passing this pipeline (issue
    # #178); this probe is what catches it regressing back to 0 hits.
    # "one piece" currently returns nothing here, so probe a title the
    # site actually carries.
    "mgeko.cc": ProbeSpec("MGeko (plain HTML)", query="solo leveling"),
    # Search filters the /api/series/list catalogue client-side, chapters
    # come from the main host's paginated chapter list, and pages from the
    # /api/capitulo reader payload (issue #183).
    "olympusxyz.com": ProbeSpec("Olympus Scanlation (Nuxt JSON API)",
                                 query="solo swordmaster"),
    # Search parses /biblioteca result cards, chapters come from the
    # li.upload-link rows on the series page, and pages from the reader's
    # <img> tags under storage.zonatmo.org/chapters/<upload_id>/ (issue #184).
    "zonatmo.org": ProbeSpec("ZonaTMO (Laravel SSR HTML)",
                              query="solo leveling"),
    # Search reads the cdn.zerocomics.net fragment the site's live search
    # fetches (the advertised /comics?q= URL ignores the query); chapters
    # and pages are server-rendered on the series/reader pages (issue #186).
    "lector-mangas.lat": ProbeSpec("Lector Manga (static Astro HTML)",
                                    query="jinx"),
    # MangaThemesia WordPress theme (not Madara): ?s= search cards, the
    # series page's #chapterlist (coin-locked rows have no href and are
    # skipped), and the reader's ts_reader.run() image list (issue #185).
    "en-thunderscans.com": ProbeSpec("Thunder Scans EN (MangaThemesia HTML)",
                                      query="solo swordmaster"),
    # Next.js SSR HTML: /semua-komik?q= result cards (the /api/comics
    # endpoint ignores the query), the series page's a.chap-cell grid, and
    # the reader's div.reader-page Blogger images (issue #187).
    "wurmz.net": ProbeSpec("Wurmz (Next.js SSR HTML)", query="solo"),
    # Search and chapters come from api.comick.dev; the web pages are
    # Cloudflare-gated (issue #181). Sampled ComicK releases have no
    # hosted page images, so this probe only guards search + chapter API
    # drift; a full chapter download from ComicK is unverified.
    "comick.io": ProbeSpec("ComicK (JSON API)", query="one piece",
                            check_pages=False),

    # ── One representative per template family ──
    "dddmanga.com": ProbeSpec("NuxtSSR template (single-manga)"),
    "akiramanga.com": ProbeSpec("OGImageMeta template (single-manga)"),
    "overlord-manga.online": ProbeSpec("LaiondCDN template (single-manga)"),
    "hxhmanga.com": ProbeSpec("Mangosm template (single-manga)"),
    # hiperdex.com used to be the Madara representative, but from the
    # audit network it serves a self-signed cert and a regional
    # access-block page (issue #180), so probe a Madara aggregator that
    # still answers.
    "mangaread.org": ProbeSpec("WordPress Madara template (aggregator)",
                                 query="solo leveling"),

    # ── ReadManga base family ──
    # Search-only: chapter listing needs a manga URL slug this site's
    # search results don't provide reliably.
    "readsnk.com": ProbeSpec("ReadManga base (Attack on Titan)",
                               query="attack on titan",
                               check_chapters=False),
    # Single-series ReadManga site: search answers offline, chapters come
    # from the chapter selector on a chapter page (the home-page fallback
    # lists only a few, so require a full listing), and pages from chapter
    # 100, since the newest chapters currently list a single reader image.
    "readblackclover.com": ProbeSpec(
        "ReadManga base (Black Clover chapter selector)",
        query="black clover", min_chapters=100, chapter="100"),
}


def _fail_message(domain: str, failure: StageFailure) -> str:
    """Multi-line failure: broken stage first, then what already passed."""
    lines = [f"[{failure.failed.status}:{failure.failed.stage}] "
             f"{domain}: {failure.failed.detail}"]
    for s in failure.stages:
        if s is failure.failed:
            mark = "FAIL"
        elif s.status == STATUS_OK:
            mark = "OK"
        else:
            mark = "WARN"
        lines.append(f"  {mark} {s.stage:12s} {s.detail}  ({s.elapsed_ms:.0f}ms)")
    return "\n".join(lines)


@pytest.mark.live
@pytest.mark.health
@pytest.mark.parametrize("domain,spec",
                          list(PARSING_PROBES.items()),
                          ids=list(PARSING_PROBES.keys()))
def test_scraper_pipeline_live(domain, spec, health_recorder):
    """Stage-by-stage check: reachability, search, chapters, pages, image."""
    # 1. Reachability first — fail fast if the site is dead.
    reach = probe_url(f"https://{domain}")
    stages = [StageResult(STAGE_REACHABILITY, reach.status, reach.detail,
                            reach.elapsed_ms)]
    if reach.status == STATUS_DEAD:
        health_recorder(HealthResult(
            domain, STATUS_DEAD, STAGE_REACHABILITY, reach.detail,
            reach.elapsed_ms, extra={"stages": [asdict(s) for s in stages]}))
        pytest.fail(f"[DEAD:reachability] {domain}: {reach.detail}")
    # PROTECTED is not fatal — the real scraper bypasses Cloudflare,
    # so still run the pipeline and let its stages decide.

    # 2. Walk the pipeline; first broken stage raises StageFailure.
    scraper = get_scraper(domain)
    pipe = ScraperPipeline(scraper, domain)
    pipe.stages = stages
    failure = None
    try:
        if spec.query is None:
            manga_url = scraper_base_url(scraper)
        else:
            results = pipe.search(spec.query)
            manga_url = results[0].url
        if spec.check_chapters:
            chapters = pipe.chapters(manga_url, spec.min_chapters)
            if spec.check_pages:
                target = (pipe.pick_chapter(chapters, spec.chapter)
                          if spec.chapter else chapters[0])
                pages = pipe.pages(target)
                if spec.check_image:
                    pipe.image(pages[0])
    except StageFailure as e:
        health_recorder(HealthResult(
            domain, e.failed.status, e.failed.stage, e.failed.detail,
            reach.elapsed_ms,
            extra={"stages": [asdict(s) for s in e.stages]}))
        failure = e

    if failure:
        pytest.fail(_fail_message(domain, failure), pytrace=False)

    result = HealthResult(
        domain, STATUS_OK, "", spec.description, reach.elapsed_ms,
        extra={"stages": [asdict(s) for s in pipe.stages]})
    health_recorder(result)
    ran = ", ".join(s.stage for s in pipe.stages)
    print(f"[{result.status:9s}] {domain:38s} {spec.description} ({ran})")


# ─────────────────────────────────────────────────────────────────────
# Summary test — runs LAST, prints a one-page status table covering
# everything probed in this run. Always passes (it's reporting, not
# validation). Useful in CI artifacts.
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.live
@pytest.mark.health
def test_zzz_health_summary_report():  # name puts it last alphabetically
    """Always-pass summary so the run finishes with a report block.

    The actual data lives in tests/scrapers/live/conftest._RESULTS,
    accumulated by every parametrized test above. We print a digest
    here — JSON dump still goes via --health-report.
    """
    # Reach into the conftest module — its session-scoped accumulator
    # is the source of truth for the run.
    import sys
    conftest = sys.modules.get("conftest") or sys.modules.get(
        "tests.scrapers.live.conftest")
    _RESULTS = getattr(conftest, "_RESULTS", []) if conftest else []

    if not _RESULTS:
        pytest.skip("no results accumulated — were any live tests run?")

    by_status: dict[str, list[str]] = {}
    for r in _RESULTS:
        label = f"{r.domain} (broke at: {r.stage})" if r.stage else r.domain
        by_status.setdefault(r.status, []).append(label)

    lines = ["", "=" * 60, "SCRAPER HEALTH SUMMARY", "=" * 60]
    for status in (STATUS_OK, STATUS_PROTECTED, STATUS_STALE,
                     STATUS_HTTP_ERROR, STATUS_DEAD):
        domains = by_status.get(status, [])
        lines.append(f"{status:10s}: {len(domains):4d}")
        for d in sorted(domains):
            lines.append(f"           - {d}")
    lines.append("=" * 60)
    print("\n".join(lines))
