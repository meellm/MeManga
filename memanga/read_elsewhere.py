"""Which chapters a check found were read elsewhere already."""

from __future__ import annotations

from typing import Any, Iterable, List

from .chapters import chapter_sort_key, chapter_value
from .trackers.mapping import read_elsewhere_marks


def not_read_elsewhere(state: Any, manga: Any, chapters: Iterable[Any]) -> List[Any]:
    """The ``chapters`` of a check without those read elsewhere: marked so,
    below the "I'm on chapter N" the series was added with, or reached by a
    tracker's progress and not in the chapter list yet. A listed one that
    the progress reaches and that has no mark was marked unread by hand."""
    title = manga.get("title", "")
    chapters = list(chapters)
    listed = {
        str(chapter.get("number")) for chapter in state.get_available_chapters(title)
    }
    marked = set(state.get_external_chapters(title))
    marked.update(
        read_elsewhere_marks(
            state.library.get_read_elsewhere_upto(title),
            [
                chapter.number
                for chapter in chapters
                if str(chapter.number) not in listed
            ],
        )
    )
    stated = chapter_value(manga.get("external_threshold"))
    return [
        chapter
        for chapter in chapters
        if str(chapter.number) not in marked
        and (stated is None or chapter_sort_key(chapter.number) >= stated)
    ]
