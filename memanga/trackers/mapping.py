"""Status and chapter-progress rules between MeManga and the trackers.

Pure functions, shared by the CLI and the desktop app.

Statuses: the provider's raw status is always kept as it is (in the
snapshot); the local status of a new series is only a projection of it.
An entry dropped on a provider becomes a local plan-to-read entry that
is never offered auto-download, and nothing here turns that projection
back into a remote status.

Progress: both providers store one whole number of chapters read. In
MeManga three things are kept apart:

- the reader's cursor and in-chapter positions (opening a chapter): never
  progress;
- finished chapters, ``read_chapters`` (the reader reached the last page,
  or ``memanga read``), and chapters read elsewhere,
  ``external_chapters``: the local progress is the highest of them;
- ``read_elsewhere_upto``, the progress a tracker reported when it was
  imported or pulled: "chapters up to N were read elsewhere". It counts
  as progress, and each chapter becomes one of ``external_chapters``
  when it is first both listed and up to N. It never marks anything
  downloaded;
- ``unread_chapters``, those up to N marked unread by hand: N does not
  mark them again when a source lists them later.

A chapter label counts by its chapter value (``memanga.chapters``):
"12.5" is chapter 12 for progress, "10 Part 1" is 10, and a label with no
number ("Extra"), a negative number or an implausibly large one counts
for nothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, List, Optional, Set

from ..chapters import chapter_sort_key, chapter_value, format_chapter_value
from .model import ANILIST, MAL, check_provider

# ── Statuses ────────────────────────────────────────────────────────────

# Local statuses (gui/theme/tokens.py and cli.VALID_STATUSES).
READING = "reading"
PLAN = "plan"
ON_HOLD = "on-hold"
COMPLETED = "completed"

# Raw provider statuses.
ANILIST_STATUSES = (
    "CURRENT",
    "PLANNING",
    "COMPLETED",
    "DROPPED",
    "PAUSED",
    "REPEATING",
)
MAL_STATUSES = ("reading", "completed", "on_hold", "dropped", "plan_to_read")

_IMPORT_STATUS = {
    ANILIST: {
        "CURRENT": READING,
        "REPEATING": READING,
        "PLANNING": PLAN,
        "PAUSED": ON_HOLD,
        "COMPLETED": COMPLETED,
        "DROPPED": PLAN,
    },
    MAL: {
        "reading": READING,
        "plan_to_read": PLAN,
        "on_hold": ON_HOLD,
        "completed": COMPLETED,
        "dropped": PLAN,
    },
}
_DROPPED = {ANILIST: "DROPPED", MAL: "dropped"}
_CURRENT = {ANILIST: "CURRENT", MAL: "reading"}
_COMPLETED = {ANILIST: "COMPLETED", MAL: "completed"}
# Remote statuses that a local "reading" entry moves to current.
_RESUMABLE = {
    ANILIST: frozenset({"PLANNING", "PAUSED", "DROPPED"}),
    MAL: frozenset({"plan_to_read", "on_hold", "dropped"}),
}
# MAL keeps re-reading as a flag; it only means "reading again" on an
# entry that is completed or being read.
_MAL_REREAD_STATUSES = frozenset({"completed", "reading"})


@dataclass(frozen=True)
class ImportProjection:
    """What a remote entry becomes as a new local series."""

    status: str
    # False for an entry dropped on the provider: it is imported as
    # plan-to-read in manual mode and auto-download is never offered.
    allow_auto_download: bool


def is_repeating(provider: str, status: Any, repeating: bool = False) -> bool:
    """Whether the remote entry is being re-read (AniList ``REPEATING``,
    MAL ``is_rereading`` on a completed or reading entry)."""
    check_provider(provider)
    if provider == ANILIST:
        return status == "REPEATING"
    return repeating is True and status in _MAL_REREAD_STATUSES


def import_projection(
    provider: str, status: Any, repeating: bool = False
) -> Optional[ImportProjection]:
    """The local status for a new series imported from a remote entry,
    or None for a status this version does not know (the row is skipped,
    never guessed). Statuses compare exactly as the provider sends them."""
    check_provider(provider)
    if is_repeating(provider, status, repeating):
        return ImportProjection(READING, True)
    local = _IMPORT_STATUS[provider].get(status) if isinstance(status, str) else None
    if local is None:
        return None
    return ImportProjection(local, status != _DROPPED[provider])


def add_status(provider: str) -> str:
    """The status sent when progress adds a series to the provider's list."""
    return _CURRENT[check_provider(provider)]


def export_status(
    provider: str,
    *,
    local_status: Any,
    remote_status: Any,
    remote_repeating: bool = False,
    progress: int,
    remote_total: Optional[int] = None,
) -> Optional[str]:
    """The status to send together with a progress update, or None to
    send progress only.

    Only two cases change a remote status:

    1. the series is "reading" locally and the remote entry is planned,
       paused or dropped: it becomes current. An imported plan-to-read
       projection never does this; the user has to set Reading.
    2. ``progress`` reaches a known remote total on a current entry: it
       becomes completed.

    A re-read entry gets progress only.
    """
    check_provider(provider)
    if is_repeating(provider, remote_status, remote_repeating):
        return None
    if local_status == READING and remote_status in _RESUMABLE[provider]:
        return _CURRENT[provider]
    total = _positive(remote_total)
    if (
        total is not None
        and valid_progress(progress) is not None
        and progress >= total
        and remote_status == _CURRENT[provider]
    ):
        return _COMPLETED[provider]
    return None


