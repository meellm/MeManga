"""The Notifications page's rows (S26, NT01 and NT03): titles and marks by
kind, real days, the details link and the names a screen reader reads.
Ports the row parts of ``pages/test_pages.py::TestNotificationsPage``."""

from __future__ import annotations

from datetime import datetime

import pytest

from memanga.gui.quick.models.notifications import ROLES
from memanga.gui.quick.viewmodels import notification_rows as rows

NOW = datetime(2026, 12, 9, 15, 0)


def _entry(kind="check", message="Found 2 new chapter(s)", when="2026-12-09T14:05:00",
           read=False, **extra):
    return {"type": kind, "message": message, "timestamp": when, "read": read, **extra}


# 1
@pytest.mark.parametrize("kind, title, mark", [
    ("check", "New chapters", ("bell", "", "accent")),
    ("download", "Download finished", ("download", "", "teal")),
    ("kindle", "Sent to Kindle", ("check", "", "lilac")),
    ("warn", "Warning", ("", "!", "amber")),
    ("error", "Error", ("close", "", "red")),
    ("system", "System", ("bell", "", "ink3")),
    ("", "Notification", ("bell", "", "ink3")),
])
def test_titles_marks_and_tones_by_kind(kind, title, mark):
    assert rows.title_of(kind) == title
    assert rows.mark_of(kind) == mark
    (row,) = rows.build([_entry(kind)], set(), NOW)
    assert (row["kind"], row["titleText"]) == (kind, title)
    assert (row["glyph"], row["markText"], row["tone"]) == mark
    assert set(row) == set(ROLES)


# 2
def test_rows_are_grouped_by_real_days():
    built = rows.build([
        _entry(when="2026-12-09T14:05:00"),
        _entry(when="2026-12-09T09:30:00"),
        _entry(when="2026-12-08T22:10:00"),
        _entry(when="2026-12-01T08:00:00"),
        _entry(when="2025-11-30T08:00:00"),
    ], set(), NOW)
    assert [r["dayText"] for r in built] == ["Today", "Today", "Yesterday", "Tue 1 Dec",
                                             "Sun 30 Nov 2025"]
    assert [r["startsDay"] for r in built] == [True, False, True, True, True]
    assert [r["timeText"] for r in built] == ["14:05", "09:30", "22:10", "08:00", "08:00"]


# 3
def test_an_unreadable_timestamp_goes_last_without_a_time():
    built = rows.build([_entry(when="not a time", message="odd"), _entry(message="fine")],
                       set(), NOW)
    assert [r["message"] for r in built] == ["fine", "odd"]
    assert (built[1]["dayText"], built[1]["timeText"], built[1]["startsDay"]) == (
        "Earlier", "", True)


# 4
def test_details_only_when_the_error_says_more():
    same = _entry("error", "Check failed: Blue Lock - timed out",
                  details="Check failed: Blue Lock - timed out")
    longer = _entry("error", "Check failed: Blue Lock - timed out",
                    details="Traceback (most recent call last):\n  timed out after 30 s")
    counted = _entry("error", "Check failed: Blue Lock - timed out", details_chars=250_000)
    plain = _entry("error", "Check failed: Blue Lock - timed out")
    built = rows.build([same, longer, counted, plain], set(), NOW)
    assert [r["hasDetails"] for r in built] == [False, True, True, False]


# 5
def test_keys_are_stable_across_filters():
    entries = [_entry("error", when="2026-12-09T14:05:00"),
               _entry("check", when="2026-12-09T13:00:00"),
               _entry("error", when="2026-12-09T12:00:00")]
    keys = rows.keys_of(entries)
    assert keys == ["2026-12-09T14:05:00|2", "2026-12-09T13:00:00|1",
                    "2026-12-09T12:00:00|0"]
    # A newer entry does not change the older ones' keys.
    assert rows.keys_of([_entry(when="2026-12-09T15:00:00"), *entries])[1:] == keys
    errors = rows.build([entries[0], entries[2]], set(), NOW, keys=[keys[0], keys[2]])
    assert [r["rowKey"] for r in errors] == [keys[0], keys[2]]
    assert rows.build(entries, set(), NOW)[2]["rowKey"] == keys[2]


# 6
def test_accessible_name_says_unread_only_when_tinted():
    entry = _entry("error", "Check failed: Blue Lock - timed out")
    (key,) = rows.keys_of([entry])
    (tinted,) = rows.build([entry], {key}, NOW)
    (plain,) = rows.build([entry], set(), NOW)
    assert tinted["unread"] is True and plain["unread"] is False
    assert tinted["a11yName"] == "Error, Check failed: Blue Lock - timed out, Today 14:05, unread"
    assert plain["a11yName"] == "Error, Check failed: Blue Lock - timed out, Today 14:05"
    (odd,) = rows.build([_entry(when="", message="")], set(), NOW)
    assert odd["a11yName"] == "New chapters, Earlier"
