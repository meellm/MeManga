"""Reading a chapter online in the reader: a chapter with no saved
copy opens at the first page the ``read_online`` seam gives and takes the
others as they arrive (asked for from the saved place's page on), a saved
copy always wins, stale answers and left
chapters let their folder go, a failed or broken off open says why and R
opens it again, reading is recorded as for a
saved chapter (never as a download), neighbours include online chapters,
"Download this chapter" and the end hint."""

from __future__ import annotations

import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from memanga.gui.quick.reader.layout import Anchor
from memanga.gui.quick.reader.online import READS_ONLINE, OnlineReading
from memanga.gui.quick.reader.position import Saved
from memanga.gui.quick.reader.session import FAILED, OPEN, OPENING, ReaderSession
from memanga.gui.quick.seams.read_online import OFFLINE
from quick_fakes import FakeReadOnline
from memanga.gui.quick.viewmodels import reader_online, reader_values
from memanga.gui.quick.viewmodels.reader_values import ONLINE_RETRY, values

from ..conftest import FakeWorker
from ..test_reader_chapters_vm import LTR, _opened, _reader
from ..test_reader_vm import FakeSession
from .page_fakes import pages
from .page_files import write_pages
from .test_session import (MANGA, TITLE, FakeEvents, _source, _with_services,  # noqa: F401
                           library, make_session, quick_open)

ONLINE_MANGA = dict(MANGA, url="https://mangadex.org/title/test-manga", source="mangadex.org")


def _listed(state, *numbers):
    state.set_available_chapters(TITLE, [
        {"number": n, "title": "", "source": "mangadex.org", "source_url": "",
         "url": f"https://mangadex.org/chapter/{n}"} for n in numbers])


@pytest.fixture
def online(tmp_path, state, qapp):
    """A fake seam answering with a three-page folder; chapters 4 and 5
    are listed and not on disk; deferred releases wait in ``later``."""
    folder = tmp_path / "online" / "1"
    write_pages(folder, 3)
    _listed(state, "1", "2", "3", "4", "5")
    seam = FakeReadOnline(folder)
    later = []
    return SimpleNamespace(seam=seam, folder=folder, later=later)


def _run_later(online):
    pending, online.later[:] = list(online.later), []
    for fn in pending:
        fn()


def _session(make_session, online):
    return make_session(read_online=online.seam, online_defer=online.later.append)


def _states(session):
    seen = []
    session.changed.connect(lambda: seen.append(session.state))
    return seen


def test_a_chapter_without_a_copy_opens_online(make_session, online, quick_open):
    session = _session(make_session, online)
    seen = _states(session)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert seen[0] == OPENING and seen[-1] == OPEN
    assert session.state == OPEN and len(session.pages) == 3
    assert session.online is True and session.online_source == "mangadex.org"
    assert session.artifact_path == online.folder
    assert online.seam.opens == [(TITLE, "4")]


def test_the_opening_notice_counts_the_pages_as_they_arrive(make_session, online,
                                                             quick_open):
    online.seam.hold = True
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert session.state == OPENING and session.loading is None
    session.notice = True  # its timer ran
    assert values(session)["messageText"] == "Opening chapter…"
    online.seam.progress(1, 2, 14)
    assert session.loading == (2, 14)
    assert values(session)["messageText"] == "Loading page 2 of 14…"
    online.seam.release_pending()
    assert session.state == OPEN and len(session.pages) == 3


@pytest.mark.parametrize("up", [True, False])
def test_with_the_setting_off_it_ends_not_downloaded(make_session, online, quick_open, up):
    online.seam.on, online.seam.up = False, up
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert session.state == FAILED and session.online is False
    assert session.failure.startswith("Could not load chapter 4 images.")
    assert online.seam.opens == []


def test_offline_it_says_so_until_the_network_is_back(make_session, online, quick_open):
    online.seam.up = False
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert (session.state, session.failure) == (FAILED, OFFLINE)
    assert session.retry() is True
    assert (session.state, session.failure) == (FAILED, OFFLINE)
    assert values(session)["messageText"] == f"{OFFLINE}\n\n{ONLINE_RETRY}"
    online.seam.up = True
    assert session.retry() is True
    assert session.state == OPEN and len(session.pages) == 3


def test_offline_a_chapter_without_an_address_ends_not_downloaded(make_session, state, online,
                                                                  quick_open):
    state.set_available_chapters(TITLE, [{"number": "4", "title": "", "source": "", "url": ""}])
    online.seam.up = False
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert session.failure.startswith("Could not load chapter 4 images.")


