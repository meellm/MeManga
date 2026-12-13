"""The Notifications page's rows from the stored notifications (the widget
page's ``TYPE_TO_VARIANT``, ``_title_for`` and its rows): a title and a
mark by kind, the day and time, whether the stored error says more than
the message, and the name a screen reader reads. No Qt here."""

from __future__ import annotations

from datetime import datetime

from ..core.errors import has_more_detail
from .download_history import EARLIER, _when, day_label

KINDS = ("check", "download", "kindle", "warn", "error")
FILTERS = ("all", "new", "downloads", "system")

# kind: (title, icon, text, tone); the mark is the icon, or the text when
# there is no icon.
_KINDS = {
    "check": ("New chapters", "bell", "", "accent"),
    "download": ("Download finished", "download", "", "teal"),
    "kindle": ("Sent to Kindle", "check", "", "lilac"),
    "warn": ("Warning", "", "!", "amber"),
    "error": ("Error", "close", "", "red"),
}


def title_of(kind: str) -> str:
    """The row's title: the kind's name, else the kind with a capital
    letter, "Notification" when there is none."""
    kind = str(kind or "")
    if kind in _KINDS:
        return _KINDS[kind][0]
    return kind[:1].upper() + kind[1:] if kind else "Notification"


def mark_of(kind: str) -> tuple[str, str, str]:
    """(icon name, text, tone) of the row's mark; exactly one of the icon
    and the text is set."""
    _title, glyph, text, tone = _KINDS.get(str(kind or ""), ("", "bell", "", "ink3"))
    return glyph, text, tone


def key_of(notification: dict, index: int) -> str:
    """A row's key: the stored time and the entry's place counted from the
    oldest, so a key keeps naming the same entry when newer ones arrive
    and under every filter."""
    return f"{notification.get('timestamp', '')}|{index}"


def keys_of(notifications: list[dict]) -> list[str]:
    """The keys of the store's list, newest first."""
    count = len(notifications)
    return [key_of(entry, count - 1 - i) for i, entry in enumerate(notifications)]


def build(notifications: list[dict], unread_keys: set[str], now: datetime, *,
          keys: list[str] | None = None) -> list[dict]:
    """The rows of ``notifications`` (newest first); ``keys`` are their
    keys (by default those of a whole store list, :func:`keys_of`). A key
    in ``unread_keys`` is tinted. Entries whose time cannot be read come
    last, under "Earlier", without a time."""
    if keys is None:
        keys = keys_of(notifications)
    today = now.date()
    dated: list[tuple[dict, str, datetime | None]] = []
    undated: list[tuple[dict, str, datetime | None]] = []
    for entry, key in zip(notifications, keys):
        when = _when(entry.get("timestamp"))
        (dated if when is not None else undated).append((entry, key, when))
    rows: list[dict] = []
    last_day = None
    for entry, key, when in dated + undated:
        day_text = day_label(when.date(), today) if when is not None else EARLIER
        time_text = when.strftime("%H:%M") if when is not None else ""
        kind = str(entry.get("type") or "")
        title = title_of(kind)
        glyph, mark_text, tone = mark_of(kind)
        message = str(entry.get("message") or "")
        unread = key in unread_keys
        details = entry.get("details") or ""
        rows.append({
            "rowKey": key,
            "kind": kind,
            "titleText": title,
            "message": message,
            "glyph": glyph,
            "markText": mark_text,
            "tone": tone,
            "timeText": time_text,
            "dayText": day_text,
            "startsDay": day_text != last_day,
            "unread": unread,
            "hasDetails": bool(has_more_detail(message, str(details))
                               or entry.get("details_chars")),
            "a11yName": ", ".join(part for part in (
                title, message, f"{day_text} {time_text}".strip(),
                "unread" if unread else "") if part),
        })
        last_day = day_text
    return rows
