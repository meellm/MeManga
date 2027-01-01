"""
Background worker for long-running operations.
Wraps ThreadPoolExecutor; publishes events to the EventBus.
"""

import functools
import itertools
import logging
import math
import os
import shutil
import stat
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import requests

from ..email_settings import EmailSettings
from .counts import plural, verb
from .events import EventBus

logger = logging.getLogger(__name__)


# Relevance filter and popularity ranking are shared with the CLI's
# `memanga search` — single source of truth lives in memanga.search.
# Re-imported under the historical names so existing callers (and
# tests) keep working.
from ..search import (  # noqa: E402
    CHAPTER_COUNT_WORKERS,
    result_matches_query as _result_matches_query,
    source_rank,
    sort_sources_by_popularity,
)
from ..scrapers import POPULAR_SOURCES as SOURCE_POPULARITY  # noqa: E402,F401

# Same body sniffing the scrapers use before writing an image to disk:
# caching a non-image body (an HTML block page served with 200) would
# leave the cover permanently blank — the disk cache file exists, so
# the URL is never refetched.
from ..scrapers.base import looks_like_image, BROWSER_USER_AGENT_SHORT  # noqa: E402,F401


# ─────────────────────────────────────────────────────────────────────
# Cover fetch helpers — some cover CDNs hotlink-protect their images:
# they refuse the request (or answer 200 with an HTML block page)
# unless it carries the source site's Referer. Scrapers send these
# headers in their own download_image(), but the GUI fetches covers
# straight from the stored URL, outside any scraper — so the worker
# needs its own marker → referer table. Keyed on a stable URL
# fragment: MangaPill's CDN hostname rotates
# (cdn.readdetectiveconan.com at the time of writing) but the
# /file/mangapill/ path prefix does not.
# ─────────────────────────────────────────────────────────────────────


_COVER_REFERERS = (
    ("/file/mangapill/", "https://mangapill.com/"),
    ("mangapill.com", "https://mangapill.com/"),
    # MangaHere hotlink-checks its cover CDN: fmcdn.mangahere.com
    # answers a refererless request with a 403 HTML page, so the cover
    # never renders (issue #174). Matched on the CDN host, not on
    # "mangahere", so mangahere.onl (a different site on mghcdn) is
    # unaffected.
    ("fmcdn.mangahere.com", "https://www.mangahere.cc/"),
)

_COVER_USER_AGENT = BROWSER_USER_AGENT_SHORT
# Hosts that answer a browser identity from a client that is no browser
# with an HTML page (200) instead of the image: MangaDex's covers
# (uploads.mangadex.org), as its API asks for an honest client
# User-Agent. They get the one its scraper sends.
_COVER_CLIENT_HOSTS = ("mangadex.org",)

# Parallel cover downloads. Covers are small and come from many hosts;
# a few at a time fills a library quickly without a burst on any site.
COVER_WORKERS = 4

# Limits of one cover download: its size, its total time (checked between
# chunks of the body), and the redirects followed. The socket timeout
# applies to each wait for data, not to the whole download.
COVER_MAX_BYTES = 10 << 20
COVER_DEADLINE_S = 30.0
COVER_MAX_REDIRECTS = 5
_COVER_TIMEOUT_S = 15
_COVER_CHUNK = 16384

# Chapters downloading at once: the Settings slider's range, and the
# size of the download pool, so every started chapter has a thread.
MIN_CONCURRENT_DOWNLOADS = 1
MAX_CONCURRENT_DOWNLOADS = 8
DEFAULT_CONCURRENT_DOWNLOADS = 2
# Chapters of one source downloading at once, whatever the total limit:
# each chapter fetches several pages in parallel, so a higher total only
# multiplies requests to the same site (and its rate limits).
DOWNLOADS_PER_SOURCE = 2

# A source that asked us to wait (HTTP 429, or 503 with Retry-After) is
# held: its queued chapters stay queued while other sources go on. The
# hold lasts the wait it asked for, within these bounds, then reopens by
# itself. A source that asks for longer than the most, or is held this
# many times in a row with no chapter saved in between, is stopped until
# the user resumes it. The bounds and the count are chosen values.
SOURCE_HOLD_MIN = 60.0
SOURCE_HOLD_MAX = 600.0
SOURCE_HOLD_STRIKES = 3

# Bound once so tests can drive hold deadlines with their own clock.
_monotonic = time.monotonic


def wait_text(seconds) -> str:
    """A wait in words: "45 s", "10 min", "2 h"."""
    try:
        seconds = max(0.0, float(seconds))
    except (TypeError, ValueError):
        seconds = 0.0
    if not math.isfinite(seconds):
        return "a long time"
    if seconds < 120:
        return f"{seconds:.0f} s"
    if seconds < 2 * 3600:
        return f"{round(seconds / 60)} min"
    return f"{round(seconds / 3600)} h"


def source_hold_message(data) -> str:
    """The notification for a ``source_hold`` event."""
    host = data.get("host") or data.get("source") or "A source"
    waiting = int(data.get("waiting") or 0)
    seconds = data.get("seconds") or 0
    chapters = f"{plural(waiting, 'chapter')} {verb(waiting, 'is', 'are')} waiting"
    if not data.get("stopped"):
        return (f"{host} asked to wait {wait_text(seconds)}. {chapters} and will "
                f"continue by {verb(waiting, 'itself', 'themselves')}.")
    if seconds > SOURCE_HOLD_MAX:
        return (f"{host} asked to wait {wait_text(seconds)}. {chapters}. "
                "After that, press Resume all on the Downloads page, or "
                "Download all again.")
    return (f"{host} keeps limiting requests. {chapters}. Press Resume all "
            "on the Downloads page, or Download all again, to try again.")


def admission_message(queued, *, already_queued=0, saved=0, not_queued=0,
                      selected=0, listed=0, not_listed=0, explicit=True,
                      again=0, retry_failed=False) -> str:
    """The one statement made after a request's chapters were admitted,
    from what really happened: ``queued`` admitted now (``again`` of them
    already saved, so downloaded again), ``already_queued`` already
    waiting or running, ``saved`` already downloaded and skipped (listed
    in the request's range), ``not_queued`` refused (offline, closing),
    ``not_listed`` failed records the source no longer lists."""
    extras = [text for n, text in (
        (already_queued, f"{already_queued} already in the queue"),
        (saved, f"{saved} already saved"),
        (not_queued, f"{not_queued} not queued")) if n]
    tail = (" " + ", ".join(extras) + ".") if extras else ""
    if retry_failed:
        if queued:
            head = f"Retrying {plural(queued, 'failed chapter')}."
        elif already_queued or not_queued:
            # There are failed chapters; none could be added now.
            head = "Nothing new to retry."
        else:
            head = "No failed chapters to retry."
        if not_listed:
            head += f" {not_listed} not listed by the source."
        return head + tail
    if not explicit:
        return f"Found {plural(selected, 'new chapter')}. Queued {queued}." + tail
    if queued:
        if again and again >= queued:
            return f"Queued {plural(queued, 'chapter')} to download again." + tail
        if again:
            return (f"Queued {plural(queued, 'chapter')}, {again} to download again."
                    + tail)
        return f"Queued {plural(queued, 'chapter')}." + tail
    if listed and saved >= listed and not already_queued and not not_queued:
        if listed == 1:
            return "The listed chapter is already saved."
        return f"All {listed} listed chapters are already saved."
    if extras:
        return "Nothing new to queue." + tail
    return "No chapters to download"


# Per download batch, failures that keep their own detailed notification;
# later ones are counted in the batch summary (details stay on the row and
# in the failed-chapter record).
BATCH_DETAILED_ERRORS = 5


def batch_summary(label, saved=0, partial=0, failed=0, unlisted_failures=0) -> str:
    """One line for a finished download batch: ``label`` is the manga's
    title or "N manga"; zero counts are left out."""
    parts = [text for n, text in (
        (saved, f"{saved} saved"), (partial, f"{partial} partial"),
        (failed, f"{failed} failed")) if n]
    line = f"{label}: " + ", ".join(parts)
    if unlisted_failures:
        line += (f" ({plural(unlisted_failures, 'failure')} without "
                 f"{verb(unlisted_failures, 'its', 'their')} own "
                 "notification; see the Downloads page or 'memanga failed')")
    return line


def _with_attempt(payload: Dict[str, Any], item) -> Dict[str, Any]:
    """``payload`` with the job's attempt id (``item["_seq"]``) when it has
    one. Every admission gets its own id; a chapter deferred and queued
    again keeps it; a new request after a cancel gets a new one. Ids only
    grow, so an event of an earlier attempt is told apart by value."""
    attempt = item.get("_seq") if isinstance(item, dict) else None
    if attempt is not None:
        payload["attempt"] = attempt
    return payload


_CLOSE_EXPLANATION = (
    "\n\nIf you close now, the downloads stop and the waiting list is not "
    "kept: nothing in it is downloaded later by itself. Chapters already "
    "saved stay saved. A chapter that is being saved right now is finished "
    "and recorded first. MeManga stays open until that is done. If it is "
    "also looking up chapters, that cannot be interrupted and can take a "
    "while.\n\nTo get the rest later, use Download all again.")


def close_downloads_text(counts) -> str:
    """The question asked when closing with download work (``counts`` as
    :meth:`BackgroundWorker.download_counts` returns them)."""
    running = int(counts.get("running") or 0)
    waiting = int(counts.get("waiting") or 0)
    held = int(counts.get("held") or 0)
    parts = []
    if running and waiting:
        parts.append(f"{plural(running, 'chapter')} {verb(running, 'is', 'are')} "
                     f"downloading and {waiting} {verb(waiting, 'is', 'are')} waiting.")
    elif running:
        parts.append(f"{plural(running, 'chapter')} {verb(running, 'is', 'are')} "
                     "downloading.")
    elif waiting:
        parts.append(f"{plural(waiting, 'chapter')} {verb(waiting, 'is', 'are')} "
                     "waiting to download.")
    if held and waiting:
        parts.append(f"{held} of the waiting ones {verb(held, 'is', 'are')} held "
                     "because a source asked to wait.")
    if counts.get("paused"):
        parts.append("Downloads are paused.")
    if counts.get("listing"):
        parts.append("A download request is still looking up its chapters.")
    return " ".join(parts) + _CLOSE_EXPLANATION