def test_a_saved_copy_wins(make_session, library, online, quick_open):
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "1", entering=False)
    assert session.state == OPEN and session.online is False
    assert session.artifact_path == library.files["1"]
    assert online.seam.opens == []


def test_a_stale_answer_is_let_go(make_session, online, quick_open):
    online.seam.hold = True
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert session.state == OPENING
    session.open(ONLINE_MANGA, TITLE, "1", entering=False)
    assert online.seam.cancelled == [1]
    online.seam.release_pending()
    assert session.state == OPEN and session.chapter == "1" and session.online is False
    assert online.seam.released == []  # after the window dropped its pages
    _run_later(online)
    assert online.seam.released == [online.folder]


def test_leaving_lets_the_folder_go(make_session, online, quick_open):
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    session.leave()
    assert session.online is False
    _run_later(online)
    assert online.seam.released == [online.folder]


def test_leaving_cancels_a_pending_open(make_session, online, quick_open):
    online.seam.hold = True
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    session.leave()
    assert online.seam.cancelled == [1]
    online.seam.release_pending()  # the late answer opens nothing
    assert session.state != OPEN
    _run_later(online)
    assert online.seam.released == [online.folder]


def test_shutdown_lets_the_folder_go_at_once(make_session, online, quick_open):
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    session.shutdown()
    assert online.seam.released == [online.folder]
    assert online.later == []


def test_a_failed_open_says_why_and_r_opens_again(make_session, online, quick_open):
    online.seam.fail_text = "The source did not answer."
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert session.state == FAILED and session.failure == "The source did not answer."
    shown = values(session)
    assert shown["messageText"] == f"The source did not answer.\n\n{ONLINE_RETRY}"
    online.seam.fail_text = ""
    assert session.retry() is True
    assert session.state == OPEN and session.online is True
    assert len(online.seam.opens) == 2
    assert session.retry() is False  # only a failed online open


def test_an_empty_answer_says_so(make_session, online, tmp_path, quick_open):
    online.seam.folder = tmp_path / "empty"
    online.seam.folder.mkdir()
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert session.state == FAILED
    assert session.failure == "This chapter could not be opened online."


def test_reading_is_recorded_never_as_a_download(library, state, config, online, quick_open):
    config.set("reader.remove_after_read", True)
    assert config.reader_remove_after_read is True
    events = FakeEvents()
    session = ReaderSession(_with_services(library, events=events), read_online=online.seam,
                            online_defer=online.later.append)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    _source(session)
    session.save_position()
    record = state.get_reader_position(TITLE, "4")
    assert (record["page_index"], record["page_count"]) == (1, 3)
    assert session.mark_read() is True
    assert state.is_chapter_read(TITLE, "4")
    assert state.get_reader_position(TITLE, "4") is None
    assert events.published == [("chapter_read", {"title": TITLE, "chapter": "4"})]
    assert not state.is_chapter_downloaded(TITLE, "4")
    assert session.removals.pending is None and session.removals.queue == []
    session.shutdown()
    assert not state.is_chapter_downloaded(TITLE, "4")


def test_neighbours_include_online_chapters(make_session, state, online, quick_open):
    for chapter in ("1", "2", "3"):
        state.add_downloaded_chapter(TITLE, chapter)
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "3", entering=False)
    assert session.neighbour(+1) == "4"
    assert session.reads_online("4") is True and session.reads_online("2") is False
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert (session.neighbour(-1), session.neighbour(+1)) == ("3", "5")
    online.seam.on = False
    session.open(ONLINE_MANGA, TITLE, "3", entering=False)
    assert session.neighbour(+1) is None and session.reads_online("4") is False


def test_a_downloaded_chapter_whose_file_is_gone_says_so(make_session, state, online,
                                                         quick_open):
    # Recorded as downloaded, its file deleted: the missing-file message,
    # never an online open (that is for chapters never downloaded).
    state.add_downloaded_chapter(TITLE, "4")
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert session.state == FAILED and session.online is False
    assert session.failure.startswith("Could not load chapter 4 images.")
    assert online.seam.opens == []
    assert session.reads_online("4") is False
    # A listed chapter never downloaded still reads online.
    session.open(ONLINE_MANGA, TITLE, "5", entering=False)
    assert session.online is True and online.seam.opens == [(TITLE, "5")]


