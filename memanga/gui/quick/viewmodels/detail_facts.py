"""What the series page says: the read button, the progress card, the
facts under it and the status pills.

Pure functions of plain values; no Qt beyond the status labels'
translation lookup (``core.strings``). The view-model reads the config and
the state and passes what they hold.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..core import strings
from . import library_home

SEP = " · "
READ_START = "Start reading"
CAUGHT_UP = "Caught up"
NOTHING_DOWNLOADED = "Nothing downloaded yet"
AUTO_OFF = "Auto-check is off"
NO_CHAPTERS = "No chapters yet"


def chapter_text(value: Any) -> str:
    """A chapter number as stored, without a trailing ".0"."""
    text = "" if value is None else str(value).strip()
    return text[:-2] if text.endswith(".0") else text


def read_label(last_chapter: Any) -> str:
    """"Resume Ch. 12" for a reading position, else "Start reading"."""
    chapter = chapter_text(last_chapter)
    return f"Resume Ch. {chapter}" if chapter else READ_START


def parse_time(value: Any) -> datetime | None:
    """An ISO time from the state; None when missing or not a time."""
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _local(when: datetime) -> datetime:
    """Naive local time (an aware time is converted first)."""
    return when.astimezone().replace(tzinfo=None) if when.tzinfo is not None else when


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def relative(when: datetime | None, now: datetime) -> str:
    """"just now", "5 min ago", "3 h ago", "yesterday", "4 days ago",
    "2 months ago", "1 year ago"; "" for None or a time more than a
    minute ahead."""
    if when is None:
        return ""
    seconds = (_local(now) - _local(when)).total_seconds()
    if seconds < -60:
        return ""
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    days = int(seconds // 86400)
    if days == 1:
        return "yesterday"
    if days < 30:
        return f"{days} days ago"
    if days < 60:
        return "1 month ago"
    if days < 365:
        return f"{days // 30} months ago"
    if days < 730:
        return "1 year ago"
    return f"{days // 365} years ago"


def progress(read: int, total: int, new: int) -> dict:
    """The progress card's numbers and texts. The new fraction is the new
    chapters, at most the unread ones."""
    read = max(0, int(read))
    total = max(0, int(total))
    new = max(0, int(new))
    if total <= 0:
        count = "chapter read" if read == 1 else "chapters read"
        return {"read": read, "total": 0, "countText": count, "percentText": "",
                "readFraction": 0.0, "newFraction": 0.0, "a11y": f"{read} {count}"}
    done = min(read, total)
    percent = round(100 * done / total)
    count = f"of {_plural(total, 'chapter')} read"
    return {"read": read, "total": total, "countText": count, "percentText": f"{percent}%",
            "readFraction": done / total, "newFraction": min(new, total - done) / total,
            "a11y": f"{read} {count}, {percent} percent"}


def facts(*, read: int, total: int, last_chapter: Any, last_updated: Any, downloaded: int,
          output_format: str, last_check: Any, next_due: Any, now: datetime) -> list[dict]:
    """The three facts under the progress bar: what is unread and the
    latest chapter, what is on this device, the last and next check."""
    if total <= 0:
        unread = NO_CHAPTERS
    else:
        left = max(0, total - read)
        unread = CAUGHT_UP if left == 0 else f"{left} unread"
    latest = ""
    chapter = chapter_text(last_chapter)
    if chapter:
        latest = f"Latest: Chapter {chapter}"
        age = relative(parse_time(last_updated), now)
        if age:
            latest += f", {age}"
    downloaded = max(0, int(downloaded))
    device = str(output_format or "").upper() if downloaded > 0 else NOTHING_DOWNLOADED
    next_check = (f"Next check {next_due:%H:%M}" if isinstance(next_due, datetime)
                  else AUTO_OFF)
    return [{"value": unread, "label": latest},
            {"value": f"{downloaded} on this device", "label": device},
            {"value": library_home.caught_up_text(last_check, now), "label": next_check}]


def status_pills(current: Any) -> list[dict]:
    """One pill per status, in the library's order; the current one
    selected."""
    selected = strings.status_key(current)
    return [{"key": key, "label": strings.status_label(key), "tone": strings.status_tone(key),
             "selected": key == selected}
            for key in strings.STATUS_ORDER]
