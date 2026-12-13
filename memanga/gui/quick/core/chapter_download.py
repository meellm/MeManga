"""One chapter's download request with the series' and the settings'
delivery options, as the widget series page made it
(``DetailPage._download_chapter``). The series page, "Download from
chapter…" and the reader's prefetch use it, so their requests match.
:func:`request_many` asks for several chapters as one download batch.

No Qt and no toast: the caller says what went wrong.
"""

from __future__ import annotations

from typing import Any

NUMBER_MISSING = "Chapter number missing"
URL_MISSING = "Chapter URL missing — re-run Check Updates"


def delivery_options(controller: Any, manga: dict) -> dict:
    """The worker's ``download_chapter`` arguments that do not depend on
    the chapter, read from the settings and the series now."""
    from ....email_settings import app_password_reader, kindle_delivery_settings

    config = controller.config
    return {
        "output_dir": config.download_dir,
        "output_format": config.output_format,
        "state": controller.state,
        "kindle_cfg": kindle_delivery_settings(config, manga, resolve_password=False),
        # Read on the download thread when the chapter is sent.
        "app_password": app_password_reader(config),
        "naming_template": config.delivery.naming_template,
        # The live section: turning the hook off also stops queued chapters.
        "post_processing": config.get("delivery.post_processing"),
        "allow_partial": config.partial_enabled,
        "partial_threshold": config.partial_threshold,
        "delete_after_send": config.delivery.delete_after_send,
        # The user asked for this chapter: a stopped source reopens.
        "explicit": True,
    }


class EntryProblem(ValueError):
    """A listed entry the engine cannot fetch (its text says why)."""


def chapter_from_entry(entry: dict, source: str | None = None) -> Any:
    """The engine's chapter for a listed ``entry``, as a download asks for
    it; ``source`` in place of the entry's own. Raises
    :class:`EntryProblem` without a number or an address."""
    from ....downloader import ChapterWithSource
    from ....scrapers.base import Chapter

    number = str(entry.get("number", ""))
    if not number:
        raise EntryProblem(NUMBER_MISSING)
    url = entry.get("url") or entry.get("source_url") or ""
    if not url:
        raise EntryProblem(URL_MISSING)
    base = Chapter(number=number, title=entry.get("title") or "", url=url, date=None)
    chapter = ChapterWithSource(base, entry.get("source", "") if source is None else source,
                                entry.get("source_url") or url,
                                is_backup=bool(entry.get("is_backup", False)))
    chapter.group_ids = entry.get("group_ids", [])
    chapter.group_names = entry.get("group_names", [])
    return chapter


def request_chapter(controller: Any, manga: dict, entry: dict,
                    options: dict | None = None) -> str:
    """Ask the worker for one chapter with the series' and the settings'
    delivery options (``options``, from :func:`delivery_options`, when the
    caller read them already). Returns "" when the request was made, else
    the text to show."""
    try:
        chapter = chapter_from_entry(entry)
    except EntryProblem as problem:
        return str(problem)
    except Exception as error:
        return f"Download unavailable: {error}"

    if options is None:
        options = delivery_options(controller, manga)
    controller.worker.download_chapter(manga=manga, chapter=chapter, **options)
    return ""


def request_many(controller: Any, manga: dict, entries: list[dict], *, label: str) -> dict:
    """Ask for ``entries`` in their order as one download batch, with the
    delivery options read once. Returns the counts the admission text is
    made of, the admitted numbers in order, and the first refusal text."""
    title = str(manga.get("title") or "")
    worker = controller.worker
    is_pending = getattr(worker, "is_pending", None)
    last_attempt = getattr(worker, "last_admitted_attempt", None)
    downloaded = {str(n) for n in (controller.state.get_downloaded_chapters(title) or [])}
    result = {"queued": 0, "already_queued": 0, "not_queued": 0, "again": 0,
              "numbers": [], "problem": ""}
    options = delivery_options(controller, manga)
    batches = controller.batches
    batch = batches.begin_download_batch()
    try:
        for entry in entries:
            number = str(entry.get("number", ""))
            task_id = f"{title}:{number}"
            if is_pending is not None and is_pending(task_id):
                result["already_queued"] += 1
                continue
            problem = request_chapter(controller, manga, entry, options)
            if problem:
                result["not_queued"] += 1
                result["problem"] = result["problem"] or problem
                continue
            attempt = last_attempt(task_id) if last_attempt is not None else None
            if attempt is None:
                # Refused by the worker: offline, closing, or a duplicate.
                result["not_queued"] += 1
                continue
            batches.add_batch_member(batch, task_id, attempt)
            result["queued"] += 1
            result["numbers"].append(number)
            if number in downloaded:
                result["again"] += 1
    finally:
        batches.end_download_batch(batch, label)
    return result


def request_summary(result: dict) -> tuple[str, str]:
    """The toast for a :func:`request_many` result: (text, kind)."""
    if result["problem"] and not result["queued"]:
        return result["problem"], "error"
    from ...workers import admission_message

    text = admission_message(result["queued"], already_queued=result["already_queued"],
                             not_queued=result["not_queued"], again=result["again"])
    return text, "warning" if result["not_queued"] else "info"
