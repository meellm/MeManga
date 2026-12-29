"""Tracker state: accounts, per-series snapshots and progress read
elsewhere, kept in state.json through the shared State lock."""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest

from memanga.trackers.model import RemoteEntry, snapshot_record

FETCHED = "2026-11-29T10:00:00"


def _record(media_id=101, status="DROPPED", progress=10, **extra):
    entry = RemoteEntry(provider="anilist", media_id=media_id, status=status,
                        progress=progress, **extra)
    return snapshot_record(entry, FETCHED)


def _reload(state):
    from memanga.state import State
    state.flush()
    return State(config_dir=state.config_dir)


@pytest.fixture
def connected(state):
    state.trackers.connect_account("anilist", 1, "reader")
    return state


class TestAccounts:
    def test_not_connected_by_default(self, state):
        assert state.trackers.get_account("anilist") is None
        assert "trackers" not in state._data

    def test_connect_saves_and_survives_reload(self, state):
        assert state.trackers.connect_account(
            "anilist", 1, "reader", token_store="keyring") is True
        account = _reload(state).trackers.get_account("anilist")
        assert account["account"] == {"id": 1, "name": "reader"}
        assert account["token_store"] == "keyring"
        assert account["connection_id"] and account["connected_at"]

    def test_same_account_keeps_connection_and_snapshots(self, connected):
        before = connected.trackers.get_account("anilist")["connection_id"]
        connected.trackers.set_snapshot("A", "anilist", _record())
        assert connected.trackers.connect_account("anilist", 1, "renamed") is False
        account = connected.trackers.get_account("anilist")
        assert account["connection_id"] == before
        assert account["account"]["name"] == "renamed"
        assert connected.trackers.get_snapshot("A", "anilist") is not None

    def test_other_account_drops_that_providers_snapshots(self, connected):
        connected.trackers.connect_account("mal", 7, "reader")
        connected.trackers.set_snapshot("A", "anilist", _record())
        mal = snapshot_record(RemoteEntry(provider="mal", media_id=2,
                                          status="dropped"), FETCHED)
        connected.trackers.set_snapshot("A", "mal", mal)
        before = connected.trackers.get_account("anilist")["connection_id"]

        assert connected.trackers.connect_account("anilist", 2, "other") is True

        assert connected.trackers.get_account("anilist")["connection_id"] != before
        assert connected.trackers.get_snapshot("A", "anilist") is None
        assert "anilist" not in connected._data["manga"]["A"]["tracker_sync"]
        assert connected.trackers.get_snapshot("A", "mal") is not None

    @pytest.mark.parametrize("args, kwargs", [
        (("kitsu", 1, "x"), {}),
        (("anilist", 0, "x"), {}),
        (("anilist", "1", "x"), {}),
        (("anilist", 1, None), {}),
        (("anilist", 1, "x"), {"connection_id": "planted"}),
        (("anilist", 1, "x"), {"account": {"id": 9}}),
    ])
    def test_connect_rejects_bad_input(self, state, args, kwargs):
        with pytest.raises(ValueError):
            state.trackers.connect_account(*args, **kwargs)
        assert state.trackers.get_account("anilist") is None

    def test_update_account_marks_dirty_and_keeps_identity(self, connected):
        connected.flush()
        assert connected.trackers.update_account(
            "anilist", auth_state="reauth_required") is True
        assert connected._dirty is True
        assert connected.trackers.get_account("anilist")["auth_state"] == "reauth_required"
        connected.trackers.update_account("anilist", auth_state=None)
        assert "auth_state" not in connected.trackers.get_account("anilist")
        with pytest.raises(ValueError):
            connected.trackers.update_account("anilist", connection_id="x")
        assert connected.trackers.update_account("mal", auth_state="ok") is False

    def test_disconnect_drops_account_and_snapshots_only(self, connected):
        connected.trackers.set_snapshot("A", "anilist", _record())
        connected.trackers.set_snapshot("B", "anilist", _record(media_id=102))
        connected.reading.mark_read("A", "3")

        assert connected.trackers.disconnect("anilist") == 2

        reloaded = _reload(connected)
        assert reloaded.trackers.get_account("anilist") is None
        assert "trackers" not in reloaded._data
        assert "tracker_sync" not in reloaded._data["manga"]["A"]
        assert reloaded.reading.get_read("A") == ["3"]
        assert connected.trackers.disconnect("anilist") == 0

    def test_returned_blocks_are_snapshots(self, connected):
        account = connected.trackers.get_account("anilist")
        account["account"]["id"] = 99
        assert connected.trackers.get_account("anilist")["account"]["id"] == 1


