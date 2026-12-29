"""Backup schema-version validation (issue #42).

Exports have stamped ``"version": 1`` since the feature shipped, but
the importers never read it — any file with a ``manga`` array was
imported blindly. ``validate_backup`` now gates every import: version 1
passes through, anything missing/malformed/newer is rejected with a
user-facing message, and older versions go through ``_MIGRATIONS``
(empty while EXPORT_VERSION == 1).
"""

from __future__ import annotations

import pytest

from memanga.backup import (
    EXPORT_VERSION,
    BackupVersionError,
    export_payload,
    merge_backup_state,
    merge_manga_state,
    validate_backup,
    validate_backup_contents,
    validate_tracker_fields,
    _MIGRATIONS,
)


class TestValidateBackup:
    def test_current_version_passes_through(self):
        data = {"version": 1, "manga": [], "state": {}}
        assert validate_backup(data) is data

    def test_export_version_is_supported(self):
        # Whatever we export must round-trip through our own validator.
        assert validate_backup({"version": EXPORT_VERSION})["version"] == EXPORT_VERSION

    def test_missing_version_rejected(self):
        with pytest.raises(BackupVersionError, match="no version field"):
            validate_backup({"manga": []})

    def test_non_dict_rejected(self):
        for payload in ([], "x", 1, None):
            with pytest.raises(BackupVersionError, match="Not a MeManga backup"):
                validate_backup(payload)

    @pytest.mark.parametrize("bad", ["1", 1.0, True, [1], {}])
    def test_malformed_version_rejected(self, bad):
        with pytest.raises(BackupVersionError, match="Invalid backup version"):
            validate_backup({"version": bad, "manga": []})

    def test_non_dict_state_rejected(self):
        with pytest.raises(BackupVersionError, match="state must be an object"):
            validate_backup({"version": EXPORT_VERSION, "manga": [], "state": []})

    def test_newer_version_rejected_with_update_hint(self):
        with pytest.raises(BackupVersionError, match="newer.*update MeManga"):
            validate_backup({"version": EXPORT_VERSION + 1, "manga": []})

    def test_older_version_without_migration_rejected(self):
        # No version 0 ever existed, so nothing migrates from it.
        with pytest.raises(BackupVersionError, match="not supported"):
            validate_backup({"version": 0, "manga": []})

    def test_migration_chain_runs(self, monkeypatch):
        # Document how a future schema bump is expected to work: register
        # a step per old version and validate_backup walks the chain.
        monkeypatch.setitem(
            _MIGRATIONS, 0, lambda d: {**d, "version": 1, "migrated": True}
        )
        out = validate_backup({"version": 0, "manga": []})
        assert out["migrated"] is True


