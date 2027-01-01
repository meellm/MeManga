"""Tests for the focused state stores behind State (issue #225).

The stores split State's rules by domain but share one state.json, one
lock and one dirty flag. These tests pin:
  - the compatibility wrappers: every flat State method still exists,
    keeps its signature and forwards every argument to its store;
  - the shared backend: stores see the same data, lock and save path;
  - schema compatibility: existing state files load and save unchanged,
    and store writes produce the same keys as before;
  - common CLI and GUI state flows through the store APIs, persisted and
    read back through the old flat methods.
"""

from __future__ import annotations

import inspect
import json
import random
from contextlib import contextmanager

import pytest


# Flat State method -> (store attribute, store method).
WRAPPERS = {
    # state.library
    "merge_missing_manga_state": ("library", "merge_missing"),
    "get_manga_state": ("library", "get_entry"),
    "get_last_chapter": ("library", "get_last_chapter"),
    "set_last_chapter": ("library", "set_last_chapter"),
    "get_downloaded_chapters": ("library", "get_downloaded"),
    "add_downloaded_chapter": ("library", "add_downloaded"),
    "is_chapter_downloaded": ("library", "is_downloaded"),
    "remove_downloaded_chapter": ("library", "remove_downloaded"),
    "set_chapter_groups": ("library", "set_chapter_groups"),
    "get_chapter_groups": ("library", "get_chapter_groups"),
    "mark_external_chapter": ("library", "mark_external"),
    "get_external_chapters": ("library", "get_external"),
    "is_external_chapter": ("library", "is_external"),
    "get_read_counts": ("library", "get_read_counts"),
    "reset_manga_progress": ("library", "reset_progress"),
    "rename_manga": ("library", "rename"),
    "has_manga_history": ("library", "has_history"),
    "remove_manga": ("library", "remove"),
    # state.backups
    "get_pending_backup": ("backups", "get_pending"),
    "set_pending_backup": ("backups", "set_pending"),
    "keep_pending_backups": ("backups", "keep_pending"),
    "clear_pending_backup": ("backups", "clear_pending"),
    "clear_all_pending_backups": ("backups", "clear_all_pending"),
    "get_all_pending_backups": ("backups", "get_all_pending"),
    "set_suspicious_batch": ("backups", "set_suspicious_batch"),
    "get_suspicious_batch": ("backups", "get_suspicious_batch"),
    "clear_suspicious_batch": ("backups", "clear_suspicious_batch"),
    # state.failures
    "add_failed_chapter": ("failures", "add_failed"),
    "get_failed_chapters": ("failures", "get_failed"),
    "get_all_failed_chapters": ("failures", "get_all_failed"),
    "clear_failed_chapter": ("failures", "clear_failed"),
    "add_partial_chapter": ("failures", "add_partial"),
    "get_partial_chapters": ("failures", "get_partials"),
    "get_partial_chapter": ("failures", "get_partial"),
    "get_all_partial_chapters": ("failures", "get_all_partials"),
    "clear_partial_chapter": ("failures", "clear_partial"),
    # state.activity
    "update_last_check": ("activity", "record_check"),
    "get_check_history": ("activity", "get_check_history"),
    "get_stats": ("activity", "get_stats"),
    "add_download_history": ("activity", "add_download"),
    "get_download_history": ("activity", "get_download_history"),
    "remove_download_history": ("activity", "remove_downloads"),
    # state.reading
    "set_reading_progress": ("reading", "set_progress"),
    "get_reading_progress": ("reading", "get_progress"),
    "get_continue_reading": ("reading", "get_continue_reading"),
    "set_reader_position": ("reading", "set_position"),
    "get_reader_position": ("reading", "get_position"),
    "clear_reader_position": ("reading", "clear_position"),
    "mark_chapter_read": ("reading", "mark_read"),
    "unmark_chapter_read": ("reading", "unmark_read"),
    "is_chapter_read": ("reading", "is_read"),
    "get_read_chapters": ("reading", "get_read"),
    # state.catalogue
    "set_new_chapters": ("catalogue", "set_new_count"),
    "get_new_chapters": ("catalogue", "get_new_count"),
    "decrement_new_chapters": ("catalogue", "decrement_new_count"),
    "set_available_chapters": ("catalogue", "set_available"),
    "get_available_chapters": ("catalogue", "get_available"),
    "get_listed_chapters": ("catalogue", "get_listed"),
    "get_hidden_chapters": ("catalogue", "get_hidden"),
    "get_available_chapter_count": ("catalogue", "get_available_count"),
    "get_catalogue_baseline": ("catalogue", "get_baseline"),
    "set_catalogue_baseline": ("catalogue", "set_baseline"),
    # state.notifications
    "add_notification": ("notifications", "add"),
    "get_notifications": ("notifications", "get_recent"),
    "get_unread_count": ("notifications", "get_unread_count"),
    "mark_notifications_read": ("notifications", "mark_all_read"),
    "clear_notifications": ("notifications", "clear"),
    "filter_notifications": ("notifications", "filter"),
    # state.searches
    "add_search_query": ("searches", "add"),
    "get_recent_searches": ("searches", "get_recent"),
    "clear_search_history": ("searches", "clear"),
    # state.source_health
    "update_source_health": ("source_health", "update"),
    "get_source_health": ("source_health", "get"),
    "get_all_source_health": ("source_health", "get_all"),
}

# Public State methods that belong to the persistence layer itself
# (flush_later, flush_pending and writes_held: the background save).
CORE_METHODS = {"get", "set", "save", "flush", "clear_all", "flush_later",
                "flush_pending", "writes_held", "save_soon",
                "batch_saves"}

STORE_ATTRS = ("library", "catalogue", "backups", "failures", "reading",
               "notifications", "searches", "activity", "source_health",
               "trackers")


def _store_class(attr):
    from memanga import state_stores
    return {
        "library": state_stores.LibraryStore,
        "catalogue": state_stores.CatalogueStore,
        "backups": state_stores.BackupStore,
        "failures": state_stores.FailureStore,
        "reading": state_stores.ReadingStore,
        "notifications": state_stores.NotificationStore,
        "searches": state_stores.SearchHistoryStore,
        "activity": state_stores.ActivityStore,
        "source_health": state_stores.SourceHealthStore,
        "trackers": state_stores.TrackerStore,
    }[attr]


def _params(func):
    """Parameters of a method without ``self``, comparable across classes."""
    return [
        (p.name, p.kind, p.default)
        for p in inspect.signature(func).parameters.values()
        if p.name != "self"
    ]


# ─────────────────────────────────────────────────────────────────────────
# Compatibility surface
# ─────────────────────────────────────────────────────────────────────────