# ── Chapter progress ────────────────────────────────────────────────────

# Labels above this are not chapter counts (a date such as "20240105",
# for example) and are never sent as progress.
MAX_PROGRESS = 99_999


def _positive(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def valid_progress(value: Any) -> Optional[int]:
    """``value`` as a progress count (whole number from 0 to
    MAX_PROGRESS), or None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 <= value <= MAX_PROGRESS else None


def chapter_progress(label: Any) -> Optional[int]:
    """The progress a finished chapter stands for: its chapter value,
    rounded down. None for a label without a number, a negative or
    non-finite number, or one above MAX_PROGRESS."""
    value = chapter_value(label)
    if value is None or not math.isfinite(value) or value < 0:
        return None
    return valid_progress(math.floor(value))


def local_target(
    read: Iterable[Any], external: Iterable[Any] = (), read_elsewhere_upto: Any = None
) -> Optional[int]:
    """The local progress of a series: the highest chapter among the
    finished and read-elsewhere chapters, or ``read_elsewhere_upto`` when
    that is higher. None when nothing counts.

    Highest, not contiguous: reading chapter 50 out of order counts as 50.
    Clamp it per provider with :func:`clamp_progress` before sending.
    """
    values = [
        p
        for p in (
            chapter_progress(label) for labels in (read, external) for label in labels
        )
        if p is not None
    ]
    upto = valid_progress(read_elsewhere_upto)
    if upto is not None:
        values.append(upto)
    return max(values) if values else None


def clamp_progress(progress: int, total: Optional[int] = None) -> int:
    """``progress`` limited to a known remote total (None or 0 means
    unknown)."""
    limit = _positive(total)
    return min(progress, limit) if limit is not None else progress


def needs_push(target: Optional[int], remote_progress: Any) -> bool:
    """Whether the local progress is ahead of the remote one. Progress is
    only ever raised, so equal or lower never needs a write.

    A missing remote progress (None) counts as 0. A remote progress that
    is present but not a valid progress (text, a boolean, negative, or
    above MAX_PROGRESS) is never ahead of: writing over it could lower
    the remote value."""
    if target is None:
        return False
    if remote_progress is None:
        return target > 0
    remote = valid_progress(remote_progress)
    if remote is None:
        return False
    return target > remote


def read_elsewhere_marks(
    upto: Any,
    available: Iterable[Any],
    read: Iterable[Any] = (),
    external: Iterable[Any] = (),
) -> List[str]:
    """Chapters of ``available`` to mark as read elsewhere for
    ``read_elsewhere_upto == upto``: every label whose chapter value is
    from 0 to ``upto`` and that is not already read or marked.

    "12.5" is after chapter 12, so ``upto`` 12 leaves it unread; "10 Part
    2" is part of chapter 10. Labels without a number, and negative ones,
    are never marked. Only ever adds; never touches downloads.
    """
    limit = valid_progress(upto)
    if not limit:
        return []
    done = {str(label) for label in read} | {str(label) for label in external}
    marks: List[str] = []
    for label in available:
        text = str(label)
        value = chapter_value(text)
        if value is None or not 0 <= value <= limit:
            continue
        if text not in done:
            done.add(text)
            marks.append(text)
    return marks


def _list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _listed(entry: Any) -> List[Any]:
    return [
        chapter.get("number")
        for chapter in _list(entry.get("available_chapters"))
        if isinstance(chapter, dict) and chapter.get("number") not in (None, "")
    ]


def covered(entry: Any) -> Set[str]:
    """The chapters of a series' state ``entry`` that
    ``read_elsewhere_upto`` has nothing more to say about: the listed ones
    it reaches, read or not, and those marked unread by hand. None for an
    entry of another shape, as an old file may hold."""
    if not isinstance(entry, dict):
        return set()
    reached = read_elsewhere_marks(entry.get("read_elsewhere_upto"), _listed(entry))
    return {*reached, *map(str, _list(entry.get("unread_chapters")))}


def mark_read_elsewhere(entry: Any, before: Set[str]) -> None:
    """Mark the chapters of ``entry`` that are :func:`covered` now and were
    not ``before`` the number rose or the list changed. One that was
    covered before and has no mark was marked unread by the reader, and
    stays so. Only ``external_chapters`` changes."""
    external = _list(entry.get("external_chapters"))
    marks = read_elsewhere_marks(
        entry.get("read_elsewhere_upto"),
        _listed(entry),
        _list(entry.get("read_chapters")),
        external,
    )
    new = [label for label in marks if label not in before]
    if new:
        entry["external_chapters"] = sorted([*external, *new], key=chapter_sort_key)


def download_baseline(upto: Any, last_chapter: Any) -> Optional[str]:
    """The ``last_chapter`` to record for an imported series that will
    auto-download, so that only chapters after ``upto`` are new.

    None when there is nothing to record: no progress, or a
    ``last_chapter`` already set (it is never lowered or replaced). The
    caller applies it only to a reading series with a source.
    """
    limit = valid_progress(upto)
    if not limit or last_chapter not in (None, ""):
        return None
    return format_chapter_value(float(limit))
