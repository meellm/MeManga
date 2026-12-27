"""Chapter download orchestration: fetch pages, write the output file and
run the post-processing hook."""

import logging
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Dict, Literal, Optional

from ..chapters import Chapter, ChapterWithSource
from ..image_limits import ImageTooLargeError
from ..scrapers import UnsupportedSourceError, forget_scraper, get_scraper
from ..scrapers.base import (MAX_RETRY_AFTER, BaseScraper, is_image_file,
                             request_scope, source_refusal, wait_seconds_text)
from ..state import State
from . import leave
from .errors import DownloaderError, SourceUnavailableError
from .formats import (_build_comicinfo_xml, _images_to_cbz, _images_to_epub,
                      _images_to_folder, _images_to_pdf, _manga_language)
from .leave import WORK_PREFIX
from .naming import (DEFAULT_NAMING_TEMPLATE, _chapter_base_name,
                     _format_chapter_number, _get_extension,
                     _sanitize_filename)
from .post_processing import _run_post_processing
from .sources import _configure_mangadex, _get_sources_from_manga

logger = logging.getLogger(__name__)

OutputFormat = Literal["pdf", "epub", "cbz", "zip", "jpg", "png", "webp"]

# Default number of times a failed page download is retried
DEFAULT_PAGE_RETRIES = 3

# Request attempts per page through the shared request helper: up to
# PAGE_FETCH_ATTEMPTS in the first fetch (the default of
# ``page_attempts``), then PAGE_RETRY_ATTEMPTS in each retry pass, so the
# two retry layers no longer multiply (3 + max_retries requests per
# failed page by default, not 3 * (1 + max_retries)).
PAGE_FETCH_ATTEMPTS = 3
PAGE_RETRY_ATTEMPTS = 1

# How one page fetch ended.
_SAVED = "saved"          # a valid image is on disk
_RETRY = "retry"          # failed; may succeed in a retry pass
_GIVE_UP = "give_up"      # the source refused it for good (403, 404, ...)
_DEFERRED = "deferred"    # the host asked us to wait (429, 503 + Retry-After)


def _source_unavailable(host, seconds) -> SourceUnavailableError:
    """The error for a chapter left undone because ``host`` asked us to
    wait ``seconds``; it carries the time left on the host's record."""
    left = source_refusal(host)
    if left is None:
        left = seconds
    return SourceUnavailableError(
        f"{host} asked to wait ({wait_seconds_text(left)}); the chapter will "
        "be tried again later",
        host=host, retry_after=left,
    )


def _fetch_order(total: int, first: Any = 0) -> list:
    """The page indexes of a chapter of ``total`` pages in the order they
    are fetched: ``first``, the page after it, the page before it (a
    spread may pair them), the rest forward to the end, then the rest
    backward to the start. A ``first`` that is not an index of the
    chapter is 0: page order."""
    if type(first) is not int or not 0 <= first < total:
        first = 0
    head = [i for i in (first, first + 1, first - 1) if 0 <= i < total]
    return head + list(range(first + 2, total)) + list(range(first - 2, -1, -1))