class TestCompatibilityWrappers:
    def test_public_surface_is_unchanged(self):
        # Every public method is either the persistence layer or a mapped
        # wrapper, so no flat call used by the CLI/GUI went missing.
        from memanga.state import State
        public = {
            name for name, member in inspect.getmembers(State, inspect.isfunction)
            if not name.startswith("_")
        }
        assert public == CORE_METHODS | set(WRAPPERS)

    def test_legacy_imports_still_work(self):
        from memanga.state import State, StateError, _chapter_number, _chapter_sort_key
        from memanga.state_stores import SourceHealthStore

        assert issubclass(StateError, Exception)
        assert _chapter_number("Chapter 12.5") == 12.5
        assert _chapter_sort_key("extra") == 0.0
        assert State.SLOW_LATENCY_MS == SourceHealthStore.SLOW_LATENCY_MS == 2500

    @pytest.mark.parametrize("wrapper", sorted(WRAPPERS))
    def test_wrapper_signature_matches_store(self, wrapper):
        from memanga.state import State
        attr, method = WRAPPERS[wrapper]
        store_method = getattr(_store_class(attr), method)
        assert _params(getattr(State, wrapper)) == _params(store_method)

    @pytest.mark.parametrize("wrapper", sorted(WRAPPERS))
    def test_wrapper_forwards_every_argument(self, state, monkeypatch, wrapper):
        attr, method = WRAPPERS[wrapper]
        store_cls = _store_class(attr)
        signature = inspect.signature(getattr(store_cls, method))
        calls = []
        result = object()

        def spy(self, *args, **kwargs):
            calls.append((self, signature.bind(self, *args, **kwargs).arguments))
            return result

        monkeypatch.setattr(store_cls, method, spy)

        # A distinct sentinel per parameter, passed the way a caller may.
        sent = {}
        args, kwargs = [], {}
        for param in list(signature.parameters.values())[1:]:
            value = sent[param.name] = object()
            if param.kind is inspect.Parameter.KEYWORD_ONLY:
                kwargs[param.name] = value
            else:
                args.append(value)

        returned = getattr(state, wrapper)(*args, **kwargs)

        assert len(calls) == 1
        store, arguments = calls[0]
        assert store is getattr(state, attr)
        arguments.pop("self")
        assert arguments == sent
        if signature.return_annotation in ("None", None):
            assert returned is None
        else:
            assert returned is result


# ─────────────────────────────────────────────────────────────────────────
# One file, one lock, one dirty flag
# ─────────────────────────────────────────────────────────────────────────


class TestSharedBackend:
    def test_every_store_is_backed_by_the_state(self, state):
        for attr in STORE_ATTRS:
            assert getattr(state, attr)._backend is state

    def test_store_and_wrapper_see_the_same_data(self, state):
        state.library.add_downloaded("X", "1")
        state.add_downloaded_chapter("X", "2")
        assert state.get_downloaded_chapters("X") == ["1", "2"]
        assert state.library.get_downloaded("X") == ["1", "2"]

    def test_stores_follow_clear_all(self, state):
        # clear_all() rebinds _data; stores must not hold the old dict.
        state.reading.mark_read("X", "1")
        state.clear_all()
        assert state.reading.get_read("X") == []
        state.reading.mark_read("Y", "2")
        assert state._data["manga"]["Y"]["read_chapters"] == ["2"]

    def test_store_mutators_take_the_instance_lock(self, state):
        entries = []
        original_locked = state._locked

        @contextmanager
        def recording_locked():
            entries.append(True)
            with original_locked() as data:
                yield data

        state._locked = recording_locked

        state.reading.set_position("X", "1", mode="paged", page_index=2)
        state.catalogue.set_baseline("X", 3)
        state.notifications.add("info", "x")
        state.source_health.update("a.test", True)

        assert len(entries) == 4

    def test_store_mutators_mark_the_shared_dirty_flag(self, state):
        state.flush()
        assert state._dirty is False
        state.searches.add("berserk")
        assert state._dirty is True
        state.flush()
        assert state._dirty is False
        assert json.loads(state.state_path.read_text())["search_history"] == ["berserk"]

    def test_immediate_saves_go_through_state_save(self, state, monkeypatch):
        from memanga.state import State
        saves = []
        original_save = State.save

        def counting_save(self):
            saves.append(self)
            original_save(self)

        monkeypatch.setattr(State, "save", counting_save)

        state.failures.add_failed("X", "1", "src", "boom")
        state.backups.set_pending("X", "2", "backup", "https://b.test/2")
        state.activity.record_check(new_chapters=1)

        assert saves == [state, state, state]


# ─────────────────────────────────────────────────────────────────────────
# Schema compatibility
# ─────────────────────────────────────────────────────────────────────────


LEGACY_STATE = {
    "manga": {
        "Legacy Title": {
            "downloaded": ["1", "2", "3"],
            "last_chapter": "3",
            "last_updated": "2026-05-27T12:00:00",
            "created": "2026-01-01T00:00:00",
            "reading_progress": {"last_chapter": "2", "last_read": "2026-05-27T12:05:00"},
            "new_chapters_available": 2,
            "available_chapters": [
                {"number": "4", "title": "", "source": "src.test",
                 "source_url": "https://src.test/4", "is_backup": False},
            ],
            "external_chapters": ["0.5"],
            "partial_chapters": {
                "3": {"accepted_at": "2026-05-27T12:00:00", "source": "src.test",
                      "failed_pages": [4], "total_pages": 20, "path": "c3.pdf",
                      "from_backup": False},
            },
            "failed_chapters": {
                "5": {"failed_at": "2026-05-27T12:00:00", "source": "src.test",
                      "error": "timeout", "failed_pages": [], "attempts": 2},
            },
            "pending_backup": {
                "6": {"first_seen": "2026-05-27T12:00:00",
                      "backup_source": "backup.test",
                      "backup_url": "https://backup.test/6"},
            },
            "suspicious_batch": {"chapters": [{"number": "90"}], "score": 3},
            "reader_positions": {
                "2": {"mode": "paged", "updated_at": "2026-05-27T12:05:00",
                      "page_index": 7},
            },
            "read_chapters": ["1", "2"],
            "saved_chapter_groups": {
                "1": {"source": "src.test", "group_ids": ["g1"],
                      "group_names": ["Group"]},
            },
            "catalogue_baseline": 4.0,
        },
    },
    "last_check": "2026-05-27T12:00:00",
    "check_history": [
        {"timestamp": "2026-05-27T12:00:00", "new_chapters": 2, "downloaded": 1},
    ],
    "notifications": [
        {"type": "check", "message": "Found 2 new chapter(s)",
         "timestamp": "2026-05-27T12:00:00", "read": False},
    ],
    "download_history": [
        {"title": "Legacy Title", "chapter": "3", "format": "pdf",
         "path": "c3.pdf", "size_mb": 4.2, "kindle_sent": False,
         "timestamp": "2026-05-27T12:01:30"},
    ],
    "source_health": {
        "src.test": {"status": "ok", "last_success": "2026-05-27T12:00:00",
                     "latency_ms": 220, "error_count": 0},
    },
    "search_history": ["legacy"],
    "custom_key": {"kept": True},
}


@pytest.fixture
def legacy_state(isolated_home):
    from memanga.state import State
    cfg = isolated_home / ".config" / "memanga"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "state.json").write_text(json.dumps(LEGACY_STATE))
    return State(config_dir=cfg)


