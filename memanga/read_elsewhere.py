"""Which chapters a check found were read already, here or elsewhere."""

from __future__ import annotations

from typing import Any, Iterable, List

from .chapters import chapter_sort_key, chapter_value
from .trackers.mapping import read_elsewhere_marks


def not_read(state: Any, manga: Any, chapters: Iterable[Any]) -> List[Any]:
    """The ``chapters`` of a check without those read already: read
    here, marked read elsewhere, below the "I'm on chapter N" the series was
    added with, or reached by a tracker's progress and not in the chapter
    list yet. One marked unread by hand is not read, nor is a listed one that
    the progress reaches and that has no mark."""
    title = manga.get("title", "")
    chapters = list(chapters)
    listed = {
        str(chapter.get("number")) for chapter in state.get_available_chapters(title)
    }
    marked = {*state.get_external_chapters(title), *state.get_read_chapters(title)}
    marked.update(
        read_elsewhere_marks(
            state.library.get_read_elsewhere_upto(title),
            [
                chapter.number
                for chapter in chapters
                if str(chapter.number) not in listed
            ],
            state.library.get_marked_unread(title),
        )
    )
    stated = chapter_value(manga.get("external_threshold"))
    return [
        chapter
        for chapter in chapters
        if str(chapter.number) not in marked
        and (stated is None or chapter_sort_key(chapter.number) >= stated)
    ]
