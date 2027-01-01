"""Import from the trackers through the app's tracker service, without a
window.

The test thread plays the Qt thread: it asks for a read, edits the
session it gets, and asks for Import. The providers are the engine
tests' fake at the requests boundary, guarded so that every request must
come from the tracker thread; tokens live in an in-memory keyring with
the same guard. Clocks are fakes. Ids, titles, names and tokens are
invented.
"""

from __future__ import annotations

import builtins
import contextlib
import json
import logging
import threading
import time
from datetime import datetime, timezone

import pytest
import requests
from keyring.errors import KeyringLocked

from memanga.config import Config
from memanga.gui import tracker_import as ti
from memanga.gui import tracker_import_texts as tx
from memanga.gui import tracker_service as ts
from memanga.state import State
from memanga.trackers import importer
from memanga.trackers.model import ANILIST, MAL, PROVIDERS

from test_trackers_sync import (
    ACCOUNT_IDS,
    ACCOUNT_NAME,
    ANILIST_TOKEN,
    MAL_CLIENT,
    MAL_TOKENS,
    reply,
    series,
)
from test_trackers_importer import Library, fetched, item

from .test_tracker_service import _guards  # noqa: F401  (autouse fixture)
from .test_tracker_sync_requests import home, two_ahead  # noqa: F401  (fixture)

SOURCE = "https://mangadex.org/title/abc/example"
BODY = "sentinel-provider-body"
UPDATED_LATER = 1_800_000_000  # after the fake MyAnimeList date
ROWS = 2000
# The import table's filters: what it shows and which list status.
SHOWS = ("all", "selected", "not_selected", "needs_choice", "disagree", "in_library", "skipped")
STATUSES = ("any", "reading", "plan", "on-hold", "completed", "dropped")


# ── The fake's lists, with titles, cross ids, formats and dates ─────────

def listed(h):
    """Teach the fake's list answers the titles and links given to
    ``put``; everything else is the fake's own answer."""
    fake = h.fake
    fake.extra = {}
    plain = fake._al

    def al(media_id):
        data = plain(media_id)
        extra = fake.extra.get((ANILIST, media_id), {})
        media = data["media"]
        if "title" in extra:
            media["title"] = {"userPreferred": extra["title"]}
        media["idMal"] = extra.get("mal_id")
        media["synonyms"] = list(extra.get("synonyms", ()))
        media["format"] = extra.get("fmt", "MANGA")
        data["updatedAt"] = extra.get("updated", data["updatedAt"])
        return data

    def mal_list(parts, kwargs):
        rows = []
        for provider, media_id in sorted(fake.entries):
            if provider != MAL:
                continue
            extra = fake.extra.get((MAL, media_id), {})
            node = {"id": media_id, "title": extra.get("title", f"Series {media_id}"),
                    "num_chapters": fake.entries[(MAL, media_id)]["total"] or 0}
            if "fmt" in extra:
                node["media_type"] = extra["fmt"]
            rows.append({"node": node, "list_status": fake._ls(media_id)})
        return reply({"data": rows, "paging": {}})

    fake._al = al
    fake._mal_list = mal_list
    return h


def put(h, provider, media_id, status, progress=0, *, title, total=None, **extra):
    h.fake.add(provider, media_id, status, progress, total)
    h.fake.extra[(provider, media_id)] = {"title": title, **extra}


LIBRARY = (
    series("Kept", {ANILIST: 30009}),
    {"title": "Match Me", "status": "on-hold", "mode": "manual", "sources": []},
    {"title": "Twice A", "sources": []},
    {"title": "twice-a", "sources": []},
)
READ_ALONG, GONE, FRESH, SUGGESTED = "anilist:30001", "anilist:30002", "anilist:30003", \
    "anilist:30004"
KEPT, BOTH, TWICE, ELSEWHERE = "anilist:30009", "anilist:30010+mal:40010", \
    "anilist:30011", "mal:40020"
NOVEL_A, NOVEL_B = "anilist:30030", "anilist:30031"


def lists(home):
    """Every kind of row: new reading (progress 40), dropped, progress 0,
    a suggested link, one already in the library, a merged row whose
    lists disagree, one needing a choice, two novels and one on
    MyAnimeList only."""
    h = listed(home(*LIBRARY))
    put(h, ANILIST, 30001, "CURRENT", 40, title="Read Along", total=120)
    put(h, ANILIST, 30002, "DROPPED", 10, title="Gone")
    put(h, ANILIST, 30003, "CURRENT", 0, title="Fresh Start")
    put(h, ANILIST, 30004, "CURRENT", 5, title="Match me!")
    put(h, ANILIST, 30009, "CURRENT", 7, title="Kept")
    put(h, ANILIST, 30010, "CURRENT", 3, title="Both", mal_id=40010, updated=UPDATED_LATER)
    put(h, MAL, 40010, "dropped", 3, title="Both")
    put(h, ANILIST, 30011, "CURRENT", 6, title="Twice A")
    put(h, ANILIST, 30030, "CURRENT", 1, title="Novel One", fmt="NOVEL")
    put(h, ANILIST, 30031, "CURRENT", 1, title="Novel Two", fmt="NOVEL")
    put(h, MAL, 40020, "reading", 2, title="Elsewhere Too")
    return h


@pytest.fixture
def full(home):
    return lists(home)


def now_of(h):
    return datetime.fromtimestamp(h.clock(), timezone.utc)


def read(h, providers=PROVIDERS, **options):
    rid = h.svc.import_fetch(providers)
    results = h.until(rid, ts.STEP_PLAN, **options)
    assert results[-1].step == ts.STEP_PLAN, results[-1]
    session = h.svc.import_session(rid)
    assert session is not None
    return rid, results, session


def finish(h, rid, *steps, **options):
    results = h.until(rid, ts.STEP_DONE, ts.STEP_REFUSED, *steps, **options)
    return results[-1]


class FixedWall(datetime):
    """``datetime`` with a fixed ``now()``: the stamps the state writes
    from the wall clock (``created``, ``last_updated``, ``connected_at``)
    are then the same in two homes."""

    @classmethod
    def now(cls, tz=None):
        moment = cls(2026, 11, 29, 6, 10, 0)
        return moment if tz is None else moment.replace(tzinfo=tz)


def fixed_wall(monkeypatch):
    from memanga import state as state_module
    from memanga.state_stores import library, trackers
    for module in (state_module, library, trackers):
        monkeypatch.setattr(module, "datetime", FixedWall)


def views(session):
    return {key: session.view(key) for key in session.keys()}


@contextlib.contextmanager
def no_engine_import():
    """Fails when this (the Qt) thread runs an import of the engine, the
    accounts, the token store or sync."""
    seen = []
    real = builtins.__import__
    engine = ("importer", "sync", "accounts", "tokens")

    def guarded(name, globals=None, locals=None, fromlist=(), level=0):
        if threading.current_thread() is threading.main_thread():
            names = [name] + [f"{name}.{f}" for f in (fromlist or ())]
            if any(n.rsplit(".", 1)[-1] in engine for n in names):
                seen.append(names)
        return real(name, globals, locals, fromlist, level)
    builtins.__import__ = guarded
    try:
        yield seen
    finally:
        builtins.__import__ = real
    assert seen == []


# ── The read ────────────────────────────────────────────────────────────