class TestSnapshots:
    def test_set_requires_a_connection(self, state):
        assert state.trackers.set_snapshot("A", "anilist", _record()) is False
        assert "A" not in state._data["manga"]

    def test_raw_status_is_kept_and_stamped_with_the_connection(self, connected):
        assert connected.trackers.set_snapshot("A", "anilist", _record()) is True
        stored = _reload(connected).trackers.get_snapshot("A", "anilist")
        assert stored["remote_status"] == "DROPPED"
        assert stored["remote_progress"] == 10
        connection = connected.trackers.get_account("anilist")["connection_id"]
        assert stored["connection_id"] == connection

    def test_no_account_identifier_in_per_series_state(self, connected):
        connected.trackers.connect_account("anilist", 424242, "reader")
        connected.trackers.set_snapshot("A", "anilist", _record())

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

        found = set(leaves(connected._data["manga"]))
        assert not {424242, "reader", "account", "account_id"} & found

    @pytest.mark.parametrize("record", [
        None, {}, {"media_id": 1}, {"media_id": 1, "remote_status": ""},
    ])
    def test_malformed_records_are_refused(self, connected, record):
        with pytest.raises(ValueError):
            connected.trackers.set_snapshot("A", "anilist", record)

    def test_stale_or_malformed_snapshots_read_as_missing(self, connected):
        connected.trackers.set_snapshot("A", "anilist", _record())
        with connected._lock:
            records = connected._data["manga"]["A"]["tracker_sync"]
            records["anilist"]["connection_id"] = "another-connection"
        assert connected.trackers.get_snapshot("A", "anilist") is None
        assert connected.trackers.titles_with_snapshots("anilist") == []
        with connected._lock:
            records["anilist"] = "garbage"
        assert connected.trackers.get_snapshot("A", "anilist") is None

    def test_refresh_keeps_other_fields_of_the_same_entry(self, connected):
        connected.trackers.set_snapshot("A", "anilist", _record())
        with connected._lock:
            connected._data["manga"]["A"]["tracker_sync"]["anilist"]["pending"] = {
                "attempts": 2}
        connected.trackers.set_snapshot("A", "anilist", _record(progress=11))
        stored = connected.trackers.get_snapshot("A", "anilist")
        assert stored["remote_progress"] == 11
        assert stored["pending"] == {"attempts": 2}
        # A different media id is a different entry: nothing is carried over.
        connected.trackers.set_snapshot("A", "anilist", _record(media_id=555))
        assert "pending" not in connected.trackers.get_snapshot("A", "anilist")

    def test_clear_snapshot(self, connected):
        connected.trackers.set_snapshot("A", "anilist", _record())
        assert connected.trackers.clear_snapshot("A", "anilist") is True
        assert "tracker_sync" not in connected._data["manga"]["A"]
        assert connected.trackers.clear_snapshot("A", "anilist") is False
        assert connected.trackers.clear_snapshot("missing", "anilist") is False

    def test_rename_carries_and_remove_drops_the_snapshot(self, connected):
        connected.trackers.set_snapshot("Old", "anilist", _record())
        connected.library.raise_read_elsewhere_upto("Old", 10)
        assert connected.rename_manga("Old", "New") is True
        assert connected.trackers.get_snapshot("Old", "anilist") is None
        assert connected.trackers.get_snapshot("New", "anilist")["media_id"] == 101
        assert connected.library.get_read_elsewhere_upto("New") == 10
        assert connected.remove_manga("New") is True
        reloaded = _reload(connected)
        assert reloaded.trackers.get_snapshot("New", "anilist") is None
        assert reloaded.trackers.titles_with_snapshots("anilist") == []

    def test_mutators_take_the_state_lock(self, connected):
        entries = []
        original = connected._locked

        @contextmanager
        def recording():
            entries.append(True)
            with original() as data:
                yield data

        connected._locked = recording
        connected.trackers.set_snapshot("A", "anilist", _record())
        connected.trackers.update_account("anilist", auth_state="ok")
        connected.trackers.clear_snapshot("A", "anilist")
        connected.library.raise_read_elsewhere_upto("A", 3)
        connected.trackers.disconnect("anilist")
        assert len(entries) == 5

    def test_unknown_provider_is_refused(self, state):
        for call in (lambda: state.trackers.get_account("kitsu"),
                     lambda: state.trackers.get_snapshot("A", "kitsu"),
                     lambda: state.trackers.disconnect("kitsu")):
            with pytest.raises(ValueError):
                call()


