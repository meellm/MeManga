"""The series page's chapter list as plain data: one context read per
refresh, then counts, the shown numbers, one row tuple per chapter (the
roles of ``models.chapters.ROLES``, in order) and the items of a row's
menu.

The merging, counting and filter rules are the widget series page's
(``_chapter_context``, ``_chapter_row_visible``); sorting uses the
library's chapter order. A chapter that is not on disk opens in the
reader when it can be read online (the ``read_online`` seam). No Qt and
no state call per row.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Callable

from ....chapters import chapter_order_key
from ....output import redact_diagnostic
from . import detail_facts

COLLAPSED_ROWS = 12
FILTERS = ("all", "downloaded", "partial", "not_downloaded", "unread")
SORTS = ("newest", "oldest")
SORT_LABELS = {"newest": "Newest first", "oldest": "Oldest first"}
SEP = " · "
TIP_CHARS = 600
READS_ONLINE = "reads online"
# What may stand between a series title and the rest of a chapter's title.
TITLE_SEPARATORS = "-–—:·|"
# The kinds a chapter that is not on disk has; read online when it can be.
ONLINE_KINDS = ("remote", "readRemote", "external")


def _strings(values: Any) -> list[str]:
    return [str(value) for value in (values or []) if str(value)]


def _dict(value: Any) -> dict:
    return dict(value) if isinstance(value, dict) else {}


def _removed_groups(config: Any) -> set:
    # Imported here: the scraper module brings the network library with it.
    from ....scrapers.mangadex import removed_group_ids
    return set(removed_group_ids(config))


def _has_source(manga: dict) -> bool:
    from ....downloader.sources import manga_has_source
    return bool(manga_has_source(manga))


def _position(state: Any, title: str, chapter: str) -> tuple[int, int] | None:
    """(page, pages) of the reader's position in ``chapter``, else None."""
    record = state.get_reader_position(title, chapter)
    if not isinstance(record, dict):
        return None
    index, count = record.get("page_index"), record.get("page_count")
    if (not isinstance(index, int) or not isinstance(count, int)
            or isinstance(index, bool) or isinstance(count, bool)):
        return None
    if index < 0 or count <= 0:
        return None
    return (min(index + 1, count), count)


def context(manga: dict, state: Any, config: Any, is_pending: Callable[[str], bool],
            read_online: Any = None, network_up: bool = True) -> dict:
    """Everything the rows are built from, read once. ``online``: reading
    online is on and the network is up; ``openable``: the chapters not on
    disk that can be read online."""
    title = str(manga.get("title") or "")
    downloaded = _strings(state.get_downloaded_chapters(title))
    external = _strings(state.get_external_chapters(title))
    removed = _removed_groups(config)
    merged: dict[str, dict] = {}
    for entry in state.get_available_chapters(title) or []:
        if not isinstance(entry, dict):
            continue
        num = str(entry.get("number", ""))
        if num and not (removed & set(entry.get("group_ids") or [])):
            merged[num] = entry
    for num in downloaded + external:
        merged.setdefault(num, {"number": num})
    downloaded_set = set(downloaded)
    read = set(_strings(state.get_read_chapters(title)))
    partials = _dict(state.get_partial_chapters(title))
    unavailable = set()
    if removed:
        for num in downloaded_set:
            groups = _dict(state.get_chapter_groups(title, num)).get("group_ids") or []
            if removed & set(groups):
                unavailable.add(num)
    last = _dict(state.get_reading_progress(title)).get("last_chapter")
    current = "" if last is None else str(last)
    if current not in downloaded_set or current in read:
        current = ""
    pending = {num for num in merged
               if (num not in downloaded_set or partials.get(num))
               and is_pending(f"{title}:{num}")}
    online = read_online is not None and network_up and bool(read_online.enabled())
    openable = {num for num, entry in merged.items()
                if num not in downloaded_set and read_online.can_read(manga, entry)
                } if online else set()
    return {"title": title, "online": online, "openable": openable, "merged": merged, "downloaded": downloaded_set, "read": read,
            "external": set(external), "partials": partials,
            "failed": _dict(state.get_failed_chapters(title)),
            "undelivered": _dict(state.failures.get_undelivered(title)),
            "unavailable": unavailable, "current": current,
            "position": _position(state, title, current) if current else None,
            "pending": pending, "has_source": _has_source(manga)}


