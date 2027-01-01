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
    assert shelf.check(from_chapter=229) == ["229", "230"]
    shelf.state.add_downloaded_chapter(TITLE, "229")
    assert shelf.check(to_chapter=228) == ["228"]


def test_a_preview_offers_the_same(shelf):
    shelf.check()
    shelf.state.add_downloaded_chapter(TITLE, "229")
    _days_pass(shelf.state)
    before = shelf.state.get_all_pending_backups(TITLE)
    assert shelf.check(dry_run=True) == ["228", "230"]
    assert shelf.state.get_all_pending_backups(TITLE) == before
