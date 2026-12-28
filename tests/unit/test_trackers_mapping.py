"""Tracker model and rules: statuses, chapter progress, links, settings.

Pure functions shared by the CLI and the desktop app; no network.
"""

from __future__ import annotations

import pytest

from memanga.trackers import mapping, model
from memanga.trackers.mapping import (ImportProjection, add_status,
                                      chapter_progress, clamp_progress, covered,
                                      download_baseline, export_status,
                                      import_projection, is_repeating,
                                      local_target, needs_push,
                                      read_elsewhere_marks, valid_progress)


# ── Import: remote status -> local status of a new series ───────────────

@pytest.mark.parametrize("provider, status, repeating, local, auto", [
    ("anilist", "CURRENT", False, "reading", True),
    ("anilist", "REPEATING", False, "reading", True),
    ("anilist", "PLANNING", False, "plan", True),
    ("anilist", "PAUSED", False, "on-hold", True),
    ("anilist", "DROPPED", False, "plan", False),
    ("anilist", "COMPLETED", False, "completed", True),
    ("mal", "reading", False, "reading", True),
    ("mal", "completed", True, "reading", True),
    ("mal", "reading", True, "reading", True),
    ("mal", "plan_to_read", False, "plan", True),
    ("mal", "on_hold", False, "on-hold", True),
    ("mal", "dropped", False, "plan", False),
    # Re-reading only counts on completed or reading entries.
    ("mal", "dropped", True, "plan", False),
    ("mal", "completed", False, "completed", True),
])
def test_import_projection_table(provider, status, repeating, local, auto):
    assert import_projection(provider, status, repeating) == ImportProjection(local, auto)


@pytest.mark.parametrize("provider, status", [
    ("anilist", "current"),       # statuses compare exactly
    ("anilist", "WATCHING"),
    ("anilist", ""),
    ("anilist", None),
    ("anilist", "reading"),       # another provider's value
    ("mal", "READING"),
    ("mal", "plan to read"),
    ("mal", "CURRENT"),
    ("mal", 1),
])
def test_unknown_statuses_are_skipped_not_guessed(provider, status):
    assert import_projection(provider, status) is None


def test_every_documented_status_has_a_projection():
    for status in mapping.ANILIST_STATUSES:
        assert import_projection("anilist", status) is not None, status
    for status in mapping.MAL_STATUSES:
        assert import_projection("mal", status) is not None, status


def test_only_dropped_entries_refuse_auto_download():
    for provider, statuses in (("anilist", mapping.ANILIST_STATUSES),
                               ("mal", mapping.MAL_STATUSES)):
        for status in statuses:
            projection = import_projection(provider, status)
            assert projection.allow_auto_download == (
                status.lower() != "dropped"), (provider, status)


def test_unknown_provider_is_refused():
    with pytest.raises(ValueError):
        import_projection("kitsu", "CURRENT")
    with pytest.raises(ValueError):
        add_status("kitsu")


@pytest.mark.parametrize("provider, status, flag, expected", [
    ("anilist", "REPEATING", False, True),
    ("anilist", "CURRENT", True, False),   # AniList has no flag
    ("mal", "completed", True, True),
    ("mal", "on_hold", True, False),
    ("mal", "reading", False, False),
])
def test_is_repeating(provider, status, flag, expected):
    assert is_repeating(provider, status, flag) is expected


# ── Export: status sent together with progress ──────────────────────────