class TestReadElsewhere:
    def test_only_ever_raised(self, state):
        assert state.library.get_read_elsewhere_upto("A") is None
        assert state.library.raise_read_elsewhere_upto("A", 0) is False
        assert state.library.raise_read_elsewhere_upto("A", 10) is True
        assert state.library.raise_read_elsewhere_upto("A", 5) is False
        assert state.library.raise_read_elsewhere_upto("A", 10) is False
        assert _reload(state).library.get_read_elsewhere_upto("A") == 10

    @pytest.mark.parametrize("value", [-1, 1.5, "10", True, 100_000])
    def test_bad_values_are_refused(self, state, value):
        with pytest.raises(ValueError):
            state.library.raise_read_elsewhere_upto("A", value)

    def test_a_new_list_is_marked_up_to_the_progress_never_downloaded(self, state):
        state.mark_chapter_read("A", "1")
        state.library.raise_read_elsewhere_upto("A", 3)
        state.set_available_chapters("A", [
            {"number": n} for n in ("1", "2", "2.5", "3", "Extra", "4")])

        assert state.get_external_chapters("A") == ["2", "2.5", "3"]
        assert state.get_downloaded_chapters("A") == []
        assert state.get_read_chapters("A") == ["1"]
        assert state.get_reading_progress("A")["last_chapter"] is None

    def test_a_list_without_progress_marks_nothing(self, state):
        state.mark_external_chapter("A", "1")
        state.set_available_chapters("A", [{"number": "1"}, {"number": "2"}])
        assert state.get_external_chapters("A") == ["1"]

    def test_a_chapter_marked_unread_stays_so(self, state):
        """Marked read elsewhere once, when it is first both listed and
        up to the progress: a check, a sync, a restart or a higher
        progress does not mark it again."""
        listed = [{"number": str(n)} for n in range(1, 21)]

        def seen(state):
            return state.is_external_chapter("A", "3"), state.get_read_counts("A")

        state.library.raise_read_elsewhere_upto("A", 12)
        state.set_available_chapters("A", listed)
        assert seen(state) == (True, (12, 20))
        state.unmark_chapter_read("A", "3")
        assert seen(state) == (False, (11, 20))
        state.set_available_chapters("A", listed)
        assert seen(state) == (False, (11, 20))
        assert state.library.raise_read_elsewhere_upto("A", 12) is False
        assert seen(state) == (False, (11, 20))
        state = _reload(state)
        state.set_available_chapters("A", listed)
        assert seen(state) == (False, (11, 20))
        state.library.raise_read_elsewhere_upto("A", 15)
        assert seen(state) == (False, (14, 20))
        assert state.is_external_chapter("A", "15")
        state.set_available_chapters("A", [*listed, {"number": "10.5"}, {"number": "15.5"}])
        assert seen(state) == (False, (15, 22))
        assert state.is_external_chapter("A", "10.5")
        assert not state.is_external_chapter("A", "15.5")

    def test_one_marked_unread_before_it_is_listed_stays_so(self, state):
        """Chapter 8 is on a backup source only; the main one lists it later."""
        state.set_available_chapters("A", [{"number": "7"}, {"number": "9"}])
        state.set_new_chapters("A", 2, [{"number": "8"}, {"number": "9"}])
        state.library.raise_read_elsewhere_upto("A", 8)
        assert state.get_external_chapters("A") == ["7", "8"]
        for _again in range(2):
            state.unmark_chapter_read("A", "8")
        assert state.library.get_marked_unread("A") == ["8"]
        state = _reload(state)
        state.library.raise_read_elsewhere_upto("A", 10)
        state.set_available_chapters("A", [{"number": n} for n in ("7", "8", "9", "10")])
        assert state.get_external_chapters("A") == ["7", "9", "10"]
        state.mark_chapter_read("A", "8")
        state.unmark_chapter_read("A", "8")
        assert state.library.get_marked_unread("A") == ["8"]

    def test_one_marked_unread_stays_so_when_listed_again(self, state):
        listed = [{"number": n} for n in ("1", "2", "3")]
        state.library.raise_read_elsewhere_upto("A", 3)
        state.set_available_chapters("A", listed)
        state.unmark_chapter_read("A", "2")
        state.set_available_chapters("A", [listed[0], listed[2]])
        state.set_available_chapters("A", listed)
        assert state.get_external_chapters("A") == ["1", "3"]

    def test_a_later_progress_marks_one_it_did_not_reach_before(self, state):
        state.library.raise_read_elsewhere_upto("A", 3)
        state.mark_chapter_read("A", "5")
        state.unmark_chapter_read("A", "5")
        assert state.library.get_marked_unread("A") == []
        state.library.raise_read_elsewhere_upto("A", 5)
        state.set_available_chapters("A", [{"number": "5"}])
        assert state.is_external_chapter("A", "5")

    def test_marking_the_last_one_unread_keeps_the_progress(self, state):
        state.library.raise_read_elsewhere_upto("A", 12)
        state.set_available_chapters("A", [{"number": str(n)} for n in range(1, 21)])
        state.unmark_chapter_read("A", "12")
        assert state.get_read_counts("A") == (11, 20)
        assert state.library.get_progress("A") == 12
        assert '"pending"' not in json.dumps(state.get("manga"))

    def test_raising_marks_the_listed_chapters(self, state):
        state.set_available_chapters("A", [
            {"number": n} for n in ("1", "2", "10", "2.5", "3", "Extra")])
        state.mark_chapter_read("A", "1")
        state.library.raise_read_elsewhere_upto("A", 2)
        assert state.get_external_chapters("A") == ["2"]
        state.library.raise_read_elsewhere_upto("A", 3)
        assert state.get_external_chapters("A") == ["2", "2.5", "3"]
        assert state.get_read_chapters("A") == ["1"]
        assert state.get_downloaded_chapters("A") == []
        assert state.get_read_counts("A") == (4, 6)


