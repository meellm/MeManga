"""A linked series that a read of the tracker's list did not find: what a
sync keeps about it, what drops that, and what the series page says."""

from __future__ import annotations

import pytest

from memanga.gui import tracker_detail as td
from memanga.gui import tracker_texts as tt
from memanga.gui.quick.viewmodels import tracker_links
from memanga.state import State
from memanga.trackers import importer
from memanga.trackers.model import (
    ANILIST,
    MAL,
    PROVIDERS,
    RemoteEntry,
    snapshot_record,
)

import test_trackers_sync as base
from test_trackers_sync import ACCOUNT_IDS, FETCHED, MID, one, series

_guards = base._guards
make_lib = base.make_lib

NOT_READ = "Linked · not read yet"
NOT_THERE = "Linked · not on your list there"
LATER = "2026-11-30T00:00:00+00:00"
BOTH = series("A", MID)


def view(lib, provider=ANILIST):
    return td.pair_view(lib.config.get("manga")[0], lib.state, provider)


def row(lib, provider=ANILIST):
    return tracker_links.row_sub(view(lib, provider))


def synced(lib, push=False):
    plan = lib.preview()
    return lib.apply(plan, pull=False, push=push)


def noted(lib, provider=ANILIST):
    return (lib.state.trackers.get_account(provider) or {}).get("not_on_list")


def note(lib, when, provider=ANILIST):
    ids = {MID[provider]}
    assert lib.state.trackers.set_not_on_list(provider, ids, ids, when)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_sync_says_the_series_is_not_on_the_list(make_lib, provider):
    lib = make_lib(one(provider))
    assert row(lib, provider) == NOT_READ
    synced(lib)
    lib.state = State(config_dir=lib.root)
    name = {ANILIST: "AniList", MAL: "MyAnimeList"}[provider]
    found = view(lib, provider)
    assert row(lib, provider) == NOT_THERE
    assert tt.pair_line(found) == (
        f"{name}: linked (id {MID[provider]}). "
        f"Not on your {name} list when read on 2026-11-29."
    )
    assert tt.pair_state(found) == ""


def test_one_tracker_says_nothing_about_the_other(make_lib):
    lib = make_lib(BOTH)
    lib.fake.add(MAL, MID[MAL], "reading", 0)
    synced(lib)
    assert row(lib) == NOT_THERE
    assert row(lib, MAL) == "Linked · synced, no chapters read"


def test_a_failed_read_changes_nothing(make_lib):
    lib = make_lib(one(ANILIST))
    note(lib, FETCHED)
    before = noted(lib)
    lib.store.delete(ANILIST, "a" * 32)
    synced(lib)
    assert noted(lib) == before


def test_progress_here_comes_first_then_a_waiting_update(make_lib):
    lib = make_lib(one(ANILIST))
    lib.read("A", "7")
    synced(lib)
    assert row(lib) == "Linked · chapter 7 not sent yet"
    assert tt.pair_state(view(lib)) == "7 here. Not sent."
    assert "Not on your AniList list" in tt.pair_line(view(lib))
    lib.mark("A", ANILIST)
    assert row(lib) == "Linked · queued to send"


def test_a_first_send_still_adds_it_and_drops_the_note(make_lib):
    lib = make_lib(one(ANILIST))
    lib.read("A", "7")
    synced(lib)
    assert not lib.preview().held
    synced(lib, push=True)
    assert len(lib.fake.writes()) == 1
    assert row(lib) == "Linked · chapter 7 synced"
    assert noted(lib) is None


def test_a_later_read_that_finds_it_drops_the_note(make_lib):
    lib = make_lib(BOTH)
    synced(lib)
    lib.fake.add(ANILIST, MID[ANILIST], "CURRENT", 3)
    synced(lib)
    assert row(lib) == "Linked · chapter 3 there"
    assert (noted(lib), row(lib, MAL)) == (None, NOT_THERE)


def test_removed_there_after_a_snapshot(make_lib):
    lib = make_lib(one(ANILIST))
    lib.read("A", "5")
    lib.snap("A", ANILIST, "CURRENT", 5)
    assert row(lib) == "Linked · chapter 5 synced"
    synced(lib)
    found = view(lib)
    assert row(lib) == NOT_THERE
    assert (found.status, found.progress, found.record) == (None, None, "snapshot")
    lib.read("A", "6")
    assert row(lib) == NOT_THERE
    assert [r.kind for r in lib.preview().held] == ["add_again"]