class TestSchemaCompatibility:
    def test_default_top_level_keys_unchanged(self, state):
        assert set(state._data) == {
            "schema_version", "manga", "last_check", "check_history",
            "notifications", "download_history", "source_health",
        }

    def test_new_manga_entry_keys_unchanged(self, state):
        state.library.add_downloaded("X", "1")
        assert set(state._data["manga"]["X"]) == {
            "downloaded", "last_chapter", "last_updated", "created",
            "reading_progress", "new_chapters_available",
            "available_chapters", "external_chapters", "partial_chapters",
        }

    def test_existing_file_round_trips_unchanged(self, legacy_state):
        # Only the schema version (issue #409) is added on save.
        legacy_state.save()
        assert json.loads(legacy_state.state_path.read_text()) == {
            **LEGACY_STATE, "schema_version": 1}

    def test_stores_read_existing_file(self, legacy_state):
        s, title = legacy_state, "Legacy Title"
        assert s.library.get_downloaded(title) == ["1", "2", "3"]
        assert s.library.get_external(title) == ["0.5"]
        assert s.library.get_chapter_groups(title, "1")["group_names"] == ["Group"]
        assert s.catalogue.get_available_count(title) == 1
        assert s.catalogue.get_baseline(title) == 4.0
        assert s.catalogue.get_new_count(title) == 1, "two were counted, one is listed"
        assert s.failures.get_failed(title)["5"]["attempts"] == 2
        assert s.failures.get_partial(title, "3")["total_pages"] == 20
        assert s.backups.get_pending(title, "6")["backup_source"] == "backup.test"
        assert s.backups.get_suspicious_batch(title)["score"] == 3
        assert s.reading.get_position(title, "2")["page_index"] == 7
        assert s.library.get_read_counts(title) == (3, 5)
        assert s.reading.get_continue_reading()["title"] == title
        assert s.notifications.get_unread_count() == 1
        assert s.searches.get_recent() == ["legacy"]
        assert s.activity.get_stats() == {
            "total_manga": 1, "total_chapters": 3,
            "last_check": "2026-05-27T12:00:00", "checks_logged": 1,
        }
        assert s.source_health.get("src.test")["latency_ms"] == 220
        assert s.get("custom_key") == {"kept": True}

    def test_store_writes_keep_serialized_keys(self, state):
        t = "X"
        state.failures.add_failed(t, "1", "src", "boom", failed_pages=[2])
        state.failures.add_partial(t, "2", "src", [3], 10, "c2.pdf", True)
        state.backups.set_pending(t, "3", "backup", "https://b.test/3")
        state.backups.set_suspicious_batch(t, {"chapters": ["9"]})
        state.library.set_chapter_groups(t, "1", "src", ["g"], ["G"])
        state.library.mark_external(t, "0")
        state.reading.set_progress(t, "1")
        state.reading.set_position(t, "1", mode="scroll", scroll_ratio=0.5)
        state.reading.mark_read(t, "1")
        state.catalogue.set_available(t, [{"number": "4"}])
        state.catalogue.set_new_count(t, 1)
        state.catalogue.set_baseline(t, 4)
        state.notifications.add("check", "found")
        state.searches.add("query")
        state.activity.add_download(t, "1", "pdf", source="src")
        state.activity.record_check(new_chapters=1, downloaded=1)
        state.source_health.update("src.test", False, "down", latency_ms=10)
        state.flush()

        data = json.loads(state.state_path.read_text())
        entry = data["manga"][t]
        assert set(entry["failed_chapters"]["1"]) == {
            "failed_at", "source", "error", "failed_pages", "attempts"}
        assert set(entry["partial_chapters"]["2"]) == {
            "accepted_at", "source", "failed_pages", "total_pages", "path",
            "from_backup"}
        assert set(entry["pending_backup"]["3"]) == {
            "first_seen", "backup_source", "backup_url"}
        assert entry["suspicious_batch"] == {"chapters": ["9"]}
        assert entry["saved_chapter_groups"]["1"] == {
            "source": "src", "group_ids": ["g"], "group_names": ["G"]}
        assert entry["external_chapters"] == ["0"]
        assert set(entry["reading_progress"]) == {"last_chapter", "last_read"}
        assert set(entry["reader_positions"]["1"]) == {
            "mode", "updated_at", "scroll_ratio"}
        assert entry["read_chapters"] == ["1"]
        assert entry["available_chapters"] == [{"number": "4"}]
        assert entry["new_chapters_available"] == 1
        assert entry["catalogue_baseline"] == 4.0
        assert set(data["notifications"][0]) == {"type", "message", "timestamp", "read"}
        assert data["search_history"] == ["query"]
        assert set(data["download_history"][0]) == {
            "title", "chapter", "format", "path", "size_mb", "kindle_sent",
            "source", "from_backup", "partial", "deleted_after_send",
            "timestamp"}
        assert set(data["check_history"][0]) == {"timestamp", "new_chapters", "downloaded"}
        assert set(data["source_health"]["src.test"]) == {
            "error_count", "last_error", "last_error_msg", "status", "latency_ms"}
        assert data["last_check"] == data["check_history"][0]["timestamp"]

    def test_notification_details_are_optional_and_redacted(self, state):
        # Issue #342: the full error behind a short message, never a secret.
        state.notifications.add("error", "Check failed: X - short…",
                                details="boom password=hunter22 at end")
        state.notifications.add("error", "plain")
        state.notifications.add("error", "blank", details="")
        s = _reload(state)
        blank, plain, detailed = s.get_notifications()
        assert detailed["details"] == "boom password=*** at end"
        assert "details" not in plain
        assert "details" not in blank

    def test_long_details_kept_whole_in_a_private_side_file(self, state):
        # Issue #342: the actionable tail after the inline preview is not
        # lost; state.json keeps only the preview and a file name.
        import os
        from memanga.output import DETAIL_MAX_CHARS
        error = "x" * (DETAIL_MAX_CHARS + 500) + " token=abc123 CAUSE: refused"
        state.notifications.add("error", "Failed: T - x…", details=error)
        state.flush()

        note = json.loads(state.state_path.read_text())["notifications"][0]
        assert len(note["details"]) == DETAIL_MAX_CHARS
        assert note["details_chars"] > DETAIL_MAX_CHARS
        assert "/" not in note["details_file"] and "\\" not in note["details_file"]

        text, complete = state.notifications.full_details(note)
        assert complete
        assert text.endswith("token=*** CAUSE: refused")
        assert "abc123" not in text
        path = state.config_dir / "error-details" / note["details_file"]
        if os.name == "posix":
            assert path.stat().st_mode & 0o077 == 0

    def test_runaway_details_are_bounded_and_flagged(self, state, monkeypatch):
        from memanga.state_stores import NotificationStore
        monkeypatch.setattr(NotificationStore, "FULL_DETAILS_MAX_CHARS", 6000)
        state.notifications.add("error", "m", details="y" * 9000)
        note = state.get_notifications()[0]
        text, complete = state.notifications.full_details(note)
        assert len(text) == 6000
        assert not complete

    def test_missing_or_foreign_side_file_falls_back_to_preview(self, state):
        from memanga.output import DETAIL_MAX_CHARS
        state.notifications.add("error", "m", details="z" * (DETAIL_MAX_CHARS + 1))
        note = state.get_notifications()[0]
        (state.config_dir / "error-details" / note["details_file"]).unlink()
        text, complete = state.notifications.full_details(note)
        assert text == note["details"] and not complete

        outside = state.config_dir / "secret.txt"
        outside.write_text("not for the dialog", encoding="utf-8")
        forged = dict(note, details_file="../secret.txt")
        text, complete = state.notifications.full_details(forged)
        assert text == note["details"] and not complete

    def test_side_files_go_with_their_notifications(self, state, monkeypatch):
        from memanga.output import DETAIL_MAX_CHARS
        from memanga.state_stores import NotificationStore
        folder = state.config_dir / "error-details"
        monkeypatch.setattr(NotificationStore, "MAX_NOTIFICATIONS", 2)
        long = "w" * (DETAIL_MAX_CHARS + 1)
        state.notifications.add("error", "a", details=long)
        state.notifications.add("error", "b", details=long)
        assert len(list(folder.glob("*.txt"))) == 2
        state.notifications.add("error", "c", details="short")
        # "a" dropped off the capped log, and its file with it.
        assert len(list(folder.glob("*.txt"))) == 1
        state.notifications.clear()
        assert list(folder.glob("*.txt")) == []

    def test_only_newest_long_errors_keep_a_side_file(self, state,
                                                      monkeypatch):
        # Bounded disk use: older long errors keep their preview and are
        # then reported as partial, never as complete.
        from memanga.output import DETAIL_MAX_CHARS
        from memanga.state_stores import NotificationStore
        monkeypatch.setattr(NotificationStore, "MAX_DETAIL_FILES", 1)
        folder = state.config_dir / "error-details"
        long = "v" * (DETAIL_MAX_CHARS + 10)
        state.notifications.add("error", "old", details=long + " OLD")
        state.notifications.add("error", "new", details=long + " NEW")

        assert len(list(folder.glob("*.txt"))) == 1
        new, old = state.get_notifications()
        assert "details_file" not in old
        text, complete = state.notifications.full_details(old)
        assert not complete and text == old["details"]
        text, complete = state.notifications.full_details(new)
        assert complete and text.endswith(" NEW")

    def test_concurrent_add_cannot_lose_a_new_side_file(self, state,
                                                        monkeypatch):
        # A cap-drop prune from another thread must not delete the side
        # file of an entry still being added (issue #342 review).
        import threading
        from memanga.output import DETAIL_MAX_CHARS
        from memanga.state_stores import NotificationStore
        from memanga.state_stores import notifications as notif_mod
        monkeypatch.setattr(NotificationStore, "MAX_NOTIFICATIONS", 2)
        long = "u" * (DETAIL_MAX_CHARS + 10)
        state.notifications.add("error", "oldest", details=long)
        state.notifications.add("error", "short", details="x")

        writing, release = threading.Event(), threading.Event()
        real_write = notif_mod.atomic_write_text

        def slow_write(path, text, *a, **k):
            real_write(path, text, *a, **k)
            writing.set()
            release.wait(5)
        monkeypatch.setattr(notif_mod, "atomic_write_text", slow_write)

        adder = threading.Thread(target=state.notifications.add,
                                 args=("error", "A", long + " A-TAIL"))
        adder.start()
        assert writing.wait(5)
        other = threading.Thread(target=state.notifications.add,
                                 args=("error", "B", "short"))
        other.start()
        other.join(0.3)  # blocked on the state lock while A writes
        release.set()
        adder.join(5)
        other.join(5)
        assert not adder.is_alive() and not other.is_alive()

        a = next(n for n in state.get_notifications() if n["message"] == "A")
        text, complete = state.notifications.full_details(a)
        assert complete and text.endswith(" A-TAIL")

    def test_source_health_keeps_the_whole_redacted_error(self, state):
        error = ("HTTPSConnectionPool(host='127.0.0.1', port=9): Max retries "
                 "exceeded with url: /x?token=abc123 (Caused by "
                 "NewConnectionError('Connection refused'))")
        state.source_health.update("src.test", False, error)
        msg = state.source_health.get("src.test")["last_error_msg"]
        assert msg.endswith("Connection refused'))")
        assert "abc123" not in msg

    def test_caps_unchanged(self, state):
        from memanga.state_stores import ActivityStore, NotificationStore
        assert NotificationStore.MAX_NOTIFICATIONS == 100
        assert ActivityStore.MAX_CHECKS == 50
        assert ActivityStore.MAX_DOWNLOADS == 200
        for i in range(55):
            state.activity.record_check(new_chapters=i)
        assert len(state._data["check_history"]) == 50
        assert state.get_check_history(limit=1)[0]["new_chapters"] == 54