def closing_wait_text(downloads, other) -> str:
    """What the closing wait says while ``downloads`` chapters and
    ``other`` counted jobs are still ending."""
    lines = ["Finishing before MeManga closes…"]
    if downloads:
        lines.append(f"{plural(downloads, 'chapter')} {verb(downloads, 'is', 'are')} "
                     "stopping or being saved.")
    if other:
        lines.append(f"{plural(other, 'other task')} {verb(other, 'is', 'are')} finishing.")
    return "\n".join(lines) + (
        "\n\nA request already sent to a site cannot be interrupted; it "
        "ends when the site answers or the request times out. A chapter "
        "that is already being saved is finished and recorded. MeManga "
        "closes by itself when this is done.")


def _start_timer(delay: float, fn, *args) -> threading.Timer:
    """Run ``fn(*args)`` on a daemon timer thread after ``delay`` seconds."""
    timer = threading.Timer(delay, fn, args=args)
    timer.daemon = True
    timer.start()
    return timer


def download_source_domain(manga, chapter) -> str:
    """The domain a queued chapter will be downloaded from, as people read
    it: the chapter's own source (a backup chapter names its backup), else
    the manga's primary; lower case, without ``www.``; "" when unknown."""
    source = getattr(chapter, "source", None)
    if not source:
        from ..downloader.sources import _get_sources_from_manga
        sources = _get_sources_from_manga(manga) if isinstance(manga, dict) else []
        source = sources[0].get("source") if sources else ""
    source = str(source or "").strip().lower()
    return source[4:] if source.startswith("www.") else source


def download_source_key(manga, chapter) -> str:
    """The source a queued chapter will be downloaded from, as one key
    for every spelling of it (:func:`download_source_domain`). Domains
    served by one scraper share its key
    (:func:`~memanga.scrapers.scraper_key`), as they share its request
    spacing; an unknown domain keys by itself. An internal name, never
    shown: events give the domain beside it. No scraper is imported."""
    source = download_source_domain(manga, chapter)
    if not source:
        return "unknown"
    from ..scrapers import scraper_key
    return scraper_key(source) or source


def cover_request_headers(url: str) -> Dict[str, str]:
    """Headers for a cover fetch, with a Referer for CDNs known to
    require one and the client's own User-Agent where a browser's is
    refused."""
    headers = {"User-Agent": _cover_user_agent(url)}
    for marker, referer in _COVER_REFERERS:
        if marker in url:
            headers["Referer"] = referer
            break
    return headers


def read_cover(url: str,
               clock: Callable[[], float] = time.monotonic) -> Tuple[bytes, str]:
    """The body and Content-Type of a cover address; raises on refusal:
    an address that is not http or https, an error status, a body over
    COVER_MAX_BYTES, or a download that passes COVER_DEADLINE_S."""
    scheme = urlsplit(str(url)).scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"cover address scheme {scheme!r} is not fetched")
    start = clock()

    def in_time() -> None:
        if clock() - start > COVER_DEADLINE_S:
            raise TimeoutError("the cover download took too long")

    with requests.Session() as session:
        session.max_redirects = COVER_MAX_REDIRECTS
        resp = session.get(url, timeout=_COVER_TIMEOUT_S,
                           headers=cover_request_headers(url), stream=True)
        try:
            in_time()
            resp.raise_for_status()
            declared = str(resp.headers.get("Content-Length") or "").strip()
            if declared.isdigit() and int(declared) > COVER_MAX_BYTES:
                raise ValueError("the cover is too large")
            body = bytearray()
            for chunk in resp.iter_content(chunk_size=_COVER_CHUNK):
                body += chunk
                if len(body) > COVER_MAX_BYTES:
                    raise ValueError("the cover is too large")
                in_time()
            return bytes(body), resp.headers.get("Content-Type", "")
        finally:
            resp.close()


def _cover_user_agent(url: str) -> str:
    try:
        host = (urlsplit(str(url)).hostname or "").lower()
    except ValueError:
        host = ""
    if any(host == known or host.endswith("." + known) for known in _COVER_CLIENT_HOSTS):
        from ..scrapers.mangadex import USER_AGENT
        return USER_AGENT
    return _COVER_USER_AGENT


def check_failed_outright(payload) -> bool:
    """True when a ``check_complete`` payload checked nothing and
    reported at least one error (offline, no source, every check
    failed). Its errors already reached the user, so callers show no
    "No new chapters" / "All caught up" outcome and do not record a
    last check. A check with any result keeps the usual handling."""
    return not payload.get("results") and bool(payload.get("errors"))


def _record_source_health(state, outcomes) -> None:
    """Record how each source of a check answered (the ``sources`` of
    :func:`check_for_updates`'s ``report``), each under its own name."""
    for outcome in outcomes:
        if outcome["source"]:
            state.update_source_health(outcome["source"], outcome["ok"],
                                       error_msg=outcome["error"])


def _with_downloaded_in_range(selected, listed, from_chapter, title, state):
    """``selected`` plus the chapters of ``listed`` (the primary source's
    full list) that start at ``from_chapter`` and are recorded as
    downloaded: the selection of an explicit redownload. The bound is
    the one :func:`check_for_updates` applies to ``from_chapter``, so
    both halves cover the same range. Records are only read."""
    chosen = {ch.number for ch in selected}
    again = [
        ch for ch in listed
        if ch.numeric > from_chapter - 0.001
        and ch.number not in chosen
        and state.is_chapter_downloaded(title, ch.number)
    ]
    return sorted([*selected, *again])


def _in_range(chapter, from_chapter) -> bool:
    # The bound check_for_updates applies to ``from_chapter``.
    return chapter.numeric > from_chapter - 0.001


def _range_counts(listed, from_chapter, title, state, count_saved=True):
    """``listed``: primary chapters in the request's range (one per number;
    backup-only chapters are not in ``listed``). ``saved``: of those,
    recorded as downloaded now (left out of the selection already)."""
    in_range = {ch.number for ch in listed if _in_range(ch, from_chapter)}
    counts = {"listed": len(in_range)}
    if count_saved:
        saved = set(state.get_downloaded_chapters(title))
        counts["saved"] = len(in_range & saved)
    return counts


def _failed_listed(listed, title, state):
    """The listed chapters with a failed record (one per number, sorted),
    and how many failed records no source lists. Of two with the
    same number the first is taken: the primary source's come first."""
    failed = set(state.get_failed_chapters(title))
    chosen = {}
    for ch in listed:
        if ch.number in failed and ch.number not in chosen:
            chosen[ch.number] = ch
    return sorted(chosen.values()), len(failed - set(chosen))