class TestMergeMangaState:
    def test_partial_chapters_preserve_imported_records_and_local_conflicts(self):
        local = {
            "partial_chapters": {
                "4": {"pages": ["local-1.jpg"], "error": "local"},
            }
        }
        imported = {
            "partial_chapters": {
                "4": {"pages": ["imported-1.jpg"], "error": "imported"},
                "5": {"pages": ["imported-2.jpg"], "error": "backup"},
            }
        }

        merged = merge_manga_state(local, imported)

        assert merged["partial_chapters"]["4"] == local["partial_chapters"]["4"]
        assert merged["partial_chapters"]["5"] == imported["partial_chapters"]["5"]

    def test_undelivered_chapters_merge_per_chapter(self):
        # Issue #360: records of chapters not sent to Kindle merge like
        # the failure records; a local record wins.
        local = {"undelivered_chapters": {"4": {"path": "local.pdf", "attempts": 2}}}
        imported = {"undelivered_chapters": {
            "4": {"path": "imported.pdf", "attempts": 1},
            "5": {"path": "five.pdf", "attempts": 1},
        }}

        merged = merge_manga_state(local, imported)

        assert merged["undelivered_chapters"] == {
            "4": {"path": "local.pdf", "attempts": 2},
            "5": {"path": "five.pdf", "attempts": 1},
        }

    def test_older_backup_cannot_requeue_a_resolved_delivery(self):
        # Issue #360: a chapter sent (or dismissed) after the backup was
        # made stays resolved; its old record is not restored.
        local = {"resolved_deliveries": {
            "4": {"resolved_at": "2026-10-02T09:00:00.000000+00:00", "reason": "sent"}}}
        imported = {"undelivered_chapters": {
            "4": {"failed_at": "2026-10-01T09:00:00.000000+00:00", "path": "four.pdf"},
            "5": {"failed_at": "2026-10-01T09:00:00.000000+00:00", "path": "five.pdf"},
        }}

        merged = merge_manga_state(local, imported)

        assert list(merged["undelivered_chapters"]) == ["5"]
        assert merged["resolved_deliveries"] == local["resolved_deliveries"]

    def test_failure_newer_than_resolution_stays_pending(self):
        local = {"undelivered_chapters": {
            "4": {"failed_at": "2026-10-03T09:00:00.000000+00:00", "path": "four.pdf"}}}
        imported = {"resolved_deliveries": {
            "4": {"resolved_at": "2026-10-02T09:00:00.000000+00:00", "reason": "sent"}}}

        merged = merge_manga_state(local, imported)

        assert merged["undelivered_chapters"] == local["undelivered_chapters"]

    def test_older_local_record_cannot_hide_newer_imported_failure(self):
        # Imported failure 10:00, local failure 08:00, resolution 09:00:
        # the 08:00 record is resolved, the 10:00 one is still pending.
        newer = {"failed_at": "2026-10-22T10:00:00.000000+00:00", "path": "new.pdf"}
        local = {
            "undelivered_chapters": {
                "4": {"failed_at": "2026-10-22T08:00:00.000000+00:00", "path": "old.pdf"}},
            "resolved_deliveries": {
                "4": {"resolved_at": "2026-10-22T09:00:00.000000+00:00", "reason": "sent"}},
        }
        imported = {"undelivered_chapters": {"4": newer}}

        merged = merge_manga_state(local, imported)
        assert merged["undelivered_chapters"] == {"4": newer}

        # Same when the resolution comes from the backup instead.
        local = {"undelivered_chapters": {
            "4": {"failed_at": "2026-10-22T08:00:00.000000+00:00", "path": "old.pdf"}}}
        imported = {
            "undelivered_chapters": {"4": newer},
            "resolved_deliveries": {
                "4": {"resolved_at": "2026-10-22T09:00:00.000000+00:00", "reason": "sent"}},
        }
        merged = merge_manga_state(local, imported)
        assert merged["undelivered_chapters"] == {"4": newer}

    def test_later_of_two_surviving_failures_wins(self):
        newer = {"failed_at": "2026-10-22T10:00:00.000000+00:00", "attempts": 3}
        local = {"undelivered_chapters": {
            "4": {"failed_at": "2026-10-22T08:00:00.000000+00:00", "attempts": 1}}}
        imported = {"undelivered_chapters": {"4": newer}}

        assert merge_manga_state(local, imported)["undelivered_chapters"] == {"4": newer}

    @pytest.mark.parametrize("failed_at, resolved_at, pending", [
        # Same second: the fraction decides, whether or not it is written.
        ("2026-10-22T09:00:00.500000+00:00", "2026-10-22T09:00:00+00:00", True),
        ("2026-10-22T09:00:00+00:00", "2026-10-22T09:00:00.000001+00:00", False),
        # The same instant is not later: resolved.
        ("2026-10-22T09:00:00+00:00", "2026-10-22T09:00:00.000000+00:00", False),
        # Instants, not strings: 11:00+02:00 is 09:00 UTC, before 09:30 UTC.
        ("2026-10-22T11:00:00+02:00", "2026-10-22T09:30:00+00:00", False),
        ("2026-10-22T10:00:00+00:00", "2026-10-22T11:30:00+02:00", True),
    ])
    def test_imported_failure_is_ordered_by_instant(
            self, failed_at, resolved_at, pending):
        local = {"resolved_deliveries": {"4": {"resolved_at": resolved_at}}}
        imported = {"undelivered_chapters": {"4": {"failed_at": failed_at}}}

        merged = merge_manga_state(local, imported)

        assert ("4" in merged["undelivered_chapters"]) is pending

    def test_legacy_naive_times_never_requeue_from_a_backup(self):
        # A naive local time has no order against a resolution, so an
        # imported record is not restored even if its text sorts later.
        local = {"resolved_deliveries": {
            "4": {"resolved_at": "2026-10-22T09:00:00.000000+00:00"},
            "5": {"resolved_at": "2026-10-22T09:00:00"},
        }}
        imported = {"undelivered_chapters": {
            "4": {"failed_at": "2026-10-23T09:00:00"},
            "5": {"failed_at": "2026-10-23T09:00:00.000000+00:00"},
            "6": {"failed_at": "not a time"},
        }}

        merged = merge_manga_state(local, imported)

        # Chapter 6 has no resolution, so nothing to order against.
        assert list(merged["undelivered_chapters"]) == ["6"]

    def test_legacy_local_failure_is_dropped_by_any_resolution(self):
        # Unordered against a resolution, a local record is dropped too:
        # a lost retry is preferred to a duplicate delivery. Without a
        # resolution a legacy record stays, as before.
        local = {"undelivered_chapters": {
            "4": {"failed_at": "2026-10-23T09:00:00"},
            "6": {"failed_at": "2026-10-01T09:00:00"},
        }}
        imported = {"resolved_deliveries": {
            "4": {"resolved_at": "2026-10-22T09:00:00.000000+00:00"},
        }}

        merged = merge_manga_state(local, imported)

        assert merged["undelivered_chapters"] == {"6": local["undelivered_chapters"]["6"]}

    @pytest.mark.parametrize("local_at, imported_at", [
        # Local UTC 09:00, imported legacy naive 11:00, and the reverse.
        ("2026-10-22T09:00:00.000000+00:00", "2026-10-22T11:00:00"),
        ("2026-10-22T11:00:00", "2026-10-22T09:00:00.000000+00:00"),
    ])
    def test_unordered_resolution_survives_successive_imports(
            self, local_at, imported_at):
        # Import 1 brings an unordered resolution; import 2 an old UTC
        # failure at 10:00. The second import must still see the
        # ambiguity, not just the 09:00 time, and keep it resolved.
        state = {"resolved_deliveries": {"4": {"resolved_at": local_at, "reason": "sent"}}}

        state = merge_manga_state(state, {"resolved_deliveries": {
            "4": {"resolved_at": imported_at, "reason": "sent"}}})
        assert state["resolved_deliveries"]["4"]["unordered"] is True
        assert state.get("undelivered_chapters", {}) == {}

        state = merge_manga_state(state, {"undelivered_chapters": {
            "4": {"failed_at": "2026-10-22T10:00:00.000000+00:00", "path": "four.pdf"}}})
        assert state["undelivered_chapters"] == {}
        assert state["resolved_deliveries"]["4"]["unordered"] is True

        # The tombstone stays through further imports, even a later UTC one.
        state = merge_manga_state(state, {"resolved_deliveries": {
            "4": {"resolved_at": "2026-10-22T12:00:00.000000+00:00", "reason": "sent"}}})
        state = merge_manga_state(state, {"undelivered_chapters": {
            "4": {"failed_at": "2026-10-22T13:00:00.000000+00:00"}}})
        assert state["undelivered_chapters"] == {}
        assert state["resolved_deliveries"]["4"]["unordered"] is True

    def test_ordered_resolutions_are_not_marked_unordered(self):
        local = {"resolved_deliveries": {
            "4": {"resolved_at": "2026-10-22T09:00:00.000000+00:00"}}}
        imported = {"resolved_deliveries": {
            "4": {"resolved_at": "2026-10-22T11:00:00.000000+00:00"}}}

        merged = merge_manga_state(local, imported)

        assert merged["resolved_deliveries"] == imported["resolved_deliveries"]

    @pytest.mark.parametrize("resolved_at, pending", [
        ("2026-10-22T09:00:00.000000+00:00", True),   # failure provably later
        ("2026-10-23T09:00:00.000000+00:00", False),  # resolution provably later
        ("2026-10-22T10:00:00+00:00", False),         # same instant
        ("2026-10-22T09:00:00", False),               # legacy naive: unordered
        ("not a time", False),                        # unparseable: unordered
    ])
    def test_local_failure_against_imported_resolution(self, resolved_at, pending):
        local = {"undelivered_chapters": {
            "4": {"failed_at": "2026-10-22T10:00:00.000000+00:00", "path": "four.pdf"}}}
        imported = {"resolved_deliveries": {"4": {"resolved_at": resolved_at}}}

        merged = merge_manga_state(local, imported)

        assert ("4" in merged["undelivered_chapters"]) is pending

    def test_preserves_local_and_imported_progress_fields(self):
        local = {
            "downloaded": ["1", "3"],
            "read_chapters": ["1"],
            "external_chapters": ["7"],
            "failed_chapters": {
                "4": {"error": "local", "attempts": 2},
            },
            "available_chapters": [
                {"number": "1", "source": "local", "source_url": "local/1"},
            ],
            "reading_progress": {
                "last_chapter": "3",
                "last_read": "2026-07-17T09:00:00",
            },
            "new_chapters_available": 1,
        }
        imported = {
            "downloaded": ["2", "3"],
            "read_chapters": ["2"],
            "external_chapters": ["8"],
            "failed_chapters": {
                "4": {"error": "imported", "attempts": 1},
                "5": {"error": "backup", "attempts": 1},
            },
            "available_chapters": [
                {"number": "1", "source": "local", "source_url": "local/1"},
                {"number": "2", "source": "backup", "source_url": "backup/2"},
            ],
            "reading_progress": {
                "last_chapter": "5",
                "last_read": "2026-07-17T10:00:00",
            },
            "new_chapters_available": 4,
        }

        merged = merge_manga_state(local, imported)

        assert merged["downloaded"] == ["1", "2", "3"]
        assert merged["read_chapters"] == ["1", "2"]
        assert merged["external_chapters"] == ["7", "8"]
        assert merged["failed_chapters"]["4"]["error"] == "local"
        assert merged["failed_chapters"]["5"]["error"] == "backup"
        assert merged["available_chapters"] == [
            {"number": "1", "source": "local", "source_url": "local/1"},
            {"number": "2", "source": "backup", "source_url": "backup/2"},
        ]
        assert merged["reading_progress"]["last_chapter"] == "5"
        assert merged["new_chapters_available"] == 4

    @pytest.mark.parametrize("local, imported, expected", [
        ((1, "2"), (2, "34"), (3, "234")),
        ((1, "2"), (4, None), (1, "2")),
        ((3, None), (2, "34"), (3, None)),
        ((0, None), (2, "34"), (2, "34")),
        ((1, None), (4, None), (4, None)),
    ])
    def test_the_merged_badge_names_its_chapters(self, local, imported, expected):
        def entry(count, numbers):
            named = {} if numbers is None else {"new_chapters": [{"number": n} for n in numbers]}
            return {"new_chapters_available": count, **named}

        merged = merge_manga_state(entry(*local), entry(*imported))
        assert {k: v for k, v in merged.items() if k.startswith("new_")} == entry(*expected)

    def test_merge_backup_state_adds_new_titles(self):
        merged = merge_backup_state(
            {"Local": {"downloaded": ["1"]}},
            {
                "Local": {"downloaded": ["2"]},
                "Imported": {"read_chapters": ["9"]},
            },
        )

        assert merged["Local"]["downloaded"] == ["1", "2"]
        assert merged["Imported"]["read_chapters"] == ["9"]

    def test_merge_backup_state_alias_preserves_local_key_casing(self):
        merged = merge_backup_state(
            {
                "Stateful": {
                    "downloaded": ["1"],
                    "failed_chapters": {
                        "4": {"error": "local", "attempts": 2},
                    },
                }
            },
            {
                "stateful": {
                    "downloaded": ["2"],
                    "failed_chapters": {
                        "4": {"error": "imported", "attempts": 1},
                        "5": {"error": "backup", "attempts": 1},
                    },
                }
            },
            title_aliases={"stateful": "Stateful"},
        )

        assert list(merged) == ["Stateful"]
        assert merged["Stateful"]["downloaded"] == ["1", "2"]
        assert merged["Stateful"]["failed_chapters"]["4"]["error"] == "local"
        assert merged["Stateful"]["failed_chapters"]["5"]["error"] == "backup"
        assert "stateful" not in merged

    def test_merge_backup_state_keeps_new_import_casing_without_alias(self):
        merged = merge_backup_state(
            {"Stateful": {"downloaded": ["1"]}},
            {"stateful": {"downloaded": ["2"]}},
        )

        assert merged["Stateful"]["downloaded"] == ["1"]
        assert merged["stateful"]["downloaded"] == ["2"]

    def test_last_chapter_uses_chapter_order_not_string_order(self):
        merged = merge_manga_state(
            {"last_chapter": "9"},
            {"last_chapter": "10"},
        )

        assert merged["last_chapter"] == "10"

    @pytest.mark.parametrize("local, imported", [("1", ".5"), (".5", "1")])
    def test_leading_dot_last_chapter_does_not_roll_back(self, local, imported):
        # Issue #227: ".5" is chapter 0.5, so it never replaces cursor "1".
        merged = merge_manga_state(
            {"last_chapter": local},
            {"last_chapter": imported},
        )

        assert merged["last_chapter"] == "1"

    def test_leading_dot_chapter_merges_in_chapter_order(self):
        merged = merge_manga_state(
            {"downloaded": ["5", "1"]},
            {"downloaded": [".5"]},
        )

        assert merged["downloaded"] == [".5", "1", "5"]

    def test_labelled_last_chapter_uses_its_chapter_number(self):
        # Issue #227: "9 Part 1" is chapter 9, so it does not beat "10".
        merged = merge_manga_state(
            {"last_chapter": "9 Part 1"},
            {"last_chapter": "10"},
        )

        assert merged["last_chapter"] == "10"

    def test_merged_chapters_use_shared_chapter_order(self):
        merged = merge_manga_state(
            {"downloaded": ["10 Part 1", "Extra", "2"]},
            {"downloaded": ["10", "2.5", "Bonus"]},
        )

        assert merged["downloaded"] == [
            "Bonus", "Extra", "2", "2.5", "10", "10 Part 1"]


