"""What the series page says: the read button, the progress card, the
facts under it, the status pills, and the sources card with each source's
health and the backup rule.

Pure functions of plain values; no Qt beyond the status labels'
translation lookup (``core.strings``). The view-model reads the config and
the state and passes what they hold.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from ....chapters import chapter_value
from ....downloader.updates import DEFAULT_FALLBACK_DELAY_DAYS
from ..core import strings
from . import library_home

SEP = " · "
READ_START = "Start reading"
CAUGHT_UP = "Caught up"
NOTHING_DOWNLOADED = "Nothing downloaded yet"
READ_ONLINE = "Chapters read online"
MANUAL_ONLINE = "Read online, or download chapters below."
MANUAL_HINT = "Download chapters individually below."
AUTO_OFF = "Auto-check is off"
NO_CHAPTERS = "No chapters yet"
HEALTH = {"ok": ("Working", "ink3"), "warning": ("Slow or failing", "amber"),
          "error": ("Failing", "red")}
NOT_CHECKED = "Not checked yet"
NO_SOURCE = "No source"
CHOOSE_SOURCE = "Choose a source to check for chapters."
LAYOUT_LABELS = (("continuous", "Scroll"), ("single", "Single"), ("double", "Spread"))
LAYOUT_NAMES = {"continuous": "Continuous", "single": "Single page", "double": "Two-up"}


def chapter_text(value: Any) -> str:
    """A chapter number as stored, without a trailing ".0"."""
    text = "" if value is None else str(value).strip()
    return text[:-2] if text.endswith(".0") else text


def read_label(last_chapter: Any) -> str:
    """"Resume Ch. 12" for a reading position, else "Start reading"."""
    chapter = chapter_text(last_chapter)
    return f"Resume Ch. {chapter}" if chapter else READ_START


def not_readable(state: Any, title: str, last_chapter: Any, *, offline: bool) -> str:
    """Why reading on opened nothing: the chapter it would open, or, on a
    series not started, that none is downloaded. The download is offered
    only for a chapter that the source lists."""
    chapter = chapter_text(last_chapter)
    if chapter:
        missing = f"Chapter {chapter} is not on this device."
        if offline:
            return f"You're offline. {missing}"
        listed = any(isinstance(entry, dict) and chapter_text(entry.get("number")) == chapter
                     for entry in state.get_listed_chapters(title) or [])
        return f"{missing} Download it to read it." if listed else missing
    return ("You're offline. Nothing is downloaded yet." if offline
            else "Nothing downloaded yet. Download a chapter to start reading.")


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


def latest_listed(available: Any) -> dict | None:
    """The listed chapter with the highest number (the first of equal
    ones); None without a numbered one."""
    best, best_key = None, None
    for entry in available or []:
        if not isinstance(entry, dict):
            continue
        key = chapter_value(entry.get("number"))
        if key is not None and (best_key is None or key > best_key):
            best, best_key = entry, key
    return best


def facts(*, read: int, total: int, latest: dict | None, downloaded: int, device: str,
          last_check: Any, next_due: Any, now: datetime, online: bool = False) -> list[dict]:
    """The three facts under the progress bar: what is unread and the
    newest listed chapter (``latest``, its age when it has a date), what
    is on this device (``device``: what a look at the folders found, see
    ``core.device_files``; ``online``: chapters are read online), the
    last and next check."""
    if total <= 0:
        unread = NO_CHAPTERS
    else:
        left = max(0, total - read)
        unread = CAUGHT_UP if left == 0 else f"{left} unread"
    label = ""
    chapter = chapter_text((latest or {}).get("number"))
    if chapter:
        label = f"Latest: Chapter {chapter}"
        age = relative(parse_time((latest or {}).get("date")), now)
        if age:
            label += f", {age}"
    downloaded = max(0, int(downloaded))
    device = (str(device or "") if downloaded > 0
              else READ_ONLINE if online else NOTHING_DOWNLOADED)
    next_check = (f"Next check {next_due:%H:%M}" if isinstance(next_due, datetime)
                  else AUTO_OFF)
    return [{"value": unread, "label": label},
            {"value": f"{downloaded} on this device", "label": device},
            {"value": library_home.caught_up_text(last_check, now), "label": next_check}]


def manual_hint(online: bool) -> str:
    """The Manual mode's hint: chapters are read online or downloaded."""
    return MANUAL_ONLINE if online else MANUAL_HINT


def status_pills(current: Any) -> list[dict]:
    """One pill per status, in the library's order; the current one
    selected."""
    selected = strings.status_key(current)
    return [{"key": key, "label": strings.status_label(key), "tone": strings.status_tone(key),
             "selected": key == selected}
            for key in strings.STATUS_ORDER]


def source_pair(manga: dict) -> tuple[str, str]:
    """(primary, backup) source domains, as the widget series page reads
    them: the first source (its URL when it names no domain), the second;
    without a list, the entry's single source."""
    sources = manga.get("sources")
    if isinstance(sources, list) and sources:
        first = sources[0] if isinstance(sources[0], dict) else {}
        second = sources[1] if len(sources) > 1 and isinstance(sources[1], dict) else {}
        primary = first.get("source", first.get("url", ""))
        return str(primary or ""), str(second.get("source", "") or "")
    return str(manga.get("source", "") or ""), ""


def health_text(health: dict) -> tuple[str, str]:
    """(words, tone) of a source's health status; "Not checked yet"
    without a known status."""
    status = health.get("status") if isinstance(health, dict) else None
    if status not in HEALTH:
        return NOT_CHECKED, "ink3"
    return HEALTH[status]


def checked_text(health: dict, now: datetime) -> str:
    """"checked 2 h ago" from the later of the last success and the last
    error; "" when neither is known."""
    if not isinstance(health, dict):
        return ""
    times = [t for t in (parse_time(health.get("last_success")),
                         parse_time(health.get("last_error"))) if t is not None]
    if not times:
        return ""
    age = relative(max(times, key=_local), now)
    return f"checked {age}" if age else ""


def health_line(health: dict, now: datetime) -> tuple[str, str]:
    """(text, tone) of a source's health: "Working · checked 2 h ago";
    "Not checked yet" without a known status."""
    text, tone = health_text(health)
    if text == NOT_CHECKED:
        return text, tone
    checked = checked_text(health, now)
    return (f"{text}{SEP}{checked}" if checked else text), tone


def backup_line(days: Any) -> str:
    """When the backup takes over (``fallback_delay_days``; the default
    for a missing or invalid value). The check that finds the primary
    lacking starts the wait, so without one the next check uses the backup."""
    if isinstance(days, bool) or not isinstance(days, int) or days < 0:
        days = DEFAULT_FALLBACK_DELAY_DAYS
    if days == 0:
        return "Takes over at the next check if the primary fails."
    span = "1 day" if days == 1 else f"{days} days"
    return f"Takes over if the primary fails for {span} in a row."


def sources(manga: dict, health_of: Callable[[str], dict], now: datetime,
            can_swap: bool = False) -> dict:
    """The sources card: the primary with its health, the backup with its
    rule."""
    primary, backup = source_pair(manga)
    if primary:
        health, tone = health_line(health_of(primary) or {}, now)
    else:
        health, tone = CHOOSE_SOURCE, "ink3"
    return {"primary": primary or NO_SOURCE, "primaryHealth": health, "primaryTone": tone,
            "hasPrimary": bool(primary), "backup": backup,
            "backupLine": backup_line(manga.get("fallback_delay_days")) if backup else "",
            "hasBackup": bool(backup), "canSwap": bool(backup) and can_swap}
