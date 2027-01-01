"""What the Detail page shows about trackers and read progress, without a
window: the stored-state views, the progress facts and their sentences.

State only: no request, no keyring. Ids, titles and names are invented.
"""

from __future__ import annotations

import pytest

from memanga.gui import tracker_detail as td
from memanga.gui import tracker_texts as tt
from memanga.state import State
from memanga.trackers.model import ANILIST, MAL, RemoteEntry, snapshot_record

from test_trackers_sync import ACCOUNT_IDS, ACCOUNT_NAME, CIDS, FETCHED

TITLE = "Read Along"
IDS = {ANILIST: 30001, MAL: 40001}


@pytest.fixture
def state(tmp_path):
    s = State(config_dir=tmp_path)
    for provider in (ANILIST, MAL):
        s.trackers.connect_account(provider, ACCOUNT_IDS[provider], ACCOUNT_NAME,
                                   connection_id=CIDS[provider], auth_state="ok")
    return s


def entry(links=IDS, **extra):
    return {"title": TITLE, "status": "reading", "mode": "manual", "sources": [],
            "trackers": {p: {"id": i} for p, i in links.items()}, **extra}


def snap(state, provider, status, progress, total=None, media_id=None, repeating=False):
    remote = RemoteEntry(provider, media_id or IDS[provider], status, progress, total,
                         repeating, None, None)
    state.trackers.set_snapshot(TITLE, provider, snapshot_record(remote, FETCHED))


def mark(state, provider, /, **fields):
    value = {"since": "2026-11-28T10:00:00+00:00", "state": "pending", "attempts": 0}
    value.update(fields)
    state.trackers.set_pending(TITLE, provider, IDS[provider], value)


def view(state, provider, e=None):
    return dict(zip((ANILIST, MAL), td.pair_views(e or entry(), state)))[provider]


# ── the views ───────────────────────────────────────────────────────

def test_both_trackers_always_and_not_linked(state):
    views = td.pair_views(entry(links={}), state)
    assert [v.provider for v in views] == [ANILIST, MAL]
    assert all(not v.linked and v.sync is None and v.url is None for v in views)
    assert tt.pair_line(views[0]) == "AniList: not linked"


def test_not_connected(state):
    state.trackers.disconnect(MAL)
    v = view(state, MAL)
    assert v.linked and not v.connected and v.sync == td.NOT_CONNECTED
    assert tt.pair_line(v) == "MyAnimeList: linked (id 40001). MyAnimeList is not connected."
    assert tt.pair_state(v) == ""


def test_nothing_stored_and_progress_here(state):
    v = view(state, ANILIST)
    assert v.record == "none" and v.sync is None
    assert tt.pair_line(v) == "AniList: linked (id 30001). Not read from AniList yet."
    state.library.raise_read_elsewhere_upto(TITLE, 7)
    v = view(state, ANILIST)
    assert v.sync == td.AHEAD and tt.pair_state(v) == "7 here. Not sent."


@pytest.mark.parametrize("here, there, sync, words", [
    (20, 20, td.UP_TO_DATE, "Up to date."),
    (25, 20, td.AHEAD, "25 here, 20 there. Not sent."),
    (12, 20, td.BEHIND, "20 there, 12 here."),
    (None, 20, td.BEHIND, "20 there, 0 here."),
])
def test_stored_entry_states(state, here, there, sync, words):
    if here is not None:
        state.library.raise_read_elsewhere_upto(TITLE, here)
    snap(state, ANILIST, "DROPPED", there, 40)
    v = view(state, ANILIST)
    assert v.record == "snapshot" and v.sync == sync
    assert tt.pair_state(v) == words
    line = tt.pair_line(v)
    assert line.startswith(f"AniList: Dropped · chapter {there} of 40 · read from AniList on ")
    assert line.endswith(" (id 30001)")


def test_ahead_is_clamped_to_the_total(state):
    state.library.raise_read_elsewhere_upto(TITLE, 60)
    snap(state, MAL, "reading", 50, 50)
    assert view(state, MAL).sync == td.UP_TO_DATE


@pytest.mark.parametrize("fields, sync, words", [
    ({}, td.QUEUED, "Queued to send."),
    ({"state": "retrying", "attempts": 2,
      "next_attempt_at": "2026-11-28T11:30:00+00:00"}, td.RETRYING, "Trying again at "),
    ({"state": "retrying", "attempts": 2}, td.QUEUED, "Queued to send."),
    ({"state": "needs_attention", "last_error": "not_on_list"}, td.NEEDS_ATTENTION,
     "Needs attention: the series is not on your list there."),
    ({"state": "failed", "last_error": "refused"}, td.FAILED,
     "Not sent: the tracker refused the update."),
    ({"state": "failed"}, td.FAILED, "Not sent."),
])
def test_a_waiting_mark_comes_first(state, fields, sync, words):
    snap(state, ANILIST, "CURRENT", 5)
    mark(state, ANILIST, **fields)
    v = view(state, ANILIST)
    assert v.sync == sync and sync in td.WAITING
    assert tt.pair_state(v).startswith(words)