@pytest.mark.parametrize("provider, local, remote, progress, total, expected", [
    # Case 1: local reading resumes a planned, paused or dropped entry.
    ("anilist", "reading", "PLANNING", 3, None, "CURRENT"),
    ("anilist", "reading", "PAUSED", 3, None, "CURRENT"),
    ("anilist", "reading", "DROPPED", 3, None, "CURRENT"),
    ("mal", "reading", "plan_to_read", 3, None, "reading"),
    ("mal", "reading", "on_hold", 3, 0, "reading"),
    ("mal", "reading", "dropped", 3, None, "reading"),
    # The imported projection of a dropped entry never resumes it.
    ("anilist", "plan", "DROPPED", 3, None, None),
    ("mal", "plan", "dropped", 3, None, None),
    ("anilist", "on-hold", "PAUSED", 3, None, None),
    # Case 2: reaching a known total on a current entry completes it.
    ("anilist", "reading", "CURRENT", 12, 12, "COMPLETED"),
    ("mal", "completed", "reading", 13, 12, "completed"),
    ("anilist", "reading", "CURRENT", 11, 12, None),
    ("anilist", "reading", "CURRENT", 12, None, None),
    ("anilist", "reading", "CURRENT", 12, 0, None),
    # Nothing else changes a remote status.
    ("anilist", "completed", "PLANNING", 12, 12, None),
    ("anilist", "dropped", "CURRENT", 3, None, None),
    ("mal", "reading", "completed", 3, 10, None),
])
def test_export_status_table(provider, local, remote, progress, total, expected):
    assert export_status(provider, local_status=local, remote_status=remote,
                         progress=progress, remote_total=total) == expected


@pytest.mark.parametrize("provider, remote, flag", [
    ("anilist", "REPEATING", False),
    ("mal", "completed", True),
    ("mal", "reading", True),
])
def test_rereading_entries_get_progress_only(provider, remote, flag):
    assert export_status(provider, local_status="reading", remote_status=remote,
                         remote_repeating=flag, progress=99, remote_total=10) is None


def test_add_always_writes_current():
    assert add_status("anilist") == "CURRENT"
    assert add_status("mal") == "reading"


# ── Chapter labels as progress ──────────────────────────────────────────

@pytest.mark.parametrize("label, expected", [
    ("12", 12),
    ("12.5", 12),
    ("10 Part 1", 10),
    ("Chapter 7", 7),
    (".5", 0),
    ("0", 0),
    (" 3 ", 3),
    (12, 12),
    (12.9, 12),
    ("Extra", None),
    ("", None),
    ("-1", None),
    ("-0.5", None),
    (float("nan"), None),
    (float("inf"), None),
    (True, None),  # read as the text "True": no number
])
def test_chapter_progress(label, expected):
    assert chapter_progress(label) == expected


def test_implausible_chapter_numbers_are_not_progress():
    assert chapter_progress(str(mapping.MAX_PROGRESS)) == mapping.MAX_PROGRESS
    assert chapter_progress(str(mapping.MAX_PROGRESS + 1)) is None
    assert chapter_progress("20240105") is None


@pytest.mark.parametrize("value, expected", [
    (0, 0), (5, 5), (mapping.MAX_PROGRESS, mapping.MAX_PROGRESS),
    (-1, None), (mapping.MAX_PROGRESS + 1, None), (True, None), ("5", None),
    (5.0, None), (None, None),
])
def test_valid_progress(value, expected):
    assert valid_progress(value) == expected


@pytest.mark.parametrize("read, external, upto, expected", [
    ([], [], None, None),
    (["Extra", "-1"], [], None, None),
    (["1", "2", "50"], [], None, 50),         # highest, not contiguous
    (["12.5"], [], None, 12),
    (["10 Part 1"], ["3"], None, 10),
    ([], ["8"], None, 8),
    (["3"], [], 40, 40),                       # imported progress counts
    (["41"], [], 40, 41),
    ([], [], 0, 0),
    (["2"], [], "40", 2),                      # malformed upto ignored
])
def test_local_target(read, external, upto, expected):
    assert local_target(read, external, upto) == expected


def test_local_target_ignores_cursor_like_inputs():
    # Only labels count; there is no input for the cursor or positions.
    assert local_target([], []) is None


@pytest.mark.parametrize("progress, total, expected", [
    (15, 12, 12), (10, 12, 10), (15, None, 15), (15, 0, 15), (15, True, 15),
])
def test_clamp_progress(progress, total, expected):
    assert clamp_progress(progress, total) == expected


@pytest.mark.parametrize("target, remote, expected", [
    (None, 0, False), (3, 3, False), (3, 5, False), (4, 3, True),
    (1, None, True), (0, None, False), (0, 0, False),
    # A present remote progress that is not valid is never written over.
    (1, "x", False), (5, 150000, False), (1, -1, False), (1, True, False),
    (5, 100000, False), (5, 3.0, False),
])
def test_needs_push_only_upward(target, remote, expected):
    assert needs_push(target, remote) is expected