def test_the_read_runs_on_the_tracker_thread_and_stores_nothing(full):
    before = full.files()
    rid, results, session = read(full)
    steps = [(r.step, r.data.get("provider"), r.data.get("step")) for r in results]
    assert steps == [(ts.STEP_READING, ANILIST, "account"),
                     (ts.STEP_READING, ANILIST, "list"),
                     (ts.STEP_READING, MAL, "account"),
                     (ts.STEP_READING, MAL, "list"),
                     (ts.STEP_PLAN, None, None)]
    plan = results[-1].data
    assert tuple(plan) == ts._PLAN_KEYS
    assert plan["providers"] == [ANILIST, MAL] and plan["truncated"] == []
    assert plan["read_at"] == "2026-11-29T03:10:00+00:00"
    assert sum(plan["counts"].values()) == session.size == 10
    assert {t for t, _d in full.events} == {ts.EVENT_REQUEST}
    assert all(d == {"request": rid} for _t, d in full.events)
    assert full.files() == before
    assert full.fake.writes() == []
    full.assert_threads()


def test_the_default_session_has_no_source_and_no_auto_download(full):
    _rid, results, session = read(full)
    found = views(session)
    assert all(v.source_url is None and v.auto_download is False for v in found.values())
    assert all(v.auto != ti.AUTO_ON for v in found.values())
    engine = session._plan.totals()
    assert session.totals() == results[-1].data["totals"] == {
        "add": engine.add, "link": engine.link, "auto_download": 0,
        "refresh": engine.refresh}
    assert {k: v.match for k, v in found.items()} == {
        READ_ALONG: "new", GONE: "new", FRESH: "new", SUGGESTED: "suggested",
        KEPT: "linked", BOTH: "new", TWICE: "needs_choice", NOVEL_A: "new",
        NOVEL_B: "new", ELSEWHERE: "new"}
    both = found[BOTH]
    assert (both.conflict, both.follow, both.follow_basis) == (True, ANILIST, "later")
    assert found[NOVEL_A].novel is True and found[NOVEL_A].select is False
    suggested = found[SUGGESTED]
    assert (suggested.link_to, suggested.title, suggested.here) == (
        "Match Me", "Match Me", None)
    assert [v.index for v in found.values()] == list(range(10))


# ── Edits ───────────────────────────────────────────────────────────────

def _only(before, after, key):
    return {k for k in after if after[k] != before[k]} <= {key}


def test_each_edit_changes_its_row_and_only_ever_switches_auto_download_off(full):
    _rid, _results, session = read(full)
    with no_engine_import():
        before = views(session)
        result = session.set_source(READ_ALONG, SOURCE)
        assert (result.ok, result.changed, result.auto_off) == (True, (READ_ALONG,), False)
        assert _only(before, views(session), READ_ALONG)
        assert session.view(READ_ALONG).source_host == "mangadex.org"
        assert session.view(READ_ALONG).auto == ti.AUTO_OFF
        assert session.set_auto_download(READ_ALONG, True).ok
        assert session.view(READ_ALONG).auto == ti.AUTO_ON

        # 1. Unselecting, and selecting again: it stays off.
        result = session.set_selected(READ_ALONG, False)
        assert (result.ok, result.auto_off) == (True, True)
        assert session.view(READ_ALONG).auto_download is False
        assert session.view(READ_ALONG).auto == ti.AUTO_BLOCKED
        assert session.view(READ_ALONG).auto_issue == "auto_not_selected"
        result = session.set_selected(READ_ALONG, True)
        assert (result.ok, result.auto_off) == (True, False)
        assert session.view(READ_ALONG).auto_download is False
        # The user's own untick is not the session's switch.
        assert session.set_auto_download(READ_ALONG, True).ok
        result = session.set_auto_download(READ_ALONG, False)
        assert (result.ok, result.auto_off, result.changed) == (True, False, (READ_ALONG,))

        # 2. Removing the source.
        session.set_auto_download(READ_ALONG, True)
        result = session.set_source(READ_ALONG, None)
        assert (result.ok, result.auto_off) == (True, True)
        assert session.view(READ_ALONG).auto_issue == "auto_no_source"

        # 3. Linking: the source goes too.
        assert session.set_title(TWICE, "Twice A, New").ok
        assert session.set_selected(TWICE, True).ok
        assert session.set_source(TWICE, SOURCE).ok
        assert session.set_auto_download(TWICE, True).ok
        before = views(session)
        result = session.set_link(TWICE, "twice-a")
        assert (result.ok, result.auto_off) == (True, True)
        assert _only(before, views(session), TWICE)
        linked = session.view(TWICE)
        assert (linked.link_to, linked.source_url, linked.auto_download, linked.links) == (
            "twice-a", None, False, True)
        assert linked.auto == ti.AUTO_ABSENT and linked.here is None

        # 4. Following the tracker that says dropped.
        assert session.set_source(BOTH, SOURCE).ok
        assert session.set_auto_download(BOTH, True).ok
        result = session.set_follow(BOTH, MAL)
        assert (result.ok, result.auto_off) == (True, True)
        both = session.view(BOTH)
        assert (both.follow, both.follow_basis, both.status, both.auto) == (
            MAL, ti.BASIS_CHOSEN, "plan", ti.AUTO_MANUAL_ONLY)
        result = session.set_follow(BOTH, ANILIST)
        assert (result.ok, result.auto_off) == (True, False)
        assert session.view(BOTH).auto_download is False  # never back on

        # A rule over the whole plan: nothing changes, and the row is named.
        before = views(session)
        result = session.set_title(FRESH, "Match Me")
        assert (result.ok, result.code, result.key) == (False, "title_taken", FRESH)
        assert views(session) == before
        assert session.set_title(NOVEL_A, "Read Along").ok  # not selected: allowed
        result = session.set_selected(NOVEL_A, True)
        assert (result.ok, result.code, result.key) == (False, "title_twice", NOVEL_A)
        assert views(session) == {**before, NOVEL_A: session.view(NOVEL_A)}
        assert session.view(NOVEL_A).select is False
        assert session.check() is None
        assert session.edited is True


def test_a_dropped_row_has_no_auto_download_and_the_rules_have_their_codes(full):
    _rid, _results, session = read(full)
    for key in (GONE, FRESH):
        assert session.set_source(key, SOURCE).ok
    gone = session.view(GONE)
    assert (gone.dropped, gone.status, gone.auto) == (True, "plan", ti.AUTO_MANUAL_ONLY)
    result = session.set_auto_download(GONE, True)
    assert (result.ok, result.code) == (False, "auto_not_reading")
    assert session.view(GONE) == gone
    fresh = session.view(FRESH)
    assert (fresh.auto, fresh.auto_issue) == (ti.AUTO_BLOCKED, "auto_no_progress")
    assert session.set_auto_download(FRESH, True).code == "auto_no_progress"
    read_along = session.view(READ_ALONG)
    assert (read_along.auto, read_along.auto_issue) == (ti.AUTO_BLOCKED, "auto_no_source")
    assert session.set_auto_download(READ_ALONG, True).code == "auto_no_source"
    assert session.view(SUGGESTED).auto == ti.AUTO_ABSENT
    assert session.view(KEPT).auto == ti.AUTO_ABSENT