def test_a_downloaded_neighbour_whose_file_is_gone_is_no_online_chapter(
        make_session, state, online, quick_open):
    for chapter in ("3", "4"):
        state.add_downloaded_chapter(TITLE, chapter)
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "3", entering=False)
    assert session.neighbour(+1) == "4"
    assert session.reads_online("4") is False
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert session.state == FAILED and online.seam.opens == []


def test_no_seam_reads_nothing_online(make_session, state, online, quick_open):
    state.add_downloaded_chapter(TITLE, "3")
    session = make_session()
    session.open(ONLINE_MANGA, TITLE, "3", entering=False)
    assert session.neighbour(+1) is None and session.reads_online("4") is False
    assert session.read_online is None
    assert OnlineReading().readable(state, ONLINE_MANGA, TITLE, set()) == []


# ── pages as they arrive ────────────────────────────────────────────

TEXT = "The source did not answer."


def _opening(make_session, online, chapter="4"):
    """A session whose online open is held; the pages it says arrived and
    the texts it settled with."""
    online.seam.hold = True
    session = _session(make_session, online)
    arrived, settled = [], []
    session.page_arrived.connect(arrived.append)
    session.pages_settled.connect(settled.append)
    session.open(ONLINE_MANGA, TITLE, chapter, entering=False)
    return session, arrived, settled


def _give(online, index, total=3):
    online.seam.give_page(index, total, online.folder / f"{index + 1:03d}.jpg", 200, 300)


def test_the_first_page_opens_the_chapter(make_session, online, quick_open):
    session, arrived, settled = _opening(make_session, online)
    seen = _states(session)
    assert session.state == OPENING and session.pages == []
    _give(online, 1)
    assert session.state == OPEN and seen == [OPEN] and session.notice is False
    assert len(session.pages) == 3 and session.pending == {0, 2}
    page = session.pages[1]
    assert (page.source, page.width, page.height) == (online.folder / "002.jpg", 200, 300)
    assert (session.pages[0].width, session.pages[0].height) == (0, 0)
    assert session.artifact_path == online.folder and arrived == []
    online.seam.release_pending()
    assert arrived == [0, 2] and settled == [""] and seen == [OPEN]
    assert session.pending == set() and session.never_arrived == set()
    assert [p.source.name for p in session.pages] == ["001.jpg", "002.jpg", "003.jpg"]


def test_the_saved_place_is_read_at_the_first_page(make_session, online, state, quick_open):
    state.set_reader_position(TITLE, "4", mode="continuous", page_index=2, page_offset=0.5,
                              page_count=3)
    session, _arrived, _settled = _opening(make_session, online)
    _give(online, 0)
    assert (session.saved.anchor.page, session.saved.anchor.offset) == (2, 0.5)


@pytest.mark.parametrize("record, first", [
    (None, 0),
    ({"mode": "continuous", "page_index": 21, "page_offset": 0.25, "page_count": 52}, 21),
    ({"mode": "single", "page_index": 20, "page_count": 52}, 20),
    ({"mode": "continuous", "scroll_ratio": 0.4}, 0),  # an older record: a ratio only
    ({"mode": "continuous", "page_index": "21"}, 0),
], ids=["none", "strip", "paged", "ratio-only", "not-a-number"])
def test_the_open_asks_for_the_saved_page_first(make_session, online, state, monkeypatch,
                                                 quick_open, record, first):
    monkeypatch.setattr(state, "get_reader_position", lambda title, chapter: record)
    session, _arrived, _settled = _opening(make_session, online)
    assert online.seam.firsts == [first]
    _give(online, 0, total=52)
    assert session.state == OPEN and len(session.pages) == 52


@pytest.mark.parametrize("index", [-3, 52, 99])
def test_a_place_outside_the_chapter_opens_at_its_start(make_session, online, state,
                                                        monkeypatch, quick_open, index):
    record = {"mode": "continuous", "page_index": index, "page_count": 52}
    monkeypatch.setattr(state, "get_reader_position", lambda title, chapter: record)
    session, _arrived, _settled = _opening(make_session, online)
    assert online.seam.firsts[-1] in (0, index)  # the engine takes it as page order
    _give(online, 0, total=52)
    assert session.state == OPEN
    assert session.saved is None or session.saved.anchor.page == 0