class TestValidateBackupContents:
    """Issue #354: payload shape is checked before an import writes."""

    def test_valid_payload_returns_manga_and_state(self):
        manga = [{"title": "A", "url": "u"}]
        state = {"A": {"downloaded": ["1"]}}
        assert validate_backup_contents(
            {"version": 1, "manga": manga, "state": state}) == (manga, state)

    @pytest.mark.parametrize("state", [None, "missing"])
    def test_absent_state_is_empty(self, state):
        data = {"version": 1, "manga": []}
        if state != "missing":
            data["state"] = state
        assert validate_backup_contents(data) == ([], {})

    @pytest.mark.parametrize("data, match", [
        ({"version": 1}, "missing 'manga' key"),
        ({"version": 1, "manga": {}}, "manga must be a list"),
        ({"version": 1, "manga": [None]}, "entry 1 must be an object"),
        ({"version": 1, "manga": [{}]}, "entry 1 has no title"),
        ({"version": 1, "manga": [{"title": ""}]}, "entry 1 has no title"),
        ({"version": 1, "manga": [{"title": ["A"]}]}, "entry 1 has no title"),
        ({"version": 1, "manga": [], "state": []}, "state must be an object"),
        ({"version": 1, "manga": [], "state": {"A": "x"}}, "state for 'A'"),
        # Issue #246: manga fields the downloader reads.
        ({"version": 1, "manga": [{"title": "A", "url": 5}]},
         "entry 1 \\('A'\\): url must be text"),
        ({"version": 1, "manga": [{"title": "A", "source": None}]},
         "source must be text"),
        ({"version": 1, "manga": [{"title": "A", "sources": "https://x"}]},
         "sources must be a list"),
        ({"version": 1, "manga": [{"title": "A", "sources": [{"url": 1}]}]},
         "sources must be a list"),
        ({"version": 1, "manga": [{"title": "A", "sources": [3]}]},
         "sources must be a list"),
        ({"version": 1, "manga": [{"title": "A", "fallback_delay_days": "2"}]},
         "fallback_delay_days must be a whole number"),
        ({"version": 1, "manga": [{"title": "A", "fallback_delay_days": True}]},
         "fallback_delay_days must be a whole number"),
    ])
    def test_malformed_payload_rejected(self, data, match):
        with pytest.raises(BackupVersionError, match=match):
            validate_backup_contents(data)

    @pytest.mark.parametrize("entry", [
        {"title": "A", "source": "mangadex.org", "url": "https://x"},
        {"title": "A", "fallback_delay_days": 0, "sources": [
            "https://x", {"url": "https://y", "source": "y.test"},
            {"url": "https://z", "source": None}]},
        {"title": "A", "sources": [], "cover_url": None, "extra": [1]},
    ])
    def test_manga_entry_shapes_memanga_writes_are_accepted(self, entry):
        data = {"version": 1, "manga": [entry]}
        assert validate_backup_contents(data) == ([entry], {})

    @pytest.mark.parametrize("field, value", [
        ("downloaded", 5),
        ("downloaded", "12"),
        ("downloaded", [True]),
        ("read_chapters", [None]),
        ("external_chapters", {}),
        ("unread_chapters", 5),
        ("available_chapters", [1]),
        ("new_chapters", ["4"]),
        ("failed_chapters", []),
        ("pending_backup", "x"),
        ("partial_chapters", 1),
        ("saved_chapter_groups", []),
        ("reading_progress", []),
        ("reader_positions", []),
        ("reader_positions", "1"),
        ("reader_positions", None),
        ("new_chapters_available", "3"),
        ("new_chapters_available", True),
        ("new_chapters", ["4"]),
        ("last_chapter", {}),
        ("last_updated", 1),
        ("created", []),
    ])
    def test_malformed_nested_state_field_rejected(self, field, value):
        data = {"version": 1, "manga": [], "state": {"A": {field: value}}}
        with pytest.raises(BackupVersionError, match=f"state for 'A': {field}"):
            validate_backup_contents(data)

    def test_none_and_unknown_state_fields_pass(self):
        entry = {key: None for key in (
            "downloaded", "available_chapters", "failed_chapters",
            "reading_progress", "new_chapters_available", "last_chapter",
            "last_updated", "created")}
        entry["future_field"] = object()
        data = {"version": 1, "manga": [], "state": {"A": entry}}
        assert validate_backup_contents(data)[1] == {"A": entry}

    def test_state_as_written_by_state_passes(self):
        entry = {
            "downloaded": ["1", 2, 2.5], "read_chapters": [],
            "external_chapters": ["3"],
            "available_chapters": [{"number": "1", "url": "u"}],
            "failed_chapters": {"4": {"error": "e", "attempts": 1}},
            "pending_backup": {}, "partial_chapters": {},
            "saved_chapter_groups": {},
            "reading_progress": {"last_chapter": None, "last_read": None},
            "reader_positions": {"2": {"mode": "paged", "page_index": 3,
                                       "updated_at": "2026-01-01T00:00:00"}},
            "new_chapters_available": 0, "last_chapter": "2.5",
            "last_updated": "2026-01-01T00:00:00",
            "created": "2026-01-01T00:00:00",
        }
        data = {"version": 1, "manga": [], "state": {"A": entry}}
        assert validate_backup_contents(data)[1] == {"A": entry}


