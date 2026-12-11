"""Which rows of an import from the trackers show, and in what order:
pure rules over row views (:class:`memanga.gui.tracker_import.RowView`).

The widget table's filter and sort (``components/tracker_import_model``),
without Qt: a text over the title and every list title, one "Show" and
one "Status" choice, and the sort choices of ``IT.SORT_CHOICES``. The
filter is applied once, to the rows as they are then: ticking a row
never makes it vanish.
"""

from __future__ import annotations

from typing import Any, Iterable

from ... import tracker_import_texts as IT
from .text_fold import fold

SHOWS = ("all", "selected", "not_selected", "needs_choice", "disagree", "in_library",
         "skipped")
STATUSES = ("any", "reading", "plan", "on-hold", "completed", "dropped")
NO_BOX = ("linked", "skipped")  # rows with no Import box
AUTO_BOX = ("blocked", "off", "on")  # auto states with a box
_AUTO_ORDER = {"absent": 0, "manual_only": 1, "blocked": 2, "off": 3, "on": 4}
# Sort columns as the widget table numbers them.
COL_IMPORT, COL_TITLE, COL_LISTS, COL_RESULT, COL_SOURCE, COL_AUTO = range(6)


def needs_choice(view: Any) -> bool:
    """A row that cannot be imported until the user links or renames it."""
    return not view.select and view.select_issue in ("unresolved", "link_needed")


def shows(view: Any, show: str) -> bool:
    if show == "selected":
        return bool(view.select)
    if show == "not_selected":
        return not view.select and view.match not in NO_BOX
    if show == "needs_choice":
        return needs_choice(view)
    if show == "disagree":
        return bool(view.conflict)
    if show == "in_library":
        return view.match == "linked"
    if show == "skipped":
        return view.match == "skipped"
    return True


def has_status(view: Any, status: str) -> bool:
    if status == "any":
        return True
    if status == "dropped":
        return bool(view.dropped)
    return not view.dropped and view.status == status


def matches_text(view: Any, needle: str) -> bool:
    """``needle`` (any case or accent, ``text_fold``) in the title or one
    of the list titles."""
    wanted = fold(str(needle or "").strip())
    if not wanted:
        return True
    return any(wanted in fold(str(title)) for title in (view.title, *view.titles))


def shown_keys(views: Iterable[Any], text: str = "", show: str = "all",
               status: str = "any") -> list[str]:
    """The keys of the rows the filter lets through, in the given order.
    Unknown choices raise ValueError."""
    if show not in SHOWS or status not in STATUSES:
        raise ValueError("unknown filter")
    return [view.key for view in views
            if matches_text(view, text) and shows(view, show) and has_status(view, status)]


def hidden_counts(views: Iterable[Any], shown: Iterable[str]) -> dict[str, int]:
    """Of the rows not in ``shown``: how many there are (``rows``), how many
    are selected, have auto-download on, and still need a choice."""
    shown = set(shown)
    found = {"rows": 0, "selected": 0, "auto_download": 0, "needs_choice": 0}
    for view in views:
        if view.key in shown:
            continue
        found["rows"] += 1
        found["selected"] += int(bool(view.select))
        found["auto_download"] += int(view.auto == "on")
        found["needs_choice"] += int(needs_choice(view))
    return found


def sort_value(view: Any, column: int) -> Any:
    """What a row is sorted by in ``column`` (the widget table's)."""
    if column == COL_IMPORT:
        return -1 if view.match in NO_BOX else int(view.select)
    if column == COL_TITLE:
        return IT.title_text(view).casefold()
    if column == COL_LISTS:
        return IT.lists_text(view).casefold()
    if column == COL_RESULT:
        return IT.result_text(view).casefold()
    if column == COL_SOURCE:
        return IT.source_text(view).casefold()
    return _AUTO_ORDER.get(view.auto, 0)


def ordered(views: Iterable[Any], choice: int = 0) -> list[Any]:
    """``views`` in the order of sort choice ``choice`` (an index into
    ``IT.SORT_CHOICES``; anything else is "List order"). Rows of equal
    value keep the plan order in either direction."""
    in_plan = sorted(views, key=lambda view: view.index)
    if not 0 <= int(choice) < len(IT.SORT_CHOICES):
        return in_plan
    _words, column, descending = IT.SORT_CHOICES[int(choice)]
    if column is None:
        return in_plan
    # A stable sort keeps the plan order among equals, reversed or not.
    return sorted(in_plan, key=lambda view: sort_value(view, column), reverse=descending)