class BackgroundWorker:
    """Runs download/check/search tasks in background threads."""

    def __init__(self, event_bus: EventBus):
        self._events = event_bus
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="memanga-worker")
        self._send_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="kindle-send")
        # Chapter downloads run on their own pool, sized for the highest
        # limit: a started chapter never waits for a thread, and checks,
        # searches and other work on `_pool` never wait for downloads.
        self._download_pool = ThreadPoolExecutor(
            max_workers=MAX_CONCURRENT_DOWNLOADS,
            thread_name_prefix="chapter-download",
        )
        self._download_queue: list = []
        # Chapters started (each holds a slot until its job ends) in
        # total and per source key; changed only under `_lock`.
        self._active_downloads: int = 0
        self._running_by_source: Dict[str, int] = {}
        # The started chapters themselves, by id(item), from the slot's
        # reservation until its release; changed only under `_lock`.
        self._started: Dict[int, dict] = {}
        # Sources held because they asked us to wait, by source key:
        # {"deadline": monotonic seconds (inf = stopped), "gen": int,
        #  "host": str, "seconds": float asked, "timer": Timer or None}.
        # Hold generations and consecutive hold counts outlive a hold.
        # All three are changed only under `_lock`.
        self._source_holds: Dict[str, Dict[str, Any]] = {}
        self._admission_seq = itertools.count()
        # The attempt id of each calling thread's last admission.
        self._admitted = threading.local()
        self._hold_gen: Dict[str, int] = {}
        self._hold_strikes: Dict[str, int] = {}
        self._max_concurrent_downloads = DEFAULT_CONCURRENT_DOWNLOADS
        self._paused: bool = False
        self._lock = threading.Lock()
        # One-way stop of all admission (stop_downloads, shutdown); it
        # decides under `_lock` wherever work would be admitted.
        self._shutdown = False
        # Counted `_pool` jobs that may write state or config, and of
        # those the pending "Download all" listings (see _submit_writer).
        self._writer_jobs = 0
        self._listings = 0
        # Bumped by cancel_all(): a listing started before it queues
        # nothing (its check_complete says ``cancelled``).
        self._listing_cancels = 0
        self._cancel_flags: Dict[str, threading.Event] = {}
        # Each call to search_manga() bumps _search_seq. Every event the
        # search task publishes carries that seq, and the UI drops
        # events whose seq doesn't match its current search. Without
        # this, results from "Oshi No Ko" would bleed into a
        # subsequent "One Piece" search because the old worker's
        # scrapers are still running.
        # One cancel slot and pool per channel: a search replaces only
        # its own channel's ("search" is the Search page's; the numbers
        # are shared, so a seq never means two searches).
        self._search_seq: int = 0
        self._search_cancel: Dict[str, threading.Event] = {}
        self._search_pool: Dict[str, ThreadPoolExecutor] = {}
        self._search_lock = threading.Lock()
        # Dedicated pool for chapter-count probes — separate from
        # the 3-slot shared pool so a busy download queue doesn't
        # block chips from appearing. Same bound as the CLI's
        # `memanga search` (issue #405).
        self._count_pool = ThreadPoolExecutor(
            max_workers=CHAPTER_COUNT_WORKERS,
            thread_name_prefix="chapter-count",
        )
        # Covers get their own small pool too: on the shared one a cover
        # waited behind running downloads and checks, so a new library
        # stayed on placeholders until the queue drained.
        self._cover_pool = ThreadPoolExecutor(
            max_workers=COVER_WORKERS, thread_name_prefix="cover-fetch",
        )
        # Optional NetworkMonitor — wired up by quick.launch after both
        # the worker and the monitor exist. When set, network-bound
        # entry points short-circuit (with a friendly event) instead
        # of timing out per-source against an unreachable host.
        self.network = None
        # The folder chapter downloads fetch their pages into (a "dl-*"
        # folder each); None: the system temp folder. Set by
        # use_work_root() once the folder's leftovers are listed.
        self._work_root: Optional[Path] = None

    def _is_offline(self) -> bool:
        """True only when we've actively confirmed we're offline.
        Defaults to optimistic (online) if no monitor is wired —
        keeps existing test setups working.
        """
        return self.network is not None and not self.network.is_online

    def shutdown(self):
        """Clean up the thread pool."""
        self._shutdown = True
        self._pool.shutdown(wait=False)
        self._send_pool.shutdown(wait=False)
        # Running chapters finish as before; nothing queued starts.
        self._download_pool.shutdown(wait=False)
        # No source reopens after this.
        with self._lock:
            for hold in self._source_holds.values():
                if hold.get("timer") is not None:
                    hold["timer"].cancel()
                hold["timer"] = None
        for pool in (self._count_pool, self._cover_pool):
            try:
                pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
        # Tear down every in-flight search so its threads don't outlive
        # the app and try to publish into a destroyed event bus.
        with self._search_lock:
            channels = set(self._search_cancel) | set(self._search_pool)
        for channel in channels:
            self.cancel_search(channel)

    def submit_task(self, fn):
        """Run a fire-and-forget callable on the shared worker pool.

        Use this for one-off background work (e.g. cover backfill) so
        callers don't have to reach into ``_pool`` directly. Counted as a
        job that may write (see :meth:`_submit_writer`): closing waits for
        it.

        Becomes a no-op after :meth:`shutdown` — guards against
        QTimer-driven callbacks firing during application close (and
        keeps tests that re-use a process across many windows clean).
        """
        return self._submit_writer(fn)

    def submit_waiting(self, fn):
        """Run ``fn`` on a daemon thread of its own; returns the thread, or
        None when refused (after the stop, or no thread can start).

        Only for work that waits for a person, such as an answer to a
        system window, and writes no state or config itself. It is not
        counted in :meth:`owned_jobs` and is not on a pool, so neither
        closing nor the exit of Python waits for it.
        """
        with self._lock:
            if self._shutdown:
                return None
            thread = threading.Thread(target=fn, name="memanga-waiting", daemon=True)
            try:
                thread.start()
            except RuntimeError:
                return None
        return thread

    def _submit_writer(self, fn, *args, listing=False, pool=None):
        """Run ``fn(*args)`` on ``pool`` (the shared one) as a job that may
        write state or config; returns its future, or None when refused.

        Counted under `_lock` from submission until the job has ended, in
        its own thread after everything it published (so closing can wait
        for it and then handle its events). Refused once downloads are
        stopped; a counted job that starts after the stop does nothing. A
        submission the pool refuses gives its count back. ``listing``
        marks a pending "Download all" listing; its start and its end are
        announced (``downloads_listing``).
        """
        with self._lock:
            if self._shutdown:
                return None
            self._writer_jobs += 1
            if listing:
                self._listings += 1
            try:
                future = (pool or self._pool).submit(self._run_writer, fn, args, listing)
            except RuntimeError:
                self._writer_jobs -= 1
                if listing:
                    self._listings -= 1
                return None
        if listing:
            self._listing_changed()
        return future

    def _run_writer(self, fn, args, listing):
        try:
            with self._lock:
                stopped = self._shutdown
            if not stopped:
                return fn(*args)
            return None
        finally:
            with self._lock:
                self._writer_jobs -= 1
                if listing:
                    self._listings -= 1
            if listing:
                self._listing_changed()

    def _listing_changed(self) -> None:
        """Announces the count of pending "Download all" listings after it
        changed. A listing is live work (Downloads offers "Cancel all"), and
        no other event comes while it lists. Published after the count
        changed, so a reader sees the new count; nothing once stopped."""
        with self._lock:
            if self._shutdown:
                return
            count = self._listings
        self._events.publish("downloads_listing", {"listing": count})

    def use_work_root(self, root):
        """Fetch chapter pages into ``root`` (the library's work folder in
        the cache) from now on, and remove the ``dl-*`` folders an earlier
        run left there (a run killed mid-download). Once per run, on the
        shared pool: the folder is listed first and only then given to new
        downloads, so no folder of this run is ever in that listing; a
        chapter that starts before uses the system temp folder. Only real
        folders are removed, never links; errors are ignored. Returns the
        job's future, or None when it was refused (closing)."""
        return self._safe_submit(self._sweep_work_root, Path(root))

    def _sweep_work_root(self, root: Path) -> None:
        from ..downloader.chapter import WORK_PREFIX

        try:
            root.mkdir(parents=True, exist_ok=True)
            names = sorted(n for n in os.listdir(root) if n.startswith(WORK_PREFIX))
        except OSError as e:
            logger.warning("Download work folder not usable, using the temp folder: %s", e)
            return
        self._work_root = root
        removed = 0
        for name in names:
            path = root / name
            try:
                if not stat.S_ISDIR(os.lstat(path).st_mode):
                    continue
            except OSError:
                continue
            shutil.rmtree(path, ignore_errors=True)
            removed += 1
        if removed:
            logger.info("Removed %d download work folder(s) left by an earlier run", removed)

    def _safe_submit(self, fn, *args, **kwargs):
        """Internal pool.submit wrapper that becomes a no-op after
        shutdown instead of raising ``RuntimeError``."""
        if getattr(self, "_shutdown", False):
            return None
        try:
            return self._pool.submit(fn, *args, **kwargs)
        except RuntimeError:
            return None

    # ------------------------------------------------------------------
    # Cover fetching
    # ------------------------------------------------------------------

    def fetch_cover(self, url: str, size=(180, 230), cache=None):
        """Download a cover image in the background and save the raw
        bytes to the cover cache. The GUI promotes them to QPixmap
        lazily, on the main thread, when a card actually paints."""
        # Skip silently when offline — covers are best-effort and we
        # don't want the cover backfill to flood the network as soon
        # as the user opens the library while their wifi is down.
        # When they come back online, the next library refresh kicks
        # off another round.
        if self._is_offline():
            if cache:
                cache.mark_failed(url)
            self._events.publish("cover_loaded", {"url": url, "error": True,
                                                    "offline": True})
            return None

        def _task():
            try:
                body, ctype = read_cover(url)
                if not looks_like_image(body, ctype):
                    raise ValueError("response body is not an image")
                if cache:
                    cache.save_to_disk(url, body)
            except Exception:
                if cache:
                    cache.mark_failed(url)
                self._events.publish("cover_loaded", {"url": url, "error": True})

        if getattr(self, "_shutdown", False):
            return None
        try:
            return self._cover_pool.submit(_task)
        except RuntimeError:
            return None  # pool already shut down

    # ------------------------------------------------------------------
    # Chapter checking
    # ------------------------------------------------------------------

    def check_updates(self, manga_list: list, state, config,
                      force: bool = False, queue_all: bool = False,
                      request_id=None, from_chapter: Optional[float] = None,
                      redownload: bool = False, only_failed: bool = False):
        """Check for new chapters across a list of manga.

        The library-wide sweep only checks manga whose status is
        ``reading`` — there's no point polling something that is on hold,
        dropped or completed. Explicit per-manga actions (the Detail
        page's "Check updates" button, a context-menu check, a download
        request) pass ``force=True`` so the requested manga is always
        checked regardless of its status.

        ``queue_all`` marks the check as an explicit download request
        ("Download All" / "Download from chapter"). It is echoed on the
        ``check_complete`` event so the Downloads page queues the resolved
        chapters for every manga regardless of mode — manual-mode manga
        are otherwise only surfaced, never auto-queued.

        ``from_chapter`` is the request's own inclusive start, passed to
        :func:`check_for_updates` as `memanga check --from`/`--all` do
        (0 selects every chapter, chapter 0 and unnumbered labels
        included). It is fixed when the request is made, so the stored
        last-chapter cursor is neither read nor written for it, and a
        download that finishes before this check runs cannot narrow it.
        Without it the check is the ordinary incremental one.

        ``redownload`` (only with ``from_chapter``) also selects the
        chapters in range that are recorded as downloaded, once the
        source has listed them. Their records are left alone: a chapter
        only replaces its saved copy and records when it downloads again.
        It is echoed on ``check_complete`` so the Downloads page queues
        those chapters instead of skipping them.

        ``only_failed`` ("Retry failed") lists each manga's whole range
        once and selects exactly the listed chapters that have a failed
        record, whether or not an older copy is recorded as downloaded,
        and whatever the cursor says. Records are only read; the download
        clears a record when it saves the chapter. Each result carries
        ``not_listed``: failed records the source no longer lists (kept).
        ``retry_failed`` is echoed on ``check_complete``.

        An explicit range request's results also carry ``listed`` (primary
        chapters in its range) and ``saved`` (of those, recorded as
        downloaded when listed), so the page can say what it skipped:
        the selection alone has already left saved chapters out.

        ``check_complete`` also carries ``errors``: how many
        ``check_error`` events this check published. See
        :func:`check_failed_outright`.
        """
        if only_failed:
            from_chapter = 0.0
            redownload = False
        # A redownload is a range request; it means nothing without one.
        redownload = bool(redownload) and from_chapter is not None

        def _complete_payload(results, **extra):
            payload = {"results": results, **extra}
            if request_id is not None:
                payload["request_id"] = request_id
            return payload

        def _error_payload(title, error):
            # Issue #107: errors carry the caller's request_id too, so a
            # correlated background check (the reader prefetch fallback)
            # can be kept out of the user-facing error surfaces while
            # ordinary checks keep their notifications/toasts.
            payload = {"title": title, "error": error}
            if request_id is not None:
                payload["request_id"] = request_id
            return payload

        def _progress_payload(current, total, title):
            payload = {"current": current, "total": total, "title": title}
            if request_id is not None:
                payload["request_id"] = request_id
            return payload

        if self._shutdown:
            # Closing: no check starts, and nothing is published.
            return
        # Short-circuit when we know we're offline. Every per-manga
        # check_for_updates() would otherwise burn 30 s × 3 retries
        # against an unreachable host.
        if self._is_offline():
            self._events.publish("check_error", _error_payload(
                "Offline", "Can't check for updates while offline."))
            self._events.publish("check_complete", _complete_payload(
                [], errors=1, queue_all=queue_all, retry_failed=only_failed))
            return
        for m in manga_list:
            logger.debug("  '%s' source=%s status=%s", m.get('title'),
                         m.get('source', ''), m.get('status', 'reading'))

        listing = bool(queue_all and request_id is None)
        generation = self._listing_cancels

        def _cancelled() -> bool:
            # "Cancel all" came after this download request was made.
            return listing and self._listing_cancels != generation

        def _task():
            try:
                from ..downloader import DownloaderError, check_for_updates
                from ..downloader.sources import _get_sources_from_manga, manga_has_source
            except Exception as e:
                logger.exception("Failed to import downloader: %s", e)
                self._events.publish(
                    "check_error", _error_payload("Import Error", str(e)))
                self._events.publish("check_complete",
                                     _complete_payload([], errors=1))
                return

            def _checked(manga):
                # The same two tests as the skips below: the counter counts
                # only the series that are really checked.
                return ((force or manga.get("status", "reading") == "reading")
                        and manga_has_source(manga))

            total = sum(1 for manga in manga_list if _checked(manga))
            position = 0
            logger.info("Checking %d manga for updates", total)
            results = []
            errors = 0
            for manga in manga_list:
                if self._shutdown:
                    # Closing: stop at the next manga, publish nothing.
                    return
                if _cancelled():
                    break
                status = manga.get("status", "reading")
                if not force and status != "reading":
                    logger.debug("Skipping '%s' — status=%s", manga.get('title'), status)
                    continue
                title = manga.get("title", "")
                # Saved without a source: the sweep passes over it, and an
                # explicit check reports it once instead of a traceback.
                if not manga_has_source(manga):
                    logger.debug("Skipping '%s' — no source", title)
                    if force:
                        self._events.publish("check_error", _error_payload(
                            title, "No source set. Add one with Edit on the "
                                   "manga's page."))
                        errors += 1
                    continue
                position += 1
                logger.info("Checking '%s' (%d/%d)", title, position, total)
                self._events.publish(
                    "check_progress",
                    _progress_payload(position, total, title),
                )

                # Filled by the check: how each source answered.
                report = {}
                try:
                    new_chapters, all_chapters = check_for_updates(
                        manga, state, return_all=True, report=report,
                        from_chapter=from_chapter, read_elsewhere=request_id is not None,
                        no_wait=state.get_failed_chapters(title) if only_failed else (),
                    )
                    counts = {}
                    if only_failed:
                        new_chapters, counts["not_listed"] = _failed_listed(
                            [*all_chapters, *new_chapters], title, state)
                    elif redownload:
                        new_chapters = _with_downloaded_in_range(
                            new_chapters, all_chapters, from_chapter,
                            title, state,
                        )
                    if from_chapter is not None:
                        counts.update(_range_counts(
                            all_chapters, from_chapter, title, state,
                            count_saved=not (redownload or only_failed)))
                    logger.info(
                        "'%s': %d new chapter(s) (total %d available on primary)",
                        title, len(new_chapters), len(all_chapters),
                    )
                    # Always include the result so the GUI can cache the full
                    # chapter list (used by Detail page for Read/Download UI).
                    # Empty `chapters` is fine — auto-queue will simply skip.
                    results.append({
                        "manga": manga,
                        "chapters": new_chapters,
                        "all_chapters": all_chapters,
                        "only_on_backup": report.get("only_on_backup", []),
                        **counts,
                    })
                    _record_source_health(state, report.get("sources", ()))
                except Exception as e:
                    if isinstance(e, DownloaderError):
                        # Handled: each source's answer is already logged
                        # and the user is told; no traceback.
                        logger.error("Check failed for '%s': %s", title, e)
                    else:
                        logger.exception("Check failed for '%s': %s", title, e)
                    # A check that ended before it tried a source blames
                    # every source the series has.
                    _record_source_health(state, report.get("sources") or [
                        {"source": source["source"], "ok": False, "error": str(e)}
                        for source in _get_sources_from_manga(manga)])
                    self._events.publish(
                        "check_error", _error_payload(title, str(e)))
                    errors += 1
            logger.info("Check done: %d manga checked", len(results))
            if self._shutdown:
                return
            extra = {"cancelled": True} if _cancelled() else {}
            self._events.publish(
                "check_complete",
                _complete_payload(results, queue_all=queue_all,
                                  redownload=redownload,
                                  retry_failed=only_failed, errors=errors, **extra),
            )

        # A user's download request that is still listing is pending work:
        # closing asks about it and waits for it.
        self._submit_writer(_task, listing=listing)

    # ------------------------------------------------------------------
    # Downloading
    # ------------------------------------------------------------------

    def download_chapter(self, manga, chapter, output_dir, output_format, state,
                         kindle_cfg: Optional[EmailSettings] = None,
                         naming_template=None,
                         post_processing=None, allow_partial=False,
                         partial_threshold=0.0, delete_after_send=False,
                         explicit=False,
                         app_password: Optional[Callable[[], Optional[str]]] = None):
        """Queue a chapter download.

        ``explicit`` marks a request the user made for this chapter
        (Download all / from chapter, a Detail-page chapter button). Only
        such a request reopens a source stopped because it kept asking us
        to wait; background checks and the reader prefetch leave it
        stopped. A finite hold and the host's own request to wait are
        never lifted here.

        ``allow_partial``/``partial_threshold`` carry the partial-chapter
        tolerance settings (issue #86) from config through to the
        downloader. Off by default so behavior is unchanged unless the
        caller opts in. ``kindle_cfg`` (from
        :func:`~memanga.email_settings.kindle_delivery_settings`) sends
        the chapter to Kindle; None keeps it local. ``delete_after_send``
        removes the local file once it has been sent. ``app_password``,
        when given, is called on the download thread when the chapter is
        sent and replaces ``kindle_cfg.app_password``; the
        ``AppPasswordUnread`` it raises is that chapter's Kindle error.

        ``state`` receives the chapter's records (downloaded, partial,
        failed) before the matching event is published.
        """
        task_id = f"{manga['title']}:{chapter.number}"
        self._admitted.attempt = None
        # Issue #107: drop duplicate requests for a chapter that is
        # already active or queued (its cancel flag stays registered
        # until the job finishes). The reader prefetch, a Detail-page
        # click and quick chapter changes could otherwise race the same
        # title:chapter task id into the queue twice.
        # Refuse to enqueue while offline — the request would just
        # block a worker slot until per-source retries time out.
        # Surfacing `download_error` lets the Downloads page + Toast
        # show the user a clean reason.
        if self._shutdown:
            # Closing: nothing is admitted, and nothing is published.
            return None
        if self._is_offline():
            self._events.publish("download_error", {
                "task_id": task_id,
                "title": manga.get("title", ""),
                "chapter": getattr(chapter, "number", ""),
                "error": "Offline — connect to the internet and try again.",
                "offline": True,
            })
            return
        # Resolved before taking the lock: the first lookup reads the
        # scraper registry.
        source_key = download_source_key(manga, chapter)
        with self._lock:
            # Check and register under the same lock: reader windows and
            # Detail-page actions can enqueue from separate GUI callbacks,
            # and a check outside the lock leaves a duplicate race.
            existing = self._cancel_flags.get(task_id)
            if existing is not None and not existing.is_set():
                # A duplicate. Asking again, explicitly, for a chapter
                # waiting on a stopped source is asking to try it again.
                to_start = (self._resume_stopped_for_locked(task_id)
                            if explicit else [])
                duplicate = True
            else:
                duplicate = False
        if duplicate:
            self._start_downloads(to_start)
            return None
        with self._lock:
            # Checked again: registration must happen under the same
            # lock as the duplicate check, and as the stop.
            if self._shutdown:
                return None
            existing = self._cancel_flags.get(task_id)
            if existing is not None and not existing.is_set():
                return None
            cancel = threading.Event()
            self._cancel_flags[task_id] = cancel
            item = {
                "task_id": task_id,
                "manga": manga,
                "chapter": chapter,
                "output_dir": output_dir,
                "output_format": output_format,
                "state": state,
                "kindle_cfg": kindle_cfg,
                "naming_template": naming_template,
                "post_processing": post_processing,
                "cancel": cancel,
                "allow_partial": allow_partial,
                "partial_threshold": partial_threshold,
                "delete_after_send": delete_after_send,
                "app_password": app_password,
                "source_key": source_key,
                # Admission order: a deferred chapter goes back in it.
                # Also the attempt id on this job's events.
                "_seq": next(self._admission_seq),
            }
            self._admitted.attempt = (task_id, item["_seq"])
            # One path starts chapters: the new one joins the queue and
            # starts now only if it is first in line for a free slot of
            # its source (never ahead of an older chapter of it).
            self._download_queue.append(item)
            if explicit:
                # A new chapter the user asked for reopens a stopped
                # source, as asking again for a queued one does. If the
                # host's wait still runs, the chapter is refused locally
                # and held again with a new message: never a silent wait.
                self._reopen_stopped_locked(source_key)
            to_start = self._take_startable_locked()
            if not any(started is item for started in to_start):
                # Paused, at the limit, or its source is busy. Published
                # under the lock so it always precedes the job's start.
                self._events.publish("download_queued", _with_attempt({
                    "task_id": task_id,
                    "title": manga["title"],
                    "chapter": chapter.number,
                    "source": source_key,
                    "domain": download_source_domain(manga, chapter),
                }, item))
        self._start_downloads(to_start)
        return task_id

    def last_admitted_attempt(self, task_id: Optional[str] = None) -> Optional[int]:
        """The attempt id of this thread's last ``download_chapter`` call,
        or None when that call admitted nothing (duplicate, offline, shut
        down) or, with ``task_id``, admitted another chapter. Read right
        after the call it belongs to."""
        admitted = getattr(self._admitted, "attempt", None)
        if admitted is None:
            return None
        admitted_id, attempt = admitted
        if task_id is not None and admitted_id != task_id:
            return None
        return attempt

    def cancel_download(self, task_id: str):
        """Cancel a download. A queued one (held sources included, whose
        chapters may not start for a long time) leaves the queue at once
        with ``download_cancelled``; a running one is signalled and
        publishes it when it stops."""
        with self._lock:
            cancel = self._cancel_flags.get(task_id)
            if cancel is None:
                return
            cancel.set()
            for index, queued in enumerate(self._download_queue):
                if queued["task_id"] == task_id and queued["cancel"] is cancel:
                    del self._download_queue[index]
                    del self._cancel_flags[task_id]
                    self._events.publish("download_cancelled", _with_attempt(
                        {"task_id": task_id}, queued))
                    self._drop_idle_holds_locked()
                    break

    def cancel_all(self):
        """Cancel every queued and running download at once; returns
        ``(queued_ids, running_ids)``.

        Under one lock: queued chapters leave the queue with their cancel
        flags dropped (they never run) and get ``download_cancelled`` here;
        running ones are signalled and publish it themselves when they
        stop, so no chapter gets two. A source with nothing left queued or
        running loses its hold. The hosts' own requests to wait are kept.
        A "Download all" still listing its chapters stops at its next
        series, and its ``check_complete`` says ``cancelled``: it queues
        nothing.
        """
        with self._lock:
            self._listing_cancels += 1
            return self._cancel_all_locked(publish=True)

    def _cancel_all_locked(self, publish):
        """The body of :meth:`cancel_all` (caller holds `_lock`); with
        ``publish`` false, queued chapters leave without any event."""
        queued_ids = []
        queued_items = list(self._download_queue)
        for item in self._download_queue:
            task_id = item["task_id"]
            item["cancel"].set()
            if self._cancel_flags.get(task_id) is item["cancel"]:
                del self._cancel_flags[task_id]
            queued_ids.append(task_id)
        self._download_queue.clear()
        # What is left registered is running (or already cancelled).
        running_ids = [task_id for task_id, flag in self._cancel_flags.items()
                       if not flag.is_set()]
        for task_id in running_ids:
            self._cancel_flags[task_id].set()
        self._drop_idle_holds_locked()
        if publish:
            for item in queued_items:
                self._events.publish("download_cancelled", _with_attempt(
                    {"task_id": item["task_id"]}, item))
        return queued_ids, running_ids

    def stop_downloads(self):
        """Stop for closing; returns ``(queued_ids, running_ids)``.

        In one `_lock` hold: admission ends for good (no chapter starts or
        goes back to the queue, no counted job starts its work), every
        hold timer is cancelled, the waiting list is dropped without any
        event (nothing is kept or reported for it), and running chapters
        are signalled. Running jobs end on their own; :meth:`owned_jobs`
        tells when. Safe to call again.
        """
        with self._lock:
            self._shutdown = True
            for hold in self._source_holds.values():
                if hold.get("timer") is not None:
                    hold["timer"].cancel()
                hold["timer"] = None
            return self._cancel_all_locked(publish=False)

    def owned_jobs(self):
        """``(downloads, other)``: chapters holding a slot, and counted jobs
        that may write state or config, not yet ended."""
        with self._lock:
            return self._active_downloads, self._writer_jobs

    def download_counts(self) -> Dict[str, Any]:
        """Download work now: ``running`` chapters, ``waiting`` queued ones
        (``held`` of them wait on a source's request to wait), ``paused``,
        and pending ``listing`` requests; ``stopped`` once nothing is
        admitted any more (:meth:`stop_downloads` or :meth:`shutdown`), so
        none of it can go on. Reads only: an expired hold is neither
        counted nor dropped."""
        now = _monotonic()
        with self._lock:
            held_keys = {key for key, hold in self._source_holds.items()
                         if hold["deadline"] > now}
            return {
                "running": self._active_downloads,
                "waiting": len(self._download_queue),
                "held": sum(1 for queued in self._download_queue
                            if queued.get("source_key") in held_keys),
                "paused": self._paused,
                "listing": self._listings,
                "stopped": self._shutdown,
            }

    def is_pending(self, task_id: str) -> bool:
        """Whether ``task_id`` is queued or running and not cancelled."""
        with self._lock:
            flag = self._cancel_flags.get(task_id)
            return flag is not None and not flag.is_set()

    def has_unfinished_downloads(self, title: str) -> bool:
        """Whether a chapter of the series ``title`` is queued, or was
        started and its job has not returned yet. A cancelled running
        chapter counts until its job returns; a cancelled queued one has
        left the queue and does not."""
        with self._lock:
            return any((item.get("manga") or {}).get("title") == title
                       for item in (*self._download_queue,
                                    *self._started.values()))

    def pending_download_ids(self, title: str) -> List[str]:
        """Task ids of the queued and running chapters of the series
        ``title`` that are not cancelled. The item's own series title
        decides, never the text of the task id."""
        with self._lock:
            return [item["task_id"]
                    for item in (*self._download_queue, *self._started.values())
                    if (item.get("manga") or {}).get("title") == title
                    and not item["cancel"].is_set()
                    and self._cancel_flags.get(item["task_id"]) is item["cancel"]]

    def send_pending(self, manga, chapter_number, state,
                     kindle_cfg: Optional[EmailSettings],
                     delete_after_send=False,
                     app_password: Optional[Callable[[], Optional[str]]] = None):
        """Send a saved chapter whose Kindle delivery failed again
        (issue #360).

        Runs :meth:`ChapterPipeline.redeliver`, the step behind `memanga
        send --pending`: the undelivered record is cleared once the
        chapter is sent and kept when it fails again, and
        ``delete_after_send`` only removes a file that was sent. Publishes
        ``kindle_sent`` or ``kindle_error`` like a download, then
        ``kindle_resend_done`` with ``sent``. ``app_password`` is as in
        :meth:`download_chapter`: called on the worker thread when the
        chapter is sent.
        """
        title = manga["title"]
        number = str(chapter_number)
        task_id = f"{title}:{number}"
        if self._shutdown:
            return None
        if self._is_offline():
            self._events.publish("kindle_error", {
                "task_id": task_id, "title": title, "chapter": number,
                "error": "Offline — connect to the internet and try again.",
            })
            self._events.publish("kindle_resend_done", {
                "task_id": task_id, "title": title, "chapter": number,
                "sent": False,
            })
            return None
        return self._submit_writer(self._run_send_pending, manga, number,
                                   state, kindle_cfg, delete_after_send,
                                   app_password, pool=self._send_pool)

    def _run_send_pending(self, manga, number, state, kindle_cfg,
                          delete_after_send, app_password=None):
        title = manga["title"]
        task_id = f"{title}:{number}"
        sent = False
        try:
            from .. import emailer
            from ..chapter_pipeline import (
                ChapterPipeline,
                DeliveryStatus,
                PipelineOptions,
            )
            from ..chapters import Chapter
            from .download_events import GuiChapterReporter

            options = PipelineOptions(
                # Nothing is downloaded: the recorded file is sent.
                download_dir=Path(),
                output_format="",
                delivery_mode="email" if kindle_cfg is not None else "local",
                email=kindle_cfg or EmailSettings(),
                delete_after_send=delete_after_send,
            )
            pipeline = ChapterPipeline(
                options=options,
                state=state,
                reporter=GuiChapterReporter(
                    self._events, task_id, manga, Chapter(number=number),
                    threading.Event(), delete_after_send=delete_after_send,
                ),
                send=emailer.send_to_kindle,
                app_password=app_password or (lambda: options.email.app_password),
            )
            sent = pipeline.redeliver(title, number, manga) is DeliveryStatus.SENT
        except Exception as e:
            logger.exception("Resending %s Ch.%s to Kindle failed: %s",
                             title, number, e)
            self._events.publish("kindle_error", {
                "task_id": task_id, "title": title, "chapter": number,
                "error": str(e),
            })
        finally:
            self._events.publish("kindle_resend_done", {
                "task_id": task_id, "title": title, "chapter": number,
                "sent": sent,
            })

    def _run_download(self, item):
        """Run one started chapter, then give back exactly its own slot
        and refill from the queue, however the job ended."""
        try:
            if item["cancel"].is_set():
                # Cancelled (or stopped for closing) after its slot was
                # reserved and before it began: nothing runs, no request.
                self._events.publish("download_cancelled", _with_attempt(
                    {"task_id": item["task_id"]}, item))
                return
            self._download(item)
        except Exception as e:
            # Failed before the pipeline ran (e.g. building its options):
            # still end the job visibly.
            logger.exception("Download job failed: %s", item.get("task_id"))
            self._events.publish("download_error", _with_attempt({
                "task_id": item.get("task_id"), "error": str(e),
                "title": (item.get("manga") or {}).get("title", ""),
                "chapter": getattr(item.get("chapter"), "number", "?"),
            }, item))
        finally:
            self._release_download(item)
            self._fill_download_slots()

    def _download(self, item):
        """Execute a single download task through the shared chapter
        pipeline (issue #295), so recovery, delivery and state records
        match `memanga check` and `failed retry`."""
        try:
            from .. import downloader, emailer
            from ..chapter_pipeline import (
                ChapterPipeline,
                PipelineOptions,
                chapter_source,
            )
            from ..downloader.errors import SourceUnavailableError
            from .download_events import (
                GuiChapterReporter,
                download_complete_payload,
                download_error_payload,
            )
        except Exception as e:
            logger.exception("Failed to import downloader: %s", e)
            self._events.publish("download_error", _with_attempt({
                "task_id": item["task_id"], "error": f"Import error: {e}",
                "title": item["manga"]["title"], "chapter": "?",
            }, item))
            # `_run_download` releases the slot this job held.
            return
        task_id = item["task_id"]
        manga = item["manga"]
        chapter = item["chapter"]

        logger.info("Downloading %s Ch.%s", manga['title'], chapter.number)
        logger.debug("Output: %s format=%s", item['output_dir'], item['output_format'])

        # Kindle delivery is opted into per job: the page passes a
        # kindle_cfg only when email delivery applies to this manga.
        kindle_cfg = item.get("kindle_cfg")
        options = PipelineOptions(
            download_dir=Path(item["output_dir"]),
            output_format=item["output_format"],
            post_processing=item.get("post_processing"),
            allow_partial=item.get("allow_partial", False),
            partial_threshold=item.get("partial_threshold", 0.0),
            delivery_mode="email" if kindle_cfg is not None else "local",
            email=kindle_cfg or EmailSettings(),
            delete_after_send=item.get("delete_after_send", False),
            naming_template=item.get("naming_template"),
        )
        # Collaborators are looked up when the job runs, not bound at
        # import, so they can be replaced on their own modules.
        download = downloader.download_chapter
        work_root = self._work_root
        if work_root is not None:
            # The pages go to the library's work folder in the cache.
            download = functools.partial(download, work_root=work_root)
        pipeline = ChapterPipeline(
            options=options,
            state=item["state"],
            reporter=GuiChapterReporter(
                self._events, task_id, manga, chapter, item["cancel"],
                delete_after_send=options.delete_after_send,
                attempt=item.get("_seq"),
            ),
            download=download,
            find_backup=downloader._find_chapter_on_backup,
            send=emailer.send_to_kindle,
            # Read on this thread, only when the chapter is sent.
            app_password=item.get("app_password")
            or (lambda: options.email.app_password),
            cancel_event=item["cancel"],
        )

        try:
            outcome = pipeline.process(manga, chapter)
        except InterruptedError:
            self._events.publish("download_cancelled", _with_attempt(
                {"task_id": task_id}, item))
        except SourceUnavailableError as e:
            # The source asked us to wait: nothing was recorded, and
            # `_release_download` puts the chapter back in the queue and
            # holds its source.
            logger.info("Deferred %s Ch.%s: %s", manga['title'],
                        chapter.number, e)
            item["_deferred"] = e
        except Exception as e:
            # Not a download failure the pipeline knows how to record
            # (those come back as a FAILED outcome): keep a record anyway
            # so the chapter shows up as failed and can be retried.
            logger.exception("Download failed: %s Ch.%s: %s",
                             manga['title'], chapter.number, e)
            state = item.get("state")
            if state is not None:
                try:
                    state.add_failed_chapter(
                        manga["title"],
                        chapter.number,
                        chapter_source(manga, chapter),
                        str(e),
                    )
                except Exception:
                    logger.exception("Could not record the failed chapter")
            self._events.publish("download_error", _with_attempt({
                "task_id": task_id, "error": str(e),
                "title": manga["title"], "chapter": chapter.number,
            }, item))
        else:
            if outcome.saved:
                item["_saved"] = True
                self._events.publish(
                    "download_complete", _with_attempt(
                        download_complete_payload(task_id, manga, outcome),
                        item),
                )
            else:
                self._events.publish(
                    "download_error", _with_attempt(
                        download_error_payload(task_id, manga, outcome),
                        item),
                )

    def _take_startable_locked(self) -> list:
        """Reserve a slot for every queued chapter that may start now and
        take it off the queue; the caller holds ``_lock`` and submits
        the returned items with :meth:`_start_downloads` after releasing
        it. The only place a slot is reserved.

        Walks the queue in order: a chapter starts while fewer than
        ``_max_concurrent_downloads`` run in total and fewer than
        ``DOWNLOADS_PER_SOURCE`` run from its source. A chapter of a busy
        source stays queued without holding back later chapters of
        other sources; chapters of one source start in queue order. A
        held source's chapters wait the same way.
        Nothing starts while paused or after shutdown.
        """
        if self._paused or getattr(self, "_shutdown", False):
            return []
        now = _monotonic()
        to_start = []
        index = 0
        while (index < len(self._download_queue)
               and self._active_downloads < self._max_concurrent_downloads):
            item = self._download_queue[index]
            key = item.get("source_key")
            if not key:
                key = item["source_key"] = download_source_key(
                    item.get("manga"), item.get("chapter"))
            if (self._running_by_source.get(key, 0) >= DOWNLOADS_PER_SOURCE
                    or self._source_held_locked(key, now)):
                index += 1
                continue
            del self._download_queue[index]
            item["_reserved"] = True
            self._started[id(item)] = item
            # Which hold epoch of its source this job started in.
            item["_hold_gen"] = self._hold_gen.get(key, 0)
            self._active_downloads += 1
            self._running_by_source[key] = self._running_by_source.get(key, 0) + 1
            to_start.append(item)
        return to_start

    def _start_downloads(self, items):
        """Submit reserved chapters (outside ``_lock``). One the pool
        refuses (shut down) gives its reservation back."""
        for item in items:
            try:
                future = self._download_pool.submit(self._run_download, item)
            except RuntimeError:
                future = None
            if future is None:
                logger.debug("Not started (shutting down): %s", item["task_id"])
                self._release_download(item)

    def _release_download(self, item):
        """Give back the slot and source count ``item`` reserved, once,
        and drop its cancel flag unless a newer request for the same
        chapter has already registered its own.

        A chapter deferred because its source asked us to wait goes back
        in the queue, ahead of its source's other queued chapters, with
        its cancel flag, and its source is held. If it was cancelled
        meanwhile (or the worker is shutting down) it ends as cancelled.
        Publishes ``download_settled`` when the job is over (not when the
        chapter went back to the queue).
        """
        with self._lock:
            if not item.get("_reserved"):
                return
            item["_reserved"] = False
            self._started.pop(id(item), None)
            self._active_downloads = max(0, self._active_downloads - 1)
            key = item.get("source_key") or "unknown"
            running = self._running_by_source.get(key, 0) - 1
            if running > 0:
                self._running_by_source[key] = running
            else:
                self._running_by_source.pop(key, None)
            task_id = item["task_id"]
            own_flag = self._cancel_flags.get(task_id) is item["cancel"]
            deferred = item.pop("_deferred", None)
            if item.pop("_saved", False) and (
                    item.get("_hold_gen", 0) == self._hold_gen.get(key, 0)):
                # Saved since the source's last hold began: no longer a
                # run of holds. A job that started before it proves nothing.
                self._hold_strikes.pop(key, None)
            if (deferred is not None and own_flag
                    and not item["cancel"].is_set()
                    and not getattr(self, "_shutdown", False)):
                # Back in admission order among its source's chapters.
                seq = item.get("_seq", -1)
                position = next(
                    (i for i, queued in enumerate(self._download_queue)
                     if queued.get("source_key") == key
                     and queued.get("_seq", math.inf) > seq),
                    len(self._download_queue))
                self._download_queue.insert(position, item)
                self._events.publish("download_queued", _with_attempt({
                    "task_id": task_id,
                    "title": item["manga"]["title"],
                    "chapter": item["chapter"].number,
                    "source": key,
                    "domain": download_source_domain(item["manga"], item["chapter"]),
                }, item))
                self._hold_source_locked(key, item, deferred)
                return
            if own_flag:
                del self._cancel_flags[task_id]
            if deferred is not None and own_flag:
                self._events.publish("download_cancelled", _with_attempt(
                    {"task_id": task_id}, item))
            # The last chapter of a held source has left (saved, failed or
            # cancelled): nothing is waiting on its hold any more.
            self._drop_idle_holds_locked()
            # Last event of the job: when it is handled, the slot is back.
            self._events.publish("download_settled", _with_attempt({
                "task_id": task_id,
                "title": (item.get("manga") or {}).get("title", ""),
            }, item))

    # ── Source holds ─────────────────────────────────────────────────

    def _source_held_locked(self, key, now) -> bool:
        """Whether ``key``'s chapters must wait; an expired hold is dropped."""
        hold = self._source_holds.get(key)
        if hold is None:
            return False
        if hold["deadline"] > now:
            return True
        self._clear_hold_locked(key, keep_strikes=True)
        return False

    def _clear_hold_locked(self, key, keep_strikes=False):
        hold = self._source_holds.pop(key, None)
        if hold is not None and hold.get("timer") is not None:
            hold["timer"].cancel()
        if not keep_strikes:
            self._hold_strikes.pop(key, None)

    def _waiting_count_locked(self, key) -> int:
        """Chapters of ``key`` not yet done: queued, and still running
        (those either finish or come back to wait)."""
        return (sum(1 for queued in self._download_queue
                    if queued.get("source_key") == key)
                + self._running_by_source.get(key, 0))

    def _hold_source_locked(self, key, item, error):
        """Hold ``key`` after ``item`` was deferred with ``error`` (caller
        holds ``_lock``).

        Deferrals during one hold, and those of jobs that started before
        it, belong to it: they only extend its deadline, never shorten
        it, and add no count and no message. A new hold counts toward
        ``SOURCE_HOLD_STRIKES`` only for a job that started after the
        previous hold began. One ``source_hold`` event per hold, and one
        more if it becomes stopped.
        """
        now = _monotonic()
        try:
            asked = float(getattr(error, "retry_after", None))
        except (TypeError, ValueError):
            asked = SOURCE_HOLD_MIN
        if math.isnan(asked) or asked < 0:
            asked = SOURCE_HOLD_MIN
        # An unbounded wait stops the source like any long one.
        too_long = asked > SOURCE_HOLD_MAX
        deadline = now + min(max(asked, SOURCE_HOLD_MIN), SOURCE_HOLD_MAX)
        host = getattr(error, "host", "") or key
        gen = self._hold_gen.get(key, 0)
        hold = self._source_holds.get(key)
        same_epoch = item.get("_hold_gen", 0) < gen

        if hold is not None and hold["deadline"] > now:
            # The hold in force: extend it, or stop it if asked for longer.
            if math.isinf(hold["deadline"]):
                return
            if too_long:
                self._stop_hold_locked(key, hold, asked, host)
            elif deadline > hold["deadline"]:
                hold["deadline"] = deadline
                self._arm_hold_timer_locked(key, hold)
            return

        if not same_epoch:
            self._hold_strikes[key] = self._hold_strikes.get(key, 0) + 1
            gen += 1
            self._hold_gen[key] = gen
        if hold is not None:
            self._clear_hold_locked(key, keep_strikes=True)
        hold = self._source_holds[key] = {
            "deadline": deadline, "gen": gen, "host": host,
            "seconds": asked, "timer": None,
        }
        if too_long or self._hold_strikes.get(key, 0) >= SOURCE_HOLD_STRIKES:
            self._stop_hold_locked(key, hold, asked, host)
            return
        self._arm_hold_timer_locked(key, hold)
        self._events.publish("source_hold", {
            "source": key, "host": host, "seconds": asked,
            "waiting": self._waiting_count_locked(key), "stopped": False,
        })

    def _stop_hold_locked(self, key, hold, asked, host):
        """Stop ``key`` until the user resumes it: no timer, no probe."""
        if hold.get("timer") is not None:
            hold["timer"].cancel()
        hold.update(deadline=math.inf, timer=None, seconds=asked, host=host)
        self._events.publish("source_hold", {
            "source": key, "host": host, "seconds": asked,
            "waiting": self._waiting_count_locked(key), "stopped": True,
        })

    def _arm_hold_timer_locked(self, key, hold):
        """One wake-up per source at its hold's deadline."""
        if hold.get("timer") is not None:
            hold["timer"].cancel()
        hold["timer"] = None
        if getattr(self, "_shutdown", False) or math.isinf(hold["deadline"]):
            return
        delay = max(0.0, hold["deadline"] - _monotonic())
        hold["timer"] = _start_timer(delay, self._on_hold_timer, key,
                                     hold["gen"], hold["deadline"])

    def _on_hold_timer(self, key, gen, deadline):
        """A hold's wake-up: reopen the source if this is still its hold
        and its time is up; ignore a stale or superseded wake-up."""
        with self._lock:
            hold = self._source_holds.get(key)
            if (hold is None or hold["gen"] != gen
                    or hold["deadline"] != deadline
                    or getattr(self, "_shutdown", False)):
                return
            if hold["deadline"] > _monotonic():
                # Woke early (timer clocks may differ): wait the rest.
                self._arm_hold_timer_locked(key, hold)
                return
            hold["timer"] = None
            self._clear_hold_locked(key, keep_strikes=True)
            self._events.publish("source_resumed", {
                "source": key, "host": hold["host"],
                "waiting": self._waiting_count_locked(key),
            })
        self._fill_download_slots()

    def _resume_stopped_for_locked(self, task_id) -> list:
        """Reopen the stopped source of queued chapter ``task_id``, if it
        is stopped; returns the chapters that may start now."""
        queued = next((q for q in self._download_queue
                       if q["task_id"] == task_id), None)
        key = queued.get("source_key") if queued else None
        if not key or not self._reopen_stopped_locked(key):
            return []
        return self._take_startable_locked()

    def _reopen_stopped_locked(self, key) -> bool:
        """Lift ``key``'s hold and its count if the source is stopped, with
        ``source_resumed``. A finite hold reopens by itself and is left
        alone. Returns whether it reopened."""
        hold = self._source_holds.get(key)
        if hold is None or not math.isinf(hold["deadline"]):
            return False
        self._clear_hold_locked(key)
        self._events.publish("source_resumed", {
            "source": key, "host": hold["host"],
            "waiting": self._waiting_count_locked(key),
        })
        return True

    def _drop_idle_holds_locked(self):
        """A hold, or a run of holds, exists only while a chapter of its
        source is queued or running; drop those with none left."""
        for key in set(self._source_holds) | set(self._hold_strikes):
            if self._waiting_count_locked(key) == 0:
                self._clear_hold_locked(key)

    def held_sources(self) -> Dict[str, Dict[str, Any]]:
        """Sources holding their chapters now, by source key: ``host``,
        ``seconds`` asked, ``stopped``, ``waiting`` chapters."""
        now = _monotonic()
        with self._lock:
            return {
                key: {"host": hold["host"], "seconds": hold["seconds"],
                      "stopped": math.isinf(hold["deadline"]),
                      "waiting": self._waiting_count_locked(key)}
                for key, hold in self._source_holds.items()
                if hold["deadline"] > now
            }

    def _fill_download_slots(self):
        """Start queued chapters into free slots (see
        :meth:`_take_startable_locked`).

        Never touches the slot counter for jobs it didn't start, so it's
        safe to call from anywhere — job completion, ``resume_all``, a
        limit change, repeated pause/resume toggles — without dropping
        queued items or breaching either limit.
        """
        with self._lock:
            to_start = self._take_startable_locked()
        self._start_downloads(to_start)

    @property
    def max_concurrent_downloads(self) -> int:
        """Chapters that may download at once, across all sources."""
        return self._max_concurrent_downloads

    def set_max_concurrent_downloads(self, value) -> int:
        """Set the total download limit (Settings slider, startup).

        Read as a whole number and clamped to
        ``MIN_CONCURRENT_DOWNLOADS``–``MAX_CONCURRENT_DOWNLOADS``; a value
        that can't be read as one keeps the current limit.
        Raising it starts queued chapters at once; lowering it lets
        running chapters finish and starts nothing new until fewer run.
        Returns the limit in effect.
        """
        try:
            limit = int(value)
        except (TypeError, ValueError, OverflowError):
            return self._max_concurrent_downloads
        limit = max(MIN_CONCURRENT_DOWNLOADS,
                    min(MAX_CONCURRENT_DOWNLOADS, limit))
        with self._lock:
            self._max_concurrent_downloads = limit
        self._fill_download_slots()
        return limit

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def cancel_search(self, channel: str = "search") -> None:
        """End the running search of ``channel``, if any: its queued
        sources are dropped and nothing more is published for it. A
        request already running at a source cannot be interrupted; its
        result is dropped."""
        with self._search_lock:
            cancel = self._search_cancel.pop(channel, None)
            pool = self._search_pool.pop(channel, None)
        if cancel is not None:
            cancel.set()
        if pool is not None:
            try:
                pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass

    def search_manga(self, query: str, sources: List[str], *, channel: str = "search") -> int:
        """Search across multiple sources in parallel. Returns the sequence
        number its events carry, or -1 when it answered "offline" at once.

        ``channel`` names the events (``<channel>_started``,
        ``<channel>_result``, ``<channel>_source_done``,
        ``<channel>_source_failed``, ``<channel>_complete``) and the slot
        a new search replaces. The default is the Search page's, with the
        event names it always had; another channel's search never reaches
        its subscribers and never cancels its search.

        Each scraper's `search()` returns a list of `Manga` dataclasses
        — we convert each into a dict the UI can render directly and
        publish it as a `search_result` event. Per-source success and
        failure are published as `search_source_done` /
        `search_source_failed` so the UI can show progress instead of
        silently hiding broken sources.

        Results are filtered for relevance before publishing:
            - Single-manga aggregators (BeastarsManga, TGManga, etc.)
              blindly return their one manga regardless of the query.
              We drop those when the query terms don't appear in the
              returned title — otherwise searching "Blue Lock" returns
              Beastars, Tokyo Ghoul, Akira, …
        """
        # Bail immediately if the network is down — searching 100+
        # sources with 30 s timeouts would freeze the bar for minutes.
        started_event = f"{channel}_started"
        result_event = f"{channel}_result"
        done_event = f"{channel}_source_done"
        failed_event = f"{channel}_source_failed"
        complete_event = f"{channel}_complete"
        if self._is_offline():
            self._events.publish(started_event, {
                "query": query, "total_sources": 0, "seq": -1,
            })
            self._events.publish(complete_event, {
                "query": query, "offline": True, "seq": -1,
            })
            return -1
        from concurrent.futures import as_completed

        # ── Generation tagging ──────────────────────────────────────
        # Bump the seq, signal any previous search to abort, then drop
        # the previous pool. cancel_futures=True (Py 3.9+) discards
        # any queued tasks that haven't started; in-flight scraper
        # calls have to finish on their own (we can't interrupt
        # Playwright mid-navigation) but their post-publish work is
        # short-circuited by the cancel event below.
        with self._search_lock:
            self._search_seq += 1
            seq = self._search_seq
            cancel = threading.Event()
            prev_cancel = self._search_cancel.get(channel)
            prev_pool = self._search_pool.pop(channel, None)
            self._search_cancel[channel] = cancel
        if prev_cancel is not None:
            prev_cancel.set()
        if prev_pool is not None:
            try:
                prev_pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass

        def _search_source(source_domain: str):
            # Pre-flight cancel check so user-issued new search can
            # abandon stale work fast without spamming the bus.
            if cancel.is_set():
                return 0
            from ..scrapers import get_scraper
            try:
                scraper = get_scraper(source_domain)
            except Exception as e:
                if cancel.is_set():
                    return 0
                # Issue #342: the whole cause; the Search page summarises
                # and shows it on request.
                logger.warning("Search on %s failed: no scraper: %s",
                               source_domain, e)
                self._events.publish(failed_event, {
                    "source": source_domain, "seq": seq,
                    "error": f"no scraper: {e}",
                })
                return 0
            try:
                results = scraper.search(query) or []
            except Exception as e:
                if cancel.is_set():
                    return 0
                logger.warning("Search on %s failed: %s: %s",
                               source_domain, type(e).__name__, e)
                self._events.publish(failed_event, {
                    "source": source_domain, "seq": seq,
                    "error": f"{type(e).__name__}: {e}",
                })
                return 0
            if cancel.is_set():
                return 0
            count = 0
            for m in results:
                if cancel.is_set():
                    return count
                # Tolerate both Manga dataclass (the contract) and plain
                # dict (older scrapers / future variants).
                if hasattr(m, "title") and hasattr(m, "url"):
                    payload = {
                        "title": getattr(m, "title", ""),
                        "url": getattr(m, "url", ""),
                        "cover_url": getattr(m, "cover_url", None),
                        "description": getattr(m, "description", None),
                        "source": source_domain,
                        "seq": seq,
                    }
                elif isinstance(m, dict):
                    payload = dict(m)
                    payload["source"] = source_domain
                    payload["seq"] = seq
                else:
                    continue
                if not payload.get("title") or not payload.get("url"):
                    continue
                if not _result_matches_query(payload.get("title", ""), query):
                    # Single-manga site returned its manga for an
                    # unrelated query. Drop it silently — counted as
                    # source_done with 0 below.
                    continue
                self._events.publish(result_event, payload)
                count += 1
            if not cancel.is_set():
                self._events.publish(done_event, {
                    "source": source_domain, "count": count, "seq": seq,
                })
            return count

        def _task():
            # Submit in popularity order so MangaDex / MangaPill /
            # MangaFire etc. always start before the long tail. The
            # search pool has 8 slots, so the 8 most popular sources
            # are running before any unranked one starts. UI sort
            # in SearchPage uses the same rank to keep results in
            # popularity order regardless of which source's network
            # was fastest.
            ordered = sort_sources_by_popularity(sources)
            self._events.publish(started_event, {
                "query": query, "total_sources": len(ordered), "seq": seq,
            })
            # Cap concurrency — 290 supported sources × 1 thread each
            # would saturate the network stack and spin up a flood of
            # Playwright browsers. 8 keeps it responsive without
            # melting the laptop.
            pool = ThreadPoolExecutor(max_workers=8,
                                       thread_name_prefix=f"search-{seq}")
            with self._search_lock:
                # Register so the next search_manga can shut us down.
                # Skip if a newer search has already replaced us.
                if self._search_cancel.get(channel) is cancel:
                    self._search_pool[channel] = pool
                else:
                    # We were cancelled before even starting; bail.
                    try:
                        pool.shutdown(wait=False, cancel_futures=True)
                    except Exception:
                        pass
                    return
            try:
                futures = {pool.submit(_search_source, src): src for src in ordered}
                # as_completed gives each future the full timeout window
                # instead of serializing — one slow source no longer
                # eats every subsequent source's budget.
                for f in as_completed(futures, timeout=None):
                    if cancel.is_set():
                        break
                    src = futures[f]
                    try:
                        f.result(timeout=20)
                    except Exception as e:
                        if cancel.is_set():
                            break
                        self._events.publish(failed_event, {
                            "source": src, "seq": seq,
                            "error": f"timeout/{type(e).__name__}",
                        })
            finally:
                try:
                    pool.shutdown(wait=False, cancel_futures=True)
                except Exception:
                    pass
                with self._search_lock:
                    if self._search_pool.get(channel) is pool:
                        del self._search_pool[channel]
                    if self._search_cancel.get(channel) is cancel:
                        del self._search_cancel[channel]
                if not cancel.is_set():
                    self._events.publish(complete_event, {
                        "query": query, "seq": seq,
                    })

        self._safe_submit(_task)
        return seq

    # Retries used when a probe returns -1 (network blip / Cloudflare /
    # transient site error). Three attempts spaced 4, 8, 16 seconds —
    # within ~30 s a typical recoverable failure resolves; permanent
    # failures (404, dead site) burn the budget and stay hidden.
    _COUNT_RETRY_DELAYS = (4.0, 8.0, 16.0)

    def count_chapters(self, source_domain: str, manga_url: str):
        """Fetch the chapter count for a single search result in the
        background. Publishes ``search_chapter_count`` with
        ``{source, url, count}`` once known (count = -1 if every retry
        attempt failed; the row drops the chip).

        - Runs on a dedicated pool (`_count_pool`) so it doesn't
          compete with downloads for the shared 3-slot worker pool.
        - **Not** tied to the search seq. The UI matches incoming
          events to result rows by URL, so a late-arriving chip for
          a now-removed search just no-ops. Tying it to the seq
          meant a quick second search killed every in-flight probe
          from the first one — which is what made MangaFire chips
          appear to "never load" for users who searched twice.
        - Retries on failure (see _COUNT_RETRY_DELAYS) — as long as
          you stay on the same search, the chip will eventually fill
          in once the source responds.
        """
        if self._is_offline() or not manga_url:
            return

        def _task():
            from ..scrapers import get_scraper
            count = -1
            # Try once + retry deltas defined above. Each attempt does
            # a full scraper.get_chapters() — for plain-requests
            # sources that's ~1 s, for JSON-API sources (Comick/...)
            # usually <1 s, for Playwright browser-driven sources
            # (WeebCentral/MangaKatana) 3-10 s.
            for i, delay in enumerate((0.0,) + self._COUNT_RETRY_DELAYS):
                if delay > 0:
                    import time as _t
                    _t.sleep(delay)
                if self._is_offline() or getattr(self, "_shutdown", False):
                    return
                try:
                    scraper = get_scraper(source_domain)
                    chapters = scraper.get_chapters(manga_url) or []
                    count = len(chapters)
                    if count > 0:
                        break  # success — publish below
                except Exception:
                    count = -1
            self._events.publish("search_chapter_count", {
                "source": source_domain,
                "url": manga_url,
                "count": count,
            })

        try:
            if not getattr(self, "_shutdown", False):
                self._count_pool.submit(_task)
        except RuntimeError:
            # Pool was shut down between the check and submit.
            pass

    # ------------------------------------------------------------------
    # Source health pings
    # ------------------------------------------------------------------

    def ping_sources(self, sources: List[str], state, timeout: float = 3.0):
        """Issue a parallel HEAD against each source's homepage to refresh
        its health entry in :class:`State`. Publishes
        ``sources_health_updated`` for the UI when done.
        """
        # No point pinging individual sources when we can't even reach
        # the open internet — the eventual results would all be
        # "error". Just bounce so the UI doesn't show a frozen
        # "rechecking…" spinner.
        if self._shutdown:
            return
        if self._is_offline():
            self._events.publish("sources_health_updated", {
                "count": 0, "offline": True,
            })
            return

        def _ping_one(domain: str):
            url = f"https://{domain}/"
            import time
            t0 = time.perf_counter()
            try:
                resp = requests.head(
                    url, timeout=timeout, allow_redirects=True,
                    headers={"User-Agent": "MeManga/health-check"},
                )
                latency = int((time.perf_counter() - t0) * 1000)
                ok = 200 <= resp.status_code < 500
                state.update_source_health(
                    domain, ok,
                    error_msg=f"HTTP {resp.status_code}" if not ok else "",
                    latency_ms=latency,
                )
            except requests.RequestException as e:
                latency = int((time.perf_counter() - t0) * 1000)
                state.update_source_health(
                    domain, False, error_msg=str(e), latency_ms=latency,
                )

        def _task():
            # Fan out with a small thread pool — bounded so a clean machine
            # doesn't pop hundreds of connections at once.
            from concurrent.futures import ThreadPoolExecutor as _TPE
            with _TPE(max_workers=8) as ex:
                list(ex.map(_ping_one, sources))
            self._events.publish("sources_health_updated", {"count": len(sources)})

        self._submit_writer(_task)

    # ------------------------------------------------------------------
    # Pause / resume
    # ------------------------------------------------------------------

    @property
    def active_tasks(self) -> Dict[str, threading.Event]:
        """Read-only view of in-flight cancel-flag map. Used for the
        Downloads badge count and by `pause_all` to enumerate jobs.
        """
        return dict(self._cancel_flags)

    def is_paused(self) -> bool:
        return self._paused

    def pause_all(self):
        """Stop dequeuing new downloads. In-flight jobs continue (Playwright
        sessions can't be cleanly interrupted), but the queue drains naturally.
        """
        with self._lock:
            self._paused = True
        self._events.publish("downloads_paused", {})

    def resume_all(self):
        """End a pause and every source hold, stopped ones included, even
        when nothing was paused. A host's own request to wait still holds:
        its chapters are refused here without a request and held again."""
        with self._lock:
            self._paused = False
            for key in list(self._source_holds):
                self._clear_hold_locked(key)
            self._hold_strikes.clear()
        self._events.publish("downloads_resumed", {})
        # Refill every free download slot from the held queue. Only a
        # finishing job releases a slot (_release_download); releasing
        # one here would breach the cap on each pause/resume.
        self._fill_download_slots()