def test_the_saved_page_arriving_first_opens_the_chapter_there(make_session, online, state,
                                                               quick_open):
    state.set_reader_position(TITLE, "4", mode="continuous", page_index=21, page_offset=0.25,
                              page_count=52)
    session, arrived, _settled = _opening(make_session, online)
    assert online.seam.firsts == [21]
    _give(online, 21, total=52)
    assert session.state == OPEN and len(session.pages) == 52
    assert len(session.pending) == 51 and 21 not in session.pending
    assert (session.saved.anchor.page, session.saved.anchor.offset) == (21, 0.25)
    _give(online, 22, total=52)
    _give(online, 20, total=52)
    assert arrived == [22, 20]
    assert session.pages[20].source == online.folder / "021.jpg"
    assert session.saved.anchor.page == 21


def test_pages_of_a_chapter_left_change_nothing(make_session, online, quick_open):
    session, arrived, settled = _opening(make_session, online)
    _give(online, 0)
    token, page, ended = online.seam._last
    session.open(ONLINE_MANGA, TITLE, "1", entering=False)
    before = list(session.pages)
    page(token, 1, 3, online.folder / "002.jpg", 200, 300)
    ended(token, TEXT)
    assert session.pages == before and arrived == [] and settled == []
    assert session.pending == set() and session.never_arrived == set()


def test_leaving_while_pages_arrive_cancels_and_lets_the_folder_go(make_session, online,
                                                                   quick_open):
    session, _arrived, _settled = _opening(make_session, online)
    _give(online, 0)
    session.leave()
    assert online.seam.cancelled == [1] and session.pending == set()
    _run_later(online)
    assert online.seam.released == [online.folder]


def test_a_chapter_that_breaks_off_keeps_its_pages(make_session, online, quick_open):
    session, _arrived, settled = _opening(make_session, online)
    _give(online, 0)
    online.seam.end(TEXT)
    assert session.state == OPEN and len(session.pages) == 3
    assert session.never_arrived == {1, 2} and session.pending == set()
    assert settled == [TEXT] and online.seam.released == []


def test_r_opens_a_broken_off_chapter_again_at_its_place(make_session, online, state,
                                                         quick_open):
    session, _arrived, _settled = _opening(make_session, online)
    _give(online, 0)
    assert session.retry() is False  # its pages are still to come
    online.seam.end(TEXT)
    _source(session)
    online.seam.up = False
    assert session.retry() is False and session.state == OPEN  # it keeps what it has
    assert len(session.pages) == 3 and session.never_arrived == {1, 2}
    online.seam.up = True
    assert session.retry() is True
    assert session.state == OPENING and session.never_arrived == set()
    assert online.seam.opens == [(TITLE, "4")] * 2
    assert state.get_reader_position(TITLE, "4")["page_index"] == 1
    assert online.seam.firsts == [0, 1]  # fetched from its place
    online.seam.release_pending()
    assert session.state == OPEN and session.saved.anchor.page == 1


AT_PAGE_3 = (Anchor(2, 0.5), 2000.0, 2000.0, False)


def _read_and_broken_off(make_session, online, state, place):
    """Chapter 4 broke off after its first page and was marked read (no
    place is saved); the window is at ``place``."""
    session, _arrived, _settled = _opening(make_session, online)
    _give(online, 0)
    online.seam.end(TEXT)
    assert session.mark_read() is True
    assert state.get_reader_position(TITLE, "4") is None
    _source(session, place)
    return session


def test_r_opens_a_broken_off_chapter_read_in_this_visit_again_at_its_place(
        make_session, online, state, quick_open):
    session = _read_and_broken_off(make_session, online, state, AT_PAGE_3)
    assert session.retry() is True
    assert online.seam.firsts == [0, 2]  # fetched from where the window is
    assert state.get_reader_position(TITLE, "4") is None  # still no bookmark
    _give(online, 2)
    assert session.state == OPEN and session.saved == Saved(anchor=Anchor(2, 0.5))
    # The place was kept for that open only.
    session.position_source = None
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert online.seam.firsts[-1] == 0
    _give(online, 0)
    assert session.state == OPEN and session.saved is None