def test_bulk_selection_counts_refusals_and_changes_only_the_selection(full):
    _rid, _results, session = read(full)
    assert session.set_source(READ_ALONG, SOURCE).ok
    assert session.set_auto_download(READ_ALONG, True).ok
    before = views(session)
    result = session.select_many(session.keys(), True)
    assert result.ok is True
    # Linked and needing a choice are refused; the novels are selected.
    assert result.refused == 2
    assert set(result.changed) == {NOVEL_A, NOVEL_B}
    after = views(session)
    for key in session.keys():
        for name in ("source_url", "title", "link_to", "follow", "auto_download"):
            assert getattr(after[key], name) == getattr(before[key], name), (key, name)
    result = session.unselect_all()
    assert (result.ok, result.auto_off) == (True, True)
    assert all(not v.select and not v.auto_download for v in views(session).values())

    # A rule over the whole plan undoes the whole call.
    assert session.set_title(NOVEL_A, "Same Name").ok
    assert session.set_title(NOVEL_B, "Same Name").ok
    result = session.select_many([READ_ALONG, NOVEL_A, NOVEL_B], True)
    assert (result.ok, result.code, result.key) == (False, "title_twice", NOVEL_B)
    assert not any(session.view(k).select for k in (READ_ALONG, NOVEL_A, NOVEL_B))


# ── Import equals the CLI path ──────────────────────────────────────────

def _edits(session):
    assert session.set_source(READ_ALONG, SOURCE).ok
    assert session.set_auto_download(READ_ALONG, True).ok
    assert session.set_title(TWICE, "Twice A, New").ok
    assert session.set_selected(TWICE, True).ok
    assert session.set_follow(BOTH, MAL).ok


def test_import_equals_the_cli_apply_and_writes_what_the_rules_say(home, monkeypatch):
    fixed_wall(monkeypatch)
    app, cli = lists(home), lists(home)
    for h in (app, cli):  # the series to be linked has a state of its own
        h.state.set_last_chapter("Match Me", "1")
        h.state.library.raise_read_elsewhere_upto("Match Me", 2)
        h.state.save()
    assert app.files() == cli.files()
    before = {e["title"]: dict(e) for e in app.config.get("manga")}
    state_before = app.state.get_manga_state("Match Me")
    assert state_before["last_chapter"] == "1"
    rid, _results, session = read(app)
    _edits(session)
    cli_rid, _results, cli_session = read(cli)
    _edits(cli_session)
    text = importer.dump_plan(cli_session._plan)
    assert cli.svc.cancel(cli_rid) is True
    cli.idle()
    importer.apply_plan(importer.load_plan(text), cli.config, cli.state, now_of(cli))

    assert app.svc.import_apply(rid) is True
    done = finish(app, rid)
    assert done.step == ts.STEP_DONE, done
    assert app.config.get("manga") == cli.config.get("manga")
    assert app.state.get("manga") == cli.state.get("manga")
    assert app.state.get("trackers") == cli.state.get("trackers")
    on_disk = Config(config_dir=app.root).get("manga")
    assert on_disk == app.config.get("manga")

    entries = {e["title"]: e for e in app.config.get("manga")}
    opted = entries["Read Along"]
    assert (opted["mode"], opted["status"]) == ("auto", "reading")
    assert opted["sources"] == [{"url": SOURCE, "source": "mangadex.org"}]
    state = State(config_dir=app.root)
    assert state.get_last_chapter("Read Along") == "40"
    assert state.library.get_read_elsewhere_upto("Read Along") == 40
    assert state.get_downloaded_chapters("Read Along") == []
    for title in ("Fresh Start", "Gone", "Elsewhere Too", "Twice A, New"):
        entry = entries[title]
        assert (entry["sources"], entry["mode"]) == ([], "manual"), title
        assert state.get_last_chapter(title) is None, title
    assert entries["Gone"]["status"] == "plan"
    assert entries["Both"]["status"] == "plan"  # follows MyAnimeList: dropped
    linked = dict(entries["Match Me"])
    assert linked.pop("trackers") == {"anilist": {"id": 30004}}
    assert linked == before["Match Me"]
    state_after = state.get_manga_state("Match Me")
    assert set(state_after.pop("tracker_sync")) == {ANILIST}
    assert state_after == state_before
    assert done.data == {
        "added": done.data["added"], "linked": ["Match Me"], "refreshed": 1,
        "auto_download": [{"title": "Read Along", "after": "40"}],
        "ahead": done.data["ahead"], "config_saved": True, "state_saved": True}
    assert set(done.data["added"]) == {"Read Along", "Gone", "Fresh Start", "Both",
                                       "Twice A, New", "Elsewhere Too"}


# ── Nothing is sent, marked, checked or downloaded ──────────────────────

def test_import_sends_marks_checks_and_downloads_nothing(full, monkeypatch):
    from memanga import downloader
    from memanga.gui.workers import BackgroundWorker

    called = []
    for name in ("check_updates", "download_chapter", "count_chapters"):
        monkeypatch.setattr(BackgroundWorker, name,
                            lambda *a, _n=name, **k: called.append(_n))
    for name in ("check_for_updates", "download_chapter"):
        monkeypatch.setattr(downloader, name, lambda *a, _n=name, **k: called.append(_n))
    queued = []
    real_enqueue = full.svc._enqueue

    def enqueue(kind, *args, **kwargs):
        queued.append(kind)
        return real_enqueue(kind, *args, **kwargs)
    monkeypatch.setattr(full.svc, "_enqueue", enqueue)

    rid, _results, session = read(full)
    _edits(session)
    assert full.svc.import_apply(rid) is True
    assert finish(full, rid).step == ts.STEP_DONE
    full.idle()
    assert queued == [ts.IMPORT_FETCH, ts.IMPORT_APPLY]
    assert called == []
    assert full.fake.writes() == []
    assert all(c.method in ("GET", "POST") for c in full.fake.calls)
    assert all("mutation" not in json.dumps(c.kwargs.get("json") or {})
               for c in full.fake.calls)
    assert '"pending"' not in (full.root / "state.json").read_text(encoding="utf-8")
    updates = [d for t, d in full.pump() if t == "library_updated"]
    assert updates == [{"action": "tracker_import"}]
    assert full.svc._jobs == type(full.svc._jobs)()
    full.assert_threads()


# ── Refusals and failures ───────────────────────────────────────────────

@pytest.mark.parametrize("change, code", [
    ("library", "library"), ("connection", "connection"), ("age", "expired")])
def test_a_refused_import_changes_nothing_and_keeps_the_request(full, change, code):
    rid, _results, session = read(full)
    if change == "library":
        full.config.set("manga", full.config.get("manga") + [
            {"title": "Added Later", "sources": []}])
    elif change == "connection":
        full.state.trackers.connect_account(MAL, 999, "other", connection_id="c" * 32)
    else:
        full.clock.now += 24 * 3600 + 1
    before = full.files()  # a new connection is saved at once; Import adds nothing
    assert full.svc.import_apply(rid) is True
    refused = finish(full, rid)
    assert (refused.step, refused.code, refused.data) == (ts.STEP_REFUSED, code,
                                                          {"key": None})
    assert full.files() == before
    assert tx.import_refusal_needs_read(refused.code) is True
    assert full.svc.import_session(rid) is session and session.frozen is False
    assert full.svc.cancel(rid) is True