class TestCompatibility:
    def test_state_without_tracker_data_loads_unchanged(self, isolated_home):
        from memanga.state import State
        config_dir = isolated_home / ".config" / "memanga"
        legacy = {"schema_version": 1,
                  "manga": {"A": {"downloaded": ["1"], "read_chapters": ["1"]}}}
        (config_dir / "state.json").write_text(json.dumps(legacy))
        state = State(config_dir=config_dir)
        assert state.load_error is None
        assert state.trackers.get_account("anilist") is None
        assert state.trackers.get_snapshot("A", "anilist") is None
        assert state.library.get_read_elsewhere_upto("A") is None
        state.save()
        assert json.loads((config_dir / "state.json").read_text()) == legacy

    def test_schema_version_is_unchanged(self):
        from memanga.state import STATE_SCHEMA_VERSION
        assert STATE_SCHEMA_VERSION == 1


class TestConnectionIdForTokensFirst:
    """Stage 5 connect: tokens are stored under an id made beforehand,
    and a failed save leaves the previous connection in memory."""

    CID = "d" * 32

    def test_new_connection_uses_the_given_id(self, state):
        assert state.trackers.connect_account(
            "anilist", 1, "reader", connection_id=self.CID, auth_state="ok") is True
        assert _reload(state).trackers.get_account("anilist")["connection_id"] == self.CID

    def test_same_account_keeps_its_own_id(self, connected):
        before = connected.trackers.get_account("anilist")["connection_id"]
        assert connected.trackers.connect_account(
            "anilist", 1, "reader", connection_id=self.CID) is False
        assert connected.trackers.get_account("anilist")["connection_id"] == before

    def test_block_with_a_malformed_id_counts_as_new(self, connected):
        connected._data["trackers"]["anilist"]["connection_id"] = "hand-edited"
        assert connected.trackers.connect_account(
            "anilist", 1, "reader", connection_id=self.CID) is True
        assert connected.trackers.get_account("anilist")["connection_id"] == self.CID

    @pytest.mark.parametrize("bad", ["planted", "D" * 32, "d" * 31, 5])
    def test_given_id_must_look_like_one_made_here(self, state, bad):
        with pytest.raises(ValueError):
            state.trackers.connect_account("anilist", 1, "x", connection_id=bad)
        assert "trackers" not in state._data

    @pytest.mark.parametrize("first", [True, False])
    def test_failed_save_puts_the_previous_block_and_snapshots_back(
            self, connected, monkeypatch, first):
        if first:
            connected.trackers.disconnect("anilist")
        else:
            connected.trackers.set_snapshot("A", "anilist", _record())
        connected.trackers.connect_account("mal", 7, "m")
        before = json.loads(json.dumps(connected._data))

        def broken():
            raise OSError("disk full")
        monkeypatch.setattr(connected, "save", broken)
        with pytest.raises(OSError):
            connected.trackers.connect_account(
                "anilist", 2, "other", connection_id=self.CID, auth_state="ok")
        assert connected._data == before
        if not first:
            assert connected.trackers.get_snapshot("A", "anilist") is not None

    def test_failed_save_of_the_first_block_leaves_no_trackers_key(self, state, monkeypatch):
        def broken():
            raise OSError("disk full")
        monkeypatch.setattr(state, "save", broken)
        with pytest.raises(OSError):
            state.trackers.connect_account("anilist", 1, "x", connection_id=self.CID)
        assert "trackers" not in state._data


