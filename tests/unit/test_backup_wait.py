"""Chapters only the backup has: each waits its days, whatever is saved
in the meantime."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from memanga.downloader import updates
from memanga.scrapers.base import Chapter
from memanga.state import State

TITLE = "M"
MANGA = {"title": TITLE, "mode": "auto", "fallback_delay_days": 5,
         "sources": [{"url": "https://main.test/m", "source": "main.test"},
                     {"url": "https://back.test/m", "source": "back.test"}]}


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    """The state, what each site lists and ``check``, which gives the
    numbers a check finds."""
    made = SimpleNamespace(state=State(config_dir=tmp_path), main=["226", "227"],
                           back=["226", "227", "228", "229", "230"])
    listed = {"main.test": lambda: made.main, "back.test": lambda: made.back}
    monkeypatch.setattr(updates, "get_scraper", lambda domain: SimpleNamespace(
        get_chapters=lambda url: [Chapter(number=n, url=f"{url}/{n}") for n in listed[domain]()]))

    def check(**options):
        return [c.number for c in updates.check_for_updates(MANGA, made.state, **options)]

    made.check = check
    made.state.add_downloaded_chapter(TITLE, "227")
    return made


def _days_pass(state, days=6):
    seen = (datetime.now() - timedelta(days=days)).isoformat()
    for record in state._data["manga"][TITLE]["pending_backup"].values():
        record["first_seen"] = seen


def test_a_waiting_chapter_is_offered_after_a_newer_one_was_saved(shelf):
    assert shelf.check() == []
    shelf.state.add_downloaded_chapter(TITLE, "229")
    assert shelf.check() == []
    _days_pass(shelf.state)
    assert shelf.check() == ["228", "230"]
    assert shelf.check() == ["228", "230"]


def test_the_main_site_catching_up_ends_the_wait(shelf):
    shelf.check()
    shelf.state.add_downloaded_chapter(TITLE, "229")
    shelf.main = ["226", "227", "228"]
    found = updates.check_for_updates(MANGA, shelf.state)
    assert [(c.number, c.source, c.is_backup) for c in found] == [("228", "main.test", False)]
    assert shelf.check() == ["228"]


@pytest.mark.parametrize("handle", ["add_downloaded_chapter", "mark_chapter_read",
                                    "mark_external_chapter"])
def test_a_waiting_chapter_saved_or_read_meanwhile_is_not_offered(shelf, handle):
    shelf.check()
    shelf.state.add_downloaded_chapter(TITLE, "229")
    getattr(shelf.state, handle)(TITLE, "228")
    _days_pass(shelf.state)
    assert shelf.check() == ["230"]


def test_in_manual_mode_only_what_comes_after_the_last_saved_one_is_new(shelf, monkeypatch):
    monkeypatch.setitem(MANGA, "mode", "manual")
    shelf.check()
    shelf.state.add_downloaded_chapter(TITLE, "229")
    _days_pass(shelf.state)
    assert shelf.check() == ["230"]


def test_an_older_chapter_that_never_waited_is_not_offered(shelf):
    shelf.state.add_downloaded_chapter(TITLE, "229")
    shelf.check()
    _days_pass(shelf.state)
    assert shelf.check() == ["230"]


def test_a_range_asked_for_keeps_its_ends(shelf):
    shelf.check()
    _days_pass(shelf.state)
    shelf.state.add_downloaded_chapter(TITLE, "229")
    assert shelf.check(to_chapter=228) == ["228"]
    assert shelf.check(from_chapter=229) == ["230"]
    assert shelf.check(from_chapter=228) == ["228", "230"]


def test_a_preview_offers_the_same(shelf):
    shelf.check()
    shelf.state.add_downloaded_chapter(TITLE, "229")
    _days_pass(shelf.state)
    before = shelf.state.get_all_pending_backups(TITLE)
    assert shelf.check(dry_run=True) == ["228", "230"]
    assert shelf.state.get_all_pending_backups(TITLE) == before


def _save(shelf, *numbers):
    """Save chapters as a download does: saved first, then the wait ends."""
    for number in numbers:
        shelf.state.add_downloaded_chapter(TITLE, number)
        shelf.state.clear_pending_backup(TITLE, number)


def _from_the_start(shelf, *saved):
    """A series the main site lists from 1 to 97, with 1.7 and 89.1 on the
    backup only."""
    shelf.state.remove_manga(TITLE)
    shelf.main = [str(n) for n in range(1, 98)]
    shelf.back = [*shelf.main, "1.7", "89.1"]
    _save(shelf, *saved)


def test_saving_the_older_chapter_leaves_the_start_of_the_next_check(shelf):
    shelf.check()
    _save(shelf, "229")
    _days_pass(shelf.state)
    _save(shelf, "228")
    assert shelf.state.get_last_chapter(TITLE) == "229"
    assert shelf.check() == ["230"]


@pytest.mark.parametrize("saved", [(), ("5",)])
def test_a_start_at_a_later_chapter_leaves_out_what_it_jumps_over(shelf, saved):
    _from_the_start(shelf, *saved)
    shelf.check()
    assert shelf.check(from_chapter=96) == ["96", "97"]
    _save(shelf, "96", "97")
    _days_pass(shelf.state)
    assert shelf.check() == []


def test_a_jump_leaves_a_chapter_kept_before_the_last_saved_one(shelf):
    _from_the_start(shelf)
    shelf.check()
    _save(shelf, "5")
    shelf.check(from_chapter=96)
    _save(shelf, "96", "97")
    _days_pass(shelf.state)
    assert shelf.check() == ["1.7"]


@pytest.mark.parametrize("options", [{}, {"from_chapter": 0}])
def test_a_new_series_keeps_its_waiting_chapters(shelf, options):
    _from_the_start(shelf)
    shelf.check(**options)
    _save(shelf, *shelf.main)
    _days_pass(shelf.state)
    assert shelf.check() == ["1.7", "89.1"]


def test_waits_of_an_older_version_count_only_ahead_of_the_last_saved_one(shelf):
    for number in ("225", "228"):
        shelf.state.set_pending_backup(TITLE, number, "back.test", "https://back.test/m")
    shelf.back.append("225")
    _days_pass(shelf.state)
    assert shelf.check() == ["228"]
    _save(shelf, "229")
    assert shelf.check() == ["228"]


def test_a_look_from_a_later_chapter_does_not_start_the_days_again(shelf):
    _from_the_start(shelf)
    shelf.check()
    _days_pass(shelf.state)
    before = shelf.state.get_all_pending_backups(TITLE)
    shelf.check(from_chapter=96)
    assert shelf.state.get_all_pending_backups(TITLE) != before
    shelf.check()
    assert shelf.state.get_all_pending_backups(TITLE) == before


def test_looking_at_everything_does_not_bring_old_waits_back(shelf):
    shelf.state.set_pending_backup(TITLE, "225", "back.test", "https://back.test/m")
    shelf.back.append("225")
    _days_pass(shelf.state)
    assert "225" in shelf.check(from_chapter=0)
    assert shelf.check() == []


def test_a_preview_from_a_later_chapter_changes_no_wait(shelf):
    _from_the_start(shelf)
    shelf.check()
    before = shelf.state.get_all_pending_backups(TITLE)
    shelf.check(from_chapter=96, dry_run=True)
    assert shelf.state.get_all_pending_backups(TITLE) == before


def test_an_older_chapter_without_a_mark_does_not_become_the_last_one(shelf):
    shelf.state.set_pending_backup(TITLE, "100", "back.test", "https://back.test/m")
    _save(shelf, "100")
    assert shelf.state.get_last_chapter(TITLE) == "227"


@pytest.mark.parametrize("handle", ["add_downloaded_chapter", "mark_chapter_read",
                                    "mark_external_chapter"])
def test_a_number_the_backup_writes_differently_is_not_offered_again(shelf, handle):
    shelf.main, shelf.back = ["227"], ["0228", "0229", "0230"]
    shelf.check()
    getattr(shelf.state, handle)(TITLE, "228")
    _save(shelf, "229")
    _days_pass(shelf.state)
    assert shelf.check() == ["0230"]


def test_an_older_wait_survives_a_backup_that_does_not_answer(shelf):
    shelf.state.set_pending_backup(TITLE, "228", "back.test", "https://back.test/m")
    shelf.main, shelf.back = ["227", "229"], None
    assert shelf.check() == ["229"]
    _save(shelf, "229")
    shelf.back = ["228"]
    _days_pass(shelf.state)
    assert shelf.check() == ["228"]


def test_a_chapter_asked_for_and_declined_is_offered_again(shelf):
    shelf.check()
    _save(shelf, "229")
    shelf.main = ["226", "227", "228"]
    assert shelf.check(from_chapter=228, to_chapter=228) == ["228"]
    assert shelf.check() == ["228"]


@pytest.mark.parametrize("main, back, only", [
    (["5"], ["5.1", "5.2"], []),
    (["5.1", "5.2"], ["5"], []),
    (["5"], ["5", "5.5"], ["5.5"]),
    (["001"], ["1", "2"], ["2"]),
    (["10"], ["10 Part 1", "10 Part 2"], []),
    (["1"], ["Extra", "3", "2"], ["2", "3"]),
    ([], ["1"], []),
])
def test_what_only_the_backup_has_is_reported(shelf, main, back, only):
    shelf.main, shelf.back, report = main, back, {}
    updates.check_for_updates(MANGA, shelf.state, report=report)
    assert [(c.number, c.source, c.is_backup) for c in report["only_on_backup"]] == [
        (number, "back.test", True) for number in only]


def test_two_backups_report_a_chapter_once(shelf, monkeypatch):
    shelf.main, shelf.back, report = ["1"], ["2", "3"], {}
    third = {"url": "https://back.test/other", "source": "back.test"}
    monkeypatch.setitem(MANGA, "sources", [*MANGA["sources"], third])
    updates.check_for_updates(MANGA, shelf.state, report=report)
    assert [(c.number, c.source_url) for c in report["only_on_backup"]] == [
        ("2", "https://back.test/m"), ("3", "https://back.test/m")]


def test_reporting_them_changes_neither_the_list_nor_the_waits(shelf):
    report = {}
    new, listed = updates.check_for_updates(MANGA, shelf.state, return_all=True, report=report)
    assert (new, [c.number for c in listed]) == ([], ["226", "227"])
    assert [c.number for c in report["only_on_backup"]] == ["228", "229", "230"]
    assert sorted(shelf.state.get_all_pending_backups(TITLE)) == ["228", "229", "230"]