def test_a_retry_that_cannot_open_holds_no_place(make_session, online, state, quick_open):
    session, _arrived, _settled = _opening(make_session, online)
    _give(online, 0)
    _source(session, AT_PAGE_3)
    assert session.retry() is False  # its pages are still to come
    online.seam.end(TEXT)
    assert session.mark_read() is True
    online.seam.up = False
    assert session.retry() is False  # it cannot be read online now
    online.seam.up = True
    session.open(ONLINE_MANGA, TITLE, "5", entering=False)
    assert online.seam.firsts == [0, 0]  # the next chapter from its start
    _give(online, 0)
    assert session.chapter == "5" and session.state == OPEN and session.saved is None


def _retry_fails(session, online):
    online.seam.fail_text = TEXT
    assert session.retry() is True
    online.seam.release_pending()
    assert session.state == FAILED
    online.seam.fail_text = ""


def test_r_after_a_retry_that_failed_keeps_the_place(make_session, online, state,
                                                     quick_open):
    session = _read_and_broken_off(make_session, online, state, AT_PAGE_3)
    _retry_fails(session, online)
    assert session.retry() is True
    assert online.seam.firsts == [0, 2, 2]
    _give(online, 2)
    assert session.state == OPEN and session.saved == Saved(anchor=Anchor(2, 0.5))


def test_another_chapter_after_a_failed_retry_opens_at_its_start(make_session, online, state,
                                                                  quick_open):
    session = _read_and_broken_off(make_session, online, state, AT_PAGE_3)
    _retry_fails(session, online)
    session.open(ONLINE_MANGA, TITLE, "5", entering=False)
    assert online.seam.firsts == [0, 2, 0]
    _give(online, 0)
    assert session.chapter == "5" and session.state == OPEN and session.saved is None


def test_r_at_the_start_of_a_read_chapter_opens_at_the_start(make_session, online, state,
                                                             quick_open):
    session = _read_and_broken_off(make_session, online, state,
                                   (Anchor(0, 0.0), 0.0, 2000.0, False))
    assert session.retry() is True
    assert online.seam.firsts == [0, 0]
    _give(online, 0)
    assert session.state == OPEN and session.saved is None


def test_nothing_is_read_while_pages_are_to_come(make_session, online, state, quick_open):
    session, _arrived, _settled = _opening(make_session, online)
    _give(online, 0)
    assert session.mark_read() is False and not state.is_chapter_read(TITLE, "4")
    online.seam.release_pending()
    assert session.mark_read() is True and state.is_chapter_read(TITLE, "4")


# ── the same, in OnlineReading ──────────────────────────────────────


def _reading(online):
    """OnlineReading over the held fake; everything it is told, in order."""
    online.seam.hold = True
    reading = OnlineReading(online.seam, defer=online.later.append)
    told = []

    def start():
        reading.start(ONLINE_MANGA, {"number": "4"},
                      lambda folder: told.append(("done", folder)),
                      lambda text: told.append(("failed", text)),
                      page=lambda *page: told.append(("page", *page)),
                      ended=lambda text: told.append(("ended", text)))

    start()
    return reading, told, start


def test_the_folder_is_the_reader_s_from_the_first_page(online):
    reading, told, _start = _reading(online)
    assert reading.folder is None
    page = online.folder / "page_000.png"
    online.seam.give_page(0, 3, page, 20, 30)
    assert told == [("page", 0, 3, page, 20, 30)]
    assert reading.folder == online.folder
    online.seam.release_pending()
    assert [what[0] for what in told[1:]] == ["page", "page", "done"]
    assert told[-1] == ("done", online.folder)
    reading.let_go(now=True)
    assert online.seam.released == [online.folder] and reading.folder is None


def test_the_folder_stays_for_a_chapter_that_breaks_off(online):
    reading, told, _start = _reading(online)
    online.seam.give_page(0, 3, online.folder / "page_000.png")
    online.seam.end("The source did not answer.")
    assert told[1:] == [("ended", "The source did not answer.")]
    assert reading.folder == online.folder and online.seam.released == []
    reading.cancel()  # it was over: nothing to cancel
    assert online.seam.cancelled == []


def test_a_cancelled_request_forwards_nothing(online):
    reading, told, _start = _reading(online)
    reading.cancel()
    online.seam.give_page(0, 3, online.folder / "page_000.png")
    online.seam.end("The source did not answer.")
    assert told == [] and reading.folder is None


def test_a_replaced_request_forwards_nothing(online):
    reading, told, start = _reading(online)
    first = online.seam._last
    start()
    assert online.seam.cancelled == [1]
    token, page, ended = first
    page(token, 0, 3, online.folder / "page_000.png", 20, 30)
    ended(token, "The source did not answer.")
    assert told == [] and reading.folder is None
    online.seam.give_page(1, 3, online.folder / "page_001.png")
    assert [what[:2] for what in told] == [("page", 1)]