# ── Imported progress -> read elsewhere, and the download baseline ──────

def test_read_elsewhere_marks_up_to_and_including_n():
    available = ["0", "1", "2", "10", "10 Part 1", "10 Part 2", "10.5", "11",
                 "Extra", "-1", ".5"]
    assert read_elsewhere_marks(10, available) == [
        "0", "1", "2", "10", "10 Part 1", "10 Part 2", ".5"]


@pytest.mark.parametrize("entry", [None, [], {}, {"read_elsewhere_upto": 2},
                                   {"read_elsewhere_upto": 2, "available_chapters": 5}])
def test_nothing_is_covered_without_a_list(entry):
    assert covered(entry) == set()


def test_covered_chapters_are_the_listed_ones_up_to_n_read_or_not():
    assert covered({"read_elsewhere_upto": 2, "external_chapters": ["1"], "available_chapters": [
        {"number": n} for n in ("1", "2", "2.5", None, "")] + ["3"]}) == {"1", "2"}


def test_read_elsewhere_marks_skip_read_and_marked_and_duplicates():
    marks = read_elsewhere_marks(3, ["1", "2", "2", "3", "4"],
                                 read=["1"], external=[3])
    assert marks == ["2"]


@pytest.mark.parametrize("upto", [None, 0, -1, "5", True, 5.0])
def test_read_elsewhere_marks_need_real_progress(upto):
    assert read_elsewhere_marks(upto, ["1", "2"]) == []


@pytest.mark.parametrize("upto, last, expected", [
    (40, None, "40"),
    (40, "", "40"),
    (40, "12", None),     # never lowered or replaced
    (40, "45", None),
    (0, None, None),
    (None, None, None),
    ("40", None, None),
])
def test_download_baseline(upto, last, expected):
    assert download_baseline(upto, last) == expected


# ── Remote entries and snapshots ────────────────────────────────────────

def test_remote_entry_round_trips_through_a_snapshot_record():
    entry = model.RemoteEntry(provider="anilist", media_id=101, status="DROPPED",
                              progress=10, total=None, repeating=False,
                              updated_at=1700000000, entry_id=9001)
    record = model.snapshot_record(entry, "2026-11-29T10:00:00")
    assert record["remote_status"] == "DROPPED"  # raw, never projected
    assert set(record) == set(model.SNAPSHOT_FIELDS)
    assert model.entry_from_record("anilist", record) == entry


@pytest.mark.parametrize("changes", [
    {"provider": "kitsu"}, {"media_id": 0}, {"media_id": True},
    {"media_id": "101"}, {"status": ""}, {"status": None}, {"progress": -1},
    {"progress": 1.5}, {"total": -1}, {"repeating": 1}, {"updated_at": "x"},
    {"entry_id": 0}, {"media_id": model.MAX_REMOTE_ID + 1},
])
def test_remote_entry_rejects_bad_values(changes):
    values = dict(provider="mal", media_id=2, status="reading")
    values.update(changes)
    with pytest.raises(ValueError):
        model.RemoteEntry(**values)


@pytest.mark.parametrize("record", [
    None, [], {}, {"media_id": 2}, {"media_id": 2, "remote_status": 5},
    {"media_id": "2", "remote_status": "reading"},
])
def test_malformed_records_read_as_no_entry(record):
    assert model.entry_from_record("mal", record) is None


def test_errors_carry_provider_and_retry_delay():
    error = model.RateLimited("slow down", provider="anilist", retry_after=30)
    assert isinstance(error, model.TrackerError)
    assert (error.provider, error.retry_after, str(error)) == ("anilist", 30, "slow down")
    for cls in (model.AuthRequired, model.Transient, model.Permanent):
        assert issubclass(cls, model.TrackerError)


# ── Series links ────────────────────────────────────────────────────────

