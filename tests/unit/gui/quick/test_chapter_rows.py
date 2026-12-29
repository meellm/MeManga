"""The series page's chapter rows as plain data: the context read once,
the counts, the filters and order, and each row's texts and action."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from memanga.gui.quick.models.chapters import ROLES
from memanga.gui.quick.viewmodels import chapter_rows

NOW = datetime(2026, 12, 8, 12, 0)
TITLE = "Berserk"


def _ctx(**over) -> dict:
    ctx = {"title": TITLE, "merged": {}, "downloaded": set(), "read": set(),
           "external": set(), "partials": {}, "failed": {}, "undelivered": {},
           "unavailable": set(), "current": "", "position": None, "pending": set(),
           "has_source": True}
    ctx.update(over)
    for num in ctx["downloaded"] | ctx["external"] | set(ctx["failed"]) | ctx["pending"]:
        ctx["merged"].setdefault(num, {"number": num})
    return ctx


def _row(ctx, num, live=None, sending=None) -> dict:
    return dict(zip(ROLES, chapter_rows.row(ctx, num, live or {}, sending, NOW)))


class CountingState:
    """Counts the per-chapter state calls made around a real state."""

    def __init__(self, state):
        self._state = state
        self.group_calls = 0

    def get_chapter_groups(self, title, num):
        self.group_calls += 1
        return self._state.get_chapter_groups(title, num)

    def __getattr__(self, name):
        return getattr(self._state, name)


# 2
def test_context_merges_hides_removed_groups_and_asks_pending_sparingly(state, config):
    state.set_available_chapters(TITLE, [
        {"number": "1", "title": "Start"}, {"number": "2", "group_ids": ["gone"]},
        {"number": "3"}, {"number": "4"}])
    for num in ("1", "2", "5"):
        state.add_downloaded_chapter(TITLE, num)
    state.mark_external_chapter(TITLE, "6")
    state.add_partial_chapter(TITLE, "5", failed_pages=[3], total_pages=10)
    state.set_chapter_groups(TITLE, "2", "mangadex.org", ["gone"], ["Gone"])
    state.mark_chapter_read(TITLE, "1")
    state.set_reading_progress(TITLE, "1")
    config.set("mangadex.removed_group_ids", ["gone"])
    state.hidden_groups = lambda: {"gone"}
    asked = []

    def is_pending(task_id):
        asked.append(task_id)
        return task_id == f"{TITLE}:3"

    counting = CountingState(state)
    ctx = chapter_rows.context({"title": TITLE}, counting, config, is_pending)

    assert set(ctx["merged"]) == {"1", "2", "3", "4", "5", "6"}
    assert ctx["merged"]["1"]["title"] == "Start"
    assert ctx["merged"]["2"] == {"number": "2"}  # the removed group's entry is gone
    assert ctx["unavailable"] == {"2"}
    assert counting.group_calls == 3  # downloaded chapters only
    assert ctx["current"] == ""  # chapter 1 is read
    assert ctx["pending"] == {"3"}
    # Not downloaded (3, 4, 6) or partial (5); never 1 or 2.
    assert sorted(asked) == [f"{TITLE}:{n}" for n in ("3", "4", "5", "6")]
    assert ctx["has_source"] is True


def test_context_without_removed_groups_reads_no_groups(state, config):
    state.add_downloaded_chapter(TITLE, "1")
    counting = CountingState(state)
    ctx = chapter_rows.context({"title": TITLE}, counting, config, lambda _id: False)
    assert counting.group_calls == 0
    assert ctx["unavailable"] == set()


def test_context_current_and_position(state, config):
    state.add_downloaded_chapter(TITLE, "7")
    state.set_reading_progress(TITLE, "7")
    state.set_reader_position(TITLE, "7", "single", page_index=11, page_count=21)
    ctx = chapter_rows.context({"title": TITLE}, state, config, lambda _id: False)
    assert ctx["current"] == "7"
    assert ctx["position"] == (12, 21)

    state.set_reading_progress(TITLE, "8")  # not on disk
    ctx = chapter_rows.context({"title": TITLE}, state, config, lambda _id: False)
    assert ctx["current"] == ""
    assert ctx["position"] is None


def test_context_knows_what_reads_online(state, config):
    from quick_fakes import FakeReadOnline

    state.set_available_chapters(TITLE, [
        {"number": "1", "url": "https://source.test/1"}, {"number": "2"},
        {"number": "3", "url": "https://source.test/3"}])
    state.add_downloaded_chapter(TITLE, "3")
    seam = FakeReadOnline()
    ctx = chapter_rows.context({"title": TITLE}, state, config, lambda _id: False, seam)
    # 2 has no address; 3 is on disk.
    assert (ctx["online"], ctx["openable"]) == (True, {"1"})
    for on, up in ((False, True), (True, False)):
        seam.on = on
        ctx = chapter_rows.context({"title": TITLE}, state, config, lambda _id: False, seam,
                                   network_up=up)
        assert (ctx["online"], ctx["openable"]) == (False, set())
    ctx = chapter_rows.context({"title": TITLE}, state, config, lambda _id: False)
    assert (ctx["online"], ctx["openable"]) == (False, set())


# The completion pass: chapters that are not on disk, read online or not.
@pytest.mark.parametrize("over, sub, can_open", [
    ({"merged": {"1": {"number": "1"}}, "openable": {"1"}}, "New · reads online", True),
    ({"merged": {"1": {"number": "1"}}}, "New · not downloaded", False),
    ({"read": {"1"}, "merged": {"1": {"number": "1"}}, "openable": {"1"}},
     "Read · reads online", True),
    ({"read": {"1"}, "merged": {"1": {"number": "1"}}}, "Read · not on this device", False),
    ({"external": {"1"}, "openable": {"1"}}, "Read elsewhere · reads online", True),
    ({"external": {"1"}}, "Read elsewhere", False),
    # A failed or queued chapter is not opened online.
    ({"failed": {"1": {"error": "x"}}, "openable": {"1"}}, "Download failed", False),
    ({"pending": {"1"}, "openable": {"1"}}, "Waiting to download", False),
])
def test_rows_that_read_online(over, sub, can_open):
    row = _row(_ctx(**over), "1")
    assert (row["subLine"], row["canOpen"]) == (sub, can_open)
    if row["kind"] in ("remote", "readRemote", "external"):
        assert row["action"] == "download"


def test_context_without_a_source(state, config):
    ctx = chapter_rows.context({"title": TITLE, "sources": []}, state, config,
                               lambda _id: False)
    assert ctx["merged"] == {}
    assert ctx["has_source"] is False


def test_a_chapter_read_elsewhere_is_not_the_current_one(state, config):
    state.add_downloaded_chapter(TITLE, "7")
    state.set_reading_progress(TITLE, "7")
    state.set_reader_position(TITLE, "7", "single", page_index=11, page_count=21)
    state.mark_external_chapter(TITLE, "7")
    ctx = chapter_rows.context({"title": TITLE}, state, config, lambda _id: False)
    assert (ctx["current"], ctx["position"]) == ("", None)


# 3
def test_a_filter_counts_the_rows_it_shows():
    read, on_disk_read_elsewhere, partial, failed = "1", "2", "3", "4"
    read_in_both, read_elsewhere, partial_without_its_file, new = "5", "6", "7", "8"
    pages_missing = {"total_pages": 9, "failed_pages": [1]}
    ctx = _ctx(merged={new: {"number": new},
                       partial_without_its_file: {"number": partial_without_its_file}},
               downloaded={read, on_disk_read_elsewhere, partial},
               read={read, read_in_both},
               external={on_disk_read_elsewhere, read_in_both, read_elsewhere},
               failed={failed: {"error": "x"}},
               partials={partial: pages_missing, partial_without_its_file: pages_missing})
    counts = chapter_rows.counts(ctx)
    assert counts == {"all": 8, "downloaded": 3, "partial": 1, "not_downloaded": 5,
                      "unread": 4}
    assert counts == {flt: len(chapter_rows.visible(ctx, flt, "newest"))
                      for flt in chapter_rows.FILTERS}
    assert [n for n in chapter_rows.visible(ctx, "all", "oldest")
            if _row(ctx, n)["mark"] == "unread"] == chapter_rows.visible(ctx, "unread", "oldest")


# 4
def test_filters_and_order():
    ctx = _ctx(merged={n: {"number": n} for n in ("1", "2", "3", "4", "5", "6")},
               downloaded={"1", "2", "3"}, read={"1", "5"}, external={"2", "5", "6"},
               partials={"3": {"total_pages": 9}})
    visible = chapter_rows.visible
    assert visible(ctx, "all", "newest") == ["6", "5", "4", "3", "2", "1"]
    assert visible(ctx, "all", "oldest") == ["1", "2", "3", "4", "5", "6"]
    assert visible(ctx, "downloaded", "newest") == ["3", "2", "1"]
    assert visible(ctx, "partial", "newest") == ["3"]
    assert visible(ctx, "not_downloaded", "newest") == ["6", "5", "4"]
    # Read (1, 5) and read elsewhere, with the file (2) or without (6).
    assert visible(ctx, "unread", "newest") == ["4", "3"]


def test_order_follows_the_library_rule():
    ctx = _ctx(merged={n: {"number": n} for n in ("9", "10", "11", "10.5", "2")})
    assert chapter_rows.visible(ctx, "all", "oldest") == ["2", "9", "10", "10.5", "11"]
    assert chapter_rows.visible(ctx, "all", "newest") == ["11", "10.5", "10", "9", "2"]


# 5
@pytest.mark.parametrize("over, num, live, expected", [
    ({}, "1", {"1": ("downloading", 37)},
     ("downloading", "busy", "37%", "Downloading · 37%", "ink3")),
    ({}, "1", {"1": ("downloading", -1)}, ("downloading", "busy", "…", "Downloading", "ink3")),
    ({}, "1", {"1": ("queued", 0)}, ("queued", "busy", "Queued", "Waiting to download", "ink3")),
    ({"pending": {"1"}}, "1", {}, ("queued", "busy", "Queued", "Waiting to download", "ink3")),
    ({"downloaded": {"1"}, "partials": {"1": {"total_pages": 21, "failed_pages": [1, 2, 3]}}},
     "1", {}, ("partial", "retryPartial", "", "Partial · 3 of 21 pages missing", "amber")),
    ({"downloaded": {"1"}, "partials": {"1": {"failed_pages": [1]}}},
     "1", {}, ("partial", "retryPartial", "", "Partial · pages missing", "amber")),
    ({"failed": {"1": {"error": "HTTP 500"}}}, "1", {},
     ("failed", "retry", "", "Download failed", "red")),
    ({"downloaded": {"1"}, "unavailable": {"1"}}, "1", {},
     ("unavailable", "open", "", "Unavailable at the group's request", "ink3")),
    ({"downloaded": {"1"}, "current": "1", "position": (12, 21)}, "1", {},
     ("current", "continue", "", "Reading · page 12 of 21", "ink3")),
    ({"downloaded": {"1"}, "current": "1"}, "1", {},
     ("current", "continue", "", "Reading", "ink3")),
    ({"downloaded": {"1"}, "read": {"1"}}, "1", {},
     ("read", "open", "", "Read · on this device", "ink3")),
    ({"downloaded": {"1"}, "external": {"1"}}, "1", {},
     ("read", "open", "", "Read elsewhere · on this device", "ink3")),
    ({"downloaded": {"1"}, "external": {"1"}, "read": {"1"}}, "1", {},
     ("read", "open", "", "Read · on this device", "ink3")),
    ({"downloaded": {"1"}}, "1", {}, ("unread", "open", "", "Unread · on this device", "ink3")),
    ({"external": {"1"}}, "1", {}, ("external", "download", "", "Read elsewhere", "ink3")),
    ({"read": {"1"}, "merged": {"1": {"number": "1"}}}, "1", {},
     ("readRemote", "download", "", "Read · not on this device", "ink3")),
    ({"merged": {"1": {"number": "1"}}}, "1", {},
     ("remote", "download", "", "New · not downloaded", "ink3")),
    # Precedence: a partial being retried is downloading, a failed one
    # that is queued is queued.
    ({"downloaded": {"1"}, "partials": {"1": {"total_pages": 2}}}, "1",
     {"1": ("downloading", 5)}, ("downloading", "busy", "5%", "Downloading · 5%", "ink3")),
    ({"failed": {"1": {"error": "x"}}, "pending": {"1"}}, "1", {},
     ("queued", "busy", "Queued", "Waiting to download", "ink3")),
])
def test_row_kinds(over, num, live, expected):
    row = _row(_ctx(**over), num, live)
    assert (row["kind"], row["action"], row["busyText"], row["subLine"],
            row["subTone"]) == expected
    assert row["canOpen"] is (num in over.get("downloaded", set()))
    assert row["send"] == ""


def test_marks_and_weight():
    assert (_row(_ctx(downloaded={"1"}, read={"1"}), "1")["mark"],
            _row(_ctx(downloaded={"1"}, read={"1"}), "1")["strong"]) == ("read", False)
    unread = _row(_ctx(downloaded={"1"}), "1")
    assert (unread["mark"], unread["strong"]) == ("unread", True)
    external = _row(_ctx(external={"1"}), "1")
    assert (external["mark"], external["strong"]) == ("read", False)
    current = _row(_ctx(downloaded={"1"}, current="1"), "1")
    assert (current["mark"], current["strong"]) == ("unread", True)
    # Busy and failed rows mark by read.
    for where in ("read", "external"):
        for over in ({"pending": {"1"}}, {"failed": {"1": {"error": "x"}}},
                     {"downloaded": {"1"}, "partials": {"1": {"total_pages": 9}}}):
            busy = _row(_ctx(**{where: {"1"}}, **over), "1")
            assert (busy["mark"], busy["strong"]) == ("read", False)


def test_failed_tooltip_is_redacted_and_bounded():
    home = str(Path.home())
    error = f"Saving to {home}/Manga failed: " + "x" * 900
    tip = _row(_ctx(failed={"1": {"error": error}}), "1")["subTip"]
    assert tip.startswith("Saving to ~/Manga failed: ")
    assert home not in tip
    assert tip.endswith("more characters cut]")
    assert len(tip) < len(error)
    assert _row(_ctx(failed={"1": {}}), "1")["subTip"] == ""


# 6
@pytest.mark.parametrize("text, expected", [
    ("", "Chapter 5"), (None, "Chapter 5"), ("  ", "Chapter 5"),
    ("Chapter 5: The End", "Chapter 5: The End"), ("ch. 5 - End", "ch. 5 - End"),
    ("The End", "Chapter 5 · The End"), ("Two\nlines", "Chapter 5 · Two lines"),
])
def test_titles(text, expected):
    assert chapter_rows.row_title("5", text) == expected


FRIEREN = "Sousou no Frieren"


@pytest.mark.parametrize("text, expected", [
    ("Sousou no Frieren Chapter 301", "Chapter 301"),
    ("SOUSOU  NO frieren chapter 301", "chapter 301"),
    ("Sousou No Frieren - The Journey", "Chapter 12 · The Journey"),
    ("Sousou no Frieren – The Journey", "Chapter 12 · The Journey"),
    ("Sousou no Frieren — The Journey", "Chapter 12 · The Journey"),
    ("Sousou no Frieren: The Journey", "Chapter 12 · The Journey"),
    ("Sousou no Frieren · The Journey", "Chapter 12 · The Journey"),
    ("Sousou no Frieren | The Journey", "Chapter 12 · The Journey"),
    ("Sousou no Frieren-The Journey", "Chapter 12 · The Journey"),
    ("Sousou no Frieren", "Chapter 12"),
    ("sousou no frieren :", "Chapter 12"),
    ("Sousou no Frierens", "Chapter 12 · Sousou no Frierens"),
    ("The Journey", "Chapter 12 · The Journey"),
    ("Chapter 12: Sousou no Frieren", "Chapter 12: Sousou no Frieren"),
    ("", "Chapter 12"),
])
def test_a_title_leaves_out_the_series(text, expected):
    assert chapter_rows.row_title("12", text, FRIEREN) == expected
    assert chapter_rows.row_title("12", text, "  sousou   NO frieren ") == expected


@pytest.mark.parametrize("text, expected", [
    ("Berserker's Rest", "Chapter 12 · Berserker's Rest"),
    ("Berserk Chapter 12", "Chapter 12"),
])
def test_only_the_series_as_a_whole_word_goes(text, expected):
    assert chapter_rows.row_title("12", text, "Berserk") == expected


@pytest.mark.parametrize("series", ["", None, "   "])
def test_no_series_keeps_the_title(series):
    assert chapter_rows.row_title("12", "Berserk Chapter 12", series) == \
        "Chapter 12 · Berserk Chapter 12"
    assert chapter_rows.row_title("12", "Eclipse", series) == "Chapter 12 · Eclipse"


def test_a_row_shows_the_title_without_the_series():
    ctx = _ctx(title=FRIEREN, downloaded={"301"},
               merged={"301": {"number": "301", "title": "Sousou no Frieren Chapter 301"}})
    row = _row(ctx, "301")
    assert row["title"] == "Chapter 301"
    assert row["a11yName"] == "Chapter 301, Unread, on this device"
    ctx["merged"]["301"]["title"] = "Sousou no Frieren - Departure"
    assert _row(ctx, "301")["title"] == "Chapter 301 · Departure"


# 7
def test_dates():
    assert chapter_rows.row_date("2026-12-05T10:00:00", NOW) == "3 days ago"
    assert chapter_rows.row_date("2026-12-08", NOW) == "12 h ago"
    assert chapter_rows.row_date("last week", NOW) == "last week"
    assert chapter_rows.row_date("2030-01-01T00:00:00", NOW) == "2030-01-01"
    assert chapter_rows.row_date("", NOW) == ""
    assert chapter_rows.row_date(None, NOW) == ""
    row = _row(_ctx(merged={"1": {"number": "1", "date": "2026-12-07T12:00:00"}}), "1")
    assert row["date"] == "yesterday"


# 8
def test_undelivered_rows():
    undelivered = {"1": {"error": "SMTP refused"}, "2": {"error": "Too big"}, "3": {}}
    ctx = _ctx(downloaded={"1", "2", "3"},
               partials={"2": {"total_pages": 4, "failed_pages": [1]}}, undelivered=undelivered)
    plain = _row(ctx, "1")
    assert plain["subLine"] == "Unread · on this device · Not sent to Kindle"
    assert plain["subTip"] == "SMTP refused"
    assert plain["send"] == ""  # no Send button without a sending set
    partial = _row(ctx, "2", sending={(TITLE, "2")})
    assert partial["subLine"] == "Partial · 1 of 4 pages missing · Not sent to Kindle"
    assert partial["send"] == "sending"
    assert _row(ctx, "1", sending=set())["send"] == "send"
    assert _row(ctx, "3", sending=set())["subTip"] == ""
    # Not on disk: nothing to send.
    assert _row(_ctx(undelivered=undelivered, merged={"1": {"number": "1"}}), "1",
                sending=set())["send"] == ""


# 9
def test_accessible_names():
    ctx = _ctx(downloaded={"12"}, merged={"12": {"number": "12", "title": "Eclipse"}})
    assert _row(ctx, "12")["a11yName"] == "Chapter 12 · Eclipse, Unread, on this device"
    assert _row(_ctx(merged={"3": {"number": "3"}}), "3")["a11yName"] == \
        "Chapter 3, New, not downloaded"
    assert _row(_ctx(merged={"3": {"number": "3"}}, openable={"3"}), "3")["a11yName"] == \
        "Chapter 3, New, reads online"


def test_percent():
    assert chapter_rows.percent(37, 100) == 37
    assert chapter_rows.percent(1, 3) == 33
    assert chapter_rows.percent(100, 100) == 99
    assert chapter_rows.percent(-1, 10) == 0
    assert chapter_rows.percent(1, 0) == -1
    assert chapter_rows.percent("x", 10) == -1
    assert chapter_rows.percent(None, None) == -1


UNSENT = {"error": "SMTP refused"}


def _menu(ctx, num, sending=None, network_up=True) -> list[dict]:
    return chapter_rows.menu(ctx, _row(ctx, num, sending=sending), network_up)


def _labels(items) -> list[str]:
    """The labels in order, "-" for a separator."""
    return [text for item in items
            for text in (["-"] if item["separatorBefore"] else []) + [item["label"]]]


@pytest.mark.parametrize("over, num, labels", [
    ({"downloaded": {"1"}}, "1", ["Read", "-", "Mark as read"]),
    ({"downloaded": {"1"}, "read": {"1"}}, "1", ["Read", "-", "Mark as unread"]),
    ({"downloaded": {"1"}, "current": "1"}, "1", ["Read", "-", "Mark as read"]),
    ({"merged": {"1": {}}, "openable": {"1"}}, "1",
     ["Read online", "-", "Mark as read", "-", "Download"]),
    ({"merged": {"1": {}}}, "1", ["Mark as read", "-", "Download"]),
    ({"failed": {"1": {}}}, "1", ["Mark as read", "-", "Retry download"]),
    ({"pending": {"1"}}, "1", ["Mark as read"]),
    ({"downloaded": {"1"}, "unavailable": {"1"}, "undelivered": {"1": UNSENT}}, "1",
     ["Mark as read"]),
    ({"downloaded": {"1", "2"}, "read": {"2"}}, "2",
     ["Read", "-", "Mark as unread", "Mark previous as read"]),
    ({"downloaded": {"1", "2"}, "read": {"1"}}, "2", ["Read", "-", "Mark as read"]),
    ({"downloaded": {"2"}, "external": {"1"}}, "2", ["Read", "-", "Mark as read"]),
    ({"downloaded": {"1", "2"}, "external": {"2"}}, "2",
     ["Read", "-", "Mark as unread", "Mark previous as read"]),
    ({"external": {"1"}}, "1", ["Mark as unread", "-", "Download"]),
    # Every place of the menu is taken.
    ({"downloaded": {"1", "2"}, "partials": {"2": {"total_pages": 9}},
      "undelivered": {"2": UNSENT}}, "2",
     ["Read", "-", "Mark as read", "Mark previous as read", "-", "Retry download",
      "Send to Kindle again"]),
], ids=["on-disk", "read", "reading", "online", "remote", "failed", "queued", "unavailable",
        "read-with-unread-before", "nothing-unread-before", "read-elsewhere-before",
        "elsewhere-with-unread-before", "elsewhere-not-on-disk", "all"])
def test_the_menu_lists_what_applies(over, num, labels):
    assert _labels(_menu(_ctx(**over), num, sending=set())) == labels


def test_the_menu_while_offline_and_while_sending():
    remote = _ctx(merged={"1": {}})
    assert [(i["id"], i["enabled"]) for i in _menu(remote, "1", network_up=False)] == [
        ("markRead", True), ("download", False)]
    failed = _ctx(failed={"1": {}})
    assert [(i["id"], i["enabled"]) for i in _menu(failed, "1", network_up=False)] == [
        ("markRead", True), ("retry", False)]
    unsent = _ctx(downloaded={"1"}, undelivered={"1": UNSENT})
    assert "send" not in [i["id"] for i in _menu(unsent, "1", sending={(TITLE, "1")})]


def test_up_to_follows_the_reading_order():
    ctx = _ctx(merged={n: {} for n in ("10", "2", "10.5", "1", "11", "9")})
    assert chapter_rows.up_to(ctx, "10") == ["1", "2", "9", "10"]
    assert chapter_rows.up_to(ctx, "10.5") == ["1", "2", "9", "10", "10.5"]