def test_a_caller_without_pages_asks_for_none(online):
    online.seam.hold = True
    reading = OnlineReading(online.seam, defer=online.later.append)
    reading.start(ONLINE_MANGA, {"number": "4"}, lambda folder: None, lambda text: None)
    assert online.seam._last == (1, None, None)


# ── the view-model's side ───────────────────────────────────────────

TAIL = " · not added to your downloads"


def test_the_strip_values(make_session, online, quick_open):
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    shown = values(session)
    # A MangaDex chapter keeps its credit on the strip. The head and the
    # tail are shown apart (only the head elides), one sentence together.
    assert shown["creditText"] == "Reading online from MangaDex"
    assert shown["creditTail"] == TAIL == reader_values.ONLINE_TAIL
    assert shown["creditText"] + shown["creditTail"] == (
        "Reading online from MangaDex · not added to your downloads")
    assert shown["readOnline"] is True
    assert values(session, fullscreen=True)["creditText"] == ""
    assert values(session, fullscreen=True)["creditTail"] == ""
    assert values(session, fullscreen=True)["readOnline"] is False
    session.open(ONLINE_MANGA, TITLE, "1", entering=False)
    assert values(session)["readOnline"] is False
    assert values(session)["creditTail"] == ""


def test_the_strip_names_the_groups_of_a_mangadex_chapter(make_session, online, state,
                                                         quick_open):
    state.set_available_chapters(TITLE, [
        {"number": "4", "title": "", "source": "mangadex.org", "source_url": "",
         "url": "https://mangadex.org/chapter/4", "group_names": ["Group A", "Group B"],
         "group_ids": ["ga", "gb"]}])
    session = _session(make_session, online)
    session.open(ONLINE_MANGA, TITLE, "4", entering=False)
    assert session.online is True
    assert values(session)["creditText"] == "Reading online from MangaDex · Group A, Group B"
    assert values(session)["creditTail"] == TAIL


def _where(credit="", host=""):
    return SimpleNamespace(credit=credit, online_source=host)


@pytest.mark.parametrize("session, where", [
    (_where(host="mangapill.com"), "mangapill.com"),
    (_where(credit="MangaDex · Group A", host="mangadex.org"), "MangaDex · Group A"),
    (_where(), "the source"),
], ids=["host", "credit", "neither"])
def test_where_an_online_chapter_is_read_from(session, where):
    assert reader_values.online_where(session) == where
    assert reader_values.ONLINE_HEAD.format(where=where) == f"Reading online from {where}"
    assert reader_values.ONLINE_TEXT.format(where=where) == (
        f"Reading online from {where}" + TAIL)


def test_a_long_name_is_cut_and_the_sentence_stays_whole():
    whole, long = "h" * 48, "h" * 49
    assert reader_values.WHERE_MAX == 48
    assert reader_values.online_where(_where(host=whole)) == whole
    cut = reader_values.online_where(_where(host=long))
    assert cut == "h" * 47 + "…" and len(cut) == 48
    for where in (whole, cut):
        assert reader_values.ONLINE_TEXT.format(where=where).endswith(
            "· not added to your downloads")


def _keeper(state, online_now=True, pending=()):
    worker = FakeWorker()
    worker.active_tasks = {task: threading.Event() for task in pending}
    network = SimpleNamespace(is_online=online_now)
    config = SimpleNamespace(get=lambda key, default=None: default)
    controller = SimpleNamespace(state=state, worker=worker, network=network, config=config)
    session = SimpleNamespace(manga=ONLINE_MANGA, chapter="4")
    return controller, session, worker


class _Notice:
    def __init__(self):
        self.shown = []

    def show(self, text, ms=0):
        self.shown.append(text)


def test_keep_chapter_texts(state, monkeypatch):
    _listed(state, "4")
    monkeypatch.setattr(reader_online, "request_chapter", lambda c, m, e: "")
    controller, session, _worker = _keeper(state)
    notice = _Notice()
    reader_online.keep_chapter(controller, session, notice)
    assert notice.shown == ["Chapter 4 queued for download"]
    controller, session, _worker = _keeper(state, pending=[f"{TITLE}:4"])
    assert reader_online.keep_text(controller, session) == "Already in the download queue"
    controller, session, _worker = _keeper(state, online_now=False)
    assert reader_online.keep_text(controller, session) == (
        "You're offline. Connect to download new chapters.")
    monkeypatch.setattr(reader_online, "request_chapter",
                        lambda c, m, e: "Chapter URL missing — re-run Check Updates")
    controller, session, _worker = _keeper(state)
    assert reader_online.keep_text(controller, session) == (
        "Chapter URL missing — re-run Check Updates")
    assert reader_online.keep_text(controller, SimpleNamespace(manga=None, chapter="4")) == ""