@pytest.mark.parametrize(
    "when, absent",
    [("2026-11-27T10:00:00+00:00", False), (FETCHED, True), (LATER, True)],
)
def test_the_newer_of_snapshot_and_note_counts(make_lib, when, absent):
    lib = make_lib(one(ANILIST))
    lib.snap("A", ANILIST, "CURRENT", 5)
    note(lib, when)
    assert view(lib).absent is absent


def test_a_damaged_snapshot_is_still_damaged(make_lib):
    lib = make_lib(one(ANILIST))
    lib.snap("A", ANILIST, "CURRENT", 5)
    note(lib, LATER)
    with lib.state._locked() as data:
        data["manga"]["A"]["tracker_sync"][ANILIST]["remote_progress"] = "lots"
    assert (view(lib).sync, view(lib).absent) == (td.DAMAGED, False)


@pytest.mark.parametrize(
    "stored", ["lots", [], {"30001": 5}, {"30001": "soon"}, {"30001": "2026-11-30"}]
)
def test_a_malformed_note_reads_as_missing(make_lib, stored):
    lib = make_lib(one(ANILIST))
    lib.state.trackers.update_account(ANILIST, not_on_list=stored)
    assert row(lib) == NOT_READ
    synced(lib)
    assert row(lib) == NOT_THERE


def test_unlinking_drops_the_note_of_that_series_only(make_lib):
    lib = make_lib(one(ANILIST), series("B", {ANILIST: 30002}))
    synced(lib)
    assert set(noted(lib)) == {"30001", "30002"}
    assert importer.unlink(lib.config, lib.state, "A", ANILIST) is True
    assert set(noted(lib)) == {"30002"}
    importer.link(lib.config, lib.state, "A", ANILIST, 30001)
    assert row(lib) == NOT_READ


def test_a_link_changed_and_changed_back_starts_as_not_read(make_lib):
    lib = make_lib(one(ANILIST))
    synced(lib)
    for media_id in (30009, 30001):
        importer.link(lib.config, lib.state, "A", ANILIST, media_id, replace=True)
        assert row(lib) == NOT_READ


def test_a_sync_drops_the_note_of_a_series_no_longer_linked(make_lib):
    lib = make_lib(one(ANILIST), series("B", {ANILIST: 30002}))
    synced(lib)
    lib.config.set("manga", [one(ANILIST)])
    synced(lib)
    assert set(noted(lib)) == {"30001"}


def test_a_link_changed_since_the_read_gets_no_note(make_lib):
    lib = make_lib(one(ANILIST))
    plan = lib.preview()
    lib.config.set("manga", [series("A", {ANILIST: 30009})])
    lib.apply(plan, pull=False, push=False)
    assert noted(lib) is None


def test_another_account_drops_the_note_and_the_same_one_keeps_it(make_lib):
    lib = make_lib(one(ANILIST))
    synced(lib)
    accounts = lib.state.trackers
    accounts.connect_account(ANILIST, ACCOUNT_IDS[ANILIST], "Same", auth_state="ok")
    assert row(lib) == NOT_THERE
    plan = lib.preview()
    accounts.connect_account(ANILIST, 99, "Other", auth_state="ok")
    assert row(lib) == NOT_READ
    lib.apply(plan, pull=False, push=False)
    assert row(lib) == NOT_READ
    accounts.disconnect(ANILIST)
    assert row(lib) == "Linked · account not connected"
    assert accounts.set_not_on_list(ANILIST, {1}, {1}, LATER) is False


def test_a_note_needs_a_time_with_a_zone(make_lib):
    lib = make_lib(one(ANILIST))
    with pytest.raises(ValueError):
        note(lib, "2026-11-30T00:00:00")


def test_any_stored_snapshot_drops_the_note(make_lib):
    lib = make_lib(one(ANILIST))
    note(lib, LATER)
    remote = RemoteEntry(ANILIST, MID[ANILIST], "CURRENT", 1, None, False, None, None)
    lib.state.trackers.set_snapshot("A", ANILIST, snapshot_record(remote, FETCHED))
    assert noted(lib) is None


def test_the_same_note_again_changes_nothing(make_lib):
    lib = make_lib(one(ANILIST))
    note(lib, LATER)
    ids = {MID[ANILIST]}
    assert lib.state.trackers.set_not_on_list(ANILIST, ids, ids, LATER) is False
    assert lib.state.trackers.set_not_on_list(ANILIST, set(), set(), LATER) is True
    assert lib.state.trackers.set_not_on_list(ANILIST, set(), set(), LATER) is False