# ─────────────────────────────────────────────────────────────────────────
# Common flows through the stores, read back after a restart
# ─────────────────────────────────────────────────────────────────────────


def _reload(state):
    from memanga.state import State
    state.flush()
    return State(config_dir=state.config_dir)


class TestCliFlow:
    def test_check_download_failure_retry_cycle(self, state):
        t = "Series"
        # A check sees a chapter only on the backup source and a new one
        # on the primary; the primary download fails once.
        state.backups.set_pending(t, "11", "backup.test", "https://b.test/11")
        state.catalogue.set_available(t, [{"number": "10"}, {"number": "11"}])
        state.catalogue.set_new_count(t, 2)
        state.failures.add_failed(t, "10", "src.test", "HTTP 500", failed_pages=[1])
        state.source_health.update("src.test", False, "HTTP 500")
        state.activity.record_check(new_chapters=2, downloaded=0)

        # The retry succeeds; chapter 11 arrives partially from the backup.
        state.library.add_downloaded(t, "10")
        state.failures.clear_failed(t, "10")
        state.activity.add_download(t, "10", "pdf", "c10.pdf", 3.456,
                                    source="src.test")
        state.library.add_downloaded(t, "11")
        state.failures.add_partial(t, "11", "backup.test", [5], 20, "c11.pdf", True)
        state.backups.clear_pending(t, "11")
        state.activity.add_download(t, "11", "pdf", "c11.pdf", 1, source="backup.test",
                                    from_backup=True, partial=True)
        state.catalogue.set_new_count(t, 0)
        state.source_health.update("src.test", True, latency_ms=300)

        s = _reload(state)
        assert s.get_downloaded_chapters(t) == ["10", "11"]
        assert s.get_last_chapter(t) == "11"
        assert s.get_failed_chapters(t) == {}
        assert s.get_all_failed_chapters() == {}
        assert list(s.get_all_partial_chapters()) == [t]
        assert s.get_partial_chapter(t, "11")["from_backup"] is True
        assert s.get_all_pending_backups(t) == {}
        assert s.get_new_chapters(t) == 0
        history = s.get_download_history()
        assert [h["chapter"] for h in history] == ["11", "10"]
        assert history[1]["size_mb"] == 3.46
        assert history[0]["partial"] is True
        assert s.get_source_health("src.test")["status"] == "ok"
        assert s.get_source_health("src.test")["error_count"] == 0
        assert s.get_stats()["total_chapters"] == 2
        assert s.get_check_history()[0]["new_chapters"] == 2

    def test_undelivered_record_cycle(self, state):
        # Issue #360: a chapter saved but not sent to Kindle stays on
        # record, counts its attempts and is cleared once sent.
        t = "Series"
        state.library.add_downloaded(t, "4")
        state.failures.add_undelivered(t, "4", "c4.pdf", "SMTP down")
        state.failures.add_undelivered(t, "4", "c4.pdf", "x" * 400)
        state.failures.add_undelivered(t, "5", "c5.pdf", "auth failed")

        s = _reload(state)
        record = s.failures.get_undelivered(t)["4"]
        assert (record["path"], record["attempts"]) == ("c4.pdf", 2)
        # UTC with an offset and a fixed fraction, so backups order it.
        from datetime import datetime, timezone
        failed_at = datetime.fromisoformat(record["failed_at"])
        assert failed_at.tzinfo is not None
        assert failed_at.utcoffset() == timezone.utc.utcoffset(None)
        assert len(record["failed_at"]) == len("2026-10-22T08:00:00.000000+00:00")
        assert record["error"] == "x" * 300
        assert sorted(s.failures.get_all_undelivered()[t]) == ["4", "5"]
        # Download records are a separate list.
        assert s.get_all_failed_chapters() == {}

        s.failures.clear_undelivered(t, "4")
        s.failures.clear_undelivered(t, "5")
        s.failures.clear_undelivered(t, "missing")
        s = _reload(s)
        assert s.failures.get_undelivered(t) == {}
        assert s.failures.get_all_undelivered() == {}
        assert s.get_downloaded_chapters(t) == ["4"]
        # The resolutions persist (backup merges rely on them); clearing
        # a chapter with no record leaves none.
        resolved = s.get_manga_state(t)["resolved_deliveries"]
        assert sorted(resolved) == ["4", "5"]
        assert resolved["4"]["reason"] == "cleared"
        assert resolved["4"]["resolved_at"].endswith("+00:00")

        # A new failure supersedes the resolution.
        s.failures.add_undelivered(t, "4", "c4.pdf", "SMTP down")
        assert "4" not in s.get_manga_state(t)["resolved_deliveries"]

    def test_undelivered_split_progress(self, state):
        # Issue #364: the parts the mail server accepted are kept until a
        # later failure reports new progress or the chapter is sent.
        t = "Series"
        parts = {"total": 3, "accepted": [1]}
        state.failures.add_undelivered(t, "4", "c4.pdf", "part 2 failed",
                                       parts=parts)
        parts["accepted"].append(2)  # the caller's dict is not stored
        state.failures.add_undelivered(t, "4", "c4.pdf", "auth failed")

        s = _reload(state)
        record = s.failures.get_undelivered(t)["4"]
        assert (record["parts"], record["attempts"]) == (
            {"total": 3, "accepted": [1]}, 2)

        s.failures.add_undelivered(t, "4", "c4.pdf", "part 3 failed",
                                   parts={"total": 3, "accepted": [1, 2]})
        assert s.failures.get_undelivered(t)["4"]["parts"]["accepted"] == [1, 2]
        # A record without split progress has no ``parts`` key.
        s.failures.add_undelivered(t, "5", "c5.pdf", "SMTP down")
        assert "parts" not in s.failures.get_undelivered(t)["5"]

        s.failures.clear_undelivered(t, "4", reason="sent")
        s.failures.add_undelivered(t, "4", "c4.pdf", "SMTP down")
        assert "parts" not in s.failures.get_undelivered(t)["4"]

    def test_reset_and_rename(self, state):
        state.library.add_downloaded("Old", "1")
        state.library.add_downloaded("Old", "2")
        state.library.reset_progress("Old", from_chapter=2)
        assert state.library.rename("Old", "New") is True
        s = _reload(state)
        assert s.get_manga_state("Old") == {}
        assert s.get_downloaded_chapters("New") == ["1"]
        assert s.get_last_chapter("New") is None

    def test_rename_moves_download_history(self, state):
        # Issue #392: history rows follow a rename, so deleting the
        # manga's history finds them; a manga added later under the old
        # title keeps its own rows.
        state.library.add_downloaded("A", "1")
        state.activity.add_download("A", "1", "pdf")
        state.activity.add_download("Other", "1", "pdf")
        assert state.library.rename("A", "B") is True
        state.activity.add_download("A", "7", "pdf")
        assert state.activity.remove_downloads("B") == 1
        s = _reload(state)
        assert [(e["title"], e["chapter"]) for e in s.get_download_history()] == [
            ("A", "7"), ("Other", "1")]

    def test_has_history_sees_state_entries_and_history_rows(self, state):
        # Issue #392: rename flows refuse titles that still have either.
        state.library.add_downloaded("Kept", "1")
        state.activity.add_download("Logged", "1", "pdf")
        assert state.library.has_history("Kept") is True
        assert state.library.has_history("Logged") is True
        assert state.library.has_history("kept") is False
        assert state.library.has_history("Fresh") is False

    def test_rename_moves_download_history_without_a_state_entry(self, state):
        # Issue #392: history kept without a state entry still follows
        # the rename, so purging the new title finds it.
        state.activity.add_download("A", "1", "pdf")
        state.activity.add_download("Other", "1", "pdf")
        assert state.library.rename("A", "B") is True
        state.activity.add_download("A", "7", "pdf")
        assert state.activity.remove_downloads("B") == 1
        s = _reload(state)
        assert s.get_manga_state("B") == {}
        assert [(e["title"], e["chapter"]) for e in s.get_download_history()] == [
            ("A", "7"), ("Other", "1")]

    def test_mark_download_sent_updates_only_the_unsent_entry(self, state):
        # Issue #338: a later successful send updates the chapter's own
        # history entry; other entries keep what they said.
        a = state.activity
        a.add_download("T", "1", "pdf", "old.pdf", 1, True)
        a.add_download("T", "1", "pdf", "c1.pdf", 1)
        a.add_download("T", "2", "pdf", "c2.pdf", 1)
        a.add_download("U", "1", "pdf", "u1.pdf", 1)

        assert a.mark_download_sent("T", "1", "other.pdf") is False
        assert a.mark_download_sent("T", "1", "c1.pdf",
                                    deleted_after_send=True) is True
        assert a.mark_download_sent("T", "1", "c1.pdf") is False

        s = _reload(state)
        status = {h["path"]: (h["kindle_sent"], h["deleted_after_send"])
                  for h in s.get_download_history()}
        assert status == {"old.pdf": (True, False), "c1.pdf": (True, True),
                          "c2.pdf": (False, False), "u1.pdf": (False, False)}

    def test_mark_download_sent_keeps_old_entries_compatible(self, state):
        # An entry logged before #338 has no deleted_after_send key.
        state.activity.add_download("T", "1", "pdf", "c1.pdf", 1)
        with state._locked() as data:
            data["download_history"][0].pop("deleted_after_send")

        assert state.activity.mark_download_sent("T", "1") is True
        entry = _reload(state).get_download_history()[0]
        assert (entry["kindle_sent"], entry["deleted_after_send"]) == (True, False)