def test_damaged_record(state):
    snap(state, ANILIST, "CURRENT", 5)
    with state._locked() as data:
        data["manga"][TITLE]["tracker_sync"][ANILIST]["remote_progress"] = "lots"
    v = view(state, ANILIST)
    assert v.record == "damaged" and v.sync == td.DAMAGED
    assert tt.pair_line(v) == "AniList: linked (id 30001). The stored details cannot be read."


def test_record_of_another_id_or_connection_reads_as_nothing_stored(state):
    snap(state, ANILIST, "CURRENT", 5, media_id=39999)
    assert view(state, ANILIST).record == "none"
    snap(state, MAL, "reading", 5)
    state.trackers.disconnect(MAL)
    state.trackers.connect_account(MAL, ACCOUNT_IDS[MAL], ACCOUNT_NAME,
                                   connection_id="c" * 32, auth_state="ok")
    assert view(state, MAL).record == "none"


def test_sign_in_needed_is_said_and_no_account_fact_is_shown(state):
    state.trackers.update_account(ANILIST, auth_state="reauth_required")
    snap(state, ANILIST, "CURRENT", 5)
    v = view(state, ANILIST)
    assert tt.pair_state(v).endswith(
        "AniList needs a new sign-in. Reconnect it in Settings → Trackers.")
    for v in td.pair_views(entry(), state):
        text = repr(v) + tt.pair_line(v) + tt.pair_state(v)
        for secret in (ACCOUNT_NAME, str(ACCOUNT_IDS[ANILIST]), str(ACCOUNT_IDS[MAL]),
                       CIDS[ANILIST], CIDS[MAL]):
            assert secret not in text


@pytest.mark.parametrize("status, repeating, words", [
    ("PLANNING", False, "Planning"), ("plan_to_read", False, "Planning"),
    ("REPEATING", True, "Re-reading"), ("completed", True, "Completed · re-reading"),
    ("SOMETHING_NEW", False, "status not known to this version"),
])
def test_raw_status_in_words(state, status, repeating, words):
    provider = MAL if status.islower() else ANILIST
    snap(state, provider, status, 3, repeating=repeating)
    assert tt.pair_line(view(state, provider)).startswith(
        f"{tt.label(provider)}: {words} · chapter 3 · ")


def test_page_url_only_for_a_valid_id():
    assert td.page_url(ANILIST, 30001) == "https://anilist.co/manga/30001"
    assert td.page_url(MAL, 40001) == "https://myanimelist.net/manga/40001"
    for bad in (0, -1, True, "30001", 2 ** 31, None):
        assert td.page_url(ANILIST, bad) is None
    assert td.page_url("other", 1) is None


# ── the facts and the baseline the store then writes ────────────────

@pytest.mark.parametrize("upto, last, downloads, expected", [
    (40, None, 0, "40"),
    (None, None, 0, None),
    (40, "12", 0, None),
    (40, "55", 0, None),
    (40, None, 2, None),   # something downloaded: no start is written
])
def test_baseline_is_what_the_store_writes(state, upto, last, downloads, expected):
    state.library.mark_external(TITLE, "1")
    if upto is not None:
        state.library.raise_read_elsewhere_upto(TITLE, upto)
    for n in range(downloads):
        state.library.add_downloaded(TITLE, str(n + 1))
    if downloads:
        state.library.set_last_chapter(TITLE, None)  # "Download all" clears it
    if last is not None:
        state.library.set_last_chapter(TITLE, last)
    state.save()
    facts = td.progress_facts(entry(mode="auto"), state)
    assert facts.baseline == expected
    assert facts.downloaded == downloads and facts.upto == upto
    if expected is not None:
        assert state.library.ensure_download_baseline(TITLE) == expected
        assert td.progress_facts(entry(mode="auto"), state).baseline is None


def test_facts_of_mode_source_and_a_held_batch(state):
    assert td.progress_facts({"title": TITLE}, state).auto is True  # no mode: auto
    assert td.progress_facts(entry(), state).auto is False
    assert td.progress_facts(entry(), state).has_source is False
    with_source = entry(sources=[{"url": "https://mangapill.com/manga/1/x",
                                  "source": "mangapill.com"}])
    assert td.progress_facts(with_source, state).has_source is True
    state.set_suspicious_batch(TITLE, {"chapters": ["41", "42", "43"], "count": 3})
    assert td.progress_facts(entry(), state).held == 3