def test_a_refusal_an_edit_cures_lets_import_run_again(full):
    rid, _results, session = read(full)
    before = full.files()
    # Only a plan changed outside the session can hold this; the session's
    # own edits never leave a rule over the whole plan broken.
    session._plan.set_title(FRESH, "Read Along")
    assert full.svc.import_apply(rid) is True
    refused = finish(full, rid)
    assert (refused.step, refused.code, refused.data) == (
        ts.STEP_REFUSED, "title_twice", {"key": FRESH})
    assert tx.import_refusal_needs_read(refused.code) is False  # an edit cures it
    assert tx.refused_import_text(refused.code) == (
        "Two new series would get the same title or download folder.")
    assert full.files() == before
    assert full.svc.import_apply(rid) is True  # again, before an edit: refused again
    assert finish(full, rid).code == "title_twice"
    assert session.set_title(FRESH, "Fresh Start, Again").ok
    assert full.svc.import_apply(rid) is True
    assert finish(full, rid).step == ts.STEP_DONE
    assert "Fresh Start, Again" in [e["title"] for e in full.config.get("manga")]


def _save_failing(monkeypatch, cls, error, *, after_writing=False):
    real = cls.save

    def save(self):
        if after_writing:
            real(self)
        raise error
    monkeypatch.setattr(cls, "save", save)


@pytest.mark.parametrize("cls, after_writing", [
    (State, False), (Config, False), (Config, True)],
    ids=["state", "between", "config-after-write"])
def test_a_failed_import_puts_both_files_back_and_ends(full, monkeypatch, cls,
                                                        after_writing):
    rid, _results, session = read(full)
    _edits(session)
    before = full.files()
    _save_failing(monkeypatch, cls, OSError("No space left on device"),
                  after_writing=after_writing)
    assert full.svc.import_apply(rid) is True
    failed = finish(full, rid)
    assert (failed.step, failed.code, failed.data) == (ts.STEP_FAILED, ts.INTERNAL,
                                                       {"error": "OSError"})
    assert full.files() == before
    assert full.svc.import_session(rid) is None
    assert tx.failed_import_text(failed.code, failed.data) == (
        "The import did not finish (OSError). Nothing was changed.")


@pytest.mark.parametrize("failing, code", [
    ("state.json", ts.ROLLBACK_STATE), ("config.yaml", ts.ROLLBACK_CONFIG)])
def test_a_failed_write_back_is_its_own_code(full, monkeypatch, failing, code):
    rid, _results, session = read(full)
    _edits(session)
    real_put_back = importer._put_back

    def put_back(path, original):
        if path.name == failing:
            raise OSError("read-only file system")
        real_put_back(path, original)
    _save_failing(monkeypatch, Config, OSError("No space left on device"),
                  after_writing=True)
    monkeypatch.setattr(importer, "_put_back", put_back)
    assert full.svc.import_apply(rid) is True
    failed = finish(full, rid)
    assert (failed.step, failed.code) == (ts.STEP_FAILED, code)
    assert full.svc.import_session(rid) is None


# ── Cancel, one action at a time, the queue, shutdown ───────────────────

def test_cancel_in_a_read_in_review_and_while_import_runs(full, monkeypatch):
    before = full.files()
    full.fake.gate.clear()
    full.fake.started.clear()
    rid = full.svc.import_fetch(PROVIDERS)
    assert full.fake.started.wait(5)
    assert full.svc.cancel(rid) is True
    full.fake.gate.set()
    full.idle()
    assert {c.provider for c in full.fake.calls} == {ANILIST}  # MyAnimeList not read
    assert full.svc.take(rid) == [] and full.svc.import_session(rid) is None
    assert full.files() == before

    rid, _results, session = read(full)
    assert full.svc.cancel(rid) is True
    assert full.svc.import_session(rid) is None and full.svc.import_apply(rid) is False
    assert full.files() == before

    rid, _results, session = read(full)
    _edits(session)
    entered, release = threading.Event(), threading.Event()
    real = State.save

    def slow_save(self):
        entered.set()
        assert release.wait(10)
        real(self)
    monkeypatch.setattr(State, "save", slow_save)
    assert full.svc.import_apply(rid) is True
    assert entered.wait(5)
    assert full.svc.cancel(rid) is False
    assert session.set_selected(FRESH, False).code == ti.BUSY
    assert session.select_many([FRESH], False).code == ti.BUSY
    release.set()
    assert finish(full, rid).step == ts.STEP_DONE  # still posted
    full.assert_threads()


def test_one_tracker_action_at_a_time_with_an_import(full):
    svc = full.svc
    # An import while a MyAnimeList sign-in waits for its pasted address.
    sign_in = svc.begin_mal(listen=False)
    full.until(sign_in, ts.STEP_STARTED)
    [refused] = full.until(svc.import_fetch(PROVIDERS))
    assert refused.code == ts.BUSY
    svc.cancel(sign_in)
    full.idle()
    svc._signin_thread.join(5)

    # An import while a connect checks with the provider.
    full.fake.gate.clear()
    full.fake.started.clear()
    connect = svc.connect_anilist(ANILIST_TOKEN)
    assert full.fake.started.wait(5)
    [refused] = full.until(svc.import_fetch(PROVIDERS))
    assert refused.code == ts.BUSY
    svc.cancel(connect)
    full.fake.gate.set()
    full.idle()

    # An import while a disconnect runs.
    full.keyring.gate.clear()
    full.keyring.started.clear()
    gone = svc.disconnect(MAL)
    assert full.keyring.started.wait(5)
    [refused] = full.until(svc.import_fetch(PROVIDERS))
    assert refused.code == ts.BUSY
    full.keyring.gate.set()
    full.until(gone, ts.STEP_DISCONNECTED)
    full.idle()

    # An import while a sync request is open.
    sync_rid = svc.sync_preview()
    full.until(sync_rid, ts.STEP_PREVIEW)
    assert svc._active is not None  # "Kept" is to be raised: the sync stays open
    [refused] = full.until(svc.import_fetch([ANILIST]))
    assert refused.code == ts.BUSY
    svc.cancel(sync_rid)
    full.idle()

    # During an import: a second import, a sync, a sign-in, a connect, a
    # disconnect.
    rid, _results, _session = read(full, [ANILIST])
    for other in (svc.import_fetch([ANILIST]), svc.sync_preview(),
                  svc.begin_mal(listen=False), svc.connect_anilist(ANILIST_TOKEN),
                  svc.disconnect(ANILIST)):
        [refused] = full.until(other)
        assert refused.code == ts.BUSY
    svc.cancel(rid)

    # An import while the service is paused.
    assert svc.pause() is True
    [refused] = full.until(svc.import_fetch([ANILIST]))
    assert refused.code == ts.BUSY
    svc.resume()
    full.assert_threads()


@pytest.mark.parametrize("end", ["cancel", "done"])
def test_no_automatic_job_runs_while_an_import_request_is_open(full, end):
    rid, _results, session = read(full)
    calls = len(full.fake.calls)
    full.state.mark_chapter_read("Kept", "8")
    assert full.svc.chapter_finished("Kept", ["8"]) is True
    assert full.svc.request_drain("timer") is True
    status = full.svc.request_status()
    [answer] = full.until(status, ts.STEP_STATUS)  # a status job still runs
    assert answer.step == ts.STEP_STATUS
    time.sleep(0.3)
    assert len(full.fake.calls) == calls
    assert {job[0] for job in full.svc._jobs} == {ts.FINISH, ts.DRAIN_ALL}
    if end == "cancel":
        assert full.svc.cancel(rid) is True
    else:
        assert full.svc.import_apply(rid) is True
        assert finish(full, rid).step == ts.STEP_DONE
    full.idle()
    assert full.svc._jobs == type(full.svc._jobs)()
    assert full.fake.writes(ANILIST)  # the held drain ran after the request