class TestGuiFlow:
    def test_mark_read_says_whether_the_chapter_was_newly_read(self, state):
        # The reader tells a first finish from a reopened chapter by this.
        assert state.reading.mark_read("Series", "1") is True
        assert state.reading.mark_read("Series", "1") is False
        assert state.mark_chapter_read("Series", "2") is True
        assert state.mark_chapter_read("Series", "2") is False
        assert state.mark_chapter_read("Series", "") is False
        assert state.get_read_chapters("Series") == ["1", "2"]

    def test_reader_detail_and_library_badges(self, state):
        t = "Series"
        state.catalogue.set_available(t, [{"number": str(n)} for n in range(1, 6)])
        state.catalogue.set_new_count(t, 3)
        state.catalogue.decrement_new_count(t)
        state.library.add_downloaded(t, "1")
        state.library.mark_external(t, "0")

        state.reading.set_progress(t, "1")
        state.reading.mark_read(t, "1")
        state.reading.mark_read(t, "2")
        state.reading.unmark_read(t, "2")
        state.reading.set_position(t, "1", mode="paged", page_index=-4)
        state.reading.set_position(t, "3", mode="scroll", scroll_ratio=2.0)
        state.reading.clear_position(t, "3")

        s = _reload(state)
        assert s.get_available_chapter_count(t) == 5
        assert s.get_new_chapters(t) == 2
        assert s.is_external_chapter(t, "0") is True
        assert s.is_chapter_read(t, "1") is True
        assert s.is_chapter_read(t, "2") is False
        assert s.get_read_counts(t) == (2, 6)
        assert s.get_reader_position(t, "1")["page_index"] == 0
        assert s.get_reader_position(t, "3") is None
        assert s.get_continue_reading()["last_chapter"] == "1"

    def test_notification_chips_and_recent_searches(self, state):
        state.notifications.add("check", "new")
        state.notifications.add("download", "saved")
        state.notifications.add("error", "failed")
        state.searches.add("One Piece")
        state.searches.add("berserk")
        state.searches.add("one piece")

        s = _reload(state)
        assert s.get_unread_count() == 3
        assert [n["message"] for n in s.filter_notifications("downloads")] == ["saved"]
        assert [n["message"] for n in s.filter_notifications("system")] == ["failed"]
        assert [n["message"] for n in s.get_notifications()] == ["failed", "saved", "new"]
        assert s.get_recent_searches() == ["one piece", "berserk"]

        s.notifications.mark_all_read()
        assert s.get_unread_count() == 0
        s.notifications.clear()
        s.searches.clear()
        s = _reload(s)
        assert s.get_notifications() == []
        assert s.get_recent_searches() == []


