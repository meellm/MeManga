"""One chapter's download request with the series' and the settings'
delivery options, as the widget series page made it
(``DetailPage._download_chapter``). The series page, "Download from
chapter…" and the reader's prefetch use it, so their requests match.

No Qt and no toast: the caller says what went wrong.
"""

from __future__ import annotations

from typing import Any

NUMBER_MISSING = "Chapter number missing"
URL_MISSING = "Chapter URL missing — re-run Check Updates"


def request_chapter(controller: Any, manga: dict, entry: dict) -> str:
    """Ask the worker for one chapter with the series' and the settings'
    delivery options. Returns "" when the request was made, else the text
    to show."""
    try:
        from ....downloader import ChapterWithSource
        from ....scrapers.base import Chapter
    except Exception as error:
        return f"Download unavailable: {error}"

    number = str(entry.get("number", ""))
    if not number:
        return NUMBER_MISSING
    url = entry.get("url") or entry.get("source_url") or ""
    if not url:
        return URL_MISSING
    base = Chapter(number=number, title=entry.get("title") or "", url=url, date=None)
    chapter = ChapterWithSource(base, entry.get("source", ""), entry.get("source_url") or url,
                                is_backup=bool(entry.get("is_backup", False)))
    chapter.group_ids = entry.get("group_ids", [])
    chapter.group_names = entry.get("group_names", [])

    from ....email_settings import kindle_delivery_settings

    config = controller.config
    controller.worker.download_chapter(
        manga=manga, chapter=chapter,
        output_dir=config.download_dir,
        output_format=config.output_format,
        state=controller.state,
        kindle_cfg=kindle_delivery_settings(config, manga),
        naming_template=config.delivery.naming_template,
        # The live section: turning the hook off also stops queued chapters.
        post_processing=config.get("delivery.post_processing"),
        allow_partial=config.partial_enabled,
        partial_threshold=config.partial_threshold,
        delete_after_send=config.delivery.delete_after_send,
        # The user asked for this chapter: a stopped source reopens.
        explicit=True,
    )
    return ""