# ─────────────────────────────────────────────────────────────────────────
# Tracker data: links and imported progress travel, snapshots never do
# ─────────────────────────────────────────────────────────────────────────

SNAPSHOT = {"anilist": {"media_id": 101, "remote_status": "DROPPED",
                        "remote_progress": 10, "connection_id": "c0ffee"}}


class TestTrackerBackups:
    @pytest.mark.parametrize("links", [
        {"anilist": {"id": 101}}, {"anilist": {"id": 101}, "mal": {"id": 2}}, {},
    ])
    def test_valid_links_are_imported(self, links):
        entry = {"title": "A", "sources": [], "trackers": links}
        assert validate_backup_contents(
            {"version": 1, "manga": [entry]}) == ([entry], {})

    @pytest.mark.parametrize("links", [
        [], "anilist", {"kitsu": {"id": 1}}, {"anilist": 101},
        {"anilist": {"id": "101"}}, {"anilist": {"id": 0}},
        {"anilist": {"id": 101, "account_id": 5}},
    ])
    def test_malformed_links_are_rejected(self, links):
        data = {"version": 1, "manga": [{"title": "A", "trackers": links}]}
        with pytest.raises(BackupVersionError,
                           match=r"entry 1 \('A'\): trackers must be"):
            validate_backup_contents(data)
        with pytest.raises(BackupVersionError, match="trackers must be"):
            validate_tracker_fields(data["manga"], {})

    @pytest.mark.parametrize("value", [-1, "10", 1.5, True, 100_000, []])
    def test_malformed_read_elsewhere_upto_is_rejected(self, value):
        state = {"A": {"read_elsewhere_upto": value}}
        with pytest.raises(BackupVersionError,
                           match="state for 'A': read_elsewhere_upto"):
            validate_backup_contents({"version": 1, "manga": [], "state": state})
        with pytest.raises(BackupVersionError, match="read_elsewhere_upto"):
            validate_tracker_fields([], state)

    def test_snapshots_in_a_file_are_dropped(self):
        state = {"A": {"read_elsewhere_upto": 10, "tracker_sync": SNAPSHOT},
                 "B": {"tracker_sync": "not even an object"}}
        data = {"version": 1, "manga": [], "state": state}
        expected = {"A": {"read_elsewhere_upto": 10}, "B": {}}
        assert validate_backup_contents(data)[1] == expected
        assert validate_tracker_fields([], state) == expected
        # The payload itself is not changed.
        assert state["A"]["tracker_sync"] == SNAPSHOT

    def test_merge_never_takes_snapshots_from_a_file(self):
        local = {"downloaded": ["1"], "tracker_sync": {"mal": {"media_id": 2}}}
        imported = {"downloaded": ["2"], "tracker_sync": SNAPSHOT}
        assert merge_manga_state(local, imported)["tracker_sync"] == {
            "mal": {"media_id": 2}}
        assert "tracker_sync" not in merge_manga_state({}, imported)
        merged = merge_backup_state({}, {"New": imported})
        assert "tracker_sync" not in merged["New"]

    @pytest.mark.parametrize("local, imported, expected", [
        (10, 4, 10), (4, 10, 10), (None, 7, 7), (7, None, 7),
        ("bad", 7, 7), (7, "bad", 7),
    ])
    def test_read_elsewhere_upto_merges_to_the_higher(self, local, imported, expected):
        sides = [{} if v is None else {"read_elsewhere_upto": v}
                 for v in (local, imported)]
        assert merge_manga_state(*sides)["read_elsewhere_upto"] == expected

    @pytest.mark.parametrize("brings", ["read_elsewhere_upto", "available_chapters"])
    def test_a_merge_marks_the_listed_chapters_read_elsewhere(self, state, brings):
        whole = {"available_chapters": [{"number": str(n)} for n in range(1, 21)],
                 "read_elsewhere_upto": 12, "read_chapters": ["1", "20"]}
        local = {key: value for key, value in whole.items() if key != brings}
        state.set("manga", {"A": local})
        state.merge_missing_manga_state({"A": {brings: whole[brings]}},
                                        merge_existing_downloaded=True)
        assert state.get_read_counts("A") == (13, 20)
        assert state.get_external_chapters("A") == [str(n) for n in range(2, 13)]
        assert state.get_read_chapters("A") == ["1", "20"]
        assert state.get_downloaded_chapters("A") == []

    @pytest.mark.parametrize("read_file", [
        lambda state: validate_backup_contents({"manga": [], "state": state})[1],
        lambda state: validate_tracker_fields([], state)], ids=["cli", "app"])
    def test_a_file_is_taken_as_it_is(self, read_file):
        given = {"A": {"available_chapters": [{"number": "1"}, {"number": "3"}],
                       "read_elsewhere_upto": 2, "external_chapters": []}}
        assert read_file(given) == given

    @pytest.mark.parametrize("merge", [True, False], ids=["merge", "new title"])
    def test_a_chapter_marked_unread_stays_so_in_its_own_backup(self, state, merge):
        state.library.raise_read_elsewhere_upto("A", 12)
        state.set_available_chapters("A", [{"number": str(n)} for n in range(1, 21)])
        state.unmark_chapter_read("A", "3")
        given = export_payload([{"title": "A", "sources": []}], state.get("manga"))["state"]
        if not merge:
            state.remove_manga("A")
        state.merge_missing_manga_state(validate_tracker_fields([], given),
                                        merge_existing_downloaded=True)
        assert state.get_read_counts("A") == (11, 20)
        assert not state.is_external_chapter("A", "3")

    def test_one_marked_unread_before_it_is_listed_stays_so_after_an_import(self):
        local = {"read_elsewhere_upto": 9, "unread_chapters": ["4"]}
        imported = {"unread_chapters": ["8"],
                    "available_chapters": [{"number": n} for n in ("4", "7", "8")]}
        merged = merge_manga_state(local, imported)
        assert merged["unread_chapters"] == ["4", "8"]
        assert merged["external_chapters"] == ["7"]
        assert "unread_chapters" not in merge_manga_state({}, {})

    @pytest.mark.parametrize("mark", ["read_chapters", "external_chapters"])
    def test_an_older_backup_does_not_undo_an_unread_mark(self, mark):
        local = {"read_elsewhere_upto": 9, "unread_chapters": ["8"], "read_chapters": ["7"]}
        merged = merge_manga_state(local, {"read_elsewhere_upto": 9, mark: ["6", "8"]})
        assert sorted(merged["read_chapters"] + merged["external_chapters"]) == ["6", "7"]
        read_again = merge_manga_state({**local, mark: ["8"]}, {})
        assert "8" in read_again[mark]

    @pytest.mark.parametrize("mark", ["read_chapters", "external_chapters"])
    def test_one_read_on_another_computer_after_the_mark_comes_back_read(self, mark):
        desk = {"read_elsewhere_upto": 9, "unread_chapters": ["8"], "read_chapters": ["7"]}
        laptop = merge_manga_state({}, desk)
        laptop[mark] = [*(laptop.get(mark) or []), "8"]
        assert "8" in merge_manga_state(desk, laptop)[mark]

    @pytest.mark.parametrize("mark", ["read_chapters", "external_chapters"])
    def test_one_read_on_another_computer_before_the_mark_stays_unread(self, mark):
        desk = {"read_elsewhere_upto": 9, "unread_chapters": ["8"]}
        laptop = merge_manga_state({"read_elsewhere_upto": 9, mark: ["8"]}, desk)
        assert laptop[mark] == ["8"]
        again = merge_manga_state(desk, laptop)
        assert again["read_chapters"] == again["external_chapters"] == []
        assert again["unread_chapters"] == ["8"]

    def test_the_app_still_reads_a_file_with_entries_of_another_shape(self):
        odd = {"A": None, "B": {"read_elsewhere_upto": 2, "available_chapters": 5,
                                "external_chapters": "1"}}
        assert validate_tracker_fields([], odd) == odd

    def test_merge_without_read_elsewhere_upto_adds_none(self):
        assert "read_elsewhere_upto" not in merge_manga_state(
            {"downloaded": ["1"]}, {"downloaded": ["2"]})

    def test_export_keeps_links_and_progress_but_no_snapshot(self):
        manga = [
            {"title": "A", "sources": [], "status": "plan", "mode": "manual",
             "trackers": {"anilist": {"id": 101, "account_id": 9},
                          "mal": {"id": "2"}, "kitsu": {"id": 3}}},
            {"title": "B", "url": "u", "trackers": "garbage"},
            {"title": "C", "url": "u"},
        ]
        state = {"A": {"read_elsewhere_upto": 10, "external_chapters": ["1"],
                       "tracker_sync": SNAPSHOT},
                 "C": {"downloaded": ["1"]}}
        payload = export_payload(manga, state, exported_at="2026-11-29T10:00:00")

        assert payload["version"] == EXPORT_VERSION
        assert payload["exported_at"] == "2026-11-29T10:00:00"
        assert payload["manga"][0]["trackers"] == {"anilist": {"id": 101}}
        assert "trackers" not in payload["manga"][1]
        assert payload["manga"][2] == manga[2]
        assert payload["state"] == {
            "A": {"read_elsewhere_upto": 10, "external_chapters": ["1"]},
            "C": {"downloaded": ["1"]}}
        # The library and state given are left as they were.
        assert manga[0]["trackers"]["kitsu"] == {"id": 3}
        assert state["A"]["tracker_sync"] == SNAPSHOT
        # And this version imports what it exported.
        assert validate_backup_contents(payload) == (payload["manga"], payload["state"])

    def test_export_holds_no_account_data(self, state):
        state.trackers.connect_account("anilist", 424242, "reader-name")
        from memanga.trackers.model import RemoteEntry, snapshot_record
        state.trackers.set_snapshot("A", "anilist", snapshot_record(
            RemoteEntry(provider="anilist", media_id=101, status="CURRENT"),
            "2026-11-29T10:00:00"))
        state.library.raise_read_elsewhere_upto("A", 3)
        payload = export_payload([], state.get("manga", {}))

        def leaves(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    yield key
                    yield from leaves(item)
            elif isinstance(value, list):
                for item in value:
                    yield from leaves(item)
            else:
                yield value

        found = set(leaves(payload))
        assert not {424242, "reader-name", "connection_id", "tracker_sync",
                    "account"} & found
        assert payload["state"]["A"]["read_elsewhere_upto"] == 3