def _numbers(first, last):
    return [str(n) for n in range(first, last + 1)]


class TestReadCounts:
    """(read, total): finished here and read elsewhere count alike, and
    ``total - read`` is the number unread."""

    @pytest.mark.parametrize(("listed", "read", "upto", "downloaded", "expected"), [
        pytest.param([], [], 12, [], (12, 0), id="imported at 12, no list"),
        pytest.param([], [], 1, [], (1, 0), id="imported at 1, no list"),
        pytest.param([], ["12", "13"], 12, [], (13, 0), id="no list, 13 read too"),
        pytest.param([], [], 0, [], (0, 0), id="never read"),
        pytest.param(_numbers(1, 5), [], 0, [], (0, 5), id="never read, listed"),
        pytest.param(_numbers(1, 20), [], 12, [], (12, 20), id="imported at 12, listed"),
        pytest.param(_numbers(1, 20), _numbers(10, 14), 12, [], (14, 20), id="in both lists"),
        pytest.param(_numbers(13, 20), [], 12, [], (12, 20), id="only 13 to 20 listed"),
        pytest.param([*_numbers(1, 20), "10.5", "12.5"], [], 12, [], (13, 22), id="decimals"),
        pytest.param(_numbers(1, 12), _numbers(1, 3), 0, [], (3, 12), id="read here only"),
        pytest.param(_numbers(1, 5), [], 0, ["9"], (0, 6), id="on disk, no longer listed"),
        pytest.param(_numbers(1, 5), _numbers(1, 5), 0, [], (5, 5), id="all read"),
        pytest.param([], ["Extra"], 12, [], (13, 0), id="a label without a number"),
    ])
    def test_both_lists_count(self, state, listed, read, upto, downloaded, expected):
        state.set_available_chapters("T", [{"number": number} for number in listed])
        for number in read:
            state.mark_chapter_read("T", number)
        for number in downloaded:
            state.add_downloaded_chapter("T", number)
        state.library.raise_read_elsewhere_upto("T", upto)
        state.save()
        saved = state.state_path.read_bytes()

        assert state.get_read_counts("T") == expected

        assert state._dirty is False
        state.save()
        assert state.state_path.read_bytes() == saved

    def test_the_chapters_of_a_hidden_group_are_not_listed(self, state):
        state.set_available_chapters("T", [
            {"number": "1", "group_ids": ["a"]}, {"number": "2", "group_ids": ["a", "b"]},
            {"number": "3", "group_ids": ["b"]}, {"number": "4"}, {"number": ""}])
        state.mark_chapter_read("T", "1")

        def listed():
            return [chapter["number"] for chapter in state.get_listed_chapters("T")]

        assert (listed(), state.get_read_counts("T")) == (["1", "2", "3", "4"], (1, 4))
        state.hidden_groups = lambda: {"b"}
        assert (listed(), state.get_read_counts("T")) == (["1", "4"], (1, 2))
        state.add_downloaded_chapter("T", "3")
        assert state.get_read_counts("T") == (1, 3)
        assert len(state.get_available_chapters("T")) == 5
        state.hidden_groups = lambda: {"a", "b"}
        assert (listed(), state.get_read_counts("T")) == (["4"], (1, 3))

    def test_a_series_made_by_a_hidden_group_alone_keeps_its_total(self, state):
        state.set_available_chapters("T", [{"number": n, "group_ids": ["b"]} for n in _numbers(1, 5)])
        state.hidden_groups = lambda: {"b"}
        assert state.get_read_counts("T") == (0, 0)
        for number in _numbers(1, 3):
            state.add_downloaded_chapter("T", number)
        state.mark_chapter_read("T", "1")
        assert state.get_read_counts("T") == (1, 3)

    def test_a_check_keeps_the_chapters_of_a_hidden_group(self, state):
        state.set_available_chapters("T", [{"number": n, "group_ids": ["b"] if n in "235" else ["a"]} for n in "12345"])
        state.hidden_groups = lambda: {"b"}
        state.set_available_chapters("T", [{"number": n, "group_ids": ["a"]} for n in "1467" "3"])

        def listed():
            return sorted(chapter["number"] for chapter in state.get_listed_chapters("T"))
        assert (listed(), state.get_hidden_chapters("T")) == (list("13467"), {"2", "5"})
        assert state.get_available_chapter_count("T") == 5
        state.set_new_chapters("T", 2, [{"number": "6"}, {"number": "7"}])
        assert state.get_new_chapters("T") == 2, "the check left them out itself"
        state.hidden_groups = tuple
        assert (listed(), state.get_hidden_chapters("T")) == (list("1234567"), set())
        state.set_available_chapters("T", [{"number": "1"}])
        assert listed() == ["1"]

    def test_backup_chapters_fill_the_gaps_of_the_primary(self, state):
        def entry(number, url="p", group="a"):
            return {"number": number, "source_url": url, "is_backup": url != "p", "group_ids": [group]}

        def listed():
            return [(c["number"], c["source_url"]) for c in state.get_listed_chapters("T")]
        primary = [("1", "p"), ("2", "p")]

        state.set_available_chapters("T", [entry("1"), entry("2")],
                                     [entry("2", "b"), entry("3", "b"), entry("4", "b", "gone")], ["b"])
        assert listed() == [*primary, ("3", "b"), ("4", "b")]
        state.hidden_groups = lambda: {"gone"}
        state.set_available_chapters("T", [entry("1"), entry("2")], (), ["b"])
        assert listed() == [*primary, ("3", "b")]
        state.set_available_chapters("T", None, [entry("5", "b")], ["b"])
        assert listed() == [*primary, ("5", "b"), ("3", "b")]
        state.hidden_groups = tuple
        assert listed() == [*primary, ("5", "b"), ("3", "b"), ("4", "b")]
        state.set_available_chapters("T", [entry("1"), entry("2"), entry("3")], (), ["b"])
        assert listed() == [*primary, ("3", "p"), ("5", "b"), ("4", "b")]
        state.set_available_chapters("T", [entry("1"), entry("2")], [entry("6", "c")], ["c"])
        assert listed() == [*primary, ("6", "c")]
        state.set_available_chapters("T", [], (), ["c"])
        assert listed() == [("6", "c")]

    def test_a_blocked_chapter_of_a_silent_primary_does_not_hide_the_backups(self, state):
        state.set_available_chapters("T", [{"number": "1", "source_url": "p", "group_ids": ["gone"]}])
        state.hidden_groups = lambda: {"gone"}
        found = {"number": "1", "source_url": "b", "is_backup": True}
        state.set_available_chapters("T", None, [found], ["b"])
        assert state.get_listed_chapters("T") == [found]

    def test_the_group_of_a_saved_file_decides_whether_it_is_hidden(self, state):
        state.set_available_chapters("T", [{"number": "1", "group_ids": ["a"]}, {"number": "2", "group_ids": ["b"]}])
        state.set_chapter_groups("T", "1", "mangadex.org", ["b"], [])
        state.set_chapter_groups("T", "2", "mangadex.org", ["a"], [])
        state.hidden_groups = lambda: {"b"}
        assert state.get_hidden_chapters("T") == {"1"}

    @pytest.mark.parametrize("saved, blocked, unblocked", [("", 1, 2), ("5", 0, 1), ("4", 1, 1)])
    def test_the_new_chapters_of_a_hidden_group_are_not_counted(self, state, saved, blocked, unblocked):
        found = [{"number": "4", "group_ids": ["b"]}, {"number": "5", "group_ids": ["a"]}]
        state.set_new_chapters("T", 2, found)
        state.set_available_chapters("T", found)
        for number in saved:
            state.add_downloaded_chapter("T", number)
        state.hidden_groups = lambda: {"b"}
        assert state.get_new_chapters("T") == blocked
        state.hidden_groups = tuple
        assert state.get_new_chapters("T") == unblocked

    @pytest.mark.parametrize("upto, new", [(2, 3), (3, 3), (4, 2), (6, 1), (9, 0)])
    def test_the_new_chapters_settled_later_leave_the_badge(self, state, upto, new):
        """4 to 7 were found; 6 is downloaded, and 1, which was not new."""
        state.set_available_chapters("T", [{"number": n} for n in _numbers(1, 7)])
        state.set_new_chapters("T", 4, [{"number": n} for n in _numbers(4, 7)])
        for number in "61":
            state.add_downloaded_chapter("T", number)
            state.decrement_new_chapters("T")
        state.library.raise_read_elsewhere_upto("T", upto)
        assert state.get_new_chapters("T") == new

    def test_a_new_chapter_read_here_leaves_the_badge(self, state):
        found = [{"number": str(n), "group_ids": []} for n in (1, 2, 3)]
        state.set_new_chapters("A", 3, found)
        state.set_available_chapters("A", found)
        state.mark_chapter_read("A", "2")
        assert state.get_new_chapters("A") == 2
        state.add_downloaded_chapter("A", "2")
        assert state.get_new_chapters("A") == 2
        state.mark_chapter_read("A", "1")
        state.unmark_chapter_read("A", "1")
        assert state.get_new_chapters("A") == 2

    @pytest.mark.parametrize("count, downloaded, read, new", [
        (3, "12345", "12345", 3), (3, "12345", "12345678", 0), (3, "12345", "1234578", 1),
        (2, "123458", "8", 2), (2, "", "1234567", 1), (9, "12345", "6", 2), (2, "12345678", "", 0)])
    def test_a_bare_number_stands_for_the_highest_chapters_not_downloaded(self, state, count, downloaded, read, new):
        """As 1.0.1 saved it: 1 to 8 are listed."""
        state.set_available_chapters("T", [{"number": n} for n in _numbers(1, 8)])
        state.set_new_chapters("T", count)
        for number in downloaded:
            state.add_downloaded_chapter("T", number)
        for number in read:
            state.mark_chapter_read("T", number)
        assert state.get_new_chapters("T") == new

    def test_a_bare_number_counts_nothing_on_an_empty_page(self, state):
        state.set_new_chapters("T", 3)
        assert state.get_new_chapters("T") == 0

    def test_a_bare_number_leaves_out_a_hidden_group(self, state):
        state.set_available_chapters("T", [
            {"number": n, "group_ids": ["b"] if n == "4" else ["a"]} for n in "1234"])
        state.set_new_chapters("T", 2)
        assert state.get_new_chapters("T") == 2
        state.hidden_groups = lambda: {"b"}
        assert state.get_new_chapters("T") == 1, "of 3 and 4, 3 is left"

    def test_a_find_keeps_the_new_chapters_of_a_hidden_group(self, state):
        found = [{"number": n, "group_ids": ["b"] if n < "4" else ["a"]} for n in "234"]
        state.set_new_chapters("T", 3, found)
        state.set_available_chapters("T", found)
        state.hidden_groups = lambda: {"b"}
        state.set_new_chapters("T", 2, [{"number": "3"}, {"number": "5"}])
        state.set_available_chapters("T", [{"number": n} for n in "345"])
        assert state.get_new_chapters("T") == 2
        state.hidden_groups = tuple
        assert state.get_new_chapters("T") == 3, "2 is back; 4 was not found again"

    def test_a_blocked_chapter_of_a_removed_source_is_not_listed(self, state):
        state.set_available_chapters("T", [
            {"number": n, "group_ids": ["b"], "source_url": "https://old.test"} for n in "123"])
        state.hidden_groups = lambda: {"b"}
        state.set_available_chapters("T", [{"number": n, "source_url": "https://new.test"} for n in "12"])
        state.hidden_groups = tuple
        assert [c["number"] for c in state.get_listed_chapters("T")] == ["1", "2"]

    def test_a_new_chapter_of_a_backup_source_is_read_elsewhere_too(self, state):
        """The main source lists 7 and 9; 8 is new on the backup source."""
        def check():
            state.set_new_chapters("T", 2, [{"number": "8"}, {"number": "9"}])
            state.set_available_chapters("T", [
                {"number": "7"}, {"number": "8", "is_backup": True}, {"number": "9"}])
            return state.get_new_chapters("T")
        assert check() == 2
        state.library.raise_read_elsewhere_upto("T", 8)
        assert (state.get_new_chapters("T"), state.get_external_chapters("T")) == (1, ["7", "8"])
        state.unmark_chapter_read("T", "8")
        assert (check(), state.get_external_chapters("T")) == (2, ["7"])
        state.library.raise_read_elsewhere_upto("T", 9)
        assert (state.get_new_chapters("T"), state.get_external_chapters("T")) == (1, ["7", "9"])

    @pytest.mark.parametrize("listed, new", [
        ([("8", "a"), ("9", "a")], 2), ([("8", "a")], 1), ([], 0),
        ([("8", "a"), ("9", "blocked")], 1), ([("7", "a")], 0)])
    def test_only_the_new_chapters_on_the_page_are_counted(self, state, listed, new):
        """8 and 9 were found on a backup source, by an open group."""
        found = [{"number": n, "group_ids": ["a"], "source_url": "b", "is_backup": True} for n in "89"]
        state.set_new_chapters("T", 2, found)
        state.set_available_chapters("T", None, found, ["b"])
        assert state.get_new_chapters("T") == 2
        state.set_available_chapters("T", [{"number": n, "group_ids": [group]} for n, group in listed])
        state.hidden_groups = lambda: {"blocked"}
        assert state.get_new_chapters("T") == new

    def test_a_chapter_marked_unread_is_not_one_of_those_read_elsewhere(self, state):
        state.set_available_chapters("T", [{"number": n} for n in _numbers(1, 20)])
        for number in _numbers(1, 5):
            state.mark_chapter_read("T", number)
        state.library.raise_read_elsewhere_upto("T", 12)
        assert state.get_read_counts("T") == (12, 20)
        state.unmark_chapter_read("T", "3")
        assert state.get_read_counts("T") == (11, 20)
        state.set_available_chapters("T", [{"number": n} for n in _numbers(1, 20)])
        assert state.get_read_counts("T") == (11, 20)

    @pytest.mark.parametrize(("listed", "on_disk", "expected"), [
        pytest.param(["3", *_numbers(13, 20)], [], (11, 20), id="3 is unread, the rest dropped"),
        pytest.param(_numbers(13, 20), ["1", "2"], (10, 20), id="1 and 2 unread on disk"),
        pytest.param(["-1", "Extra", *_numbers(13, 20)], [], (12, 22), id="not of the first 12"),
    ])
    def test_the_unread_ones_are_taken_off_what_was_read_elsewhere(
            self, state, listed, on_disk, expected):
        state.set("manga", {"T": {"available_chapters": [{"number": n} for n in listed],
                                  "downloaded": on_disk, "read_elsewhere_upto": 12}})
        assert state.get_read_counts("T") == expected

    def test_total_less_read_is_the_unread_rows_of_any_mix(self, state, config):
        """1,000 random entries, the progress saved in them or raised. While
        every chapter up to the progress has a row, read is exact too."""
        pytest.importorskip("PySide6")
        from memanga.gui.quick.viewmodels import chapter_rows

        whole = _numbers(1, 25)
        labels = [*whole, "0", "-1", "2.5", "10.5", "12.5", "10 Part 2", "Extra"]
        for seed in range(1000):
            rng = random.Random(seed)

            def some(rng=rng):
                return rng.sample(labels, rng.randint(0, len(labels)))
            listed = list(dict.fromkeys([*rng.choice([[], whole]), *some(), "1"]))
            entry = {"available_chapters": [{"number": n} for n in listed], "downloaded": some(),
                     "read_chapters": some(), "external_chapters": some()}
            upto = rng.randint(0, 25)
            if raised := rng.random() < 0.5:
                state.set("manga", {"T": entry})
                state.library.raise_read_elsewhere_upto("T", upto)
            else:
                state.set("manga", {"T": entry | {"read_elsewhere_upto": upto}})

            read, total = state.get_read_counts("T")

            rows = chapter_rows.context({"title": "T"}, state, config, lambda _id: False)
            assert total - read == chapter_rows.counts(rows)["unread"], (seed, upto, raised, entry)
            assert read >= len(rows["read"] | rows["external"]), (seed, upto, raised, entry)
            if set(whole) <= set(listed):
                assert read == len(rows["read"] | rows["external"]), (seed, upto, raised, entry)

    @pytest.mark.parametrize("lists", [
        ["read_chapters"], ["external_chapters"], ["read_chapters", "external_chapters"], []],
        ids=["here", "elsewhere", "both", "neither"])
    def test_a_chapter_is_unread_in_both_lists_or_none(self, state, lists):
        entry = {"read_chapters": ["1"], "external_chapters": ["2"], "downloaded": ["3"]}
        marked = entry | {key: [*entry[key], "3"] for key in lists}
        state.set("manga", {"T": marked})
        state.save()
        state.unmark_chapter_read("T", "3")
        assert state.get_manga_state("T") == entry
        assert state._dirty is bool(lists)

    def test_read_chapters_the_source_dropped_stay_counted(self, state):
        state.set_available_chapters("T", [{"number": n} for n in _numbers(1, 12)])
        for number in _numbers(1, 12):
            state.mark_chapter_read("T", number)
        state.set_available_chapters("T", [{"number": n} for n in _numbers(13, 20)])
        assert state.get_read_counts("T") == (12, 20)

    def test_entries_without_a_number_are_skipped(self, state):
        state.set_available_chapters("T", [{"number": "1"}, {"number": None}, {"number": ""},
                                           {"title": "No number"}])
        assert state.get_read_counts("T") == (0, 1)

    def test_an_unknown_series_is_not_created(self, state):
        assert state.get_read_counts("Never Added") == (0, 0)
        assert state.has_manga_history("Never Added") is False


