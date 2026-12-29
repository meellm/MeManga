"""The cards above the shelf and the first-launch screen: which series the
hero card resumes, the series with new chapters, where "Resume reading"
goes, and the facts shown to a new user.

Pure functions over the config entries and the state; no Qt. The hero's
candidates are the widget Library page's continue rail
(``LibraryPage._refresh_continue_rail``), and the resume rule is its
``_continue_reading``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ....chapters import chapter_order_key
from ..core import strings
from ..models.library import primary_source

SEP = " · "
EYEBROW_RESUME = "Pick up where you left off"
EYEBROW_NEW = "Just added"
BUTTON_RESUME = "Resume reading"
BUTTON_START = "Start reading"
FORMATS = "PDF · EPUB · CBZ · ZIP · images"
KINDLE = "Send to Kindle"
NOT_CHECKED = "Not checked yet"
# English month names, whatever the locale (the interface is English).
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _title(manga: dict) -> str:
    return str(manga.get("title", "") or "")


def _chapters(count: int) -> str:
    return f"{count} {'chapter' if count == 1 else 'chapters'}"


def _new_chapters(count: int) -> str:
    return f"{count} new {'chapter' if count == 1 else 'chapters'}"


def _meta(manga: dict, state) -> str:
    read, total = state.get_read_counts(_title(manga))
    source = primary_source(manga)
    if total == 0:
        return source
    unread = f"{max(0, total - read)} unread"
    return f"{unread}{SEP}{source}" if source else unread


def last_chapter(title: str, state) -> str:
    """The chapter reading stopped in; "" for none, or when it is one of a
    blocked group, which cannot be opened."""
    value = (state.get_reading_progress(title) or {}).get("last_chapter")
    return "" if value is None or str(value) in state.get_hidden_chapters(title) else str(value)


def resume_candidates(manga_list, state) -> list[dict]:
    """Series with a reading position, not completed or dropped, newest
    ``last_read`` first."""
    found = []
    for manga in manga_list:
        title = _title(manga)
        if not title:
            continue
        if strings.status_key(manga.get("status")) in ("completed", "dropped"):
            continue
        progress = state.get_reading_progress(title) or {}
        if not last_chapter(title, state):
            continue
        found.append((str(progress.get("last_read") or ""), manga))
    found.sort(key=lambda pair: pair[0], reverse=True)
    return [manga for _when, manga in found]


def _position(title: str, chapter: str, state) -> tuple[int, int] | None:
    """(page, pages) inside the chapter, the page counted from 1 and at
    most ``pages``; None without a stored page position."""
    position = state.get_reader_position(title, chapter) or {}
    index = position.get("page_index")
    count = position.get("page_count")
    if not isinstance(index, int) or not isinstance(count, int) or count <= 0:
        return None
    return min(index + 1, count), count


def hero(manga_list, state) -> dict | None:
    """The hero card: the series read last, else the one added last; None
    for an empty library."""
    manga_list = [m for m in manga_list if isinstance(m, dict) and _title(m)]
    candidates = resume_candidates(manga_list, state)
    if candidates:
        manga = candidates[0]
        title = _title(manga)
        chapter = last_chapter(title, state)
        read, total = state.get_read_counts(title)
        position = _position(title, chapter, state)
        if position is not None:
            page, pages = position
            line = f"Chapter {chapter}{SEP}page {page} of {pages}"
            progress = page / pages
        else:
            line = f"Chapter {chapter}"
            progress = min(1.0, read / total) if total > 0 else 0.0
        return _hero_map(manga, state, EYEBROW_RESUME, line, progress, BUTTON_RESUME, chapter)
    newest = None
    newest_created = ""
    for manga in manga_list:
        created = str((state.get_manga_state(_title(manga)) or {}).get("created") or "")
        if newest is None or created >= newest_created:
            newest, newest_created = manga, created
    if newest is None:
        return None
    read, total = state.get_read_counts(_title(newest))
    if read > 0:
        line = f"{_chapters(read)} read"
    else:
        line = f"Not started{SEP}{_chapters(total)}" if total > 0 else "Not started"
    progress = min(1.0, read / total) if total > 0 else 0.0
    return _hero_map(newest, state, EYEBROW_NEW, line, progress, BUTTON_START, "")


def _hero_map(manga: dict, state, eyebrow: str, line: str, progress: float,
              button: str, chapter: str) -> dict:
    title = _title(manga)
    return {"key": title, "title": title, "coverUrl": str(manga.get("cover_url") or ""),
            "eyebrow": eyebrow, "line": line, "meta": _meta(manga, state),
            "progress": float(progress), "button": button, "chapter": chapter}


def resume_target(manga: dict, state, chapter: str = "",
                  read_online: Any = None) -> tuple[str, str]:
    """Where resuming ``chapter`` goes: ("reader", chapter) when it is on
    disk or can be read online (``read_online``, the seam), else ("detail",
    ""). Without a chapter (no reading position): the lowest downloaded
    chapter not read yet (the lowest when all are read); else, read online, the first unread listed chapter (the first
    listed when all are read); else the series page."""
    title = _title(manga)
    listed = {}
    if read_online is not None:
        for entry in state.get_listed_chapters(title) or []:
            if isinstance(entry, dict) and str(entry.get("number", "")):
                listed[str(entry["number"])] = entry

    def online(num: str) -> bool:
        return num in listed and bool(read_online.can_read(manga, listed[num]))

    if chapter:
        if state.is_chapter_downloaded(title, chapter) or online(chapter):
            return "reader", chapter
        return "detail", ""
    hidden = state.get_hidden_chapters(title)
    downloaded = [str(c) for c in state.get_downloaded_chapters(title) or []
                  if str(c) not in hidden]
    read = {str(c) for chapters in (state.get_read_chapters(title),
                                    state.get_external_chapters(title))
            for c in chapters or []}
    if downloaded:
        unread = [num for num in downloaded if num not in read]
        return "reader", min(unread or downloaded, key=chapter_order_key)
    if listed:
        numbers = sorted(listed, key=chapter_order_key)
        first = next((num for num in numbers if num not in read), numbers[0])
        if online(first):
            return "reader", first
    return "detail", ""


def new_chapters(manga_list, state, exclude_key: str | None,
                 limit: int = 4) -> tuple[list[dict], int]:
    """Rows for the series with new chapters (most first, then by title),
    at most ``limit``; and the number of new chapters over the whole
    library. ``exclude_key`` (the hero's series) is left out but counted,
    unless it is the only series with new chapters: the card would then
    say "You are caught up" beside "Download all"."""
    pending = []
    total = 0
    for manga in manga_list:
        if not isinstance(manga, dict):
            continue
        title = _title(manga)
        if not title:
            continue
        count = int(state.get_new_chapters(title))
        if count <= 0:
            continue
        total += count
        pending.append((count, manga))
    pending.sort(key=lambda pair: (-pair[0], _title(pair[1]).lower()))
    shown = [pair for pair in pending if _title(pair[1]) != exclude_key] or pending
    rows = []
    for count, manga in shown[:limit]:
        source = primary_source(manga)
        text = _new_chapters(count) + (f"{SEP}{source}" if source else "")
        title = _title(manga)
        rows.append({"key": title, "title": title,
                     "coverUrl": str(manga.get("cover_url") or ""), "text": text})
    return rows, total


def pending_series(manga_list, state) -> list[dict]:
    """The config entries of every series with new chapters."""
    return [m for m in manga_list
            if isinstance(m, dict) and _title(m) and int(state.get_new_chapters(_title(m))) > 0]


def first_launch_facts(config: Any) -> dict:
    """The facts row and the download folder sentence of the first-launch
    screen."""
    try:
        from ....downloader.sources import get_supported_sources

        count = len(get_supported_sources())
        sources = f"{count} supported sources"
    except Exception:
        sources = "Many supported sources"
    folder = getattr(config, "download_dir", None)
    return {"sources": sources, "formats": FORMATS, "kindle": KINDLE,
            "folder": f"Downloads are saved to {folder}. You can change the folder in Settings."}


def caught_up_text(last_check: Any, now: datetime) -> str:
    """"Last checked 14:05" for a check today, "Last checked 8 Dec" for an
    earlier one; "Not checked yet" when unknown."""
    if not last_check:
        return NOT_CHECKED
    try:
        when = datetime.fromisoformat(str(last_check))
    except ValueError:
        return NOT_CHECKED
    if when.date() == now.date():
        return f"Last checked {when:%H:%M}"
    return f"Last checked {when.day} {MONTHS[when.month - 1]}"
