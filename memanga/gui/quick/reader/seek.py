"""The reading position as the bottom bar shows it (no Qt): the page
field's text and description, the percentage and the slider's steps (the
widget reader's ``_update_progress_display``, ``_show_progress`` and
``_unit_text``).

In a paged layout the slider has one step per view and the page field
names the view's pages ("4–5 / 21" for a spread); in the strip one step
per page, the page filling most of the view. When the strip's read rule
holds, the slider is at its end and the percentage 100 while the page
field keeps the page.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from typing import Sequence

EMPTY_TEXT = "— / —"


@dataclass(frozen=True)
class Progress:
    text: str  # "3 / 21", "4–5 / 21"
    description: str  # "Page 3 of 21", "Pages 4–5 of 21"
    percent: int  # 0..100
    units: int  # slider steps: views (paged) or pages (strip)
    unit: int  # the current step


def _pages(first: int, last: int) -> str:
    return f"{first + 1}" if first == last else f"{first + 1}–{last + 1}"


def _view_index(views: Sequence[tuple[int, int]], page: int) -> int:
    """The view holding ``page`` (``reader_layout.view_index``)."""
    firsts = [first for first, _last in views]
    return max(0, min(len(views) - 1, bisect_right(firsts, page) - 1))


def paged_progress(views: Sequence[tuple[int, int]], current_page: int,
                   total: int) -> Progress:
    """The view holding ``current_page`` of a ``total``-page chapter."""
    if not views or total <= 0:
        return empty()
    index = _view_index(views, current_page)
    first, last = views[index]
    pages = _pages(first, last)
    description = (f"Page {pages} of {total}" if first == last
                   else f"Pages {pages} of {total}")
    return Progress(f"{pages} / {total}", description, (last + 1) * 100 // total,
                    len(views), index)


def strip_progress(dominant: int, total: int, read: bool) -> Progress:
    """The strip at page ``dominant``; ``read``: the read rule holds."""
    if total <= 0:
        return empty()
    page = max(0, min(total - 1, int(dominant)))
    percent = 100 if read else (page + 1) * 100 // total
    return Progress(f"{page + 1} / {total}", f"Page {page + 1} of {total}", percent, total,
                    total - 1 if read else page)


def empty() -> Progress:
    """No pages: the bar's placeholder."""
    return Progress(EMPTY_TEXT, "", 0, 0, 0)


def unit_text(unit: int, *, paged: bool, views: Sequence[tuple[int, int]],
              total: int) -> str:
    """The page field's text for slider step ``unit`` (clamped); "" without
    pages."""
    if total <= 0:
        return ""
    if paged:
        if not views:
            return ""
        first, last = views[max(0, min(len(views) - 1, int(unit)))]
        return f"{_pages(first, last)} / {total}"
    page = max(0, min(total - 1, int(unit)))
    return f"{page + 1} / {total}"


def page_index(number: int, total: int) -> int:
    """A typed page number (1-based) as a page index, clamped."""
    if total <= 0:
        return 0
    return max(0, min(total - 1, int(number) - 1))