class TestPendingMarks:
    """Marks that a series' progress waits to be sent."""

    MARK = {"since": "2026-11-29T03:10:00+00:00", "state": "pending", "attempts": 0}

    def test_a_mark_before_any_snapshot_survives_the_first_snapshot(self, connected):
        assert connected.trackers.set_pending("A", "anilist", 101, self.MARK) is True
        assert connected.trackers.record_state("A", "anilist", 101) == "none"
        connected.trackers.set_snapshot("A", "anilist", _record())
        assert connected.trackers.get_pending("A", "anilist", 101) == self.MARK
        assert connected.trackers.record_state("A", "anilist", 101) == "snapshot"
        record = _reload(connected)._data["manga"]["A"]["tracker_sync"]["anilist"]
        assert set(record["pending"]) == {"since", "state", "attempts"}
        assert "progress" not in json.dumps(record["pending"])

    def test_a_mark_survives_a_refresh_of_a_damaged_record(self, connected):
        connected.trackers.set_snapshot("A", "anilist", _record())
        connected.trackers.set_pending("A", "anilist", 101, self.MARK)
        with connected._lock:
            connected._data["manga"]["A"]["tracker_sync"]["anilist"]["remote_progress"] = "x"
        assert connected.trackers.record_state("A", "anilist", 101) == "damaged"
        connected.trackers.set_snapshot("A", "anilist", _record())
        assert connected.trackers.record_state("A", "anilist", 101) == "snapshot"
        assert connected.trackers.get_pending("A", "anilist", 101) == self.MARK

    def test_record_state_table(self, connected, state):
        store = connected.trackers
        assert store.record_state("A", "anilist", 101) == "none"  # no record
        store.set_pending("A", "anilist", 101, self.MARK)
        assert store.record_state("A", "anilist", 101) == "none"  # mark only
        store.set_snapshot("A", "anilist", _record())
        assert store.record_state("A", "anilist", 101) == "snapshot"
        assert store.record_state("A", "anilist", 102) == "none"  # another series
        with connected._lock:
            record = connected._data["manga"]["A"]["tracker_sync"]["anilist"]
            record["remote_status"] = ""
        assert store.record_state("A", "anilist", 101) == "damaged"
        with connected._lock:
            record["connection_id"] = "f" * 32
        assert store.record_state("A", "anilist", 101) == "none"  # another connection
        assert store.get_pending("A", "anilist", 101) is None

    def test_clear_pending_drops_a_mark_only_record_and_keeps_a_snapshot(self, connected):
        store = connected.trackers
        store.set_pending("A", "anilist", 101, self.MARK)
        assert store.clear_pending("A", "anilist") is True
        assert "tracker_sync" not in connected._data["manga"]["A"]
        store.set_snapshot("A", "anilist", _record())
        store.set_pending("A", "anilist", 101, self.MARK)
        assert store.clear_pending("A", "anilist") is True
        assert store.get_snapshot("A", "anilist")["remote_progress"] == 10
        assert store.get_pending("A", "anilist", 101) is None
        assert store.clear_pending("A", "anilist") is False

    def test_a_malformed_mark_reads_as_a_plain_pending_mark(self, connected):
        store = connected.trackers
        store.set_snapshot("A", "anilist", _record())
        with connected._lock:
            connected._data["manga"]["A"]["tracker_sync"]["anilist"]["pending"] = {
                "state": "sending", "attempts": "many", "last_error": "provider said x"}
        assert store.get_pending("A", "anilist", 101) == {"state": "pending", "attempts": 0}
        assert store.pending_pairs("anilist") == [("A", 101)]

    @pytest.mark.parametrize("mark", [
        {"state": "sending"},
        {"state": "failed", "last_error": "AniList said no"},
        {"state": "pending", "attempts": -1},
        {"state": "pending", "attempts": True},
        {"state": "pending", "since": "yesterday"},
        {"state": "pending", "next_attempt_at": "2026-11-29T03:10:00"},
        {"state": "pending", "progress": 12},
    ])
    def test_only_valid_marks_are_stored(self, connected, mark):
        with pytest.raises(ValueError):
            connected.trackers.set_pending("A", "anilist", 101, mark)
        assert "A" not in connected._data["manga"]

    def test_a_mark_needs_a_connection(self, state):
        assert state.trackers.set_pending("A", "anilist", 101, self.MARK) is False
        assert state.trackers.pending_pairs("anilist") == []

    def test_pending_pairs_are_oldest_first_for_the_current_connection(self, connected):
        store = connected.trackers
        store.set_pending("B", "anilist", 102, {**self.MARK, "since": "2026-11-29T05:00:00+00:00"})
        store.set_pending("A", "anilist", 101, self.MARK)
        store.set_pending("C", "anilist", 103, {**self.MARK, "state": "failed",
                                                 "last_error": "refused"})
        assert store.pending_pairs("anilist") == [("A", 101), ("C", 103), ("B", 102)]
        assert store.count_pending("anilist") == 3
        connected.trackers.connect_account("anilist", 2, "other")  # another account
        assert store.pending_pairs("anilist") == []

    def test_disconnect_drops_the_marks(self, connected):
        connected.trackers.set_pending("A", "anilist", 101, self.MARK)
        assert connected.trackers.disconnect("anilist") == 1
        assert "tracker_sync" not in connected._data["manga"]["A"]

    def test_count_snapshots_counts_what_a_disconnect_drops(self, connected):
        store = connected.trackers
        assert store.count_snapshots("anilist") == 0
        store.set_snapshot("A", "anilist", _record())
        store.set_pending("B", "anilist", 102, self.MARK)  # only a queued update
        with connected._lock:
            connected._data["manga"]["C"] = {"tracker_sync": "garbage"}
            connected._data["manga"]["D"] = "garbage"
        assert store.titles_with_snapshots("anilist") == ["A"]
        assert store.count_snapshots("anilist") == 2
        assert store.count_snapshots("mal") == 0
        assert store.count_snapshots("anilist") == store.disconnect("anilist")
