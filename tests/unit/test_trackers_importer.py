"""Tracker import engine: fetch, plan, plan files, checks, apply, and the
offline link and unlink.

Requests are faked at the requests boundary (any other request fails
the test), tokens live in an in-memory keyring, and every account value
is a sentinel. Most plans are built from list objects directly; the
fetch tests go through the real clients on a fake session.
"""

from __future__ import annotations

import io
import json
import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga.config import Config
from memanga.state import State
from memanga.trackers import importer, tokens
from memanga.trackers.http import RateLimiter, Transport
from memanga.trackers.importer import (LINKED, NEEDS_CHOICE, NEW, SKIPPED,
                                       SUGGESTED, TITLE_IN_USE, Fetched,
                                       PlanError, RollbackFailed)
from memanga.trackers.model import (ANILIST, MAL, ListItem, MangaList,
                                    MediaInfo, RemoteEntry, TrackerError)
from memanga.trackers.tokens import Tokens, TokenStore

ACCOUNT_IDS = {ANILIST: 424242, MAL: 434343}
ACCOUNT_NAME = "sentinel-reader-name"
CIDS = {ANILIST: "a" * 32, MAL: "b" * 32}
ANILIST_TOKEN = "sentinel.anilist.token"
MAL_TOKENS = Tokens("sentinel-mal-access", "sentinel-mal-refresh")
NOW = datetime(2026, 11, 29, 3, 10, tzinfo=timezone.utc)
SOURCE = "https://mangadex.org/title/abc/example"


class _SystemKeyringUsed(BaseException):
    pass


@pytest.fixture(autouse=True)
def _guards(monkeypatch):
    def refuse_keyring():
        raise _SystemKeyringUsed("the system keyring was used")

    def refuse_request(self, *args, **kwargs):
        raise AssertionError("a request was sent")
    monkeypatch.setattr(tokens, "_system_keyring", refuse_keyring)
    monkeypatch.setattr(requests.Session, "request", refuse_request)


class MemoryKeyring:
    def __init__(self):
        self.values = {}

    def get_password(self, service, key):
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        del self.values[(service, key)]


class Library:
    """A config folder with both trackers connected (sentinel accounts)."""

    def __init__(self, root, manga=()):
        self.root = root
        self.config = Config(config_dir=root)
        self.config.set("manga", [dict(m) for m in manga])
        self.config.save()
        self.state = State(config_dir=root)
        self.store = TokenStore(root, keyring=MemoryKeyring())
        for provider in (ANILIST, MAL):
            self.state.trackers.connect_account(
                provider, ACCOUNT_IDS[provider], ACCOUNT_NAME,
                connection_id=CIDS[provider], auth_state="ok")
        self.store.save(ANILIST, CIDS[ANILIST], Tokens(ANILIST_TOKEN))
        self.store.save(MAL, CIDS[MAL], MAL_TOKENS)

    def files(self):
        return {name: (self.root / name).read_bytes()
                for name in ("config.yaml", "state.json")}

    def entry(self, title):
        return next(m for m in self.config.get("manga") if m["title"] == title)

    def reload(self):
        return Config(config_dir=self.root), State(config_dir=self.root)


@pytest.fixture
def make_lib(tmp_path):
    def make(*manga):
        return Library(tmp_path, manga)
    return make


def item(provider, media_id, status="CURRENT", progress=0, *, titles=None,
         mal_id=None, updated_at=None, fmt=None, total=None, synonyms=()):
    if fmt is None:
        fmt = "MANGA" if provider == ANILIST else "manga"
    entry = RemoteEntry(provider, media_id, status, progress, total,
                        status == "REPEATING", updated_at, media_id + 5000)
    media = MediaInfo(titles=tuple(titles or (f"Series {provider} {media_id}",)),
                      synonyms=tuple(synonyms), mal_id=mal_id, format=fmt,
                      cover_url=f"https://img.test/{provider}/{media_id}.jpg")
    return ListItem(entry, media)


def fetched(*items, providers=None):
    lists = {p: [] for p in (providers or ())}
    for it in items:
        lists.setdefault(it.entry.provider, []).append(it)
    return Fetched({p: MangaList(tuple(v)) for p, v in lists.items()},
                   {p: CIDS[p] for p in lists})


def plan_for(lib, *items, prefer=None, statuses=None, providers=None):
    return importer.build_plan(lib.config, lib.state, fetched(*items, providers=providers),
                               prefer=prefer, statuses=statuses, now=NOW)


def rows(plan):
    return {row.key: row for row in plan.rows}


def apply(plan, lib, now=NOW):
    return importer.apply_plan(plan, lib.config, lib.state, now=now)


def no_pending(state_data):
    text = json.dumps(state_data)
    return '"pending"' not in text


# ── Matching (G10.1, G10.2, G10.11) ─────────────────────────────────────

LOCAL = (
    {"title": "Bound", "sources": [], "trackers": {"anilist": {"id": 1}}},
    {"title": "Match Me", "status": "on-hold", "mode": "auto",
     "sources": [{"url": SOURCE, "source": "mangadex.org"}]},
    {"title": "Twice A", "sources": []},
    {"title": "twice-a", "sources": []},
    {"title": "Elsewhere", "sources": [], "trackers": {"mal": {"id": 500}}},
    {"title": "Pair", "sources": [], "trackers": {"anilist": {"id": 12}, "mal": {"id": 800}}},
    {"title": "Via Mal", "sources": [], "trackers": {"mal": {"id": 900}}},
    {"title": "AB", "sources": []},
)

REMOTE = (
    item(ANILIST, 1, titles=("Bound",)),
    item(ANILIST, 2, progress=50, titles=("Match me!",)),
    item(ANILIST, 3, titles=("Twice A",)),
    item(ANILIST, 4, progress=7, titles=("Fresh",)),
    item(ANILIST, 5, status="HIATUS", titles=("Odd",)),
    item(ANILIST, 6, titles=("Same New",)),
    item(ANILIST, 7, status="PLANNING", titles=("same new",)),
    item(ANILIST, 8, titles=("Amb One",), mal_id=600),
    item(ANILIST, 9, titles=("Amb Two",), mal_id=600),
    item(ANILIST, 10, progress=3, titles=("Merged",), mal_id=700),
    item(ANILIST, 11, titles=("Loner",), mal_id=800),
    item(ANILIST, 13, titles=("Different Name",), mal_id=900),
    item(ANILIST, 14, progress=150_000, titles=("Huge",)),
    item(ANILIST, 15, titles=("A|B",)),
    item(ANILIST, 16, fmt="NOVEL", titles=("A Novel",)),
    item(MAL, 501, status="reading", titles=("Elsewhere",)),
    item(MAL, 600, status="reading", titles=("Amb Three",)),
    item(MAL, 700, status="reading", progress=5, titles=("Merged",)),
)


@pytest.fixture
def matched(make_lib):
    lib = make_lib(*LOCAL)
    return lib, plan_for(lib, *REMOTE)


def test_every_match_state_comes_from_the_fixture(matched):
    _lib, plan = matched
    found = {key: (row.match, row.candidates) for key, row in rows(plan).items()}
    assert found == {
        "anilist:1": (LINKED, ("Bound",)),
        "anilist:2": (SUGGESTED, ("Match Me",)),
        "anilist:3": (NEEDS_CHOICE, ("Twice A", "twice-a")),
        "anilist:4": (NEW, ()),
        "anilist:5": (SKIPPED, ()),
        # New rows that collide with each other: no winner.
        "anilist:6": (TITLE_IN_USE, ()),
        "anilist:7": (TITLE_IN_USE, ()),
        # Two AniList entries name one MAL id: nothing is merged.
        "anilist:8": (NEW, ()),
        "anilist:9": (NEW, ()),
        "mal:600": (NEW, ()),
        "anilist:10+mal:700": (NEW, ()),
        # idMal points at a series already linked to another AniList id.
        "anilist:11": (NEW, ()),
        # Exact cross-provider id through an existing MAL link.
        "anilist:13": (SUGGESTED, ("Via Mal",)),
        "anilist:14": (SKIPPED, ()),
        # Same download folder as the local "AB".
        "anilist:15": (TITLE_IN_USE, ()),
        "anilist:16": (NEW, ()),
        # Same title as a series linked to another MAL id.
        "mal:501": (TITLE_IN_USE, ()),
    }
    picked = {key for key, row in rows(plan).items() if row.select}
    assert picked == {"anilist:2", "anilist:4", "anilist:8", "anilist:9", "mal:600",
                      "anilist:10+mal:700", "anilist:11", "anilist:13"}
    assert rows(plan)["anilist:2"].link_to == "Match Me"
    assert plan.counts() == {NEW: 7, SUGGESTED: 2, LINKED: 1, NEEDS_CHOICE: 1,
                             TITLE_IN_USE: 4, SKIPPED: 2}


def test_default_plan_has_no_source_and_no_auto_download(matched):
    _lib, plan = matched
    assert all(r.source_url is None and r.auto_download is False for r in plan.rows)
    assert plan.totals().auto_download == 0


def test_the_same_lists_give_the_same_plan(matched):
    lib, plan = matched
    again = plan_for(lib, *reversed(REMOTE))
    assert importer.dump_plan(again) == importer.dump_plan(plan)


def test_unresolved_rows_cannot_be_selected(matched):
    _lib, plan = matched
    for key in ("anilist:3", "anilist:6", "anilist:15", "mal:501"):
        with pytest.raises(PlanError):
            plan.set_select(key, True)
    for key in ("anilist:1", "anilist:5"):
        with pytest.raises(PlanError):
            plan.set_select(key, True)
    plan.set_link("anilist:3", "twice-a")
    plan.set_select("anilist:3", True)
    plan.set_title("anilist:6", "Same New (2)")
    plan.set_select("anilist:6", True)
    with pytest.raises(PlanError, match="candidates"):
        plan.set_link("anilist:4", "Bound")


def test_unresolved_collisions_are_not_applied(matched):
    lib, plan = matched
    apply(plan, lib)
    titles = [m["title"] for m in lib.config.get("manga")]
    assert titles.count("Same New") == 0 and "same new" not in titles
    assert "A|B" not in titles and titles.count("Elsewhere") == 1


