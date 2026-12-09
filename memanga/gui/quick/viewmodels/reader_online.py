""""Download this chapter" in the reader, for a chapter read online: the
chapter is asked of the download queue as from the series page, and the
reader's notice says what happened. The open pages stay as they are; the
next open of the chapter is from the device once it is downloaded."""

from __future__ import annotations

from typing import Any

from ..core.chapter_download import request_chapter
from ..reader.online import listed_entries
from .library import OFFLINE_TOAST

QUEUED = "Chapter {chapter} queued for download"
PENDING = "Already in the download queue"


def keep_chapter(controller: Any, session: Any, notice: Any) -> None:
    """Queue the open chapter's download; ``notice`` says what happened."""
    text = keep_text(controller, session)
    if text:
        notice.show(text)


def keep_text(controller: Any, session: Any) -> str:
    """Queue the open chapter's download; the text to show ("" for none)."""
    manga = getattr(session, "manga", None)
    chapter = str(getattr(session, "chapter", "") or "")
    if controller is None or manga is None or not chapter:
        return ""
    network = getattr(controller, "network", None)
    if network is not None and not network.is_online:
        return OFFLINE_TOAST
    title = str(manga.get("title") or "")
    is_pending = getattr(controller.worker, "is_pending", None)
    if is_pending is not None and is_pending(f"{title}:{chapter}"):
        return PENDING
    entry = listed_entries(controller.state, title).get(chapter) or {"number": chapter}
    return request_chapter(controller, manga, entry) or QUEUED.format(chapter=chapter)