def test_keep_chapter_asks_for_the_listed_entry(state, monkeypatch):
    _listed(state, "4")
    asked = []
    monkeypatch.setattr(reader_online, "request_chapter",
                        lambda c, m, e: asked.append((m["title"], e["url"])) or "")
    controller, session, _worker = _keeper(state)
    reader_online.keep_text(controller, session)
    assert asked == [(TITLE, "https://mangadex.org/chapter/4")]


def test_the_end_hint_says_the_next_reads_online(controller, monkeypatch):
    monkeypatch.setattr(FakeSession, "reads_online", lambda self, c: c == "13", raising=False)
    r = _reader(controller, LTR, neighbours={+1: "13", -1: "11"})
    assert r.vm.endHint == "Press → again to continue" + READS_ONLINE
    r.vm.close()
    monkeypatch.setattr(FakeSession, "reads_online", lambda self, c: False, raising=False)
    r = _reader(controller, LTR, neighbours={+1: "13", -1: "11"})
    assert r.vm.endHint == "Press → again to continue"
    r.vm.close()


def test_the_view_model_shows_the_strip_and_queues(controller, monkeypatch):
    monkeypatch.setattr(FakeSession, "online", True, raising=False)
    monkeypatch.setattr(FakeSession, "online_source", "mangadex.org", raising=False)
    r = _reader(controller)
    assert r.vm.creditText == "Reading online from mangadex.org"
    assert r.vm.creditTail == TAIL
    assert r.vm.readOnline is True
    r.session.manga = None  # nothing to queue: no notice
    r.vm.keepChapter()
    assert r.vm.noticeText == ""
    r.vm.close()


def test_no_prefetch_for_a_chapter_read_online(controller, monkeypatch):
    monkeypatch.setattr(FakeSession, "online", True, raising=False)
    controller.config.set("gui.reader_prefetch_next", True)
    assert controller.config.reader_prefetch_enabled is True
    r = _reader(controller, run=False)
    asked = []
    monkeypatch.setattr(r.vm._prefetch, "run", lambda *a: asked.append(a))
    r.vm._schedule_prefetch()
    for fn in list(r.due):
        fn()
    assert asked == []
    r.vm.close()


# ── the view-model while pages arrive ───────────────────────────────

_K = Qt.Key
NONE = Qt.KeyboardModifier.NoModifier.value


def _arriving(controller, options=None, count=3, size=(800, 1200)):
    """A reader on a chapter of which only the first page is there."""
    r = _reader(controller, options, neighbours={+1: "13"})
    r.session.show(OPEN, pages=pages(count, *size), pending=set(range(1, count)))
    return r


def _arrive(r, *indexes):
    for index in indexes:
        r.session.pending.discard(index)
        r.session.page_arrived.emit(index)


def _settled(r, never_arrived=(), text=""):
    r.session.pending, r.session.never_arrived = set(), set(never_arrived)
    r.session.pages_settled.emit(text)


def _press(r, key):
    return r.vm.key(key.value, NONE, False)


def test_the_window_takes_the_pages_as_they_arrive(controller):
    r = _arriving(controller)
    assert r.vm.state == OPEN and r.vm.pageCount == 3 and r.window.pending == {1, 2}
    _arrive(r, 2)
    assert r.window.pending == {1}
    assert (2, 720, 1080) in r.window._loader.requests
    r.session.pages[1] = replace(r.session.pages[1], height=600)
    _arrive(r, 1)
    assert r.vm.contentHeight == 1080 + 540 + 1080 + 40
    r.vm.close()


def test_the_strip_s_end_neither_reads_nor_arms_until_settled(controller):
    r = _arriving(controller)
    _press(r, _K.Key_End)
    _press(r, _K.Key_Space)
    assert r.window.at_bottom() and r.session.marks == 0 and r.vm.noticeText == ""
    _arrive(r, 1, 2)
    _settled(r)
    assert r.session.marks == 0
    _press(r, _K.Key_Space)
    assert r.session.marks == 1 and r.vm.noticeText == "Press again for Chapter 13"
    r.vm.close()