def counts(ctx: dict) -> dict:
    """The widget's five numbers."""
    merged = ctx["merged"]
    total = len(merged)
    downloaded = len(ctx["downloaded"])
    return {"all": total, "downloaded": downloaded, "partial": len(ctx["partials"]),
            "not_downloaded": total - downloaded,
            "unread": sum(1 for num in merged if num not in ctx["read"])}


def shown(ctx: dict, flt: str, num: str) -> bool:
    """Whether filter ``flt`` shows chapter ``num``."""
    on_disk = num in ctx["downloaded"]
    if flt == "downloaded":
        return on_disk
    if flt == "partial":
        return on_disk and bool(ctx["partials"].get(num))
    if flt == "not_downloaded":
        return not on_disk
    if flt == "unread":
        # Read elsewhere counts as read unless the file is here.
        return num not in ctx["read"] and (on_disk or num not in ctx["external"])
    return True


def visible(ctx: dict, flt: str, sort: str) -> list[str]:
    """The numbers ``flt`` shows, newest first unless ``sort`` is oldest."""
    nums = [num for num in ctx["merged"] if shown(ctx, flt, num)]
    nums.sort(key=chapter_order_key, reverse=sort != "oldest")
    return nums


def percent(current: Any, total: Any) -> int:
    """A download's progress, 0-99 (100 is the finished event's); -1 when
    the numbers say nothing."""
    try:
        current, total = float(current), float(total)
    except (TypeError, ValueError):
        return -1
    if not total > 0 or math.isnan(current):
        return -1
    return max(0, min(99, math.floor(100 * current / total)))


def _without_series(title: str, series: str) -> str:
    """``title`` without the series title it starts with and the spaces and
    separators after it (case and spacing ignored). A series title that is
    only the start of a longer word stays."""
    series = " ".join(series.split())
    if not series or title[:len(series)].casefold() != series.casefold():
        return title
    rest = title[len(series):]
    if rest and rest[0] != " " and rest[0] not in TITLE_SEPARATORS:
        return title
    return rest.lstrip(" " + TITLE_SEPARATORS)


def row_title(num: str, text: Any, series: Any = "") -> str:
    """"Chapter N", the source's title when it names the chapter itself, or
    "Chapter N · title"; a ``series`` title the source's title starts with
    is left out first."""
    title = _without_series(" ".join(str(text or "").split()), str(series or ""))
    if not title:
        return f"Chapter {num}"
    if title.casefold().startswith(("chapter", "ch.")):
        return title
    return f"Chapter {num}{SEP}{title}"


def row_date(value: Any, now: datetime) -> str:
    """The entry's date: relative when it is a time, else its day text."""
    text = str(value or "").strip()
    if not text:
        return ""
    when = detail_facts.parse_time(text)
    relative = detail_facts.relative(when, now) if when is not None else ""
    return relative or text.split("T")[0]


def _tip(record: Any) -> str:
    error = record.get("error") if isinstance(record, dict) else None
    return redact_diagnostic(str(error), limit=TIP_CHARS) if error else ""


def _partial_line(record: Any) -> str:
    record = record if isinstance(record, dict) else {}
    total = record.get("total_pages")
    missing = record.get("failed_pages")
    if isinstance(total, int) and not isinstance(total, bool) and total > 0:
        count = len(missing) if isinstance(missing, (list, tuple, set)) else 0
        return f"Partial{SEP}{count} of {total} pages missing"
    return f"Partial{SEP}pages missing"


