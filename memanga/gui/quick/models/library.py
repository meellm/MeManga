"""The library's series as shelf rows: texts, badge and progress built
once per refresh from the config and the state.

The filter and sort rules are the widget Library page's
(``LibraryPage._get_filtered_manga``).
"""

from __future__ import annotations

from PySide6.QtQml import QmlElement, QmlUncreatable

from ....chapters import format_chapter_value
from ..core import strings
from ..core.text_fold import fold
from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

SEP = " · "
SORT_KEYS = ("title", "last_updated", "recently_added", "chapter_count", "status")


def sub_line(status_text: str, last_read: str | None, total: int) -> str:
    """The line under a card's title."""
    if last_read:
        return f"{status_text}{SEP}Ch. {last_read}"
    if total > 0:
        return f"{status_text}{SEP}{total} {'chapter' if total == 1 else 'chapters'}"
    return status_text


def badge_text(new_count: int, read_count: int, last_read: str | None) -> str:
    """The cover's corner badge: "" for none, "New" for a series not
    started, the count up to 99, then "99+"."""
    if new_count <= 0:
        return ""
    if read_count == 0 and not last_read:
        return "New"
    return "99+" if new_count > 99 else str(new_count)


def a11y_name(title: str, status_text: str, read: int, total: int, new: int) -> str:
    name = f"{title}, {status_text}"
    if total > 0:
        name += f", read {read} of {total} chapters"
    elif read > 0:
        name += f", read {read} {'chapter' if read == 1 else 'chapters'}"
    if new > 0:
        name += f", {new} new"
    return name


def primary_source(manga: dict) -> str:
    """The series' first source domain, else its single source, else ""."""
    sources = manga.get("sources")
    if isinstance(sources, list) and sources and isinstance(sources[0], dict):
        source = sources[0].get("source")
        if source:
            return str(source)
    return str(manga.get("source") or "")


def read_text(read: int, total: int) -> str:
    """The list row's read column: "3/12 read", or "3 read" when the total
    is unknown; "" when nothing is known."""
    if total > 0:
        return f"{read}/{total} read"
    return f"{read} read" if read > 0 else ""


def _last_read(value) -> str | None:
    """The reading cursor as shown: numbers without ".0"; None when unset."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return format_chapter_value(float(value))
    return str(value)


def build_row(manga: dict, state) -> tuple:
    """One row of :class:`LibraryModel` (``ROLES`` order)."""
    title = str(manga.get("title", ""))
    status = strings.status_key(manga.get("status"))
    label = strings.status_label(status)
    new = int(state.get_new_chapters(title))
    read, total = state.get_read_counts(title)
    stopped = (state.get_reading_progress(title) or {}).get("last_chapter")
    last = _last_read(stopped)
    ended = last is None or str(stopped) in state.get_hidden_chapters(title)
    has_progress = total > 0
    progress = min(1.0, read / total) if has_progress else 0.0
    finished = status in ("completed", "dropped")
    return (title, title, str(manga.get("cover_url") or ""), status, label,
            strings.status_tone(status), sub_line(label, last, total),
            badge_text(new, read, last), has_progress, progress,
            a11y_name(title, label, read, total, new), primary_source(manga),
            read_text(read, total), "" if finished or ended else last)


def filter_and_sort(manga_list, state, status_filter: str, query: str,
                    sort_by: str) -> list[dict]:
    """The series shown: ``status_filter`` ("all" or a status key; "paused"
    counts as "on-hold"), the title containing ``query`` (trimmed; case,
    accents and the dotted i do not matter, ``text_fold``), in the order
    of ``sort_by`` (an unknown key sorts by title)."""
    needle = fold(str(query or "").strip())
    results = []
    for manga in manga_list:
        if status_filter != "all" and strings.status_key(manga.get("status")) != status_filter:
            continue
        if needle and needle not in fold(str(manga.get("title", ""))):
            continue
        results.append(manga)

    def title_of(manga):
        return str(manga.get("title", ""))

    if sort_by in ("last_updated", "recently_added", "chapter_count"):
        entries = {title_of(m): state.get_manga_state(title_of(m)) or {} for m in results}
        if sort_by == "last_updated":
            results.sort(key=lambda m: entries[title_of(m)].get("last_updated") or "",
                         reverse=True)
        elif sort_by == "recently_added":
            results.sort(key=lambda m: entries[title_of(m)].get("created") or "",
                         reverse=True)
        else:
            results.sort(key=lambda m: len(entries[title_of(m)].get("downloaded", [])),
                         reverse=True)
    elif sort_by == "status":
        order = {status: i for i, status in enumerate(strings.STATUS_ORDER)}
        results.sort(key=lambda m: order.get(strings.status_key(m.get("status")), len(order)))
    else:
        results.sort(key=lambda m: title_of(m).lower())
    return results


def status_counts(manga_list) -> dict[str, int]:
    """Series per status over the whole library; unknown statuses count
    only in "all"."""
    counts = {"all": 0, **{status: 0 for status in strings.STATUS_ORDER}}
    for manga in manga_list:
        counts["all"] += 1
        status = strings.status_key(manga.get("status"))
        if status in counts and status != "all":
            counts[status] += 1
    return counts


# QmlElement must be the outer decorator: it registers what the inner one
# set up.
@QmlElement
@QmlUncreatable("LibraryModel is provided by App.library")
class LibraryModel(RoleListModel):
    """The shelf's rows, keyed by title."""

    ROLES = ("key", "title", "coverUrl", "status", "statusLabel", "statusTone",
             "subLine", "badge", "hasProgress", "progress", "a11yName", "source",
             "readText", "continueChapter")
