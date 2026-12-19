"""The reader's credit line: MangaDex chapters credit MangaDex and their
scanlation groups, and a chapter of a group that asked for removal is not
shown. The rules are the widget reader's (``ReaderPage._load_chapter``)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MANGADEX_SOURCES = ("mangadex.org", "api.mangadex.org")


@dataclass(frozen=True)
class Credit:
    text: str  # "" for none
    unavailable: bool  # a removed group's chapter: not shown


def chapter_credit(manga: dict, chapter: str, state: Any, config: Any) -> Credit:
    """The credit of ``chapter`` of ``manga``.

    The saved file's own group record wins over the cached chapter list,
    which a later check may have refilled without that group.
    """
    from ....downloader import _get_sources_from_manga
    from ....scrapers.mangadex import removed_group_ids

    title = manga.get("title", "Unknown")
    entry = state.get_chapter_groups(title, chapter)
    if not entry:
        entry = next((c for c in state.get_available_chapters(title)
                      if str(c.get("number")) == str(chapter)), {})
    sources = _get_sources_from_manga(manga)
    source = entry.get("source") or (sources[0]["source"] if sources else "")
    if source not in MANGADEX_SOURCES:
        return Credit("", False)
    unavailable = bool(removed_group_ids(config) & set(entry.get("group_ids", [])))
    names = entry.get("group_names", [])
    return Credit("MangaDex" + (" · " + ", ".join(names) if names else ""), unavailable)