def test_a_file_selecting_an_unresolved_row_is_refused_whole(matched):
    lib, plan = matched
    data = plan.to_dict()
    for row in data["rows"]:
        if row["key"] == "anilist:6":
            row["select"] = True
    loaded = importer.load_plan(json.dumps(data))
    before = lib.files()
    with pytest.raises(PlanError, match="not in use"):
        apply(loaded, lib)
    assert lib.files() == before
    assert len(lib.config.get("manga")) == len(LOCAL)


def test_novels_are_listed_but_not_selected(matched):
    _lib, plan = matched
    assert rows(plan)["anilist:16"].select is False


# ── Plan files (G10.3, G10.4) ───────────────────────────────────────────

def test_dump_holds_connection_ids_and_no_account_data(matched, tmp_path):
    lib, plan = matched
    text = importer.dump_plan(plan)
    for secret in (ACCOUNT_NAME, str(ACCOUNT_IDS[ANILIST]), str(ACCOUNT_IDS[MAL]),
                   ANILIST_TOKEN, MAL_TOKENS.access, MAL_TOKENS.refresh, str(tmp_path)):
        assert secret not in text
    data = json.loads(text)
    assert data["connections"] == CIDS
    assert data[importer.PLAN_KEY] == 1
    assert importer.load_plan(text).to_dict() == data


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_plan_file_is_private_and_never_replaced(matched, tmp_path):
    _lib, plan = matched
    path = tmp_path / "plan.json"
    importer.write_plan_file(path, plan)
    assert (path.stat().st_mode & 0o777) == 0o600
    with pytest.raises(PlanError, match="already exists"):
        importer.write_plan_file(path, plan)
    assert importer.read_plan_file(path).to_dict() == plan.to_dict()


def _row(data, key):
    return next(r for r in data["rows"] if r["key"] == key)


def _edit(change):
    def run(data):
        change(data)
        return json.dumps(data)
    return run


