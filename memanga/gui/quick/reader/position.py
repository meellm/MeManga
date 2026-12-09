"""The reading position of a chapter (no Qt): what a saved record means
for the chapter being opened, and the record to write for a place in the
continuous strip or a paged layout. The widget reader's
``_restore_reader_position`` and ``save_reading_position``, field for
field, so both interfaces and older versions read each other's places."""

from __future__ import annotations

from dataclasses import dataclass

from ...pages.reader_layout import Anchor, view_index

# A place above this fraction of the first page is the start: no record.
START_OFFSET = 0.02


@dataclass(frozen=True)
class Saved:
    """Where a chapter was left: an anchor, or (an older record) the
    fraction of the scroll range."""

    anchor: Anchor | None = None
    ratio: float | None = None


@dataclass(frozen=True)
class PagedPlace:
    """The place in a paged layout: the view holding ``current_page``."""

    mode: str
    views: tuple
    current_page: int


def _number(record: dict, key: str, kind):
    try:
        value = kind(record.get(key))
    except (TypeError, ValueError, OverflowError):
        return None
    return None if value != value else value  # drops NaN


def read_saved(record, total: int) -> Saved | None:
    """The place ``record`` (a ``get_reader_position`` value) gives a
    chapter of ``total`` pages; None when it gives none. A page index wins
    (with its offset, dropped when the page count changed); an index past
    the end means nothing; without one, a ratio above 0 is kept."""
    if not isinstance(record, dict) or total <= 0:
        return None
    page_index = _number(record, "page_index", int)
    ratio = _number(record, "scroll_ratio", float)
    if page_index is not None:
        if page_index >= total:
            return None  # saved against a longer chapter
        offset = _number(record, "page_offset", float) or 0.0
        page_count = _number(record, "page_count", int)
        if page_count is not None and page_count != total:
            offset = 0.0  # the pages changed: the offset means nothing
        return Saved(anchor=Anchor(max(0, page_index), min(1.0, max(0.0, offset))))
    if ratio is None or ratio <= 0.0:
        return None
    return Saved(ratio=min(1.0, ratio))


def record_for(anchor: Anchor, y: float, maximum: float, total: int) -> dict | None:
    """The keyword arguments of ``set_reader_position`` for the place
    ``anchor`` (at scroll position ``y`` of a range up to ``maximum``);
    None when the place is the start (the record is cleared)."""
    if anchor.page == 0 and anchor.offset < START_OFFSET:
        return None
    # Older versions read only the ratio; it exists only with a range.
    ratio = min(1.0, y / maximum) if maximum > 0 else None
    return {"mode": "continuous", "page_index": anchor.page, "scroll_ratio": ratio,
            "page_offset": anchor.offset, "page_count": total}


def record_for_view(mode: str, views, current_page: int, total: int) -> dict | None:
    """The keyword arguments of ``set_reader_position`` for the view
    holding ``current_page``; None (the record is cleared) without views
    or on the first view."""
    if not views:
        return None
    index = view_index(views, current_page)
    if index == 0:
        return None
    return {"mode": mode, "page_index": views[index][0], "page_count": total}