def test_a_read_ends_a_running_drain_between_series(home):
    h = listed(two_ahead(home))
    for title in ("First", "Second"):
        h.mark(title, ANILIST)
    h.fake.gate.clear()
    assert h.svc.request_drain("timer")
    assert h.fake.started.wait(5)
    rid = h.svc.import_fetch([ANILIST])
    h.fake.gate.set()
    h.until(rid, ts.STEP_PLAN)
    [drained] = h.finished()
    outcomes = {p["title"]: p["outcome"] for p in drained["pairs"]}
    assert outcomes == {"First": "sent", "Second": "waiting"}
    mark = h.pending("Second", ANILIST)
    assert (mark["state"], mark["attempts"]) == ("pending", 0)
    assert h.fake.max_active == 1
    h.svc.cancel(rid)
    h.assert_threads()


def test_shutdown_during_a_read_returns_within_the_grace(full):
    full.fake.gate.clear()
    full.fake.started.clear()
    rid = full.svc.import_fetch(PROVIDERS)
    assert full.fake.started.wait(5)
    full.pump()
    seen = len(full.events)
    start = time.monotonic()
    assert full.svc.shutdown(0.5) is False  # a request is on the wire
    assert time.monotonic() - start < 1.5
    full.fake.gate.set()
    full.svc._thread.join(5)
    assert full.svc.take(rid) == []
    assert len(full.pump()) == seen


# ── Failures by cause, and no secret anywhere ───────────────────────────

def _refused(*_args):
    raise KeyringLocked("sentinel-backend-words")


FAILURES = {
    "not_connected": lambda h: h.state.trackers.disconnect(ANILIST),
    "sign_in": lambda h: h.fake.script(ANILIST, "viewer", reply(
        {"errors": [{"message": "Invalid token", "status": 400}], "data": None}, 400)),
    "another_account": lambda h: h.fake.users.update({ANILIST: 1}),
    "try_later": lambda h: h.fake.script(ANILIST, "viewer",
                                         reply({}, 429, {"Retry-After": "86400"})),
    "unreachable": lambda h: h.fake.script(ANILIST, "viewer",
                                           requests.ConnectionError("offline")),
    "store_unread": lambda h: setattr(h.keyring, "get_password", _refused),
    "request_failed": lambda h: h.fake.script(ANILIST, "viewer", reply(
        {"errors": [{"message": BODY, "status": 400}], "data": None}, 400)),
}


@pytest.mark.parametrize("code", sorted(FAILURES))
def test_every_read_failure_has_its_code(full, code):
    before = full.files()
    FAILURES[code](full)
    rid = full.svc.import_fetch([ANILIST])
    failed = finish(full, rid, ts.STEP_FAILED)
    assert (failed.step, failed.code) == (ts.STEP_FAILED, code)
    assert set(failed.data) == {"provider", "error"}
    assert failed.data["provider"] == ANILIST
    assert failed.data["error"].isidentifier()
    assert full.svc.import_session(rid) is None
    text = tx.fetch_failed_text(failed.code, failed.data)
    assert "AniList" in text and BODY not in text
    if code != "sign_in":  # a rejected sign-in marks the connection (upkeep)
        assert full.files()["config.yaml"] == before["config.yaml"]
    full.idle()
    assert full.svc._active is None


def test_a_plan_that_cannot_be_made_blames_no_tracker(full, monkeypatch):
    before = full.files()

    def broken(*args, **kwargs):
        raise RuntimeError("sentinel-engine-words")
    monkeypatch.setattr(ti, "make_session", broken)
    rid = full.svc.import_fetch(PROVIDERS)
    results = full.until(rid, ts.STEP_FAILED)
    failed = results[-1]
    assert [r.step for r in results][:-1] == [ts.STEP_READING] * 4  # both lists read
    assert (failed.step, failed.code, failed.data) == (
        ts.STEP_FAILED, ts.INTERNAL, {"provider": None, "error": "RuntimeError"})
    assert "sentinel-engine-words" not in json.dumps([r.data for r in results])
    assert tx.fetch_failed_text(failed.code, failed.data) == (
        "The read did not finish (RuntimeError). Nothing was changed.")
    assert full.svc.import_session(rid) is None
    assert full.files() == before
    full.idle()
    assert full.svc._active is None


def test_no_secret_or_account_detail_in_events_logs_results_or_views(full, caplog):
    full.config.set("trackers.mal.client_id", MAL_CLIENT)
    with caplog.at_level(logging.DEBUG):
        FAILURES["request_failed"](full)
        failed = finish(full, full.svc.import_fetch([ANILIST]), ts.STEP_FAILED)
        rid, results, session = read(full)
        _edits(session)
        assert full.svc.import_apply(rid) is True
        results.append(finish(full, rid))
        full.idle()
    results.append(failed)
    text = json.dumps([full.events, [r.data for r in results]], default=str)
    reprs = " ".join(repr(r) for r in results) + repr(full.svc) + repr(session)
    rid2, _results, session2 = read(full)
    shown = [session2.view(key) for key in session2.keys()]
    words = " ".join(repr(v) for v in shown) + " ".join(
        tx.cell_sentence(c, v) for v in shown for c in range(6))
    full.svc.cancel(rid2)
    for sentinel in (ANILIST_TOKEN, MAL_TOKENS.access, MAL_TOKENS.refresh, ACCOUNT_NAME,
                     str(ACCOUNT_IDS[ANILIST]), str(ACCOUNT_IDS[MAL]), MAL_CLIENT, BODY):
        assert sentinel not in text, sentinel
        assert sentinel not in caplog.text, sentinel
        assert sentinel not in reprs, sentinel
        assert sentinel not in words, sentinel
    full.assert_threads()


# ── The texts ───────────────────────────────────────────────────────────

def view(**changes):
    base = dict(
        key="anilist:1", index=0, title="Read Along", titles=("Read Along",), novel=False,
        lists=((ANILIST, "CURRENT", False, 40, 120, None),), match="new", skip=None,
        candidates=(), conflict=False, follow=ANILIST, follow_basis="single",
        status="reading", dropped=False, progress=40, select=True, select_issue=None,
        creates=True, links=False, link_to=None, here=None, source_url=None,
        source_host=None, can_source=True, auto_download=False, auto="blocked",
        auto_issue="auto_no_source")
    base.update(changes)
    return ti.RowView(**base)


TWO_LISTS = ((ANILIST, "CURRENT", False, 40, 120, None), (MAL, "dropped", False, 40, 0, None))


