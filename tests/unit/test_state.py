"""Exhaustive tests for memanga.state.State.

State is the JSON-backed bag of everything-the-GUI-needs-to-remember.
We test every public method here, including edge cases (missing manga,
malformed numbers, idempotency, persistence round-trips).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]


# ─────────────────────────────────────────────────────────────────────────
# Construction + persistence
# ─────────────────────────────────────────────────────────────────────────


class TestStateLifecycle:
    def test_creates_config_dir_if_missing(self, isolated_home):
        from memanga.state import State
        d = isolated_home / "fresh-test"
        assert not d.exists()
        s = State(config_dir=d)
        assert d.exists()
        assert s.state_path.parent == d

    def test_starts_with_default_structure(self, state):
        # Default state has all the expected top-level keys.
        for key in ("manga", "notifications", "check_history",
                    "download_history", "source_health"):
            assert key in state._data, f"missing default key: {key}"

    def test_example_state_file_matches_real_structure(self, state):
        # examples/state.example.json is shipped as a schema reference, so
        # its keys must match what State actually writes (issue #407).
        example = json.loads(
            (REPO_ROOT / "examples" / "state.example.json").read_text(encoding="utf-8"))
        example.pop("_comment", None)
        defaults = state._default_state()
        assert set(example) == set(defaults)
        # A layout change bumps the version, so the example has to follow.
        assert example["schema_version"] == defaults["schema_version"]

        state.add_downloaded_chapter("One Piece", "1132")
        state.mark_chapter_read("One Piece", "1130")
        state.set_reading_progress("One Piece", "1130")
        state.update_last_check(new_chapters=2, downloaded=1)
        state.add_notification("check", "Found 2 new chapter(s)")
        state.add_download_history("One Piece", "1132", "pdf", "/tmp/x.pdf", 4.2)
        state.update_source_health("mangadex.org", True, latency_ms=220)

        entry = example["manga"]["One Piece"]
        assert set(entry) == set(state.get_manga_state("One Piece"))
        for chapter in entry["available_chapters"]:
            assert {"number", "title", "source", "source_url", "is_backup"} <= set(chapter)
        assert set(example["check_history"][0]) == set(state.get_check_history()[0])
        assert set(example["notifications"][0]) == set(state.get_notifications()[0])
        assert set(example["download_history"][0]) == set(state.get_download_history()[0])
        assert set(example["source_health"]["mangadex.org"]) == set(
            state.get_source_health("mangadex.org"))

    def test_flush_writes_json(self, state):
        state.add_notification("info", "hello")
        state.flush()
        assert state.state_path.exists()
        data = json.loads(state.state_path.read_text())
        assert any(n["message"] == "hello" for n in data["notifications"])

    def test_corrupted_state_file_falls_back_to_defaults(self, isolated_home):
        from memanga.state import State
        d = isolated_home / ".config" / "memanga"
        d.mkdir(parents=True, exist_ok=True)
        (d / "state.json").write_text("{this is not json")
        # Should not raise — falls back to defaults, and the damaged file
        # is kept for recovery (issue #243).
        s = State(config_dir=d)
        assert s.get_notifications() == []
        assert s.preserved_path.read_text() == "{this is not json"

    def test_get_set_arbitrary_key(self, state):
        state.set("custom_key", {"a": 1})
        assert state.get("custom_key") == {"a": 1}

    def test_dirty_flag_set_on_mutation(self, state):
        # Pristine state should not be dirty.
        state._dirty = False
        state.add_notification("info", "x")
        assert state._dirty is True


# ─────────────────────────────────────────────────────────────────────────
# Chapter tracking — downloaded / last / external / read (issue #18)
# ─────────────────────────────────────────────────────────────────────────


class TestChapterTracking:
    def test_add_downloaded_chapter_is_idempotent(self, state):
        state.add_downloaded_chapter("X", "5")
        state.add_downloaded_chapter("X", "5")
        assert state.get_downloaded_chapters("X") == ["5"]

    def test_is_chapter_downloaded(self, state):
        state.add_downloaded_chapter("X", "1")
        assert state.is_chapter_downloaded("X", "1")
        assert not state.is_chapter_downloaded("X", "2")
        assert not state.is_chapter_downloaded("Y", "1")

    def test_downloaded_part_labels_sort_by_leading_chapter(self, state):
        for chapter in ["10 Part 1", "Extra", "2 Part 1", "3.5 Part 1", "3"]:
            state.add_downloaded_chapter("X", chapter)

        assert state.get_downloaded_chapters("X") == [
            "Extra", "2 Part 1", "3", "3.5 Part 1", "10 Part 1"
        ]

    def test_remove_downloaded_chapter(self, state):
        # Issue #104: narrow removal drops only the downloaded record.
        state.add_downloaded_chapter("X", "1")
        state.add_downloaded_chapter("X", "2")
        assert state.remove_downloaded_chapter("X", "1") is True
        assert state.get_downloaded_chapters("X") == ["2"]
        assert not state.is_chapter_downloaded("X", "1")

    def test_remove_downloaded_chapter_keeps_read_state(self, state):
        # Read progress must survive the local file being removed.
        state.add_downloaded_chapter("X", "1")
        state.mark_chapter_read("X", "1")
        state.remove_downloaded_chapter("X", "1")
        assert not state.is_chapter_downloaded("X", "1")
        assert state.is_chapter_read("X", "1")

    def test_remove_downloaded_chapter_noop(self, state):
        # Unknown manga / chapter must not raise and return False.
        assert state.remove_downloaded_chapter("never", "1") is False
        state.add_downloaded_chapter("X", "1")
        assert state.remove_downloaded_chapter("X", "2") is False
        assert state.get_downloaded_chapters("X") == ["1"]

    def test_set_last_chapter(self, state):
        state.set_last_chapter("X", "10")
        assert state.get_last_chapter("X") == "10"

    def test_set_last_chapter_none_clears(self, state):
        state.set_last_chapter("X", "10")
        state.set_last_chapter("X", None)
        assert state.get_last_chapter("X") is None

    def test_get_last_chapter_unknown_manga(self, state):
        assert state.get_last_chapter("never-added") is None

    def test_get_manga_state_unknown_returns_empty(self, state):
        # Should not raise — returns an empty-ish dict.
        st = state.get_manga_state("never-added")
        assert isinstance(st, dict)

    def test_labelled_chapter_sorts_by_embedded_number(self, state):
        # Issue #107: reader prefetch can download labelled chapters like
        # "2 Part 1"; they must sort after "1" (by Chapter.numeric-style
        # extraction) or the reader's Next controls never find them.
        state.add_downloaded_chapter("X", "1")
        state.add_downloaded_chapter("X", "2 Part 1")
        assert state.get_downloaded_chapters("X") == ["1", "2 Part 1"]

    def test_labelled_chapters_interleave_with_plain_numbers(self, state):
        for ch in ["10 Part 1", "Chapter 2", "1", "3"]:
            state.add_downloaded_chapter("X", ch)
        assert state.get_downloaded_chapters("X") == [
            "1", "Chapter 2", "3", "10 Part 1"]

    def test_nonnumeric_chapter_keeps_sort_first_fallback(self, state):
        # Fully non-numeric labels keep the old 0.0 fallback (sort first).
        state.add_downloaded_chapter("X", "1")
        state.add_downloaded_chapter("X", "Extra")
        assert state.get_downloaded_chapters("X") == ["Extra", "1"]


class TestPartialChapters:
    """Accepted partial downloads stay visible and retryable (#117)."""

    def test_add_get_and_clear_partial_chapter(self, state):
        state.add_partial_chapter(
            "X",
            "5",
            source="mangadex.org",
            failed_pages=[3, 9],
            total_pages=40,
            path="/tmp/x.pdf",
            from_backup=True,
        )

        partial = state.get_partial_chapter("X", "5")
        assert partial["source"] == "mangadex.org"
        assert partial["failed_pages"] == [3, 9]
        assert partial["total_pages"] == 40
        assert partial["path"] == "/tmp/x.pdf"
        assert partial["from_backup"] is True
        assert "X" in state.get_all_partial_chapters()

        state.clear_partial_chapter("X", "5")

        assert state.get_partial_chapter("X", "5") is None

    def test_reset_manga_progress_clears_requeued_partial_records(self, state):
        state.add_downloaded_chapter("X", "1")
        state.add_downloaded_chapter("X", "5")
        state.add_partial_chapter("X", "1", failed_pages=[2], total_pages=20)
        state.add_partial_chapter("X", "5", failed_pages=[4], total_pages=20)

        state.reset_manga_progress("X", from_chapter=5)

        assert "1" in state.get_downloaded_chapters("X")
        assert "5" not in state.get_downloaded_chapters("X")
        assert "1" in state.get_partial_chapters("X")
        assert "5" not in state.get_partial_chapters("X")


class TestSavedChapterGroups:
    """Issue #400: a saved MangaDex chapter keeps its group record even
    when a later check refills the cached chapter list without it."""

    def test_record_round_trips_and_clears_with_download(self, state):
        state.add_downloaded_chapter("X", "1")
        state.set_chapter_groups("X", "1", "mangadex.org", ["g-a"], ["Group A"])
        assert state.get_chapter_groups("X", "1") == {
            "source": "mangadex.org", "group_ids": ["g-a"], "group_names": ["Group A"]}
        assert state.get_chapter_groups("X", "2") == {}
        state.remove_downloaded_chapter("X", "1")
        assert state.get_chapter_groups("X", "1") == {}

    def test_refreshed_list_keeps_group_of_saved_chapter(self, state):
        state.add_downloaded_chapter("X", "1")
        state.set_available_chapters("X", [
            {"number": "1", "source": "mangadex.org",
             "group_ids": ["g-a"], "group_names": ["Group A"]},
            {"number": "2", "source": "mangadex.org",
             "group_ids": ["g-a"], "group_names": ["Group A"]},
        ])
        # The next feed drops the group's uploads entirely.
        state.set_available_chapters("X", [{"number": "3", "group_ids": ["g-b"]}])
        assert state.get_chapter_groups("X", "1")["group_ids"] == ["g-a"]
        assert state.get_chapter_groups("X", "2") == {}  # never downloaded

    def test_refreshed_list_does_not_replace_existing_record(self, state):
        state.add_downloaded_chapter("X", "1")
        state.set_chapter_groups("X", "1", "mangadex.org", ["g-a"], ["Group A"])
        state.set_available_chapters("X", [{"number": "1", "group_ids": ["g-b"]}])
        state.set_available_chapters("X", [])
        assert state.get_chapter_groups("X", "1")["group_ids"] == ["g-a"]


class TestExternalChapters:
    def test_mark_and_check_external(self, state):
        state.mark_external_chapter("X", "3")
        assert state.is_external_chapter("X", "3")
        assert not state.is_external_chapter("X", "4")

    def test_external_chapters_list(self, state):
        state.mark_external_chapter("X", "1")
        state.mark_external_chapter("X", "2")
        ext = state.get_external_chapters("X")
        assert "1" in ext and "2" in ext

    def test_external_part_labels_sort_by_leading_chapter(self, state):
        for chapter in ["10 Part 1", "Extra", "2 Part 1", "3.5 Part 1", "3"]:
            state.mark_external_chapter("X", chapter)

        assert state.get_external_chapters("X") == [
            "Extra", "2 Part 1", "3", "3.5 Part 1", "10 Part 1"
        ]

    def test_available_chapters_set_and_get(self, state):
        chapters = [{"number": "1", "title": "first"},
                    {"number": "2", "title": "second"}]
        state.set_available_chapters("X", chapters)
        assert state.get_available_chapters("X") == chapters

    def test_available_chapter_count(self, state):
        state.set_available_chapters("X", [{"number": "1"}, {"number": "2"}])
        assert state.get_available_chapter_count("X") == 2

    def test_available_chapter_count_unknown_manga_is_zero(self, state):
        assert state.get_available_chapter_count("never") == 0


class TestReadChapters:
    """Issue #18 — per-chapter read tracking."""

    def test_mark_chapter_read_is_idempotent(self, state):
        state.mark_chapter_read("X", "5")
        state.mark_chapter_read("X", "5")
        assert state.get_read_chapters("X") == ["5"]
        assert state.get_read_counts("X") == (1, 0)

    def test_read_counts_unknown_manga_are_zero(self, state):
        assert state.get_read_counts("never") == (0, 0)

    def test_unmark_chapter_read(self, state):
        state.mark_chapter_read("X", "5")
        state.unmark_chapter_read("X", "5")
        assert state.get_read_chapters("X") == []

    def test_unmark_unknown_is_noop(self, state):
        state.unmark_chapter_read("never", "1")  # must not raise

    def test_is_chapter_read(self, state):
        state.mark_chapter_read("X", "1")
        assert state.is_chapter_read("X", "1")
        assert not state.is_chapter_read("X", "2")

    def test_blank_chapter_id_ignored(self, state):
        state.mark_chapter_read("X", "")
        state.mark_chapter_read("X", None)  # type: ignore
        assert state.get_read_chapters("X") == []


# ─────────────────────────────────────────────────────────────────────────
# Reading progress
# ─────────────────────────────────────────────────────────────────────────


class TestReadingProgress:
    def test_set_reading_progress_writes_chapter_and_timestamp(self, state):
        state.set_reading_progress("X", "7")
        rp = state.get_reading_progress("X")
        assert rp["last_chapter"] == "7"
        assert rp["last_read"]  # ISO timestamp string

    def test_get_continue_reading_picks_most_recent(self, state):
        state.set_reading_progress("Old", "1")
        # Ensure two distinct ISO timestamps.
        import time; time.sleep(0.01)
        state.set_reading_progress("New", "5")
        cr = state.get_continue_reading()
        assert cr["title"] == "New"

    def test_get_continue_reading_none_when_empty(self, state):
        assert state.get_continue_reading() is None


class TestStateLockCoverage:
    """Issue #224 — reader-position and catalogue-baseline mutators must
    hold the shared state lock like every other public method."""

    def test_remaining_public_mutators_use_shared_lock(self, state):
        from contextlib import contextmanager

        lock_entries = []
        original_locked = state._locked

        @contextmanager
        def recording_locked():
            lock_entries.append(True)
            with original_locked() as data:
                yield data

        state._locked = recording_locked

        state.set_reader_position("X", "1", mode="paged", page_index=2)
        state.clear_reader_position("X", "1")
        state.set_catalogue_baseline("X", 3)

        assert len(lock_entries) == 3, f"expected 3 shared lock entries, got {len(lock_entries)}"

    # Each mutator, its arguments, and a check for whether its write is
    # visible in ``_data``. The pairs below rotate so every mutator is both
    # the lock holder and the waiter.
    _MUTATORS = {
        "set_reader_position": (
            ("X", "1"), {"mode": "paged", "page_index": 9},
            lambda d: d["manga"]["X"]["reader_positions"].get("1", {}).get("page_index") == 9,
        ),
        "clear_reader_position": (
            ("X", "1"), {},
            lambda d: "1" not in d["manga"]["X"]["reader_positions"],
        ),
        "set_catalogue_baseline": (
            ("X", 7), {},
            lambda d: d["manga"]["X"]["catalogue_baseline"] == 7.0,
        ),
    }

    @pytest.mark.parametrize("holder,waiter", [
        ("set_reader_position", "clear_reader_position"),
        ("clear_reader_position", "set_catalogue_baseline"),
        ("set_catalogue_baseline", "set_reader_position"),
    ])
    def test_concurrent_mutators_are_serialized(self, state, holder, waiter):
        # Regression for the interleaving the lock-entry count can't show:
        # the holder is parked inside its critical section (in _mark_dirty)
        # and the waiter must block on the shared lock rather than mutate
        # alongside it. Events, not sleeps, sequence the threads.
        state.set_reader_position("X", "1", mode="paged", page_index=2)
        state.set_catalogue_baseline("X", 3)

        holder_inside = threading.Event()
        release_holder = threading.Event()
        waiter_attempted = threading.Event()
        dirty_order = []
        threads = {}

        class AttemptRecordingLock:
            def __init__(self, inner):
                self._inner = inner

            def __enter__(self):
                if threading.current_thread() is threads.get("waiter"):
                    waiter_attempted.set()
                return self._inner.__enter__()

            def __exit__(self, *exc):
                return self._inner.__exit__(*exc)

        def parking_mark_dirty():
            current = threading.current_thread()
            dirty_order.append(current.name)
            if current is threads["holder"]:
                holder_inside.set()
                assert release_holder.wait(timeout=5), "holder never released"
            state._dirty = True

        state._lock = AttemptRecordingLock(state._lock)
        state._mark_dirty = parking_mark_dirty

        errors = []

        def run(name):
            args, kwargs, _ = self._MUTATORS[name]
            try:
                getattr(state, name)(*args, **kwargs)
            except BaseException as exc:  # surfaced in the main thread
                errors.append(exc)

        threads["holder"] = threading.Thread(target=run, args=(holder,), name="holder")
        threads["waiter"] = threading.Thread(target=run, args=(waiter,), name="waiter")
        holder_applied = self._MUTATORS[holder][2]
        waiter_applied = self._MUTATORS[waiter][2]

        try:
            threads["holder"].start()
            assert holder_inside.wait(timeout=5), "holder never reached its critical section"
            threads["waiter"].start()
            assert waiter_attempted.wait(timeout=5), "waiter never tried the shared lock"

            # The waiter is now blocked on the lock the holder still owns,
            # so only the holder's write may be visible.
            assert holder_applied(state._data)
            assert not waiter_applied(state._data)
            assert dirty_order == ["holder"]
        finally:
            release_holder.set()
            for t in threads.values():
                if t.ident is not None:
                    t.join(timeout=5)

        assert not any(t.is_alive() for t in threads.values())
        assert errors == []
        assert dirty_order == ["holder", "waiter"]
        assert waiter_applied(state._data)

    @pytest.mark.parametrize("bad", [None, "", "abc", [1], {"ch": 1}, object()])
    def test_invalid_catalogue_baseline_keeps_existing_value(self, state, bad):
        # Regression: a non-numeric baseline is dropped without raising,
        # leaves the trusted high-water mark intact, and doesn't dirty
        # the state for the next flush.
        state.set_catalogue_baseline("X", 344.0)
        state.flush()
        assert state._dirty is False

        state.set_catalogue_baseline("X", bad)

        assert state.get_catalogue_baseline("X") == 344.0
        assert state._dirty is False

    def test_invalid_catalogue_baseline_on_new_manga_records_nothing(self, state):
        state.set_catalogue_baseline("Fresh", "not-a-number")
        assert state.get_catalogue_baseline("Fresh") is None


class TestReaderPosition:
    """Issue #106 — per-chapter in-reader resume position."""

    def test_set_and_get_paged_position(self, state):
        state.set_reader_position("X", "7", mode="paged", page_index=12)
        pos = state.get_reader_position("X", "7")
        assert pos["mode"] == "paged"
        assert pos["page_index"] == 12
        assert "scroll_ratio" not in pos
        assert pos["updated_at"]  # ISO timestamp string

    def test_set_and_get_scroll_position(self, state):
        state.set_reader_position("X", "7", mode="webtoon", scroll_ratio=0.42)
        pos = state.get_reader_position("X", "7")
        assert pos["mode"] == "webtoon"
        assert pos["scroll_ratio"] == pytest.approx(0.42)
        assert "page_index" not in pos

    def test_positions_are_per_chapter(self, state):
        state.set_reader_position("X", "1", mode="paged", page_index=3)
        state.set_reader_position("X", "2", mode="paged", page_index=9)
        assert state.get_reader_position("X", "1")["page_index"] == 3
        assert state.get_reader_position("X", "2")["page_index"] == 9

    def test_set_overwrites_previous(self, state):
        state.set_reader_position("X", "1", mode="paged", page_index=3)
        state.set_reader_position("X", "1", mode="webtoon", scroll_ratio=0.5)
        pos = state.get_reader_position("X", "1")
        assert pos["mode"] == "webtoon"
        assert "page_index" not in pos

    def test_page_index_clamped_nonnegative(self, state):
        state.set_reader_position("X", "1", mode="paged", page_index=-5)
        assert state.get_reader_position("X", "1")["page_index"] == 0

    def test_scroll_ratio_clamped_to_unit_range(self, state):
        state.set_reader_position("X", "1", mode="webtoon", scroll_ratio=1.7)
        assert state.get_reader_position("X", "1")["scroll_ratio"] == 1.0
        state.set_reader_position("X", "2", mode="webtoon", scroll_ratio=-0.3)
        assert state.get_reader_position("X", "2")["scroll_ratio"] == 0.0

    def test_page_anchor_fields_are_stored_only_when_given(self, state):
        state.set_reader_position("X", "1", mode="continuous", page_index=3,
                                  scroll_ratio=0.4, page_offset=1.6,
                                  page_count=12)
        pos = state.get_reader_position("X", "1")
        assert pos["page_offset"] == 1.0  # clamped to the page
        assert pos["page_count"] == 12
        state.set_reader_position("X", "2", mode="continuous", page_index=3,
                                  page_offset=-0.5, page_count=-4)
        pos = state.get_reader_position("X", "2")
        assert (pos["page_offset"], pos["page_count"]) == (0.0, 0)
        # Without them, the record keeps the shape older versions wrote.
        state.set_reader_position("X", "3", mode="single", page_index=2)
        assert set(state.get_reader_position("X", "3")) == {
            "mode", "updated_at", "page_index"}

    def test_chapter_keys_are_stringified(self, state):
        state.set_reader_position("X", 7, mode="paged", page_index=1)
        assert state.get_reader_position("X", "7")["page_index"] == 1

    def test_get_unknown_manga_or_chapter_returns_none(self, state):
        assert state.get_reader_position("never-added", "1") is None
        state.set_reader_position("X", "1", mode="paged", page_index=0)
        assert state.get_reader_position("X", "99") is None

    def test_clear_reader_position(self, state):
        state.set_reader_position("X", "1", mode="paged", page_index=4)
        state.clear_reader_position("X", "1")
        assert state.get_reader_position("X", "1") is None

    def test_clear_unknown_is_noop(self, state):
        state.clear_reader_position("never-added", "1")  # must not raise
        state.set_reader_position("X", "1", mode="paged", page_index=0)
        state.clear_reader_position("X", "99")  # must not raise

    def test_blank_chapter_id_ignored(self, state):
        state.set_reader_position("X", "", mode="paged", page_index=1)
        state.set_reader_position("X", None, mode="paged", page_index=1)
        assert state.get_manga_state("X").get("reader_positions", {}) == {}

    def test_old_state_file_without_reader_positions(self, state):
        # Entry created before the feature existed lacks the key entirely.
        state._ensure_manga_entry("Legacy")
        state._data["manga"]["Legacy"].pop("reader_positions", None)
        assert state.get_reader_position("Legacy", "1") is None
        state.clear_reader_position("Legacy", "1")  # must not raise
        state.set_reader_position("Legacy", "1", mode="paged", page_index=2)
        assert state.get_reader_position("Legacy", "1")["page_index"] == 2


# ─────────────────────────────────────────────────────────────────────────
# Notifications + filter API (issue #18)
# ─────────────────────────────────────────────────────────────────────────


class TestNotifications:
    def test_add_then_get(self, state):
        state.add_notification("info", "hello")
        n = state.get_notifications()
        assert len(n) == 1
        assert n[0]["message"] == "hello"
        assert n[0]["type"] == "info"

    def test_unread_count(self, state):
        state.add_notification("info", "a")
        state.add_notification("info", "b")
        assert state.get_unread_count() == 2
        state.mark_notifications_read()
        assert state.get_unread_count() == 0

    def test_clear_notifications(self, state):
        state.add_notification("info", "a")
        state.clear_notifications()
        assert state.get_notifications() == []

    def test_filter_by_category(self, state):
        state.add_notification("check", "new chapters")
        state.add_notification("download", "downloaded x")
        state.add_notification("error", "oops")
        assert all(n["type"] == "check"
                   for n in state.filter_notifications("new"))
        assert all(n["type"] == "download"
                   for n in state.filter_notifications("downloads"))
        assert all(n["type"] == "error"
                   for n in state.filter_notifications("system"))
        assert len(state.filter_notifications("all")) == 3

    def test_notification_capped_at_100(self, state):
        for i in range(150):
            state.add_notification("info", f"n{i}")
        assert len(state._data["notifications"]) <= 100


# ─────────────────────────────────────────────────────────────────────────
# Search history (issue #16 dependency)
# ─────────────────────────────────────────────────────────────────────────


class TestSearchHistory:
    def test_recent_queries_lifo(self, state):
        state.add_search_query("first")
        state.add_search_query("second")
        recents = state.get_recent_searches()
        assert recents[0] == "second"

    def test_dedupe_case_insensitive(self, state):
        state.add_search_query("Naruto")
        state.add_search_query("naruto")
        assert len(state.get_recent_searches()) == 1

    def test_capped_at_limit(self, state):
        for i in range(20):
            state.add_search_query(f"q{i}")
        assert len(state.get_recent_searches(limit=8)) <= 8

    def test_blank_query_ignored(self, state):
        state.add_search_query("")
        state.add_search_query("   ")
        assert state.get_recent_searches() == []

    def test_clear_search_history(self, state):
        state.add_search_query("x")
        state.clear_search_history()
        assert state.get_recent_searches() == []


# ─────────────────────────────────────────────────────────────────────────
# Source health
# ─────────────────────────────────────────────────────────────────────────


class TestSourceHealth:
    def test_success_updates_status_ok(self, state):
        state.update_source_health("mangadex.org", True, latency_ms=120)
        h = state.get_source_health("mangadex.org")
        assert h["status"] == "ok"
        assert h["latency_ms"] == 120

    def test_moderate_latency_stays_ok(self, state):
        # Sub-threshold responses are normal network variance, not a
        # problem — they must not be flagged. Regression test for the
        # old 500 ms threshold that painted healthy sources "warning".
        for latency in (589, 635, 711, state.SLOW_LATENCY_MS):
            state.update_source_health("ok.test", True, latency_ms=latency)
            assert state.get_source_health("ok.test")["status"] == "ok"

    def test_slow_latency_flagged_warning(self, state):
        state.update_source_health(
            "slow.test", True, latency_ms=state.SLOW_LATENCY_MS + 1,
        )
        assert state.get_source_health("slow.test")["status"] == "warning"

    def test_repeated_failures_escalate_to_error(self, state):
        for _ in range(4):
            state.update_source_health("dead.test", False, "timeout")
        assert state.get_source_health("dead.test")["status"] == "error"

    def test_get_all_source_health_returns_dict(self, state):
        state.update_source_health("a.test", True, latency_ms=50)
        state.update_source_health("b.test", True, latency_ms=80)
        all_h = state.get_all_source_health()
        assert "a.test" in all_h and "b.test" in all_h


# ─────────────────────────────────────────────────────────────────────────
# Reset / wipe behaviors
# ─────────────────────────────────────────────────────────────────────────


class TestResetManga:
    def test_reset_with_zero_clears_all(self, state):
        state.add_downloaded_chapter("X", "1")
        state.add_downloaded_chapter("X", "2")
        state.set_last_chapter("X", "2")
        state.reset_manga_progress("X", from_chapter=0)
        assert state.get_downloaded_chapters("X") == []
        assert state.get_last_chapter("X") is None

    def test_reset_with_threshold_keeps_lower_chapters(self, state):
        for c in ["1", "2", "3", "4", "5"]:
            state.add_downloaded_chapter("X", c)
        state.reset_manga_progress("X", from_chapter=3)
        kept = state.get_downloaded_chapters("X")
        # Only chapters strictly < 3 survive
        assert "1" in kept and "2" in kept
        assert "3" not in kept and "4" not in kept and "5" not in kept

    def test_reset_with_threshold_tolerates_nonnumeric_labels(self, state):
        # Issue #112: part-style labels like "2 Part 1" must not raise
        # during a partial reset, and their leading chapter number should
        # decide whether they are kept.
        for c in ["1", "2 Part 1", "2 Part 2", "3", "4"]:
            state.add_downloaded_chapter("X", c)
        state.reset_manga_progress("X", from_chapter=3)
        kept = state.get_downloaded_chapters("X")
        assert "1" in kept
        assert "2 Part 1" in kept and "2 Part 2" in kept
        assert "3" not in kept and "4" not in kept
        assert state.get_last_chapter("X") is None

    def test_reset_with_threshold_removes_part_labels_at_or_above_threshold(self, state):
        for c in ["Extra", "1", "2 Part 1", "3 Part 1", "3 Part 2", "10 Part 1"]:
            state.add_downloaded_chapter("X", c)

        state.reset_manga_progress("X", from_chapter=3)

        kept = state.get_downloaded_chapters("X")
        assert "Extra" in kept
        assert "1" in kept and "2 Part 1" in kept
        assert "3 Part 1" not in kept
        assert "3 Part 2" not in kept
        assert "10 Part 1" not in kept
        assert state.get_last_chapter("X") is None

    def test_reset_with_zero_clears_nonnumeric_labels(self, state):
        state.add_downloaded_chapter("X", "1")
        state.add_downloaded_chapter("X", "2 Part 1")
        state.reset_manga_progress("X", from_chapter=0)
        assert state.get_downloaded_chapters("X") == []

    def test_reset_with_threshold_handles_labelled_chapters(self, state):
        # float("2 Part 1") raises; the threshold filter must use the
        # same numeric extraction as the downloaded-list sort (issue #107).
        for c in ["1", "2 Part 1", "Chapter 3", "4"]:
            state.add_downloaded_chapter("X", c)
        state.reset_manga_progress("X", from_chapter=3)
        assert state.get_downloaded_chapters("X") == ["1", "2 Part 1"]

    def test_remove_manga(self, state):
        state.add_downloaded_chapter("X", "1")
        assert state.remove_manga("X") is True
        assert state.get_downloaded_chapters("X") == []
        assert state.remove_manga("never") is False

    def test_clear_all_resets_everything(self, state):
        state.add_notification("info", "x")
        state.add_search_query("q")
        state.clear_all()
        assert state.get_notifications() == []
        assert state.get_recent_searches() == []


# ─────────────────────────────────────────────────────────────────────────
# Download history
# ─────────────────────────────────────────────────────────────────────────


class TestDownloadHistory:
    def test_add_and_retrieve(self, state):
        state.add_download_history("X", "1", "pdf", "/tmp/x.pdf", 12.5)
        hist = state.get_download_history()
        assert hist[0]["title"] == "X"
        assert hist[0]["size_mb"] == 12.5

    def test_capped_at_200(self, state):
        for i in range(220):
            state.add_download_history("X", str(i), "pdf", "", 0.1)
        assert len(state._data["download_history"]) <= 200

    def test_source_and_flags_default_for_old_callers(self, state):
        state.add_download_history("X", "1", "pdf", "/tmp/x.pdf", 1.0, True)
        entry = state.get_download_history()[0]
        assert entry["kindle_sent"] is True
        assert (entry["source"], entry["from_backup"], entry["partial"]) == \
            (None, False, False)
        assert entry["deleted_after_send"] is False

    def test_deleted_after_send_is_stored(self, state):
        # Issue #338: a sent chapter whose local copy was deleted.
        state.add_download_history("X", "1", "pdf", "/tmp/x.pdf", 1.0, True,
                                   deleted_after_send=True)
        entry = state.get_download_history()[0]
        assert (entry["kindle_sent"], entry["deleted_after_send"]) == (True, True)

    def test_source_and_flags_are_stored(self, state):
        state.add_download_history("X", "1", "pdf", source="backup.test",
                                   from_backup=True, partial=True)
        entry = state.get_download_history()[0]
        assert (entry["source"], entry["from_backup"], entry["partial"]) == \
            ("backup.test", True, True)

    def test_remove_download_history_drops_only_that_title(self, state):
        # Issue #392: deleting a removed manga's history clears its log.
        state.add_download_history("X", "1", "pdf", "/tmp/x1.pdf", 1.0)
        state.add_download_history("Y", "1", "pdf", "/tmp/y1.pdf", 1.0)
        state.add_download_history("X", "2", "pdf", "/tmp/x2.pdf", 1.0)
        assert state.remove_download_history("X") == 2
        assert [e["title"] for e in state.get_download_history()] == ["Y"]
        assert state.remove_download_history("X") == 0


# ─────────────────────────────────────────────────────────────────────────
# Stats helpers used by Library + Downloads
# ─────────────────────────────────────────────────────────────────────────


class TestStats:
    def test_get_stats_shape(self, state):
        s = state.get_stats()
        assert "total_manga" in s and "total_chapters" in s

    def test_update_last_check_round_trips(self, state):
        state.update_last_check(new_chapters=3)
        assert state.get("last_check") is not None