class TestDownloadBaseline:
    """Where automatic downloads of a series start, from the progress a
    tracker reported: written once, saved at once, never lowered."""

    TITLE = "Read Along"

    def _entry(self, state):
        return json.loads(state.state_path.read_text())["manga"][self.TITLE]

    def _seed(self, state, upto=None, last=None):
        state.library.mark_external(self.TITLE, "1")  # makes the entry
        if upto is not None:
            state.library.raise_read_elsewhere_upto(self.TITLE, upto)
        if last is not None:
            state.library.set_last_chapter(self.TITLE, last)
        state.save()
        return state.state_path.read_bytes()

    def test_progress_and_no_start_writes_it_and_saves(self, state):
        self._seed(state, upto=40)
        before = self._entry(state)
        assert state.library.ensure_download_baseline(self.TITLE) == "40"
        after = self._entry(state)  # on disk, not only in memory
        assert after["last_chapter"] == "40"
        assert after["last_updated"] != before["last_updated"]
        assert ({k: v for k, v in after.items() if k not in ("last_chapter", "last_updated")}
                == {k: v for k, v in before.items()
                    if k not in ("last_chapter", "last_updated")})
        assert after["read_elsewhere_upto"] == 40
        # A second call writes nothing.
        saved = state.state_path.read_bytes()
        assert state.library.ensure_download_baseline(self.TITLE) is None
        assert state.state_path.read_bytes() == saved

    @pytest.mark.parametrize("upto, last", [
        (None, None),   # no progress
        (None, "7"),
        (40, "12"),     # an existing start, lower: kept
        (40, "55"),     # higher: kept
        (40, "Extra"),  # a label: kept
    ])
    def test_nothing_to_write_leaves_the_file(self, state, upto, last):
        raw = self._seed(state, upto=upto, last=last)
        assert state.library.ensure_download_baseline(self.TITLE) is None
        assert state.state_path.read_bytes() == raw
        assert state.library.get_last_chapter(self.TITLE) == last

    def test_unknown_series_writes_nothing(self, state):
        raw = self._seed(state, upto=40)
        assert state.library.ensure_download_baseline("Not Here") is None
        assert state.state_path.read_bytes() == raw

    def test_a_failed_save_puts_the_old_values_back(self, state, monkeypatch):
        raw = self._seed(state, upto=40)
        memory = state.library.get_entry(self.TITLE)

        def refuse():
            raise OSError("disk full")
        monkeypatch.setattr(state, "save", refuse)
        with pytest.raises(OSError):
            state.library.ensure_download_baseline(self.TITLE)
        assert state.library.get_entry(self.TITLE) == memory
        assert state.library.get_last_chapter(self.TITLE) is None
        assert state.state_path.read_bytes() == raw