REFUSED = {
    "unknown top-level key": _edit(lambda d: d.update(extra=1)),
    "unknown row key": _edit(lambda d: _row(d, "anilist:4").update(score=9)),
    "missing key": _edit(lambda d: _row(d, "anilist:4").pop("note")),
    "wrong type": _edit(lambda d: _row(d, "anilist:4").update(select=1)),
    "boolean as number": _edit(
        lambda d: _row(d, "anilist:4")["remote"]["anilist"].update(progress=True)),
    "version 2": _edit(lambda d: d.update({importer.PLAN_KEY: 2})),
    "changed fact": _edit(
        lambda d: _row(d, "anilist:4")["remote"]["anilist"].update(progress=99)),
    "changed date": _edit(lambda d: d.update(created_at="2026-11-29T04:00:00+00:00")),
    "unsupported source": _edit(
        lambda d: _row(d, "anilist:4").update(source_url="https://unsupported.invalid/x")),
    "source with user info": _edit(
        lambda d: _row(d, "anilist:4").update(source_url="https://u@mangadex.org/title/x")),
    "source not http": _edit(
        lambda d: _row(d, "anilist:4").update(source_url="javascript:alert(1)")),
    "source on a link row": _edit(lambda d: _row(d, "anilist:2").update(source_url=SOURCE)),
    "link outside candidates": _edit(lambda d: _row(d, "anilist:4").update(link_to="Bound")),
    "duplicate key": lambda d: json.dumps(d).replace('"select": ', '"select": false, "select": ', 1),
    "NaN": lambda d: json.dumps(d).replace('"progress": 7', '"progress": NaN', 1),
    "not an object": lambda d: "[]",
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_load_plan_refuses_and_changes_nothing(matched, case):
    lib, plan = matched
    before = lib.files()
    text = REFUSED[case](plan.to_dict())
    with pytest.raises(PlanError) as refused:
        importer.load_plan(text)
    assert "unsupported.invalid" not in str(refused.value)
    assert lib.files() == before


def test_oversized_plan_file_is_refused_before_reading(matched, tmp_path, monkeypatch):
    _lib, plan = matched
    path = tmp_path / "big.json"
    importer.write_plan_file(path, plan)
    monkeypatch.setattr(importer, "MAX_PLAN_BYTES", 100)
    with pytest.raises(PlanError, match="32 MiB"):
        importer.read_plan_file(path)
    with pytest.raises(PlanError, match="32 MiB"):
        importer.load_plan(path.read_bytes())


def test_a_folder_as_plan_file_is_not_a_regular_file(tmp_path):
    with pytest.raises(PlanError, match="is not a regular file. Nothing was changed."):
        importer.read_plan_file(tmp_path)


def _refuse_open(monkeypatch):
    def refused(path, *args, **kwargs):
        raise PermissionError(13, "Permission denied", str(path))
    monkeypatch.setattr(importer.os, "open", refused)


def test_a_folder_refused_as_on_windows_is_not_a_regular_file(tmp_path, monkeypatch):
    # Windows refuses to open a folder with "Permission denied".
    _refuse_open(monkeypatch)
    with pytest.raises(PlanError) as refused:
        importer.read_plan_file(tmp_path)
    assert "is not a regular file. Nothing was changed." in str(refused.value)
    assert "Permission denied" not in str(refused.value)


def test_an_unreadable_plan_file_says_it_could_not_be_read(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    path.write_text("{}", encoding="utf-8")
    _refuse_open(monkeypatch)
    with pytest.raises(PlanError, match="Could not read .*Permission denied"):
        importer.read_plan_file(path)


def test_a_plan_path_that_cannot_be_examined_says_it_could_not_be_read(tmp_path):
    # Opening and examining both fail for a name this long; up to
    # Python 3.13 Path.is_dir raises for it.
    with pytest.raises(PlanError, match="Could not read "):
        importer.read_plan_file(tmp_path / ("x" * 300))


class _UnreadableKeyring(MemoryKeyring):
    def get_password(self, service, key):
        raise RuntimeError("backend detail")


def test_a_lost_sign_in_file_asks_to_connect_again(make_lib):
    lib = make_lib()
    store = TokenStore(lib.root, keyring=_UnreadableKeyring())
    assert not store.path.exists()
    lib.state.trackers.update_account(ANILIST, token_store=tokens.FILE)
    with pytest.raises(importer.AuthRequired, match="sign-in is missing; connect again"):
        importer.open_client(lib.config, lib.state, ANILIST, store)
    lib.state.trackers.update_account(ANILIST, token_store=tokens.KEYRING)
    with pytest.raises(tokens.TokenStoreError):
        importer.open_client(lib.config, lib.state, ANILIST, store)


def test_edited_choices_round_trip(matched):
    lib, plan = matched
    data = plan.to_dict()
    _row(data, "anilist:4").update(source_url=SOURCE, title="Fresh Start")
    loaded = importer.load_plan(json.dumps(data).encode("utf-8-sig"))
    importer.check_plan(loaded, lib.config, lib.state, now=NOW)
    assert rows(loaded)["anilist:4"].source_url == SOURCE


# ── Freshness and connection (G10.5) ────────────────────────────────────

def test_check_refuses_an_old_plan(matched):
    lib, plan = matched
    importer.check_plan(plan, lib.config, lib.state, now=NOW + timedelta(hours=23))
    with pytest.raises(PlanError, match="older than 24 hours"):
        importer.check_plan(plan, lib.config, lib.state, now=NOW + timedelta(hours=25))
    with pytest.raises(PlanError, match="future"):
        importer.check_plan(plan, lib.config, lib.state, now=NOW - timedelta(minutes=10))


def test_check_refuses_another_connection(matched):
    lib, plan = matched
    lib.state.trackers.connect_account(MAL, 999, "other", connection_id="c" * 32)
    with pytest.raises(PlanError, match="another connection"):
        importer.check_plan(plan, lib.config, lib.state, now=NOW)


def test_check_refuses_a_disconnected_provider(matched):
    lib, plan = matched
    lib.state.trackers.disconnect(ANILIST)
    before = lib.files()
    with pytest.raises(PlanError, match="another connection"):
        apply(plan, lib)
    assert lib.files() == before


def test_check_refuses_a_changed_library(matched):
    lib, plan = matched
    manga = lib.config.get("manga")
    manga.append({"title": "Added Later", "sources": []})
    lib.config.set("manga", manga)
    with pytest.raises(PlanError, match="library changed"):
        importer.check_plan(plan, lib.config, lib.state, now=NOW)


# ── Status, conflicts and progress (G10.6, G10.7) ───────────────────────

def test_dropped_row_imports_as_manual_plan_and_refuses_auto_download(make_lib):
    lib = make_lib()
    plan = plan_for(lib, item(ANILIST, 20, "DROPPED", 10, titles=("Gone",)))
    row = rows(plan)["anilist:20"]
    assert row.status == "plan" and "dropped on AniList" in row.note
    plan.set_source(row.key, SOURCE)
    assert plan.can_auto_download(row.key) is False
    with pytest.raises(PlanError, match="being read"):
        plan.set_auto_download(row.key, True)
    data = plan.to_dict()
    _row(data, row.key)["auto_download"] = True
    with pytest.raises(PlanError, match="being read"):
        importer.load_plan(json.dumps(data))
    apply(plan, lib)
    entry = lib.entry("Gone")
    assert (entry["status"], entry["mode"]) == ("plan", "manual")
    assert lib.state.trackers.get_snapshot("Gone", ANILIST)["remote_status"] == "DROPPED"
    assert lib.state.get_last_chapter("Gone") is None


def _merged(anilist_status, mal_status, anilist_time, mal_time, **kwargs):
    return (item(ANILIST, 30, anilist_status, 40, titles=("Both",), mal_id=31,
                 updated_at=anilist_time),
            item(MAL, 31, mal_status, 50, titles=("Both",), updated_at=mal_time))


@pytest.mark.parametrize("times, follow", [
    ((200, 100), ANILIST),
    ((100, 200), MAL),
    ((100, 100), MAL),      # equal: least downloading (dropped) wins
    ((None, 200), MAL),     # missing: the same
])
def test_conflict_follows_the_later_update_then_the_least_downloading(make_lib, times, follow):
    lib = make_lib()
    plan = plan_for(lib, *_merged("CURRENT", "dropped", *times))
    row = rows(plan)["anilist:30+mal:31"]
    assert row.conflict is True and row.follow == follow
    assert row.progress == 50
    if times[0] == times[1] or None in times:
        assert "could not decide" in row.note


def test_prefer_and_follow_override_and_both_raw_statuses_are_kept(make_lib):
    lib = make_lib()
    remote = _merged("CURRENT", "dropped", 100, 200)
    assert rows(plan_for(lib, *remote, prefer=ANILIST))["anilist:30+mal:31"].follow == ANILIST
    plan = plan_for(lib, *remote)
    key = "anilist:30+mal:31"
    assert rows(plan)[key].status == "plan"
    plan.set_follow(key, ANILIST)
    assert rows(plan)[key].status == "reading"
    with pytest.raises(PlanError):
        plan.set_follow(key, "kitsu")
    apply(plan, lib)
    assert lib.entry("Both")["status"] == "reading"
    assert lib.entry("Both")["trackers"] == {"anilist": {"id": 30}, "mal": {"id": 31}}
    assert lib.state.trackers.get_snapshot("Both", ANILIST)["remote_status"] == "CURRENT"
    assert lib.state.trackers.get_snapshot("Both", MAL)["remote_status"] == "dropped"
    assert lib.state.library.get_read_elsewhere_upto("Both") == 50


def test_status_filter_uses_the_resulting_local_status(make_lib):
    lib = make_lib()
    plan = plan_for(lib, item(ANILIST, 40, "CURRENT", titles=("R",)),
                    item(ANILIST, 41, "DROPPED", titles=("D",)),
                    item(ANILIST, 42, "HIATUS", titles=("S",)), statuses=["plan"])
    assert [r.key for r in plan.rows] == ["anilist:41"]


# ── Apply (G10.8, G10.9, G10.10, G10.14) ────────────────────────────────

def test_opted_in_reading_row_gets_its_baseline(make_lib, monkeypatch):
    from memanga.downloader import check_for_updates, updates
    from memanga.scrapers.base import Chapter

    lib = make_lib()
    plan = plan_for(lib, item(ANILIST, 50, "CURRENT", 40, titles=("Read Along",)))
    key = "anilist:50"
    plan.set_source(key, SOURCE)
    plan.set_auto_download(key, True)
    result = apply(plan, lib)
    assert result.auto_download == ("Read Along",)
    config, state = lib.reload()
    entry = next(m for m in config.get("manga") if m["title"] == "Read Along")
    assert entry["mode"] == "auto" and entry["status"] == "reading"
    assert entry["sources"] == [{"url": SOURCE, "source": "mangadex.org"}]
    assert state.get_last_chapter("Read Along") == "40"
    assert state.library.get_read_elsewhere_upto("Read Along") == 40
    assert state.get_downloaded_chapters("Read Along") == []

    class Catalogue:
        def get_chapters(self, url):
            return [Chapter(number=str(n), url=f"https://x.test/{n}") for n in range(38, 43)]
    monkeypatch.setattr(updates, "get_scraper", lambda source: Catalogue())
    new = check_for_updates(entry, state, dry_run=True)
    assert [c.number for c in new] == ["41", "42"]


def test_progress_zero_cannot_be_opted_in(make_lib):
    lib = make_lib()
    plan = plan_for(lib, item(ANILIST, 51, "CURRENT", 0, titles=("Fresh Start",)))
    plan.set_source("anilist:51", SOURCE)
    with pytest.raises(PlanError, match="at least 1"):
        plan.set_auto_download("anilist:51", True)


def test_auto_download_needs_a_source_and_a_selected_row(make_lib):
    lib = make_lib()
    plan = plan_for(lib, item(ANILIST, 52, "CURRENT", 9, titles=("Needs Source",)))
    with pytest.raises(PlanError, match="needs a source"):
        plan.set_auto_download("anilist:52", True)
    plan.set_source("anilist:52", SOURCE)
    plan.set_select("anilist:52", False)
    with pytest.raises(PlanError, match="selected"):
        plan.set_auto_download("anilist:52", True)


def test_source_free_row(make_lib):
    from memanga.downloader.sources import manga_has_source

    lib = make_lib()
    plan = plan_for(lib, item(ANILIST, 60, "CURRENT", 12, titles=("No Source Yet",)))
    apply(plan, lib)
    config, state = lib.reload()
    entry = next(m for m in config.get("manga") if m["title"] == "No Source Yet")
    assert entry["sources"] == [] and entry["mode"] == "manual"
    assert "url" not in entry and "source" not in entry
    assert entry["cover_url"] == "https://img.test/anilist/60.jpg"
    assert manga_has_source(entry) is False
    data = state.get_manga_state("No Source Yet")
    assert data["last_chapter"] is None and data["downloaded"] == []
    assert data.get("read_chapters", []) == [] and data["external_chapters"] == []
    assert state.library.get_progress("No Source Yet") == 12


def test_a_removed_series_imported_again_has_its_listed_chapters_marked(make_lib):
    lib = make_lib()
    lib.state.set_available_chapters("Kept", [{"number": str(n)} for n in range(1, 21)])
    lib.state.save()
    apply(plan_for(lib, item(ANILIST, 61, "CURRENT", 12, titles=("Kept",))), lib)
    _config, state = lib.reload()
    assert state.get_read_counts("Kept") == (12, 20)
    assert state.get_external_chapters("Kept") == [str(n) for n in range(1, 13)]
    assert state.get_read_chapters("Kept") == [] and state.get_downloaded_chapters("Kept") == []
    assert no_pending(state.get_manga_state("Kept"))


def test_linking_changes_only_the_links_and_the_snapshot(matched):
    lib, plan = matched
    lib.state.set_last_chapter("Match Me", "12")
    lib.state.library.raise_read_elsewhere_upto("Match Me", 5)
    lib.state.save()
    before = dict(lib.entry("Match Me"))
    state_before = lib.state.get_manga_state("Match Me")
    apply(plan, lib)
    after = lib.entry("Match Me")
    assert after.pop("trackers") == {"anilist": {"id": 2}}
    assert after == before
    state_after = lib.state.get_manga_state("Match Me")
    snapshot = state_after.pop("tracker_sync")
    assert snapshot[ANILIST]["remote_progress"] == 50
    assert state_after == state_before
    assert lib.state.library.get_read_elsewhere_upto("Match Me") == 5


def test_second_run_adds_nothing_and_leaves_the_config(make_lib):
    lib = make_lib()
    remote = (item(ANILIST, 70, "CURRENT", 3, titles=("Again",)),
              item(MAL, 71, "reading", 2, titles=("Again Too",)))
    first = apply(plan_for(lib, *remote), lib)
    assert len(first.added) == 2
    config_bytes = lib.files()["config.yaml"]
    plan = plan_for(lib, *remote)
    assert {r.match for r in plan.rows} == {LINKED}
    second = apply(plan, lib, now=NOW + timedelta(minutes=1))
    assert second.added == () and second.refreshed == 2
    assert second.config_saved is False and second.state_saved is True
    assert lib.files()["config.yaml"] == config_bytes
    block = lib.state.trackers.get_account(ANILIST)
    assert block["last_import_at"] == "2026-11-29T03:11:00+00:00"


def test_merged_import_counts_the_series_ahead_and_marks_nothing(make_lib):
    lib = make_lib()
    result = apply(plan_for(lib, *_merged("CURRENT", "reading", 1, 2)), lib)
    assert result.ahead == 1
    assert no_pending(lib.state.get("manga"))


def test_inherited_state_keeps_its_last_chapter(make_lib):
    lib = make_lib()
    lib.state.set_last_chapter("Old Name", "55")
    lib.state.save()
    plan = plan_for(lib, item(ANILIST, 80, "CURRENT", 40, titles=("Old Name",)))
    plan.set_source("anilist:80", SOURCE)
    plan.set_auto_download("anilist:80", True)
    apply(plan, lib)
    assert lib.state.get_last_chapter("Old Name") == "55"
    assert lib.state.library.get_read_elsewhere_upto("Old Name") == 40


# ── Two files (G10.12) ──────────────────────────────────────────────────

@pytest.fixture
def ready(make_lib, monkeypatch):
    lib = make_lib({"title": "Existing", "sources": []})
    plan = plan_for(lib, item(ANILIST, 90, "CURRENT", 4, titles=("Coming",)),
                    item(ANILIST, 91, titles=("Existing",)))
    order = []
    real_state, real_config = State.save, Config.save

    def state_save(self):
        order.append("state")
        return real_state(self)

    def config_save(self):
        order.append("config")
        return real_config(self)
    monkeypatch.setattr(State, "save", state_save)
    monkeypatch.setattr(Config, "save", config_save)
    return lib, plan, order


def test_apply_saves_state_then_config(ready):
    lib, plan, order = ready
    apply(plan, lib)
    assert order == ["state", "config"]


def _fail(monkeypatch, cls, error, *, after_writing):
    real = cls.save  # the order-recording save of the fixture

    def save(self):
        if after_writing:
            real(self)  # the file is really replaced first
        raise error
    monkeypatch.setattr(cls, "save", save)


@pytest.mark.parametrize("cls, after_writing, error", [
    (State, False, OSError("No space left on device")),
    (State, True, RuntimeError("late failure")),
    (Config, False, OSError("No space left on device")),
    # Interrupted between the two saves: state is already replaced.
    (Config, False, KeyboardInterrupt()),
    (Config, True, KeyboardInterrupt()),
], ids=["state", "state-after-write", "config", "interrupt-between", "config-after-write"])
def test_failure_leaves_both_files_and_memory_as_they_were(ready, monkeypatch, cls,
                                                          after_writing, error):
    lib, plan, order = ready
    before = lib.files()
    manga_config_copy = json.loads(json.dumps(lib.config.get("manga")))
    manga_state = lib.state.get("manga")
    trackers_state = lib.state.get("trackers")
    _fail(monkeypatch, cls, error, after_writing=after_writing)
    with pytest.raises(type(error)):
        apply(plan, lib)
    if cls is Config:
        assert order[0] == "state"  # state was saved before config was tried
    assert lib.files() == before
    assert lib.config.get("manga") == manga_config_copy
    assert lib.state.get("manga") == manga_state
    assert lib.state.get("trackers") == trackers_state
    assert lib.state._dirty is False


def test_failed_write_back_is_reported_plainly(ready, monkeypatch):
    lib, plan, _order = ready
    config_before = lib.files()["config.yaml"]

    def config_save(self):
        raise OSError("No space left on device")

    def put_back(path, original):
        raise OSError("read-only file system")
    monkeypatch.setattr(Config, "save", config_save)
    monkeypatch.setattr(importer, "_put_back", put_back)
    with pytest.raises(RollbackFailed, match="state.json could not be put back") as failed:
        apply(plan, lib)
    assert "the library was not changed" in str(failed.value)
    assert lib.files()["config.yaml"] == config_before


# ── A commit next to the reader's delayed config save ───────────────────
# The reader writes a layout choice a moment later on a worker thread
# (Config.save_later). A commit holds config writes from before it reads
# the files until its rollback is done, so it neither puts back bytes from
# before that write nor lets an older snapshot replace its own.

COMMIT = "commit"


class _ConfigWrites:
    """Stands in for memanga.config.atomic_write_text. Records every
    config.yaml write as (thread name, text); with ``hold_first`` the
    first write waits inside the call until ``release`` is set; writes
    on a thread named in ``fail_on`` raise."""

    def __init__(self, monkeypatch, hold_first=False, fail_on=()):
        import threading
        from memanga import config as config_mod
        self._real = config_mod.atomic_write_text
        self.calls = []
        self.hold_first = hold_first
        self.fail_on = set(fail_on)
        self.entered = threading.Event()
        self.release = threading.Event()
        monkeypatch.setattr(config_mod, "atomic_write_text", self)

    def threads(self):
        return [name for name, _text in self.calls]

    def __call__(self, path, text, *args, **kwargs):
        import threading
        name = threading.current_thread().name
        first = not self.calls
        self.calls.append((name, text))
        if first and self.hold_first:
            self.entered.set()
            assert self.release.wait(10), "the held write was never released"
        if name in self.fail_on:
            raise OSError(28, "No space left on device")
        return self._real(path, text, *args, **kwargs)


@pytest.fixture
def reader_library(tmp_path, monkeypatch):
    """One series, saved; the reader's save delay set per test."""
    from memanga import config as config_mod

    def make(delay):
        monkeypatch.setattr(config_mod, "SAVE_LATER_DELAY", delay)
        config = Config(config_dir=tmp_path)
        config.set("manga", [{"title": "Existing", "sources": []}])
        config.save()
        return config, State(config_dir=tmp_path)
    yield make


def _choose_layout(config, mode):
    """What the reader does for a layout choice: the entry at once, the
    file a moment later."""
    def store(entry):
        entry["reader_mode"] = mode
        return False
    assert config.update_manga("Existing", store)
    config.save_later()


def _add_imported(new_manga):
    new_manga.append({"title": "Imported", "sources": []})


def _commit_on_thread(config, state, change):
    """Run _commit on a thread named COMMIT; returns (thread, outcome)."""
    import threading
    outcome = []

    def run():
        try:
            outcome.append(importer._commit(config, state, ["Imported"], change))
        except BaseException as error:
            outcome.append(error)
    thread = threading.Thread(target=run, name=COMMIT, daemon=True)
    thread.start()
    return thread, outcome


def _on_disk(config):
    import yaml
    return yaml.safe_load(config.config_path.read_text(encoding="utf-8"))


def _titles(manga):
    return [entry["title"] for entry in manga]


def test_a_commit_waits_for_a_background_write_and_its_rollback_keeps_it(
        reader_library, monkeypatch):
    import threading
    config, state = reader_library(0.01)
    writes = _ConfigWrites(monkeypatch, hold_first=True, fail_on=(COMMIT,))
    _choose_layout(config, "single")
    assert writes.entered.wait(5)  # the worker is writing the choice
    began = threading.Event()

    def change(new_manga):
        began.set()
        _add_imported(new_manga)
    thread, outcome = _commit_on_thread(config, state, change)
    # The commit reads the files only after that write is done.
    assert not began.wait(0.3)
    assert thread.is_alive()
    writes.release.set()
    thread.join(10)
    assert not thread.is_alive()
    assert began.is_set()
    assert len(outcome) == 1 and isinstance(outcome[0], OSError)
    # Its own config write failed; the file is the worker's write, which
    # holds the choice, and nothing was put back over it.
    assert writes.threads() == ["memanga-config-save", COMMIT]
    disk = _on_disk(config)
    assert _titles(disk["manga"]) == ["Existing"]
    assert disk["manga"][0]["reader_mode"] == "single"
    assert _titles(config.get("manga")) == ["Existing"]
    assert config.get("manga")[0]["reader_mode"] == "single"
    assert not config.save_pending
    assert config.flush_pending()
    assert len(writes.calls) == 2


def test_a_commit_after_an_older_snapshot_is_never_undone_by_it(
        reader_library, monkeypatch):
    import threading
    import time
    config, state = reader_library(0.01)
    writes = _ConfigWrites(monkeypatch, hold_first=True)
    _choose_layout(config, "single")
    assert writes.entered.wait(5)
    # A synchronous save on another thread takes its snapshot now and
    # waits for the held write.
    seq = config._snapshot_seq
    config.set("test.marker", "older snapshot")
    saver = threading.Thread(target=config.save, name="saver", daemon=True)
    saver.start()
    deadline = time.monotonic() + 5
    while config._snapshot_seq != seq + 1:
        assert time.monotonic() < deadline, "the saver took no snapshot"
        time.sleep(0.005)
    thread, outcome = _commit_on_thread(config, state, _add_imported)
    thread.join(0.3)
    assert thread.is_alive()  # waits for the held write too
    writes.release.set()
    for waiting in (saver, thread):
        waiting.join(10)
        assert not waiting.is_alive()
    assert outcome == [(None, False, True)]
    # Either may write first; the commit's newer snapshot is the last
    # write and the file, and the older one never comes after it.
    assert writes.threads()[-1] == COMMIT
    disk = _on_disk(config)
    assert _titles(disk["manga"]) == ["Existing", "Imported"]
    assert disk["manga"][0]["reader_mode"] == "single"
    assert disk["test"]["marker"] == "older snapshot"
    assert config.flush_pending()
    assert writes.threads()[-1] == COMMIT


def test_a_commit_skips_an_older_snapshot_waiting_to_publish(
        reader_library, monkeypatch):
    """Forced order: a save's older snapshot waits for the write lock
    while the commit publishes. The test thread holds the write lock
    first (only it, while no thread holds or waits for the config lock)
    and runs the commit inside it; the lock is reentrant."""
    import threading
    import time
    config, state = reader_library(60)
    writes = _ConfigWrites(monkeypatch)
    seq = config._snapshot_seq
    config._save_lock.acquire()
    try:
        config.set("test.marker", "older snapshot")
        saver = threading.Thread(target=config.save, name="saver", daemon=True)
        saver.start()
        deadline = time.monotonic() + 5
        while config._snapshot_seq != seq + 1:
            assert time.monotonic() < deadline, "the saver took no snapshot"
            time.sleep(0.005)
        saver.join(0.2)
        assert saver.is_alive()  # its snapshot waits for the write lock
        result = importer._commit(config, state, ["Imported"], _add_imported)
        assert result == (None, False, True)
        assert config._published_seq == seq + 2
    finally:
        config._save_lock.release()
    saver.join(10)
    assert not saver.is_alive()
    # The older snapshot was skipped: the commit's is the only write.
    assert writes.threads() == [threading.current_thread().name]
    disk = _on_disk(config)
    assert _titles(disk["manga"]) == ["Existing", "Imported"]
    assert disk["test"]["marker"] == "older snapshot"


def test_a_rolled_back_commit_starts_a_writer_for_the_reopened_choice(
        reader_library, monkeypatch):
    """The commit's own write covered the waiting choice and the worker
    left; after the rollback a writer is started for the choice, and it
    writes without any flush or new request."""
    import threading
    import time
    from memanga import config as config_mod
    config, state = reader_library(60)
    _choose_layout(config, "single")
    writes = _ConfigWrites(monkeypatch)
    real = config.save

    def save():
        real()
        if threading.current_thread().name == COMMIT:
            # The waiting worker saw the choice covered and ended.
            deadline = time.monotonic() + 5
            while config._writer is not None:
                assert time.monotonic() < deadline, "the worker did not end"
                time.sleep(0.005)
            monkeypatch.setattr(config_mod, "SAVE_LATER_DELAY", 0.01)
            raise RuntimeError("late failure")
    monkeypatch.setattr(config, "save", save)
    thread, outcome = _commit_on_thread(config, state, _add_imported)
    thread.join(10)
    assert not thread.is_alive()
    assert len(outcome) == 1 and isinstance(outcome[0], RuntimeError)
    deadline = time.monotonic() + 5
    while config.save_pending or config._writer is not None:
        assert time.monotonic() < deadline, "the reopened choice was not written"
        time.sleep(0.005)
    assert writes.threads() == [COMMIT, "memanga-config-save"]
    disk = _on_disk(config)
    assert _titles(disk["manga"]) == ["Existing"]
    assert disk["manga"][0]["reader_mode"] == "single"


def test_a_rolled_back_commit_leaves_a_waiting_choice_to_be_written(
        reader_library, monkeypatch):
    import threading
    config, state = reader_library(60)
    before = config.config_path.read_bytes()
    _choose_layout(config, "single")
    assert config.save_pending
    real = config.save

    def save():
        real()  # the commit's config.yaml is really written first
        if threading.current_thread().name == COMMIT:
            raise RuntimeError("late failure")
    monkeypatch.setattr(config, "save", save)
    thread, outcome = _commit_on_thread(config, state, _add_imported)
    thread.join(10)
    assert not thread.is_alive()
    assert len(outcome) == 1 and isinstance(outcome[0], RuntimeError)
    # Put back as it was; the choice its write held is unsaved again, not
    # counted as saved by the write that was taken back.
    assert config.config_path.read_bytes() == before
    assert _titles(config.get("manga")) == ["Existing"]
    assert config.save_pending
    assert config.flush_pending()
    disk = _on_disk(config)
    assert _titles(disk["manga"]) == ["Existing"]
    assert disk["manga"][0]["reader_mode"] == "single"


def test_a_failed_config_write_back_keeps_the_bookkeeping_of_the_file(
        reader_library, monkeypatch):
    import threading
    config, state = reader_library(60)
    _choose_layout(config, "single")
    real = config.save

    def save():
        real()
        if threading.current_thread().name == COMMIT:
            raise RuntimeError("late failure")

    def put_back(path, original):
        raise OSError("read-only file system")
    monkeypatch.setattr(config, "save", save)
    monkeypatch.setattr(importer, "_put_back", put_back)
    thread, outcome = _commit_on_thread(config, state, _add_imported)
    thread.join(10)
    assert not thread.is_alive()
    assert len(outcome) == 1 and isinstance(outcome[0], RollbackFailed)
    assert "config.yaml could not be put back" in str(outcome[0])
    # The file kept the commit's write, which holds the choice: it counts
    # as saved, and a later save writes the memory, which was put back.
    disk = _on_disk(config)
    assert _titles(disk["manga"]) == ["Existing", "Imported"]
    assert disk["manga"][0]["reader_mode"] == "single"
    assert _titles(config.get("manga")) == ["Existing"]
    assert not config.save_pending
    assert config.flush_pending()
    config.save()
    disk = _on_disk(config)
    assert _titles(disk["manga"]) == ["Existing"]
    assert disk["manga"][0]["reader_mode"] == "single"


# ── A commit next to the periodic background state save ─────────────────
# The app writes state.json on a worker thread (State.flush_later). A
# commit holds state writes from before it reads the files until its
# rollback is done, so it never puts back bytes from before that write.

STATE_WRITER = "memanga-state-save"


class _StateWrites:
    """Stands in for memanga.state.atomic_write_text. Records every
    state.json write as (thread name, text); with ``hold_first`` the
    first write waits inside the call until ``release`` is set."""

    def __init__(self, monkeypatch, hold_first=False):
        import threading
        from memanga import state as state_mod
        self._real = state_mod.atomic_write_text
        self.calls = []
        self.hold_first = hold_first
        self.entered = threading.Event()
        self.release = threading.Event()
        monkeypatch.setattr(state_mod, "atomic_write_text", self)

    def threads(self):
        return [name for name, _text in self.calls]

    def __call__(self, path, text, *args, **kwargs):
        import threading
        first = not self.calls
        self.calls.append((threading.current_thread().name, text))
        if first and self.hold_first:
            self.entered.set()
            assert self.release.wait(10), "the held write was never released"
        return self._real(path, text, *args, **kwargs)


class _AttemptedBy:
    """Wraps a lock; ``attempted`` is set when the named thread tries to
    enter or acquire it, before it waits."""

    def __init__(self, inner, thread_name):
        import threading
        self._inner = inner
        self._thread_name = thread_name
        self.attempted = threading.Event()

    def _attempt(self):
        import threading
        if threading.current_thread().name == self._thread_name:
            self.attempted.set()

    def __enter__(self):
        self._attempt()
        return self._inner.__enter__()

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)

    def acquire(self, *args, **kwargs):
        self._attempt()
        return self._inner.acquire(*args, **kwargs)

    def release(self):
        return self._inner.release()


def _state_memory(state):
    with state._lock:
        return json.loads(json.dumps(state._data, default=str))


def _assert_state_unsaved_and_idle(state):
    assert not state.state_path.exists()
    assert not state.backup_path.exists()
    assert state._dirty is False
    assert state._gen == state._written_gen
    assert state._flusher is None


def _hold_a_background_state_write(state, monkeypatch):
    """Start the background writer and hold it inside its write; the
    state write lock reports the commit thread's attempt."""
    writes = _StateWrites(monkeypatch, hold_first=True)
    write_lock = _AttemptedBy(state._write_lock, COMMIT)
    state._write_lock = write_lock
    assert state.flush_later()
    assert writes.entered.wait(5)
    flusher = state._flusher
    assert flusher is not None and flusher.is_alive()
    return writes, write_lock, flusher


def _import_into_both(state):
    """Adds the imported series to the config and records it in the
    state, so the commit writes state.json before config.yaml."""
    def change(new_manga):
        _add_imported(new_manga)
        with state._locked() as data:
            data.setdefault("manga", {})["Imported"] = {"last_chapter": "3"}
    return change


def _wait_for_both(writes, write_lock, flusher, thread, outcome):
    # The commit waits for the publication before it reads state.json.
    assert write_lock.attempted.wait(5)
    assert thread.is_alive()
    assert writes.threads() == [STATE_WRITER]
    writes.release.set()
    flusher.join(10)
    thread.join(10)
    assert not flusher.is_alive()
    assert not thread.is_alive()
    assert len(outcome) == 1 and isinstance(outcome[0], OSError)
    assert not isinstance(outcome[0], RollbackFailed)


def test_a_commit_waits_for_a_background_state_write_and_its_rollback_keeps_it(
        reader_library, monkeypatch):
    config, state = reader_library(60)
    _assert_state_unsaved_and_idle(state)
    config_before = config.config_path.read_bytes()
    state.searches.add("before the commit")
    assert state._dirty is True
    memory_before = _state_memory(state)
    config_writes = _ConfigWrites(monkeypatch, fail_on=(COMMIT,))
    writes, write_lock, flusher = _hold_a_background_state_write(state, monkeypatch)

    thread, outcome = _commit_on_thread(config, state, _import_into_both(state))
    _wait_for_both(writes, write_lock, flusher, thread, outcome)

    # The commit wrote state.json, its config write failed, and state.json
    # was put back to the background publication; no other write came in.
    published = writes.calls[0][1].encode("utf-8")
    assert writes.threads() == [STATE_WRITER, COMMIT]
    assert config_writes.threads() == [COMMIT]
    assert state.state_path.read_bytes() == published
    assert config.config_path.read_bytes() == config_before
    assert state._dirty is False
    assert _state_memory(state) == memory_before
    assert state._flusher is None


def test_a_change_after_the_background_snapshot_stays_unsaved_after_a_rollback(
        reader_library, monkeypatch):
    config, state = reader_library(60)
    _assert_state_unsaved_and_idle(state)
    state.searches.add("in the snapshot")
    config_writes = _ConfigWrites(monkeypatch, fail_on=(COMMIT,))
    writes, write_lock, flusher = _hold_a_background_state_write(state, monkeypatch)
    state.searches.add("after the snapshot")
    memory_before = _state_memory(state)

    thread, outcome = _commit_on_thread(config, state, _import_into_both(state))
    _wait_for_both(writes, write_lock, flusher, thread, outcome)

    published = writes.calls[0][1].encode("utf-8")
    assert json.loads(published)["search_history"] == ["in the snapshot"]
    assert writes.threads() == [STATE_WRITER, COMMIT]
    assert config_writes.threads() == [COMMIT]
    assert state.state_path.read_bytes() == published
    assert _state_memory(state) == memory_before
    assert state._dirty is True

    state.flush()
    import threading
    assert writes.threads() == [STATE_WRITER, COMMIT,
                                threading.current_thread().name]
    on_disk = json.loads(state.state_path.read_text(encoding="utf-8"))
    assert on_disk == _state_memory(state)
    assert on_disk["search_history"] == ["after the snapshot", "in the snapshot"]
    assert "Imported" not in on_disk["manga"]
    assert state._dirty is False


def test_the_state_drain_waits_for_a_commit_between_its_two_writes(
        reader_library, monkeypatch):
    """A commit that has written state.json and not yet config.yaml
    looks saved (its generations are equal); the drain the app runs at
    close still waits for the whole commit, and past its bound it gives
    up without starting a writer."""
    import threading
    config, state = reader_library(60)
    _assert_state_unsaved_and_idle(state)
    config_writes = _ConfigWrites(monkeypatch, hold_first=True)
    writes = _StateWrites(monkeypatch)
    lock = _AttemptedBy(state._lock, "drain")
    state._lock = lock

    thread, outcome = _commit_on_thread(config, state, _import_into_both(state))
    drain = None
    try:
        # state.json is written; the config write is held.
        assert config_writes.entered.wait(5)
        assert writes.threads() == [COMMIT]
        assert state._dirty is False
        assert state.flush_pending(timeout=0.2) is False
        assert state._flusher is None
        assert writes.threads() == [COMMIT]

        results = []
        drain = threading.Thread(
            target=lambda: results.append(state.flush_pending()), name="drain")
        drain.start()
        assert lock.attempted.wait(5)
        assert drain.is_alive()
        assert results == []
    finally:
        config_writes.release.set()
        thread.join(10)
        if drain is not None:
            drain.join(10)

    assert not thread.is_alive() and not drain.is_alive()
    assert outcome == [(None, True, True)]
    assert results == [True]
    assert writes.threads() == [COMMIT]
    assert config_writes.threads() == [COMMIT]
    assert _titles(_on_disk(config)["manga"]) == ["Existing", "Imported"]
    assert "Imported" in json.loads(
        state.state_path.read_text(encoding="utf-8"))["manga"]
    assert state._flusher is None
    assert state._dirty is False


# ── Fetch and identity (G10.15, G10.16) ─────────────────────────────────

def reply(payload, status=200):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict({"Content-Type": "application/json"})
    resp.raw = io.BytesIO(json.dumps(payload).encode())
    return resp


class FakeSession:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.replies:
            raise AssertionError("unexpected request")
        return self.replies.pop(0)


def anilist_viewer(user_id=ACCOUNT_IDS[ANILIST]):
    return reply({"data": {"Viewer": {"id": user_id, "name": ACCOUNT_NAME}}})


def anilist_chunk(*entries, user_id=ACCOUNT_IDS[ANILIST]):
    return reply({"data": {"MediaListCollection": {
        "hasNextChunk": False, "user": {"id": user_id},
        "lists": [{"entries": [
            {"id": media_id + 9000, "userId": user_id, "mediaId": media_id,
             "status": status, "progress": progress, "updatedAt": 1_700_000_100,
             "media": {"id": media_id, "type": "MANGA", "format": "MANGA",
                       "chapters": None, "idMal": None, "isAdult": False,
                       "synonyms": [], "title": {"userPreferred": title},
                       "coverImage": {"large": None}}}
            for media_id, status, progress, title in entries]}]}}})


def mal_user(user_id=ACCOUNT_IDS[MAL]):
    return reply({"id": user_id, "name": ACCOUNT_NAME})


def mal_page(*rows_):
    return reply({"data": [
        {"node": {"id": media_id, "title": title, "num_chapters": 0},
         "list_status": {"status": status, "num_chapters_read": progress,
                         "is_rereading": False, "updated_at": "2026-11-01T10:00:00+00:00"}}
        for media_id, status, progress, title in rows_], "paging": {}})


def transports(anilist=(), mal=()):
    sessions = {ANILIST: FakeSession(*anilist), MAL: FakeSession(*mal)}
    return sessions, {p: Transport(p, session=s, limiter=RateLimiter())
                      for p, s in sessions.items()}


def test_fetch_reads_both_lists_with_reads_only(make_lib):
    lib = make_lib()
    before = lib.files()
    sessions, wired = transports(
        [anilist_viewer(), anilist_chunk((100, "CURRENT", 4, "Listed"))],
        [mal_user(), mal_page((200, "reading", 2, "Also Listed"))])
    result = importer.fetch_lists(lib.config, lib.state, [MAL, ANILIST],
                                  token_store=lib.store, transports=wired)
    assert set(result.lists) == {ANILIST, MAL} and result.connections == CIDS
    assert lib.files() == before  # a token that is not due writes nothing
    plan = importer.build_plan(lib.config, lib.state, result, now=NOW)
    apply(plan, lib)
    assert no_pending(lib.state.get("manga"))
    for call in sessions[ANILIST].calls:
        assert call["method"] == "POST" and "mutation" not in call["json"]["query"]
    assert [c["method"] for c in sessions[MAL].calls] == ["GET", "GET"]


def test_another_account_stops_the_fetch_and_writes_nothing(make_lib):
    lib = make_lib()
    before = lib.files()
    sessions, wired = transports([anilist_viewer(user_id=1)])
    with pytest.raises(TrackerError, match="belongs to another account"):
        importer.fetch_lists(lib.config, lib.state, [ANILIST],
                             token_store=lib.store, transports=wired)
    assert len(sessions[ANILIST].calls) == 1  # the list was never asked for
    assert lib.files() == before
    assert lib.state.trackers.titles_with_snapshots(ANILIST) == []


def test_a_missing_sign_in_is_connect_first(make_lib):
    lib = make_lib()
    lib.state.trackers.disconnect(MAL)
    with pytest.raises(TrackerError, match="not connected"):
        importer.fetch_lists(lib.config, lib.state, [MAL], token_store=lib.store,
                             transports=transports()[1])


def test_a_rejected_sign_in_marks_the_connection(make_lib):
    lib = make_lib()
    _sessions, wired = transports([reply({"errors": [{"message": "Invalid token",
                                                     "status": 400}], "data": None}, 400)])
    with pytest.raises(TrackerError):
        importer.fetch_lists(lib.config, lib.state, [ANILIST], token_store=lib.store,
                             transports=wired)
    assert lib.state.trackers.get_account(ANILIST)["auth_state"] == "reauth_required"


def test_cancel_stops_before_any_request(make_lib):
    lib = make_lib()
    sessions, wired = transports()
    with pytest.raises(importer.Cancelled):
        importer.fetch_lists(lib.config, lib.state, [ANILIST], cancel=lambda: True,
                             token_store=lib.store, transports=wired)
    assert sessions[ANILIST].calls == []


# ── Manual links (G10.16, G10.17) ───────────────────────────────────────

GOOD_REFS = [
    (ANILIST, "30002", 30002),
    (ANILIST, " 30002 ", 30002),
    (ANILIST, "https://anilist.co/manga/30002", 30002),
    (ANILIST, "https://anilist.co/manga/30002/Berserk/", 30002),
    (ANILIST, "https://www.anilist.co/manga/30002/Berserk?x=1#top", 30002),
    (MAL, "2", 2),
    (MAL, "https://myanimelist.net/manga/2", 2),
    (MAL, "https://myanimelist.net/manga/2/Berserk", 2),
    (MAL, "https://www.myanimelist.net/manga/2/Berserk/reviews", 2),
    (MAL, str(2**31 - 1), 2**31 - 1),
]
BAD_REFS = [
    (ANILIST, "https://anilist.co/anime/30002", "anime page"),
    (MAL, "https://myanimelist.net/anime/2/x", "anime page"),
    (ANILIST, "https://myanimelist.net/manga/2", "is on MyAnimeList"),
    (MAL, "https://anilist.co/manga/30002", "is on AniList"),
    (ANILIST, "http://anilist.co/manga/30002", "https"),
    (ANILIST, "https://user@anilist.co/manga/30002", "Expected"),
    (ANILIST, "https://anilist.co:8443/manga/30002", "Expected"),
    (MAL, "https://myanimelist.net/manga/" + "1" * 2050, "Expected"),
    (MAL, "0", "from 1"),
    (MAL, str(2**31), "from 1"),
    (ANILIST, "https://anilist.co/manga/", "Expected"),
    (ANILIST, "Berserk", "Expected"),
]


@pytest.mark.parametrize("provider, text, expected", GOOD_REFS)
def test_parse_media_ref_accepts(provider, text, expected):
    assert importer.parse_media_ref(provider, text) == expected


@pytest.mark.parametrize("provider, text, message", BAD_REFS)
def test_parse_media_ref_refuses_without_echo(provider, text, message):
    with pytest.raises(ValueError) as refused:
        importer.parse_media_ref(provider, text)
    assert message in str(refused.value)
    assert text.strip() not in str(refused.value)


def test_link_and_unlink_are_offline_and_mark_nothing(make_lib):
    lib = make_lib({"title": "Solo", "status": "on-hold", "mode": "auto",
                    "sources": [{"url": SOURCE, "source": "mangadex.org"}]},
                   {"title": "Other", "sources": [], "trackers": {"mal": {"id": 7}}})
    plain = {k: v for k, v in lib.entry("Solo").items()}
    assert importer.link(lib.config, lib.state, "Solo", MAL, 5).changed is True
    assert lib.entry("Solo") == {**plain, "trackers": {"mal": {"id": 5}}}
    assert importer.link(lib.config, lib.state, "Solo", MAL, 5).changed is False
    with pytest.raises(importer.LinkConflict) as taken:
        importer.link(lib.config, lib.state, "Solo", MAL, 7)
    assert taken.value.owner == "Other"
    with pytest.raises(importer.LinkConflict) as other_id:
        importer.link(lib.config, lib.state, "Solo", MAL, 6)
    assert other_id.value.existing_id == 5
    lib.state.trackers.set_snapshot("Solo", MAL, {
        "media_id": 5, "entry_id": None, "remote_status": "reading",
        "remote_repeating": False, "remote_progress": 3, "remote_total": None,
        "remote_updated_at": None, "fetched_at": "2026-11-29T00:00:00+00:00"})
    lib.state.save()
    result = importer.link(lib.config, lib.state, "Solo", MAL, 6, replace=True)
    assert result.replaced == 5
    assert lib.state.trackers.get_snapshot("Solo", MAL) is None
    assert importer.unlink(lib.config, lib.state, "Solo", MAL) is True
    assert lib.entry("Solo") == plain
    assert importer.unlink(lib.config, lib.state, "Solo", MAL) is False
    assert no_pending(lib.state.get("manga"))


# ── Codes, one atomic change and read-only questions ────────────────────
# The desktop app reads codes instead of the sentences, changes several
# fields of a row at once, and asks the plan before and after an edit.

def _second(tmp_path):
    """Another library beside the fixture's, in its own folder."""
    root = tmp_path / "second"
    root.mkdir()
    return Library(root)


def _local(*manga):
    return importer._Local.of({"manga": [dict(m) for m in manga]})


def _refused(call, *args, **kwargs):
    with pytest.raises(PlanError) as refused:
        call(*args, **kwargs)
    return refused.value


def _dropped_plan(lib):
    return plan_for(lib, item(ANILIST, 20, "DROPPED", 10, titles=("Gone",)),
                    item(ANILIST, 51, "CURRENT", 0, titles=("Fresh Start",)),
                    item(ANILIST, 52, "CURRENT", 9, titles=("Needs Source",)))


ROW_RULES = [
    # (code, edit, key, the message of today)
    ("follow", lambda p: p.set_follow("anilist:4", MAL), "anilist:4",
     "row anilist:4: follow must name a tracker of the row"),
    ("fixed", lambda p: p.set_select("anilist:1", True), "anilist:1",
     "row anilist:1: a linked row cannot be selected or changed"),
    ("title_type", lambda p: p.change("anilist:4", title=5), "anilist:4",
     "the title must be text"),
    ("title_empty", lambda p: p.set_title("anilist:4", "  "), "anilist:4",
     "the title is empty"),
    ("title_long", lambda p: p.set_title("anilist:4", "x" * 201), "anilist:4",
     "the title is longer than 200 characters"),
    ("title_control", lambda p: p.set_title("anilist:4", "A B"), "anilist:4",
     "the title contains control characters"),
    ("title_not_used", lambda p: p.change("anilist:2", title="Other"), "anilist:2",
     "row anilist:2: a title is only set on a row that creates a series"),
    ("link_candidate", lambda p: p.set_link("anilist:4", "Bound"), "anilist:4",
     "row anilist:4: link_to must be one of the row's candidates; use tracker link "
     "for any other series"),
    ("link_needed", lambda p: p.set_link("anilist:2", None), "anilist:2",
     "row anilist:2: choose the series to link to, or do not select it"),
    ("unresolved", lambda p: p.set_select("anilist:3", True), "anilist:3",
     "row anilist:3: choose a series to link to, or a title that is not in use"),
    # The shared-title site: "Same New" is free here, but row 7 has it too.
    ("unresolved", lambda p: p.set_select("anilist:6", True), "anilist:6",
     "row anilist:6: choose a series to link to, or a title that is not in use"),
    ("source_not_used", lambda p: p.set_source("anilist:2", SOURCE), "anilist:2",
     "row anilist:2: a source is only set on a row that creates a series"),
    ("source_type", lambda p: p.change("anilist:4", source_url=5), "anilist:4",
     "the source address must be text"),
    ("source_address", lambda p: p.set_source("anilist:4", "javascript:alert(1)"),
     "anilist:4", "row anilist:4: the source address is not a plain http(s) address"),
    ("source_unsupported",
     lambda p: p.set_source("anilist:4", "https://unsupported.invalid/x"), "anilist:4",
     "row anilist:4: the source address is not on a supported source"),
    ("auto_no_source", lambda p: p.set_auto_download("anilist:4", True), "anilist:4",
     "row anilist:4: auto-download needs a source"),
    ("auto_not_selected", lambda p: p.set_auto_download("anilist:16", True), "anilist:16",
     "row anilist:16: auto-download needs a selected row that creates a series"),
    ("field", lambda p: p.change("anilist:4", note="x"), None,
     "that is not a field a row change can set"),
    ("field", lambda p: p.set_select("anilist:4", 1), "anilist:4",
     "select must be true or false"),
]


@pytest.mark.parametrize("code, edit, key, message", ROW_RULES,
                         ids=[f"{r[0]}-{n}" for n, r in enumerate(ROW_RULES)])
def test_every_row_rule_raises_its_code_with_its_message(matched, code, edit, key,
                                                         message):
    _lib, plan = matched
    before = importer.dump_plan(plan)
    refused = _refused(edit, plan)
    assert (refused.code, refused.key, str(refused)) == (code, key, message)
    assert code in importer.ISSUE_CODES
    assert importer.dump_plan(plan) == before


def test_the_status_and_auto_download_rules_raise_their_codes(make_lib):
    lib = make_lib()
    plan = _dropped_plan(lib)
    for key in ("anilist:20", "anilist:51"):
        plan.set_source(key, SOURCE)
    refused = _refused(plan.set_auto_download, "anilist:20", True)
    assert (refused.code, refused.key, str(refused)) == (
        "auto_not_reading", "anilist:20",
        "row anilist:20: auto-download is only for a series being read")
    refused = _refused(plan.set_auto_download, "anilist:51", True)
    assert (refused.code, str(refused)) == (
        "auto_no_progress", "row anilist:51: auto-download needs progress of at "
        "least 1 on the tracker; import it as manual and switch later")
    # A row whose followed status is not known (only a changed plan has one).
    row = plan.row("anilist:52")
    known = row.remote
    row.remote = {ANILIST: replace(known[ANILIST], status="HIATUS")}
    refused = _refused(plan.change, "anilist:52", select=False)
    assert (refused.code, refused.key, str(refused)) == (
        "status_unknown", "anilist:52", "row anilist:52: the tracker status is not known")
    row.remote = known
    # A plan file is refused with the code of its row.
    data = plan.to_dict()
    _row(data, "anilist:20")["auto_download"] = True
    refused = _refused(importer.load_plan, json.dumps(data))
    assert (refused.code, refused.key) == ("auto_not_reading", "anilist:20")
    assert str(refused).endswith(". Nothing was changed.")


def test_every_plan_rule_raises_its_code(matched):
    _lib, plan = matched
    rows_ = rows(plan)
    # library: a linked row whose series lost its link, and a link target
    # that is gone. No row named.
    without_bound = [m for m in LOCAL if m["title"] != "Bound"]
    issue = importer._plan_issue(plan, _local(*without_bound,
                                              {"title": "Bound", "sources": []}))
    assert issue == importer.Issue("library", None,
                                   "the library changed since this plan was made")
    without_target = [m for m in LOCAL if m["title"] != "Match Me"]
    assert importer._plan_issue(plan, _local(*without_target)).code == "library"
    # entry_linked: the tracker entry of a selected row is linked here now.
    issue = importer._plan_issue(plan, _local(*LOCAL, {
        "title": "Other", "sources": [], "trackers": {"anilist": {"id": 4}}}))
    assert issue == importer.Issue(
        "entry_linked", "anilist:4",
        "row anilist:4: that tracker entry is already linked to another series")
    # series_linked: the link target is already linked on that tracker.
    changed = [m for m in LOCAL if m["title"] != "Via Mal"]
    changed.append({"title": "Via Mal", "sources": [],
                    "trackers": {"mal": {"id": 900}, "anilist": {"id": 999}}})
    issue = importer._plan_issue(plan, _local(*changed))
    assert issue == importer.Issue(
        "series_linked", "anilist:13",
        "row anilist:13: the series is already linked on AniList; import never "
        "replaces a link")
    # entry_twice and series_twice: rows a file could hold, not build_plan.
    twin = replace(rows_["anilist:4"], key="anilist:4b")
    plan.rows.append(twin)
    assert plan.problem() == importer.Issue(
        "entry_twice", "anilist:4b", "row anilist:4b: that tracker entry is in two rows")
    plan.rows.remove(twin)
    second = rows_["anilist:2"]
    other = replace(second, key="anilist:99",
                    remote={ANILIST: replace(second.remote[ANILIST], media_id=99)})
    plan.rows.append(other)
    assert plan.problem() == importer.Issue(
        "series_twice", "anilist:99",
        "row anilist:99: two rows link the same series on one tracker")
    plan.rows.remove(other)
    assert plan.problem() is None


def test_check_and_apply_refusals_carry_their_codes(matched, monkeypatch):
    lib, plan = matched
    cases = {
        "future": NOW - timedelta(minutes=10),
        "expired": NOW + timedelta(hours=24, seconds=1),
    }
    for code, when in cases.items():
        refused = _refused(importer.check_plan, plan, lib.config, lib.state, now=when)
        assert (refused.code, refused.key) == (code, None)
    plan.set_title("anilist:4", "Match Me")  # a new row onto a library title
    refused = _refused(importer.check_plan, plan, lib.config, lib.state, now=NOW)
    assert (refused.code, refused.key, str(refused)) == (
        "title_taken", "anilist:4",
        "row anilist:4: the title is already in the library. Nothing was changed.")
    plan.set_title("anilist:4", "Fresh")
    manga = lib.config.get("manga")
    lib.config.set("manga", manga + [{"title": "Added Later", "sources": []}])
    refused = _refused(importer.check_plan, plan, lib.config, lib.state, now=NOW)
    assert (refused.code, refused.key, str(refused)) == (
        "library", None,
        "The library changed since this plan was made; make a new plan. Nothing was "
        "changed.")
    lib.config.set("manga", manga)
    lib.state.trackers.connect_account(MAL, 999, "other", connection_id="c" * 32)
    refused = _refused(importer.check_plan, plan, lib.config, lib.state, now=NOW)
    assert (refused.code, refused.key) == ("connection", None)
    assert str(refused) == ("This plan is for another connection (MyAnimeList); make a "
                            "new plan. Nothing was changed.")


def test_the_commit_refusals_carry_their_codes(make_lib, monkeypatch):
    lib = make_lib({"title": "Existing", "sources": []})
    plan = plan_for(lib, item(ANILIST, 90, "CURRENT", 4, titles=("Coming",)))
    before = lib.files()
    lib.state.load_error = "broken"
    refused = _refused(apply, plan, lib)
    assert (refused.code, str(refused)) == (
        "load_error", "The config or state file could not be loaded. Nothing was changed.")
    refused = _refused(importer.link, lib.config, lib.state, "Existing", MAL, 5)
    assert refused.code == "load_error"  # the commit's own site
    lib.state.load_error = None

    def unreadable(path):
        raise OSError(13, "Permission denied")
    with monkeypatch.context() as m:
        m.setattr(importer, "_read_bytes", unreadable)
        refused = _refused(apply, plan, lib)
    assert (refused.code, str(refused)) == (
        "files", "Could not read the library files (Permission denied). Nothing was "
        "changed.")
    with monkeypatch.context() as m:
        m.setattr(type(lib.state.trackers), "set_snapshot", lambda *a, **k: False)
        refused = _refused(apply, plan, lib)
    assert (refused.code, refused.key, str(refused)) == (
        "connection", None,
        "AniList is not connected any more; make a new plan. Nothing was changed.")
    assert lib.files() == before


@pytest.mark.parametrize("failing, file", [("config.yaml", "config"),
                                           ("state.json", "state")])
def test_a_failed_write_back_names_its_file(ready, monkeypatch, failing, file):
    lib, plan, _order = ready
    real_put_back = importer._put_back

    def config_save(self):
        # The config file is replaced, then the save fails.
        (lib.root / "config.yaml").write_text("changed: true\n", encoding="utf-8")
        raise OSError("No space left on device")

    def put_back(path, original):
        if path.name == failing:
            raise OSError("read-only file system")
        real_put_back(path, original)
    monkeypatch.setattr(Config, "save", config_save)
    monkeypatch.setattr(importer, "_put_back", put_back)
    with pytest.raises(RollbackFailed) as failed:
        apply(plan, lib)
    assert failed.value.file == file


def _fields(row):
    return {name: getattr(row, name) for name in importer.EDITABLE}


def test_a_change_of_several_fields_is_all_or_nothing(make_lib):
    lib = make_lib(*LOCAL)
    remote = REMOTE + (item(ANILIST, 50, "CURRENT", 40, titles=("Read Along",)),
                       *_merged("CURRENT", "dropped", 200, 100))
    plan = plan_for(lib, *remote)
    before = _fields(plan.row("anilist:4"))
    refused = _refused(plan.change, "anilist:4", title="Fresh Two",
                       source_url="javascript:x")
    assert refused.code == "source_address"
    assert _fields(plan.row("anilist:4")) == before

    # Unselect plus auto-download off: one call; the setters only in the
    # right order.
    key = "anilist:50"
    plan.change(key, source_url=f" {SOURCE} ", auto_download=True)
    assert plan.row(key).source_url == SOURCE
    assert _refused(plan.set_select, key, False).code == "auto_not_selected"
    plan.change(key, select=False, auto_download=False)
    assert (plan.row(key).select, plan.row(key).auto_download) == (False, False)

    # Link plus source off.
    plan.set_source("anilist:3", SOURCE)
    assert _refused(plan.set_link, "anilist:3", "twice-a").code == "source_not_used"
    plan.change("anilist:3", link_to="twice-a", source_url=None)
    assert (plan.row("anilist:3").link_to, plan.row("anilist:3").source_url) == (
        "twice-a", None)

    # Follow plus auto-download off: the other list says dropped.
    both = "anilist:30+mal:31"
    assert plan.row(both).follow == ANILIST
    plan.change(both, source_url=SOURCE, auto_download=True)
    assert _refused(plan.set_follow, both, MAL).code == "auto_not_reading"
    plan.change(both, follow=MAL, auto_download=False)
    assert (plan.row(both).follow, plan.row(both).status) == (MAL, "plan")

    assert _refused(plan.change, both, conflict=False).code == "field"
    assert plan.problem() is None


def test_problem_is_none_for_default_plans_and_names_the_row(matched, tmp_path):
    lib, plan = matched
    assert plan.problem() is None
    other = _second(tmp_path)
    defaults = [
        _dropped_plan(other),
        plan_for(other, *_merged("CURRENT", "dropped", 100, 100)),
        plan_for(other, *_merged("CURRENT", "reading", 1, 2)),
        plan_for(lib, *REMOTE, prefer=MAL),
        plan_for(lib, *REMOTE, statuses=["reading", "plan"]),
    ]
    assert all(p.problem() is None for p in defaults)

    plan.set_title("anilist:4", "Match Me")  # a library title
    assert plan.problem() == importer.Issue(
        "title_taken", "anilist:4", "row anilist:4: the title is already in the library")
    plan.set_title("anilist:4", "Fresh")
    plan.set_title("anilist:8", "fresh")  # the same title as another new row
    assert plan.problem() == importer.Issue(
        "title_twice", "anilist:8",
        "row anilist:8: two new series would have the same title or folder")
    with pytest.raises(ValueError):
        importer.load_plan(importer.dump_plan(plan)).problem()


def test_select_and_auto_download_questions_for_every_state(matched, tmp_path):
    _lib, plan = matched
    expected = {
        # key: (select_issue, auto_download_issue)
        "anilist:1": ("fixed", "fixed"),
        "anilist:5": ("fixed", "fixed"),
        "anilist:2": (None, "auto_not_selected"),  # suggested: it links
        "anilist:3": ("unresolved", "auto_not_selected"),
        "anilist:6": ("unresolved", "auto_not_selected"),
        "anilist:15": ("unresolved", "auto_not_selected"),
        "anilist:4": (None, "auto_no_source"),
        "anilist:16": (None, "auto_not_selected"),
    }
    for key, (select, auto) in expected.items():
        assert (plan.select_issue(key), plan.auto_download_issue(key)) == (select, auto), key
        assert plan.can_auto_download(key) is (plan.auto_download_issue(key) is None)
        assert plan.row(key).dropped is False
    plan.set_source("anilist:4", SOURCE)
    assert plan.auto_download_issue("anilist:4") is None
    assert plan.can_auto_download("anilist:4") is True
    plan.set_auto_download("anilist:4", True)
    assert plan.auto_download_issue("anilist:4") is None  # already on

    dropped = _dropped_plan(_second(tmp_path))
    for key in ("anilist:20", "anilist:51", "anilist:52"):
        dropped.set_source(key, SOURCE)
    assert dropped.row("anilist:20").dropped is True
    assert dropped.row("anilist:51").dropped is False
    issues = {k: dropped.auto_download_issue(k) for k in
              ("anilist:20", "anilist:51", "anilist:52")}
    assert issues == {"anilist:20": "auto_not_reading", "anilist:51": "auto_no_progress",
                      "anilist:52": None}
    for key in issues:
        assert dropped.can_auto_download(key) is (issues[key] is None)


def test_skip_codes_and_follow_bases(matched, tmp_path):
    _lib, plan = matched
    lib = _second(tmp_path)
    found = {key: importer.skip_code(row) for key, row in rows(plan).items()}
    assert found["anilist:5"] == "status_unknown"
    assert found["anilist:14"] == "progress_range"
    assert {k for k, v in found.items() if v is not None} == {"anilist:5", "anilist:14"}
    untitled = plan_for(lib, item(ANILIST, 17, titles=(" ",)))
    [row] = untitled.rows
    assert (row.match, importer.skip_code(row)) == (SKIPPED, "no_title")
    assert row.note == "skipped: no usable title"
    assert rows(plan)["anilist:5"].note == "skipped: AniList status not known to this version"
    assert rows(plan)["anilist:14"].note == (
        "skipped: AniList progress is outside the supported range")

    def remote(anilist_status, mal_status, times):
        a, m = _merged(anilist_status, mal_status, *times)
        return {ANILIST: a.entry, MAL: m.entry}

    cases = [
        # remote, prefer, follow_basis, default_follow (as it always was)
        ({ANILIST: item(ANILIST, 1).entry}, None,
         (ANILIST, False, "single"), (ANILIST, False, "")),
        (remote("CURRENT", "dropped", (200, 100)), None,
         (ANILIST, True, "later"),
         (ANILIST, True, "AniList: CURRENT · MyAnimeList: dropped; following AniList "
                         "(updated later)")),
        (remote("CURRENT", "dropped", (100, 100)), None,
         (MAL, True, "undecided"),
         (MAL, True, "AniList: CURRENT · MyAnimeList: dropped; following MyAnimeList "
                     "(the dates could not decide)")),
        (remote("CURRENT", "dropped", (None, 200)), None,
         (MAL, True, "undecided"),
         (MAL, True, "AniList: CURRENT · MyAnimeList: dropped; following MyAnimeList "
                     "(the dates could not decide)")),
        (remote("CURRENT", "dropped", (100, 200)), ANILIST,
         (ANILIST, True, "preferred"),
         (ANILIST, True, "AniList: CURRENT · MyAnimeList: dropped; following AniList "
                         "(chosen with --prefer)")),
        (remote("CURRENT", "reading", (1, 2)), None,
         (MAL, False, "later"), (MAL, False, "")),
    ]
    for value, prefer, basis, follow in cases:
        assert importer.follow_basis(value, prefer) == basis
        assert importer.default_follow(value, prefer) == follow
        assert basis[2] in importer.FOLLOW_BASES


def test_fetch_steps_cancel_and_refusals(make_lib, monkeypatch):
    lib = make_lib()
    before = lib.files()
    steps = []
    sessions, wired = transports(
        [anilist_viewer(), anilist_chunk((100, "CURRENT", 4, "Listed"))],
        [mal_user(), mal_page((200, "reading", 2, "Also Listed"))])
    importer.fetch_lists(lib.config, lib.state, [MAL, ANILIST], token_store=lib.store,
                         transports=wired, on_step=lambda p, s: steps.append((p, s)))
    assert steps == [(ANILIST, "account"), (ANILIST, "list"), (MAL, "account"),
                     (MAL, "list")]

    # A cancel asked at the account step: the identity is read, the list
    # is not, nothing is written.
    asked = []
    sessions, wired = transports([anilist_viewer()], [mal_user()])
    with pytest.raises(importer.Cancelled):
        importer.fetch_lists(lib.config, lib.state, [ANILIST, MAL], cancel=lambda: bool(asked),
                             token_store=lib.store, transports=wired,
                             on_step=lambda p, s: asked.append((p, s)))
    assert asked == [(ANILIST, "account")]
    assert len(sessions[ANILIST].calls) == 1 and sessions[MAL].calls == []
    assert lib.files() == before

    def refusal(providers, sessions_, **kwargs):
        _sessions, wired_ = transports(*sessions_)
        with pytest.raises(importer.FetchRefused) as refused:
            importer.fetch_lists(lib.config, lib.state, providers, token_store=lib.store,
                                 transports=wired_, **kwargs)
        assert isinstance(refused.value, TrackerError)
        return refused.value.code, str(refused.value)

    assert refusal([ANILIST], ([anilist_viewer(user_id=1)], ())) == (
        "another_account", "The stored AniList sign-in belongs to another account; "
        "connect again. Nothing was changed.")

    def switched(provider, step):
        if step == "list":  # another account is connected while the list is read
            lib.state.trackers.connect_account(ANILIST, 999, "other",
                                               connection_id="c" * 32)
    assert refusal([ANILIST], ([anilist_viewer(),
                                anilist_chunk((100, "CURRENT", 4, "Listed"))], ()),
                   on_step=switched) == (
        "connection_changed",
        "The AniList connection changed while its list was read; nothing was changed.")
    lib.state.trackers.connect_account(ANILIST, ACCOUNT_IDS[ANILIST], ACCOUNT_NAME,
                                       connection_id=CIDS[ANILIST], auth_state="ok")

    from memanga.trackers import anilist

    def unusable(self, **kwargs):
        raise ValueError("a setting the client refuses")
    with monkeypatch.context() as m:
        m.setattr(anilist.AniListClient, "viewer", unusable)
        assert refusal([ANILIST], ((), ())) == (
            "settings", "AniList could not be read with the current settings "
            "(trackers.anilist.client_id). Nothing was changed.")
    lib.state.trackers.disconnect(MAL)
    assert refusal([MAL], ((), ())) == (
        "not_connected", "MyAnimeList is not connected; connect it first.")


ADDRESSES = [
    (SOURCE, None, "mangadex.org"),
    ("https://www.MangaDex.org/title/x", None, "mangadex.org"),
    ("http://mangadex.org/title/x", None, "mangadex.org"),
    ("https://sub.mangadex.org/title/x", None, "sub.mangadex.org"),
    ("https://unsupported.invalid/x", "source_unsupported", "unsupported.invalid"),
    ("javascript:alert(1)", "source_address", None),
    ("https://u@mangadex.org/title/x", "source_address", None),
    ("https://mangadex.org:8080/title/x", "source_address", None),
    ("https://mangadex.org/a b", "source_address", None),
    ("ftp://mangadex.org/x", "source_address", None),
    ("https://mangadex..org/x", "source_address", None),
    ("https://mangadex.org/" + "x" * 2048, "source_address", None),
    (5, "source_type", None),
]


@pytest.mark.parametrize("value, code, host", ADDRESSES)
def test_the_moved_address_rule_gives_the_same_answers(value, code, host):
    from memanga.downloader import sources

    issue = sources.source_url_issue(value)
    assert (issue[0] if issue else None) == code
    assert importer.source_url_problem(value) == (issue[1] if issue else None)
    if isinstance(value, str):
        assert sources.source_host(value) == importer._source_host(value) == host
    assert sources.MAX_SOURCE_URL == 2048


def test_the_importer_uses_the_moved_rule(monkeypatch, matched):
    from memanga.downloader import sources

    _lib, plan = matched
    monkeypatch.setattr(sources, "source_url_issue",
                        lambda value: ("source_unsupported", "replaced rule"))
    monkeypatch.setattr(sources, "source_host", lambda url: "replaced.host")
    assert importer.source_url_problem(SOURCE) == "replaced rule"
    assert importer._source_host(SOURCE) == "replaced.host"
    refused = _refused(plan.set_source, "anilist:4", SOURCE)
    assert (refused.code, str(refused)) == ("source_unsupported",
                                            "row anilist:4: replaced rule")
    monkeypatch.setattr(sources, "_has_control", lambda text: True)
    assert importer.title_problem("Plain") == "the title contains control characters"


def test_the_plan_file_does_not_change_with_the_new_questions(matched):
    lib, plan = matched
    text = importer.dump_plan(plan)
    data = json.loads(text)
    assert list(data) == list(importer._TOP_KEYS)
    assert all(list(row) == list(importer._ROW_KEYS) for row in data["rows"])
    for row in plan.rows:
        plan.select_issue(row.key)
        plan.auto_download_issue(row.key)
        assert plan.row(row.key) is row
    assert plan.problem() is None
    _refused(plan.change, "anilist:4", title="Other", source_url="javascript:x")
    assert importer.dump_plan(plan) == text
    assert importer.dump_plan(importer.load_plan(text)) == text
    again = plan_for(lib, *REMOTE)
    assert importer.dump_plan(again) == text
    assert "_index" not in text and "_local" not in text
