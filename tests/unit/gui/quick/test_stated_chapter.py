"""Correcting "I'm currently on chapter" in the edit form: what is marked
read elsewhere, and what the next library check finds."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from memanga.chapters import chapter_value
from memanga.downloader import updates
from memanga.gui.quick.core import edit_series
from memanga.gui.tracker_detail import progress_facts
from memanga.gui.tracker_texts import mode_hint
from memanga.scrapers.base import Chapter

TITLE = "One Piece"
URL = "https://mangapill.com/manga/2/one-piece"
DEX = "https://mangadex.org/title/abc/one-piece"


class Shelf:
    """One series, its source, and the library checks of it."""

    def __init__(self, controller, monkeypatch):
        self.controller, self.state, self.top = controller, controller.state, 0
        self.numbers = None
        monkeypatch.setattr(updates, "get_scraper",
                            lambda *args, **kwargs: SimpleNamespace(get_chapters=self._chapters))

    def _chapters(self, *_args, **_kwargs):
        return [Chapter(number=str(n), title="", url=f"u{n}")
                for n in self.numbers or range(1, self.top + 1)]

    def add(self, **extra):
        self.controller.config.set("manga", [{
            "title": TITLE, "status": "reading", "mode": "manual", "url": URL,
            "source": "mangapill.com", **extra}])

    @property
    def entry(self):
        return self.controller.config.get("manga")[0]

    def begin(self):
        """What a check of the source gives, before the window handles it."""
        manga, report = copy.deepcopy(self.entry), {}
        new, listed = updates.check_for_updates(manga, self.state, return_all=True, report=report)
        return {"results": [{"manga": manga, "chapters": new, "all_chapters": listed,
                             "only_on_backup": report["only_on_backup"]}],
                "errors": []}

    def finish(self, data):
        """The first, the last and the number of chapters found as new."""
        self.controller.on_check_complete(data)
        found = [c.number for c in data["results"][0]["chapters"]]
        return (found[0], found[-1], len(found)) if found else ()

    def check(self, top=None):
        self.top = top or self.top
        return self.finish(self.begin())

    def change(self, chapter, **draft):
        return edit_series.save(self.controller, self.entry["title"],
                                {**edit_series.draft_of(self.entry), "chapter": chapter, **draft})

    def marks(self):
        """``(first, last, how many)`` marked read elsewhere."""
        marked = sorted(self.state.get_external_chapters(self.entry["title"]), key=chapter_value)
        return (marked[0], marked[-1], len(marked)) if marked else ()

    def hint(self):
        """What the page says the next check downloads, in automatic mode."""
        return mode_hint(progress_facts({**self.entry, "mode": "auto"}, self.state))

    def last(self):
        return self.state.get_last_chapter(self.entry["title"])

    def number(self):
        return {key: value for key, value in self.entry.items() if key.startswith("external")}


@pytest.fixture
def shelf(controller, monkeypatch):
    return Shelf(controller, monkeypatch)


def test_a_waiting_number_typed_wrong_can_be_lowered(shelf):
    shelf.add(external_threshold=1350.0)
    assert (shelf.check(200), shelf.marks()) == ((), ("1", "200", 200))
    assert edit_series.draft_of(shelf.entry)["chapter"] == "1350"
    entry, problem = shelf.change("135")
    assert (problem, entry) == ("", shelf.entry)
    assert shelf.marks() == ("1", "134", 134)
    for _ in range(2):
        assert shelf.check(201) == ("135", "201", 67)
        assert (shelf.marks(), shelf.last()) == (("1", "134", 134), "134")


def test_a_waiting_number_can_be_cleared(shelf):
    shelf.add(external_threshold=1350.0)
    shelf.check(200)
    shelf.change("")
    assert shelf.marks() == ()
    assert edit_series.draft_of(shelf.entry)["chapter"] == ""
    for _ in range(2):
        assert shelf.check() == ("1", "200", 200)
        assert (shelf.marks(), shelf.last(), shelf.number()) == ((), None, {})


def test_a_series_added_without_a_number_can_get_one(shelf):
    shelf.add()
    assert shelf.check(20) == ("1", "20", 20)
    assert edit_series.draft_of(shelf.entry)["chapter"] == ""
    shelf.change("12")
    assert shelf.check() == ("12", "20", 9)
    assert shelf.marks() == ("1", "11", 11)


def test_a_raised_number_marks_up_to_it(shelf):
    shelf.add(external_threshold=300.0)
    shelf.check(200)
    shelf.change("400")
    assert (shelf.marks(), shelf.last()) == (("1", "200", 200), "200")
    assert shelf.check(350) == ()
    assert (shelf.marks(), shelf.last()) == (("1", "350", 350), "350")


def test_what_was_read_here_or_by_a_tracker_stays(shelf):
    shelf.add(external_threshold=50.0)
    state = shelf.state
    shelf.check(40)
    state.mark_chapter_read(TITLE, "30")
    state.add_downloaded_chapter(TITLE, "25")
    state.library.raise_read_elsewhere_upto(TITLE, 20)
    state.unmark_chapter_read(TITLE, "5")
    shelf.change("12")
    marked = set(state.get_external_chapters(TITLE))
    assert marked == {str(n) for n in range(1, 21)} - {"5"}
    assert state.get_read_chapters(TITLE) == ["30"]
    assert state.library.get_marked_unread(TITLE) == ["5"]
    assert state.is_chapter_downloaded(TITLE, "25")
    shelf.check()
    assert set(state.get_external_chapters(TITLE)) == marked


@pytest.mark.parametrize("same", ["1350", "1350.0", " 1350 "])
def test_the_same_number_changes_nothing(shelf, same):
    shelf.add(external_threshold=1350.0)
    shelf.check(200)
    shelf.state.mark_external_chapter(TITLE, "1400")
    before = shelf.number(), shelf.last(), shelf.state.get_external_chapters(TITLE)
    shelf.change(same, title="Two Piece")
    assert shelf.entry["title"] == "Two Piece"
    assert (shelf.number(), shelf.last(),
            shelf.state.get_external_chapters("Two Piece")) == before


def test_a_draft_without_the_number_leaves_it(shelf):
    shelf.add(external_threshold=1350.0)
    edit_series.save(shelf.controller, TITLE, {"title": TITLE, "primary": URL})
    assert shelf.number() == {"external_threshold": 1350.0}


def test_a_number_saved_while_a_check_runs_is_the_one_used(shelf):
    shelf.add(external_threshold=1350.0)
    shelf.top = 200
    running = shelf.begin()
    shelf.change("135")
    assert shelf.finish(running) == ()
    assert shelf.marks() == ()
    assert shelf.check() == ("135", "200", 66)
    assert shelf.marks() == ("1", "134", 134)


def test_a_number_cleared_while_a_check_runs_marks_nothing(shelf):
    shelf.add(external_threshold=1350.0)
    shelf.top = 20
    running = shelf.begin()
    shelf.change("")
    shelf.finish(running)
    assert shelf.marks() == ()
    assert shelf.check() == ("1", "20", 20)


def test_a_new_title_and_a_new_number_together(shelf):
    shelf.add(external_threshold=1350.0)
    shelf.check(200)
    entry, problem = shelf.change("135", title="Two Piece")
    assert (entry["title"], problem) == ("Two Piece", "")
    assert shelf.marks() == ("1", "134", 134)
    assert shelf.check() == ("135", "200", 66)


@pytest.mark.parametrize("broken", ["save", "rename"])
def test_a_failed_save_changes_nothing(shelf, monkeypatch, broken):
    shelf.add(external_threshold=1350.0)
    shelf.check(200)
    before = shelf.number(), shelf.last(), shelf.state.get_external_chapters(TITLE)
    backend = type(shelf.state)
    real, calls = backend.save, []

    def save(state):
        calls.append(1)
        if broken == "save" or len(calls) == 2:
            raise OSError("disk full")
        real(state)

    monkeypatch.setattr(backend, "save", save)
    entry, problem = shelf.change("135", title="Two Piece")
    monkeypatch.setattr(backend, "save", real)
    assert entry is None and "could not be" in problem.lower()
    assert shelf.entry["title"] == TITLE
    assert shelf.number() == before[0]
    assert (shelf.last(), shelf.state.get_external_chapters(TITLE)) == before[1:]


def test_labels_without_a_number_keep_their_mark(shelf):
    shelf.add(external_threshold=50.0)
    shelf.check(40)
    shelf.state.mark_external_chapter(TITLE, "Extra")
    shelf.change("12")
    assert "Extra" in shelf.state.get_external_chapters(TITLE)


def test_a_number_the_source_had_reached_can_be_corrected(shelf):
    shelf.add(external_threshold=120.0)
    assert shelf.check(150) == ("120", "150", 31)
    assert edit_series.draft_of(shelf.entry)["chapter"] == "120"
    shelf.state.unmark_chapter_read(TITLE, "5")
    shelf.change("12")
    assert shelf.check() == ("12", "150", 139)
    assert (shelf.marks(), shelf.last()) == (("1", "11", 10), "11")
    assert shelf.number() == {"external_threshold_reached": 12.0}


def test_a_number_the_source_had_reached_can_be_cleared(shelf):
    shelf.add(external_threshold=120.0)
    shelf.check(150)
    shelf.change("")
    assert shelf.check() == ("1", "150", 150)
    assert (shelf.marks(), shelf.number()) == ((), {})


def test_later_checks_do_not_use_the_number_reached(shelf):
    shelf.add(external_threshold=12.0)
    shelf.check(20)
    shelf.state.unmark_chapter_read(TITLE, "5")
    assert shelf.check(25) == ("12", "25", 14)
    assert shelf.marks() == ("1", "11", 10)


@pytest.mark.parametrize("first", [12.0, 1.0])
def test_a_number_raised_after_downloads_counts_from_it(shelf, first):
    shelf.add(external_threshold=first)
    shelf.check(150)
    shelf.state.add_downloaded_chapter(TITLE, "150")
    shelf.change("50")
    assert shelf.check(151) == ("50", "151", 101)
    assert (shelf.marks(), shelf.last()) == (("1", "49", 49), "49")


@pytest.mark.parametrize("key", ["external_threshold", "external_threshold_reached"])
def test_a_number_that_cannot_be_read_leaves_the_field_blank(shelf, key):
    shelf.add(**{key: "soon"})
    assert edit_series.draft_of(shelf.entry)["chapter"] == ""


@pytest.mark.parametrize("typed, found", [("12", ("12", "149", 138)), ("", ("1", "149", 149))])
def test_a_download_that_ends_after_the_edit_does_not_move_the_start(shelf, typed, found):
    shelf.add(external_threshold=120.0)
    shelf.check(150)
    shelf.change(typed)
    shelf.state.add_downloaded_chapter(TITLE, "150")
    assert [shelf.check(), shelf.check()] == [found, found]


def test_a_check_begun_before_the_edit_leaves_the_number_to_the_next(shelf, controller):
    controller.worker.download_chapter = lambda **job: None
    shelf.add(external_threshold=120.0, mode="auto")
    shelf.check(150)
    running = shelf.begin()
    shelf.change("12")
    marks = shelf.marks()
    assert shelf.finish(running) == ("120", "150", 31)
    assert (shelf.marks(), edit_series.draft_of(shelf.entry)["chapter"]) == (marks, "12")
    shelf.state.add_downloaded_chapter(TITLE, "130")
    assert shelf.check() == ("12", "150", 138)
    assert shelf.marks() == ("1", "11", 11)


def test_the_old_sources_check_marks_nothing_for_the_new_one(shelf):
    shelf.add(external_threshold=120.0)
    shelf.top = 2
    running = shelf.begin()
    shelf.change("120", primary=DEX)
    shelf.finish(running)
    assert shelf.marks() == ()
    shelf.check(130)
    assert shelf.marks() == ("1", "119", 119)


def test_a_download_asked_for_leaves_the_number_waiting(shelf, controller):
    controller.worker.download_chapter = lambda **job: None
    shelf.add(external_threshold=12.0)
    shelf.top = 20
    shelf.finish({**shelf.begin(), "queue_all": True})
    assert (shelf.marks(), shelf.number()) == ((), {"external_threshold": 12.0})


def test_checks_that_list_nothing_keep_the_number(shelf):
    shelf.add(external_threshold=12.0)
    for _ in range(3):
        assert shelf.check() == ()
    assert edit_series.draft_of(shelf.entry)["chapter"] == "12"
    assert shelf.check(20) == ("12", "20", 9)
    assert shelf.marks() == ("1", "11", 11)


@pytest.mark.parametrize("typed, found, marks", [
    ("12", ("12", "150", 139), ("1", "11", 11)), ("1", ("1", "150", 150), ())])
def test_marks_of_a_number_no_longer_known_can_be_corrected(shelf, typed, found, marks):
    shelf.add()
    for n in range(1, 120):
        shelf.state.mark_external_chapter(TITLE, str(n))
    shelf.state.set_last_chapter(TITLE, "119")
    shelf.check(150)
    shelf.change(typed)
    assert (shelf.check(), shelf.marks()) == (found, marks)


@pytest.mark.parametrize("number, reached", [(12, True), (1350, False)])
def test_another_source_and_number_mark_all_of_the_new_list(shelf, number, reached):
    shelf.add(external_threshold=float(number))
    shelf.numbers = [1, 2, *range(8, 21)]
    shelf.check()
    assert ("external_threshold_reached" in shelf.entry) is reached
    shelf.change("9", primary=DEX)
    shelf.numbers = range(0, 21)
    assert shelf.check() == ("9", "20", 12)
    assert shelf.marks() == ("0", "8", 9)


def test_a_labelled_chapter_is_marked_and_reached_by_its_number(shelf):
    shelf.add(external_threshold=9.0)
    shelf.numbers = ["7", "8 Part 1", "Extra"]
    shelf.check()
    assert shelf.marks() == ("7", "8 Part 1", 2)
    assert "external_threshold" in shelf.entry
    shelf.numbers = [*shelf.numbers, "Chapter 9"]
    shelf.check()
    assert shelf.marks() == ("7", "8 Part 1", 2)
    assert "external_threshold" not in shelf.entry


def test_the_page_names_the_chapter_the_next_check_starts_at(shelf):
    shelf.add(external_threshold=120.0)
    assert "downloads chapters from 120 on." in shelf.hint()
    shelf.check(150)
    assert "downloads chapters after 119." in shelf.hint()
    shelf.change("12")
    assert "downloads chapters from 12 on." in shelf.hint()
    shelf.change("")
    assert shelf.hint() == "Auto: the next check downloads every chapter the source lists"
    shelf.change("12")
    assert shelf.check() == ("12", "150", 139)
    assert "downloads chapters after 11." in shelf.hint()


@pytest.mark.parametrize("typed", ["12", ""])
def test_the_page_names_the_trackers_chapter_when_it_is_further(shelf, typed):
    shelf.add(external_threshold=120.0)
    shelf.check(150)
    shelf.state.library.raise_read_elsewhere_upto(TITLE, 20)
    shelf.change(typed)
    assert "downloads chapters after 20." in shelf.hint()
    assert shelf.check()[0] == "21"


@pytest.fixture
def waiting(shelf, monkeypatch):
    """An automatic series saved up to 227 whose chapters 228 to 230 wait
    for the backup, already longer than they must."""
    lists = {"mangapill.com": range(1, 228), "mangadex.org": range(1, 231)}
    monkeypatch.setattr(updates, "get_scraper", lambda domain: SimpleNamespace(
        get_chapters=lambda url: [Chapter(number=str(n), title="", url=f"u{n}")
                                  for n in lists[domain]]))
    shelf.add(mode="auto", fallback_delay_days=5, sources=[
        {"url": URL, "source": "mangapill.com"}, {"url": DEX, "source": "mangadex.org"}])
    for number in range(1, 228):
        shelf.state.add_downloaded_chapter(TITLE, str(number))
    shelf.finish(shelf.begin())
    for record in shelf.state._data["manga"][TITLE]["pending_backup"].values():
        record["first_seen"] = "2026-01-01T00:00:00"
    shelf.lists = lists
    return shelf


def test_a_number_past_a_waiting_chapter_leaves_it_out(waiting):
    waiting.change("230")
    for _ in range(2):
        assert waiting.finish(waiting.begin()) == ("230", "230", 1)
    waiting.lists["mangapill.com"] = range(1, 232)
    for _ in range(2):
        assert waiting.finish(waiting.begin()) == ("230", "231", 2)


def test_a_number_below_a_waiting_chapter_keeps_it_due(waiting):
    waiting.state.add_downloaded_chapter(TITLE, "229")
    waiting.change("200")
    for _ in range(2):
        assert waiting.finish(waiting.begin()) == ("228", "230", 2)


@pytest.mark.parametrize("backup_answers", [True, False])
def test_a_waiting_chapter_below_the_number_never_comes_later(waiting, backup_answers):
    waiting.lists["mangapill.com"] = [*range(1, 228), 229, 230]
    waiting.change("229")
    listed = waiting.lists["mangadex.org"]
    waiting.lists["mangadex.org"] = listed if backup_answers else []
    waiting.finish(waiting.begin())
    waiting.lists["mangadex.org"] = listed
    assert "external_threshold" not in waiting.entry
    for number in ("229", "230"):
        waiting.state.add_downloaded_chapter(TITLE, number)
    assert waiting.finish(waiting.begin()) == ()
    assert waiting.state.is_external_chapter(TITLE, "228")


def test_one_whose_wait_the_number_ended_stays_unread_when_marked_so(waiting):
    waiting.lists["mangapill.com"] = [*range(1, 228), 229, 230]
    waiting.change("229")
    waiting.finish(waiting.begin())
    waiting.state.unmark_chapter_read(TITLE, "228")
    assert waiting.finish(waiting.begin()) == ("229", "230", 2)
    waiting.change("230")
    for _ in range(2):
        assert waiting.finish(waiting.begin()) == ("230", "230", 1)
    assert not waiting.state.is_external_chapter(TITLE, "228")
