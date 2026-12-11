"""The series page's texts and numbers: the read button, relative ages,
the progress card, the facts and the status pills."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from memanga.gui.quick.viewmodels import detail_facts as df

NOW = datetime(2026, 12, 8, 15, 30)


# 4
@pytest.mark.parametrize("chapter, label", [
    (None, "Start reading"),
    ("", "Start reading"),
    ("12.0", "Resume Ch. 12"),
    ("12.5", "Resume Ch. 12.5"),
    (12, "Resume Ch. 12"),
])
def test_read_label(chapter, label):
    assert df.read_label(chapter) == label


# 5
@pytest.mark.parametrize("delta, text", [
    (timedelta(seconds=59), "just now"),
    (timedelta(seconds=60), "1 min ago"),
    (timedelta(minutes=59), "59 min ago"),
    (timedelta(minutes=60), "1 h ago"),
    (timedelta(hours=23), "23 h ago"),
    (timedelta(hours=24), "yesterday"),
    (timedelta(days=29), "29 days ago"),
    (timedelta(days=30), "1 month ago"),
    (timedelta(days=59), "1 month ago"),
    (timedelta(days=60), "2 months ago"),
    (timedelta(days=364), "12 months ago"),
    (timedelta(days=365), "1 year ago"),
    (timedelta(days=729), "1 year ago"),
    (timedelta(days=730), "2 years ago"),
    (timedelta(seconds=-30), "just now"),
    (timedelta(minutes=-5), ""),
])
def test_relative(delta, text):
    assert df.relative(NOW - delta, NOW) == text


def test_relative_without_a_time_and_with_an_aware_one():
    assert df.relative(None, NOW) == ""
    aware = (NOW - timedelta(hours=3)).astimezone(timezone.utc)
    assert df.relative(aware, NOW) == "3 h ago"


def test_parse_time():
    assert df.parse_time("2026-12-08T10:00:00") == datetime(2026, 12, 8, 10)
    assert df.parse_time("yesterday") is None
    assert df.parse_time(None) is None
    assert df.parse_time(NOW) is NOW


# 6
def test_progress_with_chapters():
    p = df.progress(12, 86, 3)
    assert (p["read"], p["total"], p["countText"], p["percentText"]) == (
        12, 86, "of 86 chapters read", "14%")
    assert p["readFraction"] == pytest.approx(12 / 86)
    assert p["newFraction"] == pytest.approx(3 / 86)
    assert p["a11y"] == "12 of 86 chapters read, 14 percent"


def test_progress_caps_new_and_read():
    assert df.progress(84, 86, 10)["newFraction"] == pytest.approx(2 / 86)
    over = df.progress(90, 86, 4)
    assert over["percentText"] == "100%"
    assert over["readFraction"] == pytest.approx(1.0)
    assert over["newFraction"] == pytest.approx(0.0)


def test_progress_without_chapters_and_singulars():
    none = df.progress(12, 0, 3)
    assert (none["countText"], none["percentText"], none["a11y"]) == (
        "chapters read", "", "12 chapters read")
    assert (none["readFraction"], none["newFraction"]) == (pytest.approx(0), pytest.approx(0))
    assert df.progress(1, 0, 0)["countText"] == "chapter read"
    assert df.progress(0, 1, 0)["countText"] == "of 1 chapter read"


# 7
def _facts(**overrides):
    values = {"read": 12, "total": 86,
              "latest": {"number": "86.0", "date": (NOW - timedelta(days=3)).isoformat()},
              "downloaded": 4, "device": "126 MB · EPUB",
              "last_check": NOW.replace(hour=14, minute=5).isoformat(),
              "next_due": NOW.replace(hour=16, minute=5), "now": NOW}
    values.update(overrides)
    return df.facts(**values)


def test_facts():
    assert _facts() == [
        {"value": "74 unread", "label": "Latest: Chapter 86, 3 days ago"},
        {"value": "4 on this device", "label": "126 MB · EPUB"},
        {"value": "Last checked 14:05", "label": "Next check 16:05"},
    ]


def test_facts_edges():
    facts = _facts(read=86, latest={"number": "86", "date": "not a time"}, downloaded=0,
                   last_check=None, next_due=None)
    assert facts[0] == {"value": "Caught up", "label": "Latest: Chapter 86"}
    assert facts[1] == {"value": "0 on this device", "label": "Nothing downloaded yet"}
    assert facts[2] == {"value": "Not checked yet", "label": "Auto-check is off"}
    assert _facts(total=0, latest=None)[0] == {"value": "No chapters yet", "label": ""}
    # Not looked at yet: no guessed format.
    assert _facts(device="")[1] == {"value": "4 on this device", "label": ""}


# S102
def test_latest_is_the_highest_listed_chapter():
    listing = [{"number": str(n)} for n in range(1, 125)]
    listing.insert(3, {"number": "Extra"})
    assert df.latest_listed(listing) == {"number": "124"}
    assert _facts(latest=df.latest_listed(listing))[0]["label"] == "Latest: Chapter 124"
    assert df.latest_listed([{"number": "10.5"}, {"number": "10"}]) == {"number": "10.5"}
    assert df.latest_listed([]) is None and df.latest_listed(None) is None
    assert df.latest_listed([{"number": "Oneshot"}, "odd"]) is None


# 8
def test_status_pills():
    pills = df.status_pills("plan")
    assert [p["key"] for p in pills] == ["reading", "plan", "on-hold", "completed", "dropped"]
    assert [p["label"] for p in pills] == ["Reading", "Plan to read", "On hold", "Completed",
                                           "Dropped"]
    assert [p["tone"] for p in pills] == ["accent", "lilac", "amber", "teal", "red"]
    assert [p["selected"] for p in pills] == [False, True, False, False, False]
    assert [p["selected"] for p in df.status_pills("paused")] == [
        False, False, True, False, False]
    assert not any(p["selected"] for p in df.status_pills("finished"))


@pytest.mark.parametrize("status, text, tone", [
    ("ok", "Working", "ink3"),
    ("warning", "Slow or failing", "amber"),
    ("error", "Failing", "red"),
    (None, "Not checked yet", "ink3"),
])
def test_the_sources_card_says_the_primarys_own_health(status, text, tone):
    manga = {"sources": [{"source": "primary.test", "url": "u"},
                         {"source": "backup.test", "url": "u"}]}
    health = {"primary.test": {"status": status}, "backup.test": {"status": "ok"}}
    card = df.sources(manga, health.get, NOW)
    assert (card["primaryHealth"], card["primaryTone"]) == (text, tone)