def test_every_text_of_the_import():
    assert tx.result_text(view()) == "New series · Reading"
    for status, words in (("plan", "Plan to read"), ("on-hold", "Paused"),
                          ("completed", "Completed")):
        assert tx.result_text(view(status=status)) == f"New series · {words}"
    dropped = view(status="plan", dropped=True, auto="manual_only", auto_issue=None,
                   lists=((ANILIST, "DROPPED", False, 10, None, None),))
    assert tx.result_text(dropped) == "New series · Plan to read (dropped on AniList)"
    link = view(match="suggested", link_to="Match Me", links=True, creates=False,
                here=5, auto="absent", auto_issue="auto_not_selected")
    assert tx.result_text(link) == "Links to ‘Match Me’ · AniList: 40 · here: 5"
    assert tx.result_text(view(match="suggested", link_to="Match Me", here=40)) == (
        "Links to ‘Match Me’")
    assert tx.result_text(view(match="needs_choice", select=False,
                               select_issue="unresolved")) == (
        "Needs your choice: link it, or add it under another title")
    assert tx.result_text(view(match="title_in_use", select=False,
                               select_issue="unresolved")) == (
        "Title already in use: rename it or link it")
    assert tx.result_text(view(match="linked", title="Kept", select=False)) == (
        "Already in the library as ‘Kept’")
    assert tx.result_text(view(match="skipped", skip="status_unknown")) == (
        "Skipped: AniList status is not known to this version")
    assert tx.result_text(view(match="skipped", skip="progress_range")) == (
        "Skipped: progress on AniList is outside the supported range")
    assert tx.result_text(view(match="skipped", skip="no_title", lists=())) == (
        "Skipped: no usable title")
    for basis, words in (("later", "updated later"),
                         ("undecided", "the dates could not decide"),
                         ("chosen", "your choice")):
        assert tx.result_text(view(conflict=True, follow_basis=basis, lists=TWO_LISTS)) == (
            f"New series · Reading · Lists disagree; following AniList ({words})")

    assert tx.AUTO_ISSUES == {
        "auto_not_selected": "Import this row first.",
        "auto_no_source": "Choose a source first.",
        "auto_no_progress": "Needs progress of at least 1 on the tracker. Import it as "
                            "manual and switch later.",
        "auto_not_reading": "Only for a series you are reading.",
    }
    assert tx.dropped_text(dropped) == (
        "Dropped on AniList: imported as Plan to read, manual only.")
    assert tx.auto_on_text(40, "mangadex.org") == (
        "The next library check downloads chapters after 40 from mangadex.org. A first "
        "batch that looks too large is held back instead.")
    assert tx.AUTO_OFF_TEXT == "Auto-download was turned off for this row."
    refusals = {
        "unresolved": "Choose a series to link to, or a title that is not in use.",
        "link_needed": "Choose a series to link to, or a title that is not in use.",
        "title_empty": "The title is empty.",
        "title_long": "The title is longer than 200 characters.",
        "title_control": "The title contains characters that cannot be used.",
        "title_taken": "That title is already in the library.",
        "title_twice": "Two new series would get the same title or download folder.",
        "source_address": "That is not a plain http(s) address.",
        "source_unsupported": "That address is not on a supported source.",
        "entry_linked": "That tracker entry is already linked to another series.",
        "entry_twice": "That tracker entry is in two rows.",
    }
    for code, text in refusals.items():
        assert tx.edit_refusal_text(code) == text
    assert tx.edit_refusal_text("series_linked", MAL) == (
        "That series is already linked on MyAnimeList; an import never replaces a link.")
    assert tx.edit_refusal_text("series_twice", ANILIST) == (
        "Two rows would link the same series on AniList.")
    assert tx.refused_import_text("expired") == (
        "This read is more than 24 hours old. Nothing was changed. Read the lists again.")
    assert tx.refused_import_text("connection") == (
        "A tracker connection changed since the read. Nothing was changed. Read the "
        "lists again.")
    assert tx.refused_import_text("library") == (
        "The library changed since the read. Nothing was changed. Read the lists again.")
    for code in ("load_error", "files"):
        assert tx.refused_import_text(code) == (
            "The library files could not be read. Nothing was changed.")
    assert tx.failed_import_text("rollback_state", {}) == (
        "The import failed and the tracker details could not be put back. The library "
        "was not changed. Run the import again.")
    assert tx.failed_import_text("rollback_config", {}) == (
        "The import failed and the library file could not be put back as it was. Check "
        "the library before going on.")
    assert tx.failed_import_text("internal", {"error": "RuntimeError"}) == (
        "The import did not finish (RuntimeError). Nothing was changed.")
    fetch = {
        "not_connected": "AniList is not connected.",
        "sign_in": "AniList needs a new sign-in. Reconnect it in Settings → Trackers.",
        "another_account": "The stored AniList sign-in belongs to another account. "
                           "Reconnect it in Settings → Trackers. Nothing was changed.",
        "settings": "AniList cannot be used with the saved client ID.",
        "try_later": "AniList asked MeManga to wait. Try again later.",
        "unreachable": "AniList could not be reached. Nothing was changed.",
        "store_unread": "The saved AniList sign-in could not be read. Unlock the system "
                        "keyring, then try again. Nothing was changed.",
        "request_failed": "AniList could not be read (Permanent). Nothing was changed.",
        "connection_changed": "The AniList connection changed while its list was read. "
                              "Nothing was changed.",
    }
    for code, text in fetch.items():
        assert tx.fetch_failed_text(code, {"provider": ANILIST, "error": "Permanent"}) == text
    assert tx.truncated_text(ANILIST, 1000) == (
        "AniList returned 1000 entries and may have left out the least recently updated "
        "ones.")
    assert tx.totals_text({"add": 3, "link": 1, "auto_download": 1, "refresh": 2,
                           "refresh_series": 2}) == (
        "Add 3 · link 1 · auto-download 1 · 2 already in the library.")
    assert tx.lists_text(view(lists=TWO_LISTS)) == (
        "AniList: Reading · 40 of 120; MyAnimeList: Dropped · 40")

    # No sentence holds a command, a row key or an engine code.
    every = [
        *(tx.result_text(v) for v in (view(), dropped, link)),
        *tx.AUTO_ISSUES.values(), tx.AUTO_OFF_TEXT, tx.dropped_text(dropped),
        *(tx.edit_refusal_text(c, ANILIST) for c in importer.ISSUE_CODES + ("busy",)),
        *(tx.refused_import_text(c) for c in importer.ISSUE_CODES),
        *(tx.failed_import_text(c, {"error": "OSError"})
          for c in ("rollback_state", "rollback_config", "internal")),
        *(tx.fetch_failed_text(c, {"provider": MAL, "error": "OSError"})
          for c in list(fetch) + ["busy", "internal"]),
        *(tx.cell_sentence(c, v) for v in (view(), dropped, link) for c in range(6)),
    ]
    for text in every:
        assert text and "memanga " not in text and "row anilist" not in text
        assert "row mal" not in text and "--" not in text
        assert "_" not in text, text  # no code such as auto_no_source