@pytest.mark.parametrize("value", [
    {}, {"anilist": {"id": 1}}, {"anilist": {"id": 1}, "mal": {"id": 2}},
])
def test_valid_links(value):
    assert model.binding_problem(value) is None


@pytest.mark.parametrize("value", [
    None, [], "anilist:1", {"kitsu": {"id": 1}}, {"anilist": 1},
    {"anilist": {"id": "1"}}, {"anilist": {"id": 0}}, {"anilist": {"id": True}},
    {"anilist": {"id": 1.0}}, {"anilist": {"id": model.MAX_REMOTE_ID + 1}},
    {"anilist": {}}, {"anilist": {"id": 1, "account_id": 5}},
    {"mal": {"id": 2, "token": "x"}},
])
def test_strict_link_check_refuses_anything_else(value):
    assert model.binding_problem(value)


def test_lenient_link_reading_keeps_only_valid_ids():
    value = {"anilist": {"id": 1, "extra": "x"}, "mal": {"id": "2"},
             "kitsu": {"id": 3}}
    assert model.parse_bindings(value) == {"anilist": 1}
    assert model.parse_bindings("garbage") == {}
    assert model.manga_bindings({"title": "A"}) == {}


def test_set_and_remove_links_in_place():
    manga = {"title": "A", "trackers": {"mal": {"id": 2}, "kitsu": 1}}
    assert model.set_binding(manga, "anilist", 1) is True
    assert manga["trackers"] == {"anilist": {"id": 1}, "mal": {"id": 2}}
    assert model.set_binding(manga, "anilist", 1) is False
    assert model.remove_binding(manga, "mal") is True
    assert manga["trackers"] == {"anilist": {"id": 1}}
    assert model.remove_binding(manga, "mal") is False
    assert model.remove_binding(manga, "anilist") is True
    assert "trackers" not in manga
    with pytest.raises(ValueError):
        model.set_binding(manga, "anilist", 0)
    with pytest.raises(ValueError):
        model.set_binding(manga, "kitsu", 1)


# ── Settings checks ─────────────────────────────────────────────────────

SECRET = "sEcReT-value-0123456789abcdef"


@pytest.mark.parametrize("check, value, ok", [
    (model.anilist_client_id_problem, "", True),
    (model.anilist_client_id_problem, "12345", True),
    (model.anilist_client_id_problem, "123456789012", True),
    (model.anilist_client_id_problem, "1234567890123", False),
    (model.anilist_client_id_problem, "12a45", False),
    (model.anilist_client_id_problem, SECRET, False),
    (model.anilist_client_id_problem, " 12345", False),
    (model.mal_client_id_problem, "", True),
    (model.mal_client_id_problem, "0123456789abcdef0123456789abcdef", True),
    (model.mal_client_id_problem, "id with space", False),
    (model.mal_client_id_problem, "id&x=1", False),
    (model.redirect_uri_problem, "", True),
    (model.redirect_uri_problem, model.DEFAULT_MAL_REDIRECT_URI, True),
    (model.redirect_uri_problem, "http://127.0.0.1:8080/cb", True),
    (model.redirect_uri_problem, "http://[::1]:8080/", True),
    (model.redirect_uri_problem, "https://localhost:8080/cb", False),
    (model.redirect_uri_problem, "http://example.test:8080/cb", False),
    (model.redirect_uri_problem, "http://localhost/cb", False),
    (model.redirect_uri_problem, "http://localhost:0/cb", False),
    (model.redirect_uri_problem, "http://localhost:70000/cb", False),
    (model.redirect_uri_problem, "http://localhost:8080", False),
    (model.redirect_uri_problem, "http://localhost:8080/cb?x=1", False),
    (model.redirect_uri_problem, "http://localhost:8080/cb#x", False),
    (model.redirect_uri_problem, "http://user@localhost:8080/cb", False),
    (model.redirect_uri_problem, "http://localhost.example.test:8080/cb", False),
    (model.redirect_uri_problem, "http://localhost:8080/c b", False),
])
def test_setting_checks(check, value, ok):
    problem = check(value)
    assert (problem is None) is ok
    if problem:
        assert value not in problem  # never echoed