def row(ctx: dict, num: str, live: dict, sending: set | None, now: datetime) -> tuple:
    """Chapter ``num``'s row. ``live`` maps numbers to ``("queued", 0)`` or
    ``("downloading", percent)``; ``sending`` holds ``(title, number)`` of
    Kindle resends running, or None while the page has no Send button."""
    title = ctx["title"]
    entry = ctx["merged"].get(num) or {"number": num}
    on_disk = num in ctx["downloaded"]
    online = num in (ctx.get("openable") or ())
    is_read = num in ctx["read"]
    mark, strong = ("read", False) if is_read else ("unread", True)
    phase, pct = live.get(num) or ("", 0)
    tone, tip, busy = "ink3", "", ""
    partial = ctx["partials"].get(num) if on_disk else None
    if phase == "downloading":
        kind, action = "downloading", "busy"
        sub = f"Downloading{SEP}{pct}%" if pct >= 0 else "Downloading"
        busy = f"{pct}%" if pct >= 0 else "…"
    elif phase == "queued" or num in ctx["pending"]:
        kind, action, sub, busy = "queued", "busy", "Waiting to download", "Queued"
    elif partial:
        kind, action, sub, tone = "partial", "retryPartial", _partial_line(partial), "amber"
    elif not on_disk and num in ctx["failed"]:
        kind, action, sub, tone = "failed", "retry", "Download failed", "red"
        tip = _tip(ctx["failed"][num])
    elif on_disk and num in ctx["unavailable"]:
        kind, action, sub = "unavailable", "open", "Unavailable at the group's request"
    elif on_disk and num == ctx["current"]:
        kind, action, mark, strong = "current", "continue", "unread", True
        position = ctx["position"]
        sub = f"Reading{SEP}page {position[0]} of {position[1]}" if position else "Reading"
    elif on_disk and is_read:
        kind, action, sub = "read", "open", f"Read{SEP}on this device"
    elif on_disk:
        kind, action, sub = "unread", "open", f"Unread{SEP}on this device"
    elif num in ctx["external"]:
        kind, action, sub, mark, strong = "external", "download", "Read elsewhere", "read", False
        sub += f"{SEP}{READS_ONLINE}" if online else ""
    elif is_read:
        kind, action = "readRemote", "download"
        sub = f"Read{SEP}" + (READS_ONLINE if online else "not on this device")
    else:
        kind, action, mark, strong = "remote", "download", "unread", True
        sub = f"New{SEP}" + (READS_ONLINE if online else "not downloaded")
    can_open = on_disk or (kind in ONLINE_KINDS and online)
    send = ""
    undelivered = ctx["undelivered"].get(num) if on_disk else None
    if undelivered and action != "busy":
        sub = f"{sub}{SEP}Not sent to Kindle"
        tip = _tip(undelivered)
        if sending is not None:
            send = "sending" if (title, num) in sending else "send"
    name = row_title(num, entry.get("title"), title)
    return (num, name, kind, mark, strong, sub, tone, tip, row_date(entry.get("date"), now),
            can_open, action, busy, send, f"{name}, {sub.replace(SEP, ', ')}")


def rows(ctx: dict, nums: list[str], live: dict, sending: set | None,
         now: datetime) -> list[tuple]:
    return [row(ctx, num, live, sending, now) for num in nums]


def up_to(ctx: dict, num: str) -> list[str]:
    """The chapters up to and including ``num``, in reading order."""
    last = chapter_order_key(num)
    return sorted((n for n in ctx["merged"] if chapter_order_key(n) <= last),
                  key=chapter_order_key)


def menu(ctx: dict, values: dict, network_up: bool) -> list[dict]:
    """The menu of the row with the roles ``values``: ``{id, label,
    enabled, separatorBefore}`` per item that applies, in groups: open,
    mark, then download and send. A download is off while offline, as the
    row's button. A chapter unavailable at its group's request can only be
    marked."""
    num, action = values["key"], values["action"]
    available = values["kind"] != "unavailable"
    opening = []
    if available and values["canOpen"]:
        opening.append(("open", "Read" if num in ctx["downloaded"] else "Read online", True))
    marking = [("markUnread", "Mark as unread", True) if num in ctx["read"]
               else ("markRead", "Mark as read", True)]
    if any(n != num and n not in ctx["read"] for n in up_to(ctx, num)):
        marking.append(("markPrevious", "Mark previous as read", True))
    fetching = []
    if available and action == "download":
        fetching.append(("download", "Download", network_up))
    if available and action in ("retry", "retryPartial"):
        fetching.append(("retry", "Retry download", network_up))
    if available and values["send"] == "send":
        fetching.append(("send", "Send to Kindle again", True))
    items: list[dict] = []
    for group in (opening, marking, fetching):
        for index, (key, label, enabled) in enumerate(group):
            items.append({"id": key, "label": label, "enabled": enabled,
                          "separatorBefore": bool(items) and index == 0})
    return items