def test_every_engine_code_has_exactly_one_kind_of_sentence():
    edit = set(tx._EDIT_REFUSALS)
    link = set(tx._LINK_REFUSALS)
    import_only = set(tx._REFUSED_IMPORT)
    # Codes no front end offers: each gets the one plain sentence.
    not_offered = {"follow", "fixed", "link_candidate", "title_type", "title_not_used",
                   "source_type", "source_not_used", "field", "status_unknown"}
    groups = (edit, link, not_offered, import_only)
    for code in importer.ISSUE_CODES:
        assert sum(code in group for group in groups) == 1, code
    assert set().union(*groups) == set(importer.ISSUE_CODES)

    # An Import refused for a reason no edit cures, or with no known code.
    for code in (*sorted(not_offered), "internal", None, "a-code-from-later"):
        assert tx.refused_import_text(code) == (
            "The import was refused. Nothing was changed. Read the lists again.")
        assert tx.import_refusal_needs_read(code) is True
    for code in (*sorted(not_offered), ti.NO_ROW, None, "a-code-from-later"):
        assert tx.edit_refusal_text(code) == "That change cannot be made to this row."
    # One code of each group.
    assert tx.import_refusal_needs_read("title_taken") is False
    assert tx.import_refusal_needs_read("series_twice") is False
    assert tx.import_refusal_needs_read("follow") is True
    assert tx.import_refusal_needs_read("library") is True

    # The link sentences without a tracker: the refusal carries none.
    for provider in (None, "kitsu"):
        assert tx.edit_refusal_text("series_linked", provider) == (
            "That series already has a link on one of this row's trackers; an import "
            "never replaces a link.")
        assert tx.edit_refusal_text("series_twice", provider) == (
            "Two rows would link the same series on one tracker.")
    every = [tx.edit_refusal_text(c, p) for c in importer.ISSUE_CODES + (ti.NO_ROW, ti.BUSY)
             for p in (None, ANILIST)]
    every += [tx.refused_import_text(c, p) for c in importer.ISSUE_CODES + ("internal",)
              for p in (None, MAL)]
    assert not any("The tracker" in text for text in every)


# ── What was chosen away from the defaults ──────────────────────────────

NO_CHANGES = {"selected": 0, "unselected": 0, "renamed": 0, "linked": 0, "follow": 0,
              "sources": 0, "auto_download": 0}


def test_changes_count_each_kind_of_choice_and_undo_returns_to_zero(full):
    _rid, _results, session = read(full)
    assert session.changes() == NO_CHANGES
    cases = [
        ("selected", lambda: session.set_selected(NOVEL_A, True),
         lambda: session.set_selected(NOVEL_A, False)),
        ("unselected", lambda: session.set_selected(FRESH, False),
         lambda: session.set_selected(FRESH, True)),
        ("renamed", lambda: session.set_title(TWICE, "Twice A, New"),
         lambda: session.set_title(TWICE, "Twice A")),
        ("linked", lambda: session.set_link(TWICE, "twice-a"),
         lambda: session.set_link(TWICE, None)),
        ("follow", lambda: session.set_follow(BOTH, MAL),
         lambda: session.set_follow(BOTH, ANILIST)),
        ("sources", lambda: session.set_source(READ_ALONG, SOURCE),
         lambda: session.set_source(READ_ALONG, None)),
    ]
    for kind, edit, undo in cases:
        assert edit().ok, kind
        assert session.changes() == {**NO_CHANGES, kind: 1}, kind
        assert undo().ok, kind
        assert session.changes() == NO_CHANGES, kind
    assert session.set_source(READ_ALONG, SOURCE).ok
    assert session.set_auto_download(READ_ALONG, True).ok
    assert session.changes() == {**NO_CHANGES, "sources": 1, "auto_download": 1}
    assert session.set_auto_download(READ_ALONG, False).ok
    assert session.set_source(READ_ALONG, None).ok
    # A row that creates nothing is not counted for its source.
    assert session.set_source(NOVEL_A, SOURCE).ok  # not selected: creates nothing
    assert session.changes() == NO_CHANGES
    assert session.set_selected(NOVEL_A, True).ok
    assert session.changes() == {**NO_CHANGES, "selected": 1, "sources": 1}


def test_every_dialog_text_keeps_the_text_rules():
    risk = tx.AUTO_RISK_TEXT
    assert "held back" in risk and "Notifications" in risk and "command line" in risk
    some = {"selected": 2, "auto_download": 1, "needs_choice": 3, "rows": 9}
    every = [
        tx.START_TEXT, tx.READING_HINT,
        tx.BULK_UNDONE_TEXT, tx.MOVED_TEXT, tx.LINK_NOTE,
        tx.DISCARD_TEXT, risk, tx.CONFIRM_NOTHING_SENT, tx.IMPORTING_TEXT,
        tx.NOT_STARTED_TEXT, tx.EMPTY_TEXT, tx.NO_SOURCE_NOTE, tx.RESULT_NOTHING_SENT,
        tx.NO_SOURCES_TEXT, tx.OFFLINE_TEXT,
        tx.STOPPED_TEXT,
        *(tx.reading_text(p, s) for p in PROVIDERS for s in ("account", "list")),
        tx.showing_text(3, 9), tx.hidden_text(some),
        *(tx.bulk_text(4, r, on) for r in (0, 1, 3) for on in (True, False)),
        *(tx.follow_choice(p, s, later) for p, s in ((ANILIST, "CURRENT"), (MAL, "dropped"))
          for later in (True, False)),
        tx.changes_text(NO_CHANGES),
        tx.changes_text({**NO_CHANGES, "sources": 1, "auto_download": 1, "renamed": 2}),
        tx.changes_text({**NO_CHANGES, "linked": 1, "follow": 1, "selected": 1,
                         "unselected": 1}),
        tx.auto_heading(2), tx.auto_line("Read Along", 40, "mangadex.org"),
        tx.refresh_only_text(3), tx.refresh_only_text(1),
        tx.result_summary({"added": ["A"], "linked": [], "auto_download": [],
                           "refreshed": 2}, 1),
        tx.changes_text({**NO_CHANGES, "renamed": 1}, creates=False),
        tx.AUTO_HELD_NOTE, tx.AUTO_RESULT_NOTE, tx.auto_on_text(40, "mangadex.org"),
        tx.KEPT, tx.LINKED_NOTE,
        tx.added_line("Read Along", "reading", 40), tx.added_line("Gone", "plan", None),
        tx.auto_result_line("Read Along", "40"), tx.ahead_text(2), tx.more_line(5),
        tx.search_progress(3, 9, 12, 1, 4),
        *(words for words, _c, _d in tx.SORT_CHOICES),
        *tx.SHOW_WORDS.values(), *tx.STATUS_WORDS.values(),
    ]
    for text in every:
        assert text and "memanga " not in text and "row anilist" not in text
        assert "row mal" not in text and "--" not in text
        assert "_" not in text, text
    assert tx.changes_text(NO_CHANGES) == (
        "Every new series is added without a source, as manual.")
    assert tx.changes_text({**NO_CHANGES, "sources": 1, "auto_download": 1}) == (
        "Your choices: source chosen for 1 · auto-download on for 1.")
    assert tx.changes_text({**NO_CHANGES, "renamed": 2}) == (
        "Your choices: renamed 2. Every new series is added without a source, as manual.")
    assert tx.search_progress(3, 9, 12, 1) == "3 of 9 sources · 12 results · 1 failed"
    assert tx.capped(range(203)) == list(range(200)) + ["and 3 more"]
    assert set(tx.SHOW_WORDS) == set(SHOWS) and set(tx.STATUS_WORDS) == set(STATUSES)