def download_chapter(
    manga: Dict[str, Any],
    chapter: Chapter,
    output_dir: Path,
    output_format: OutputFormat = "pdf",
    state: Optional[State] = None,
    progress_callback=None,
    naming_template: Optional[str] = None,
    cancel_event=None,
    max_retries: int = DEFAULT_PAGE_RETRIES,
    post_processing: Optional[Dict[str, Any]] = None,
    allow_partial: bool = False,
    partial_threshold: float = 0.0,
    on_partial=None,
    config_dir: Optional[Path] = None,
    page_dir: Optional[Path] = None,
    on_page=None,
    work_root: Optional[Path] = None,
    first_page: int = 0,
    page_attempts: int = PAGE_FETCH_ATTEMPTS,
) -> Optional[Path]:
    """
    Download a chapter and convert to PDF or EPUB.

    Args:
        manga: Manga entry from config
        chapter: Chapter to download (can be ChapterWithSource)
        output_dir: Directory to save the file
        output_format: "pdf" or "epub"
        state: State manager (for clearing pending backup after download)
        progress_callback: Optional callable(current, total) for progress updates
        cancel_event: Optional threading.Event — when set, raises
            InterruptedError before/during page fetching to abort the download,
            without waiting for requests already sent (``leave``). Without
            one, every scraper call is made directly.
        max_retries: Number of retry passes over failed pages (with
            exponential back-off), each one more request per page. 0 to
            disable. A page the source refused for good (an HTTP status
            such as 404 seen by the shared request helper) is not retried.
        post_processing: Optional ``delivery.post_processing`` config dict
            ({"enabled", "command", "fail_on_error"}). When enabled, the
            command is run after the output file/folder is created. If
            ``fail_on_error`` is set, a command failure raises
            :class:`DownloaderError` so normal failed-chapter handling applies;
            otherwise it only prints a warning.
        allow_partial: When True, a chapter that still has missing pages
            after retries is kept as a *partial* download (only the pages
            that succeeded, in order) instead of raising — provided the
            failure rate is within ``partial_threshold``. Off by default,
            so the historical "any failure aborts the chapter" behavior is
            unchanged unless a caller opts in (issue #86).
        partial_threshold: Maximum share of pages allowed to fail, as a
            percentage (0-100). A partial is kept only when
            ``failed_pages / total_pages * 100 <= partial_threshold`` and
            at least one page downloaded. With the default 0, any failure
            still aborts.
        on_partial: Optional callable(failed_page_nums, total_pages) invoked
            when a partial download is accepted, so callers can log/surface
            it and record which pages are missing.
        config_dir: The config folder whose MangaDex choices apply when no
            ``state`` is given (reading online records nothing); None for
            the default folder.
        page_dir: Fetch the pages into this folder, as they come from the
            source (``page_000.jpg``, ...), and stop there: no cover, no
            output file, no hook and no state record, and
            ``output_format`` and ``output_dir`` are not used. The folder
            is made when missing and is the caller's: it also stays, with
            the pages fetched so far, after an error or a cancel.
        on_page: Optional callable(index, total, path) for every page as
            soon as it is saved, ``index`` from 0, on the thread that
            called this function. Pages come in the order they finish; one
            that fails is announced only if a retry saves it. An exception
            it raises is logged and ignored.
        work_root: Without ``page_dir``, the pages are fetched into a
            temporary ``dl-*`` folder made inside this folder (made when
            missing) instead of the system temp folder; it is removed when
            the download ends, however it ends. A folder a killed process
            left there is the caller's to sweep.
        first_page: The index of the page wanted first (a reader resuming
            there). The pages are requested from it on (``_fetch_order``);
            only the order of the requests changes, not the files, the
            indexes or the output. 0, or not an index of the chapter, is
            page order.
        page_attempts: Request attempts per page in the first fetch
            (default ``PAGE_FETCH_ATTEMPTS``); the retry passes keep one
            each. A reader passes fewer to learn sooner that pages are
            missing. A value that is not a whole number of at least 1 is
            the default.

    Returns:
        Path to downloaded file (``page_dir`` when given), or None if failed
    """
    title = manga["title"]

    # Defensive: keep the tolerance within [0, 100] even if a caller passes
    # something out of range directly (issue #86). The CLI/config already
    # clamp, but download_chapter is a public entry point.
    try:
        partial_threshold = max(0.0, min(100.0, float(partial_threshold)))
    except (TypeError, ValueError):
        partial_threshold = 0.0
    if type(page_attempts) is not int or page_attempts < 1:
        page_attempts = PAGE_FETCH_ATTEMPTS

    def _check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            forget_scraper(scraper)
            raise InterruptedError("Download cancelled")

    def _wait(seconds):
        """Wait between retry passes; ends early on cancel."""
        if cancel_event is None:
            time.sleep(seconds)
        elif cancel_event.wait(seconds):
            raise InterruptedError("Download cancelled")

    # Get source from chapter if available (ChapterWithSource), else from manga config
    if isinstance(chapter, ChapterWithSource):
        source = chapter.source
        is_backup = chapter.is_backup
    else:
        sources = _get_sources_from_manga(manga)
        source = sources[0]["source"] if sources else ""
        is_backup = False

    # Get scraper
    try:
        scraper = get_scraper(source)
    except UnsupportedSourceError as e:
        raise DownloaderError(f"Unsupported source: {e}") from e
    _configure_mangadex(scraper, state, config_dir=config_dir)

    calls_root = None

    def _ask(fn, *args):
        """``fn(*args)`` of the scraper; a cancel does not wait for it."""
        if cancel_event is None:
            return fn(*args)
        with leave.call(lambda _folder: fn(*args), cancel_event,
                        root=calls_root) as (answer, _folder):
            return answer

    def _save_image(source, url, img_path) -> bool:
        """Whether ``source`` saved an image as ``img_path``. With a cancel
        event it arrives in a folder of its own and is moved from there."""
        if cancel_event is None:
            return source.download_image(url, img_path) and is_image_file(img_path)
        with leave.call(
                lambda folder: source.download_image(url, folder / img_path.name),
                cancel_event, root=calls_root) as (answer, folder):
            arrived = folder / img_path.name
            if not answer or not is_image_file(arrived):
                return False
            shutil.move(arrived, img_path)
            return True

    # Bail before kicking off any expensive work if already cancelled.
    _check_cancel()

    # The images go to the caller's folder, or to a temp directory (in the
    # caller's work folder when given).
    if page_dir is not None:
        workspace = nullcontext(page_dir)
    else:
        workspace = None
        if work_root is not None:
            try:
                Path(work_root).mkdir(parents=True, exist_ok=True)
                workspace = tempfile.TemporaryDirectory(dir=work_root, prefix=WORK_PREFIX)
                calls_root = Path(work_root)
            except OSError as e:
                # An unusable work folder does not stop the download.
                logger.warning("Work folder %s not usable (%s); using the temp folder",
                               work_root, e)
        if workspace is None:
            workspace = tempfile.TemporaryDirectory()
    with workspace as temp_dir:
        temp_path = Path(temp_dir)

        # Get page URLs. Its waits end on cancel; a cancel is never
        # reported as a failed chapter (that would start backup recovery).
        try:
            with request_scope(cancel=cancel_event) as listing:
                page_urls = _ask(scraper.get_pages, chapter.url)
        except Exception as e:
            # Also catches an InterruptedError the scope raised, or a
            # scraper's own handler that swallowed it.
            _check_cancel()
            if listing.refusals:
                # The host asked us to wait: a deferral, not a failure.
                host, seconds = listing.refusals[-1]
                raise _source_unavailable(host, seconds) from e
            raise DownloaderError(f"Failed to get pages: {e}") from e

        _check_cancel()

        if not page_urls:
            raise DownloaderError("No pages found for chapter")

        if page_dir is not None:
            temp_path.mkdir(parents=True, exist_ok=True)

        # Each page worker thread downloads through its own copy of the
        # scraper, so no session is used by two threads at once (#254).
        # Copies share the scraper's request spacing; pages retried below
        # run on this thread with the scraper itself.
        caller = threading.current_thread()
        worker_local = threading.local()
        worker_copies = []
        worker_copies_lock = threading.Lock()

        def _page_scraper():
            if (threading.current_thread() is caller
                    or not isinstance(scraper, BaseScraper)):
                return scraper
            own = getattr(worker_local, "scraper", None)
            if own is None:
                own = worker_local.scraper = scraper.worker_copy()
                with worker_copies_lock:
                    worker_copies.append(own)
            return own

        def _fetch_page(url, img_path, attempts=PAGE_FETCH_ATTEMPTS) -> str:
            # A page counts only when the saved bytes are an image, whatever
            # the scraper returned: an HTML block page or empty body is a
            # failed page that goes through retry/partial handling (#229).
            # A page over the pixel limit raises ImageTooLargeError (#386).
            #
            # The scope is opened here, for each page, so the attempt cap,
            # the cancel event and the record of how its requests ended
            # belong to this page alone.
            with request_scope(cancel=cancel_event,
                               max_attempts=attempts) as scope:
                try:
                    saved = _save_image(_page_scraper(), url, img_path)
                except (ImageTooLargeError, OSError):
                    Path(img_path).unlink(missing_ok=True)
                    raise
            # Most download_image overrides return False on any exception,
            # a cancel included.
            _check_cancel()
            if saved:
                with page_refusals_lock:
                    page_refusals.pop(img_path, None)
                return _SAVED
            Path(img_path).unlink(missing_ok=True)
            if scope.refusals:
                # Recorded by the shared helper even when the override
                # swallowed the error.
                with page_refusals_lock:
                    page_refusals[img_path] = scope.refusals[-1]
                return _DEFERRED
            with page_refusals_lock:
                page_refusals.pop(img_path, None)
            # Given up only when every request the shared helper made for
            # this page was refused for good and none succeeded. Anything
            # it did not see (a scraper's own requests, a block page served
            # with 200) is retried as before.
            if (scope.failures and not any(scope.failures)
                    and not scope.successes):
                return _GIVE_UP
            return _RETRY

        # Pages refused for their size (#386): failed pages that are never
        # retried, since the same image is refused again.
        too_large: Dict[int, ImageTooLargeError] = {}
        # Pages the source refused for good (404, 403, ...): not retried
        # either, still listed as failed.
        refused = set()
        # Pages whose last fetch ended because the host asked us to wait,
        # by page path: (host, seconds).
        page_refusals: Dict[Path, Any] = {}
        page_refusals_lock = threading.Lock()

        def _host_still_waiting(img_path, longer_than=0.0) -> Optional[tuple]:
            """The page's refusal while its host's wait is not over."""
            with page_refusals_lock:
                refusal = page_refusals.get(img_path)
            if refusal is None:
                return None
            left = source_refusal(refusal[0])
            if left is None or left <= longer_than:
                return None
            return refusal

        def _refuse_page(idx, error):
            too_large[idx] = error
            logger.warning("Page %d of %s chapter %s refused: %s",
                           idx + 1, title, chapter.number, error)

        # Download images concurrently
        download_tasks = []
        for i, url in enumerate(page_urls):
            ext = _get_extension(url)
            img_path = temp_path / f"page_{i:03d}{ext}"
            download_tasks.append((i, url, img_path))

        results: Dict[int, Path] = {}
        total_pages = len(download_tasks)
        completed_count = 0

        def _page_saved(idx, img_path):
            results[idx] = img_path
            if on_page is None:
                return
            try:
                on_page(idx, total_pages, img_path)
            except Exception:
                logger.warning("Page callback failed for page %d of %s chapter %s",
                               idx + 1, title, chapter.number, exc_info=True)

        # Manually manage the pool so we can `cancel_futures=True` and stop
        # queued page fetches when the user cancels.
        executor = ThreadPoolExecutor(max_workers=4)
        cancelled = False
        try:
            # The pool starts the pages in the order they are submitted.
            futures = {
                executor.submit(_fetch_page, url, img_path, page_attempts):
                    (idx, url, img_path)
                for idx, url, img_path in (
                    download_tasks[i] for i in _fetch_order(total_pages, first_page))
            }
            for future in as_completed(futures):
                idx, url, img_path = futures[future]
                try:
                    outcome = future.result()
                    if outcome == _SAVED:
                        _page_saved(idx, img_path)
                    elif outcome == _GIVE_UP:
                        refused.add(idx)
                except ImageTooLargeError as e:
                    _refuse_page(idx, e)
                except InterruptedError:
                    if cancel_event is not None and cancel_event.is_set():
                        cancelled = True
                        break
                except Exception:
                    # Per-page failure — silent; retry loop below decides
                    # whether to give up. Old code printed a warning but
                    # the new failed-chapter handling does that more
                    # usefully via DownloaderError + state.add_failed_chapter.
                    pass
                completed_count += 1
                if progress_callback:
                    progress_callback(completed_count, total_pages)
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
        finally:
            # cancel_futures only ditches futures that haven't started yet.
            # Wait for the in-flight ones, which a cancel ends at once: they
            # are the only writers in temp_path, which is removed when this
            # block exits (or by the caller, for page_dir), and one still
            # writing then would make the cleanup fail (issue #246). After a
            # cancel a call left behind may still use its copy's session.
            executor.shutdown(wait=True, cancel_futures=True)
            left = cancel_event is not None and cancel_event.is_set()
            for own in [] if left else worker_copies:
                try:
                    own.session.close()
                except Exception:
                    pass

        if cancelled:
            _check_cancel()

        # Retry individually any pages that failed the first pass.
        # Issue #26: silent partial failures used to produce a tiny
        # incomplete CBZ and mark the chapter as "downloaded".
        # Now we retry up to `max_retries` times then raise so the
        # caller can record the failure and try the backup source.
        # Each pass sends one request per page through the shared helper,
        # whose own retries were spent in the first fetch.
        if max_retries > 0:
            for attempt in range(1, max_retries + 1):
                # A page whose host still has a long wait to run is not
                # sent again now; it would only be refused here.
                failed = [(idx, url, img_path)
                          for idx, url, img_path in download_tasks
                          if idx not in results and idx not in too_large
                          and idx not in refused
                          and _host_still_waiting(
                              img_path, longer_than=MAX_RETRY_AFTER) is None]
                if not failed:
                    break
                logger.debug(
                    "Retrying %d failed page(s), attempt %d/%d",
                    len(failed), attempt, max_retries,
                )
                _wait(2 ** (attempt - 1))
                for idx, url, img_path in failed:
                    _check_cancel()
                    try:
                        outcome = _fetch_page(url, img_path,
                                              attempts=PAGE_RETRY_ATTEMPTS)
                    except ImageTooLargeError as e:
                        _refuse_page(idx, e)
                        continue
                    except InterruptedError:
                        _check_cancel()
                        continue
                    except Exception:
                        continue
                    if outcome == _SAVED:
                        _page_saved(idx, img_path)
                    elif outcome == _GIVE_UP:
                        refused.add(idx)
            # A cancel during the last page of the last pass.
            _check_cancel()

        still_failed = [idx for idx, _, _ in download_tasks if idx not in results]
        # A page lost because its host asked us to wait, while that wait
        # is still running, makes the chapter a deferral: never a partial,
        # never a failed chapter.
        for idx, _, img_path in download_tasks:
            if idx in still_failed:
                refusal = _host_still_waiting(img_path)
                if refusal is not None:
                    raise _source_unavailable(*refusal)
        if still_failed:
            failed_page_nums = [i + 1 for i in still_failed]
            failed_pct = len(still_failed) / total_pages * 100

            # Partial-chapter tolerance (issue #86): when enabled and the
            # failure rate is within the configured threshold, keep the
            # pages we did get instead of discarding the whole chapter.
            # At least one page must have downloaded — a chapter with zero
            # usable pages is a hard failure regardless of the threshold.
            partial_ok = (
                allow_partial
                and results
                and failed_pct <= partial_threshold
            )
            if not partial_ok:
                reasons = "".join(f"; page {idx + 1}: {too_large[idx]}"
                                  for idx in sorted(too_large))
                raise DownloaderError(
                    f"Incomplete download: {len(still_failed)}/{len(page_urls)} "
                    f"pages failed (pages {failed_page_nums}){reasons}",
                    failed_pages=failed_page_nums,
                    total_pages=total_pages,
                )

            # INFO: the chapter pipeline reports the partial as a warning.
            logger.info(
                "Partial chapter kept: %d/%d page(s) missing "
                "(%.0f%% <= %g%% tolerance), pages %s",
                len(still_failed), total_pages, failed_pct,
                partial_threshold, failed_page_nums,
            )
            if on_partial is not None:
                try:
                    on_partial(failed_page_nums, total_pages)
                except Exception:
                    pass

        if page_dir is not None:
            return temp_path

        # Preserve page order
        image_paths = [results[i] for i in sorted(results)]

        # Download cover image for EPUB
        cover_path = None
        if output_format == "epub":
            cover_url = manga.get("cover_url")
            if not cover_url:
                # Try to fetch cover from the manga page
                try:
                    manga_url = manga.get("url", "")
                    if not manga_url:
                        sources = _get_sources_from_manga(manga)
                        manga_url = sources[0]["url"] if sources else ""
                    if manga_url:
                        with request_scope(cancel=cancel_event):
                            cover_url = _ask(scraper.get_cover_url, manga_url)
                except Exception:
                    pass
            if cover_url:
                cover_path = temp_path / "cover_art.jpg"
                try:
                    if _fetch_page(cover_url, cover_path) != _SAVED:
                        cover_path = None
                except Exception:
                    cover_path = None
            # Either step may have swallowed a cancel.
            _check_cancel()

        # Convert to output format
        safe_title = _sanitize_filename(title)
        # Issue #21: every format gets its own per-manga subfolder
        # (<dir>/<manga_name>/…). Image format already did this; the
        # archive/document formats used to land at the dir root, which
        # broke the Reader's file lookup (it searches <dir>/<title>/).
        manga_dir = output_dir / safe_title
        manga_dir.mkdir(parents=True, exist_ok=True)

        # Zero-pad chapter numbers so file names sort in chapter order
        # ("2" -> "0002.000"); see _format_chapter_number for the rules.
        chapter_str = _format_chapter_number(chapter.number)

        # Build filename from template; long names shorten the title so
        # the chapter text stays whole and distinct.
        template = naming_template or DEFAULT_NAMING_TEMPLATE
        base_name = _chapter_base_name(template, title, chapter_str, source)
        credit = None
        if source in ("mangadex.org", "api.mangadex.org"):
            groups = getattr(chapter, "group_names", [])
            if not groups and state is not None:
                # Chapters rebuilt by the GUI (reader, queue) carry no group
                # names; the cached chapter list from the last check does.
                cached = next((c for c in state.get_available_chapters(title)
                               if c.get("url") == chapter.url), {})
                groups = cached.get("group_names", [])
                chapter.group_names = groups
                if not getattr(chapter, "group_ids", []):
                    chapter.group_ids = cached.get("group_ids", [])
            credit = "MangaDex" + (" · " + ", ".join(groups) if groups else "")

        if output_format == "epub":
            output_path = manga_dir / f"{base_name}.epub"
            try:
                _images_to_epub(image_paths, output_path, title, chapter.number,
                                cover_path, credit=credit,
                                author=manga.get("author"),
                                language=_manga_language(manga, scraper))
            except Exception as e:
                raise DownloaderError(f"Failed to create EPUB: {e}")
        elif output_format == "cbz":
            output_path = manga_dir / f"{base_name}.cbz"
            try:
                comicinfo_xml = _build_comicinfo_xml(manga, chapter, len(image_paths),
                                                     scraper=scraper)
                _images_to_cbz(image_paths, output_path, comicinfo_xml,
                               credit=credit)
            except Exception as e:
                raise DownloaderError(f"Failed to create CBZ: {e}")
        elif output_format == "zip":
            output_path = manga_dir / f"{base_name}.zip"
            try:
                _images_to_cbz(image_paths, output_path, credit=credit)
            except Exception as e:
                raise DownloaderError(f"Failed to create ZIP: {e}")
        elif output_format in ("jpg", "png", "webp"):
            chapter_folder = manga_dir / _sanitize_filename(f"Chapter {chapter_str}")
            try:
                _images_to_folder(image_paths, chapter_folder, output_format)
                if credit:
                    (chapter_folder / "Source.txt").write_text(credit + "\n", encoding="utf-8")
            except Exception as e:
                raise DownloaderError(f"Failed to save images: {e}")
            output_path = chapter_folder  # Return the directory path
        else:
            output_path = manga_dir / f"{base_name}.pdf"
            try:
                _images_to_pdf(image_paths, output_path, credit=credit)
            except Exception as e:
                raise DownloaderError(f"Failed to create PDF: {e}")

        # Run the user's post-processing hook (if configured) after the
        # output exists but before the caller records the chapter as
        # downloaded, so a fail_on_error failure surfaces normally.
        _run_post_processing(
            post_processing,
            output_path=output_path,
            title=title,
            chapter_num=chapter.number,
            source=source,
            output_format=output_format,
        )

        if credit is not None and state is not None:
            # Survives later checks that drop this group's chapters (#400).
            state.set_chapter_groups(
                title, chapter.number, source,
                getattr(chapter, "group_ids", []),
                getattr(chapter, "group_names", []),
            )

        return output_path