# ── the sentences ───────────────────────────────────────────────────

def facts(**changes):
    base = dict(downloaded=0, last_chapter=None, progress=None, upto=None,
                has_source=True, auto=True, baseline=None, held=None)
    base.update(changes)
    return td.ProgressFacts(**base)


@pytest.mark.parametrize("f, hint", [
    (facts(auto=False), "Manual: download chapters individually below"),
    (facts(has_source=False, baseline="40"),
     "Auto: once a source is chosen, the next check downloads chapters after 40"),
    (facts(has_source=False, last_chapter="40"),
     "Auto: once a source is chosen, the next check downloads chapters after 40"),
    (facts(has_source=False),
     "Auto: once a source is chosen, the next check downloads every chapter it finds"),
    (facts(held=6), "Auto: a first batch of 6 chapters is held back. It is accepted "
                    "from the command line, not in the app."),
    (facts(last_chapter="40"), "Auto: the next check downloads chapters after 40. A first "
                               "batch that looks too large is held back instead."),
    (facts(last_chapter="40", from_chapter="12"),
     "Auto: the next check downloads chapters from 12 on. A first batch that looks too "
     "large is held back instead."),
    (facts(has_source=False, baseline="40", from_chapter="12"),
     "Auto: once a source is chosen, the next check downloads chapters from 12 on"),
    (facts(), "Auto: the next check downloads every chapter the source lists"),
    (facts(downloaded=3, last_chapter="44"), "Auto: new chapters download after each check"),
])
def test_mode_hints(f, hint):
    assert tt.mode_hint(f) == hint
    assert tt.mode_toast(f) == (tt.MANUAL_TOAST if not f.auto else f"Mode: {hint}")


def test_source_set_sentences():
    assert tt.source_set_text(facts(auto=False)) == (
        "Source set. Nothing downloads by itself: this series is on Manual.")
    assert tt.source_set_text(facts(last_chapter="5")) == (
        "Source set. The next check downloads chapters after 5. A first batch that "
        "looks too large is held back instead.")
    assert tt.source_set_text(facts(last_chapter="5", from_chapter="3")) == (
        "Source set. The next check downloads chapters from 3 on. A first batch that "
        "looks too large is held back instead.")


def every_text():
    linked = td.PairView(ANILIST, linked=True, media_id=30001, connected=True,
                         record="snapshot", status="CURRENT", progress=5, total=12,
                         fetched_at=FETCHED, here=7, sync=td.AHEAD)
    hints = [facts(auto=False), facts(has_source=False, baseline="40"),
             facts(has_source=False), facts(held=2), facts(last_chapter="9"), facts(),
             facts(from_chapter="12"), facts(has_source=False, from_chapter="12"),
             facts(downloaded=1, last_chapter="9")]
    texts = [
        tt.LINKING, tt.UNLINKING, tt.LINK_WAITING,
        tt.NO_SOURCE_CHAPTERS, tt.MANUAL_HINT, tt.MANUAL_TOAST,
        tt.pair_line(linked), tt.pair_state(linked),
        tt.mode_not_changed("OSError"),
        tt.baseline_not_saved("OSError"),
    ]
    for p in (ANILIST, MAL):
        texts += [
            tt.link_name(p), tt.unlink_name(p), tt.link_field_name(p),
            tt.link_intro(p), tt.replace_question(TITLE, p, 7, 8),
            tt.unlink_question(TITLE, p, True), tt.unlink_question(TITLE, p, False),
            tt.link_toast(p, {"changed": True, "replaced": None}),
            tt.link_toast(p, {"changed": False, "replaced": None}),
            tt.link_toast(p, {"changed": True, "replaced": 7}),
            tt.unlink_toast(p, True), tt.unlink_toast(p, False),
            *(tt.link_failure_text(code, p, {"text": "Fixed sentence.", "owner": "Other",
                                             "error": "OSError"})
              for code in ("ref", "owner", "changed", "gone", "load_error", "files",
                           "rollback_state", "rollback_config", "busy", "internal")),
        ]
    for f in hints:
        texts += [tt.mode_hint(f), tt.mode_toast(f), tt.source_set_text(f)]
    return texts


def test_every_text_keeps_the_text_rules():
    for text in every_text():
        assert text and "memanga " not in text and "--" not in text, text
        assert "_" not in text, text
        assert "will download" not in text, text


def test_unlink_question_names_a_waiting_update_only_when_one_waits():
    waiting = tt.unlink_question(TITLE, MAL, True)
    assert waiting.endswith(" An update waiting to be sent is dropped.")
    assert "waiting" not in tt.unlink_question(TITLE, MAL, False)