def big_library(root, n=ROWS):
    """A library and lists giving ``n`` rows of every kind: in the
    library, skipped, dropped, novels, needing a choice, suggested links,
    merged rows whose lists disagree, pairs of new rows sharing a title,
    and new reading rows (some at progress 0)."""
    manga, items = [], []
    for i in range(n):
        media_id = 100_000 + i
        kind = i % 50
        if kind == 0:
            manga.append({"title": f"Linked {i}", "sources": [],
                          "trackers": {"anilist": {"id": media_id}}})
            items.append(item(ANILIST, media_id, titles=(f"Linked {i}",)))
        elif kind == 1:
            items.append(item(ANILIST, media_id, "HIATUS", titles=(f"Odd {i}",)))
        elif kind == 2:
            items.append(item(ANILIST, media_id, "DROPPED", 10, titles=(f"Gone {i}",)))
        elif kind == 3:
            items.append(item(ANILIST, media_id, "CURRENT", 4, fmt="NOVEL",
                              titles=(f"Novel {i}",)))
        elif kind == 4:
            manga += [{"title": f"Pair {i}", "sources": []},
                      {"title": f"pair-{i}", "sources": []}]
            items.append(item(ANILIST, media_id, titles=(f"Pair {i}",)))
        elif kind == 5:
            manga.append({"title": f"Match {i}", "sources": []})
            items.append(item(ANILIST, media_id, "CURRENT", 7, titles=(f"Match {i}!",)))
        elif kind == 6:
            items.append(item(ANILIST, media_id, "CURRENT", 9, titles=(f"Both {i}",),
                              mal_id=media_id, updated_at=200))
            items.append(item(MAL, media_id, "dropped", 9, titles=(f"Both {i}",),
                              updated_at=100))
        elif i % 200 in (7, 8):
            items.append(item(ANILIST, media_id, "CURRENT", 3, titles=(f"Twin {i // 200}",)))
        else:
            items.append(item(ANILIST, media_id, "CURRENT", i % 30,
                              titles=(f"Series {i:04d}",)))
    lib = Library(root, manga)
    return lib, fetched(*items)


def test_import_of_2000_rows_is_measured(home, tmp_path, monkeypatch, capsys):
    lib, lists_read = big_library(tmp_path / "lists")
    h = home(*lib.config.get("manga"))
    monkeypatch.setattr(importer, "fetch_lists", lambda *a, **k: lists_read)
    rid, _results, session = read(h, timeout=120)
    assert session.size == 2000
    assert session.select_many(session.keys(), True).ok
    expected = session.totals()
    before = h.files()
    start = time.monotonic()
    assert h.svc.import_apply(rid) is True
    done = finish(h, rid, timeout=120)
    elapsed = time.monotonic() - start
    with capsys.disabled():
        print(f"\nP2 import of 2,000 rows ({expected['add']} added, "
              f"{expected['link']} linked): {elapsed:.2f} s (ceiling 120 s)")
    assert done.step == ts.STEP_DONE
    assert len(done.data["added"]) == expected["add"]
    assert len(done.data["linked"]) == expected["link"]
    assert done.data["refreshed"] == expected["refresh"]
    assert done.data["config_saved"] is True and done.data["state_saved"] is True
    after = h.files()
    assert after["config.yaml"] != before["config.yaml"]
    assert after["state.json"] != before["state.json"]
    assert elapsed < 120


def test_a_flush_during_an_import_waits_and_then_ends(full, monkeypatch):
    """The app's case at lock level: the Import holds the state lock; a
    flush on another thread waits for it and goes on when the Import ends.
    The thread that ends the hold (this test's) is not the waiting one."""
    rid, _results, session = read(full)
    _edits(session)
    entered, release = threading.Event(), threading.Event()
    real = State.save

    def held_save(self):
        if threading.current_thread().name == ts.THREAD_NAME and not release.is_set():
            entered.set()
            assert release.wait(10)
        real(self)
    monkeypatch.setattr(State, "save", held_save)
    assert full.svc.import_apply(rid) is True
    assert entered.wait(5)
    flushed = threading.Event()

    def flush():
        full.state.flush()
        flushed.set()
    flusher = threading.Thread(target=flush, name="flush-during-import", daemon=True)
    flusher.start()
    time.sleep(0.2)
    assert flusher.is_alive() and not flushed.is_set()  # waits for the Import
    release.set()
    flusher.join(5)
    assert not flusher.is_alive() and flushed.is_set()  # ends with it
    done = finish(full, rid)
    assert done.step == ts.STEP_DONE
    on_disk = State(config_dir=full.root)
    assert on_disk.get_last_chapter("Read Along") == "40"
    titles = [m["title"] for m in Config(config_dir=full.root).get("manga")]
    assert "Read Along" in titles and "Twice A, New" in titles
    assert full.state._dirty is False
    full.idle()
    assert not any(t.name == "flush-during-import" for t in threading.enumerate())



# ── Series, not tracker entries ─────────────────────────────────────────

def test_already_in_the_library_counts_series_not_entries(home):
    """A series linked on both trackers is two linked rows (one per tracker
    entry) and one series. The engine and the service count entries; the
    app's words count series."""
    h = listed(home(series("Both Lists", {ANILIST: 30060, MAL: 40060}),
                    series("One List", {ANILIST: 30061})))
    put(h, ANILIST, 30060, "CURRENT", 3, title="Both Lists")
    put(h, MAL, 40060, "reading", 3, title="Both Lists")
    put(h, ANILIST, 30061, "CURRENT", 2, title="One List")
    rid, _results, session = read(h)
    assert [row.match for row in session._plan.rows] == ["linked"] * 3
    assert session.totals()["refresh"] == 3 == session._plan.totals().refresh
    assert session.refreshed_series() == 2
    assert h.svc.import_apply(rid) is True
    done = finish(h, rid)
    assert done.step == ts.STEP_DONE
    assert done.data["refreshed"] == 3  # the engine's count is unchanged


def test_the_counts_and_auto_download_texts_say_what_they_count():
    assert tx.totals_text({"add": 0, "link": 0, "auto_download": 0, "refresh": 10,
                           "refresh_series": 5}) == (
        "Add 0 · link 0 · auto-download 0 · 5 already in the library.")
    assert tx.refresh_only_text(5) == (
        "Nothing is added or linked. The stored tracker details of 5 series are "
        "refreshed.")
    assert tx.refresh_only_text(1) == (
        "Nothing is added or linked. The stored tracker details of 1 series is "
        "refreshed.")
    summary = tx.result_summary({"added": [], "linked": [], "auto_download": [],
                                 "refreshed": 10}, 5)
    assert summary == (
        "Added 0 · linked 0 · auto-download on for 0 · 5 already in the library "
        "refreshed.")
    assert "10" not in summary
    assert tx.showing_text(1, 10) == "Showing 1 of 10 rows."
    assert tx.showing_text(1, 1) == "Showing 1 of 1 row."
    assert tx.changes_text(NO_CHANGES, creates=False) == ""
    assert tx.changes_text(NO_CHANGES, creates=True) == tx.NO_SOURCE_DEFAULT
    assert tx.AUTO_RISK_TEXT == (
        "Nothing is downloaded now. At the next library check MeManga downloads "
        "every chapter after that number that the source lists. A check runs when "
        "you start one, and by itself when MeManga starts or comes back online if "
        "automatic checks are on. If the source numbers its chapters differently "
        "from the tracker, more chapters than you expect count as new. A first "
        "batch that looks too large is held back and reported in Notifications "
        "instead; a held batch is accepted from the command line, not in the app.")
    assert tx.AUTO_RISK_TEXT.endswith(tx.AUTO_HELD_NOTE)
    on = tx.auto_on_text(5, "mangapill.com")
    for text in (on, tx.auto_result_line("Frieren", "5"), tx.AUTO_RESULT_NOTE):
        assert "will download" not in text
    assert "held back" in on and "held back" in tx.AUTO_RESULT_NOTE
    assert tx.auto_result_line("Frieren", "5") == "Frieren: auto-download on, chapters after 5"