def test_the_strip_at_its_end_stays_there_as_pages_of_other_shapes_arrive(controller):
    r = _arriving(controller)
    window = r.window
    _press(r, _K.Key_End)
    assert window.y > 0 and window.at_bottom()
    r.session.pages[1] = replace(r.session.pages[1], height=2400)
    _arrive(r, 1)
    assert window.geometry.heights == (1080, 2160, 2160)
    assert window.at_bottom() and window.y == window.maximum()
    r.session.pages[2] = replace(r.session.pages[2], height=1800)
    _arrive(r, 2)
    _settled(r)
    r.vm.panelHeight(120)
    # The end panel is under the last page and in view; nothing read yet.
    assert r.vm.endPanel is True and window.tail == 152
    assert window.at_bottom() and window.y == window.maximum()
    assert r.session.marks == 0
    _press(r, _K.Key_Space)
    assert r.session.marks == 1 and r.vm.noticeText == "Press again for Chapter 13"
    r.vm.close()


def test_the_strip_shows_no_end_panel_while_pages_are_to_come(controller):
    r = _arriving(controller)
    assert r.vm.endPanel is False
    _arrive(r, 2)
    assert r.vm.endPanel is False  # page 2 is still to come
    _arrive(r, 1)
    assert r.vm.endPanel is True  # nothing is pending: the chapter is all there
    _settled(r)
    assert r.vm.endPanel is True
    r.vm.close()


def test_the_strip_s_end_panel_shows_after_a_chapter_breaks_off(controller):
    r = _arriving(controller)
    _settled(r, {1, 2}, TEXT)
    assert r.vm.endPanel is True and r.window.never_arrived == {1, 2}
    r.vm.close()


def test_forward_keys_at_the_strip_s_end_never_cross_while_pages_are_to_come(controller):
    r = _arriving(controller)
    _press(r, _K.Key_End)
    _press(r, _K.Key_Space)
    assert r.window.at_bottom() and r.vm._turning.armed_at is None
    assert r.vm.noticeText == "" and r.vm.endPanel is False
    r.now[0] += 0.5
    _press(r, _K.Key_Space)
    assert _opened(r) == [] and r.vm._turning.armed_at is None
    r.vm.close()


def test_the_last_view_shows_no_end_panel_until_settled(controller):
    r = _arriving(controller, LTR, count=2)
    _press(r, _K.Key_Right)
    _press(r, _K.Key_Right)
    assert r.vm.viewIndex == 1 and r.vm.boundary == "" and r.session.marks == 0
    assert r.vm.endPanel is False
    _arrive(r, 1)
    _settled(r)
    _press(r, _K.Key_Right)
    assert r.session.marks == 1 and r.vm.boundary == "end" and r.vm.endPanel is True
    r.vm.close()


def test_a_chapter_that_fits_is_read_once_it_is_all_there(controller):
    r = _arriving(controller, count=2, size=(800, 200))
    assert r.due == []
    _arrive(r, 1)
    _settled(r)
    for fn in list(r.due):
        fn()
    assert r.session.marks == 1
    r.vm.close()


def test_a_drag_goes_on_when_a_page_above_arrives(controller):
    r = _arriving(controller, count=10)
    r.vm.scrolled(0, 5 * 1080)
    r.vm.panStarted()
    r.session.pages[1] = replace(r.session.pages[1], height=2400)
    _arrive(r, 1)
    held = r.window.y
    assert held == 1080 + 4 * 2160
    r.vm.panned(0, -50)
    assert r.window.y == held + 50
    r.vm.close()


def test_a_broken_off_chapter_says_why_and_retry_opens_it_again(controller):
    r = _arriving(controller)
    asked, answers = [], [True, True, False]
    r.session.retry = lambda failed_pages=False: asked.append(1) or answers.pop(0)
    _settled(r, {1, 2}, TEXT)
    assert r.vm.noticeText == TEXT and r.window.never_arrived == {1, 2}
    r.vm.retry(2)
    _press(r, _K.Key_R)
    assert len(asked) == 2 and r.vm.noticeText == TEXT
    r.vm.retry(1)  # it cannot open now
    assert len(asked) == 3 and r.vm.noticeText == reader_online.NOT_NOW
    r.vm.close()
