"""`memanga check` when only a backup source has the new chapters."""

from __future__ import annotations

import sys
import types
from datetime import datetime, timedelta

import pytest
import requests

from memanga import cli
from memanga.config import Config
from memanga.downloader import updates
from memanga.scrapers.base import Chapter
from memanga.state import State

MAIN, BACKUP = "mangadex.org", "mangapill.com"


def listing(*numbers):
    return lambda url: [Chapter(number=number, url=f"https://example.org/{number}") for number in numbers]


def unreachable(url):
    raise requests.ConnectionError("no network")


@pytest.fixture
def check(monkeypatch, config, capsys):
    """Runs `memanga check` on one series and returns what it printed, in one line."""
    sources = [{"source": MAIN, "url": "https://mangadex.org/title/a/x"},
               {"source": BACKUP, "url": "https://mangapill.com/manga/1/x"}]

    def run(main, backup, *flags, delay=2):
        config.set("manga", [{"title": "One", "mode": "manual", "sources": sources, "fallback_delay_days": delay}])
        config.save()
        answers = {MAIN: main, BACKUP: backup}
        monkeypatch.setattr(updates, "get_scraper", lambda name: types.SimpleNamespace(get_chapters=answers[name]))
        monkeypatch.setattr(sys, "argv", ["memanga", "check", *flags])
        try:
            cli.main()
        except SystemExit:
            pass
        return " ".join(capsys.readouterr().out.split())

    return run


def test_chapters_only_on_a_backup_are_named_with_their_day(check):
    said = check(unreachable, listing("1", "2"))
    day = datetime.now() + timedelta(days=2)
    assert f"2 new chapter(s) only on {BACKUP}; used from {day:%Y-%m-%d}" in said
    assert f"unless {MAIN} gets them first" in said
    assert "No new chapters" not in said
    assert "2 chapter(s) on a backup source are not used yet" in said


def test_the_day_does_not_move_with_later_checks(check, isolated_home):
    check(listing("1"), listing("1", "2"))
    state = State(config_dir=Config().config_dir)
    begun = datetime.now() - timedelta(days=1)
    state.get_pending_backup("One", "2")["first_seen"] = begun.isoformat()
    state.save()
    assert f"used from {begun + timedelta(days=2):%Y-%m-%d %H:%M}" in check(listing("1"), listing("1", "2"))


def test_a_backup_whose_wait_is_over_is_not_waiting(check):
    check(unreachable, listing("1"), delay=0)
    said = check(unreachable, listing("1"), "--dry-run", delay=0)
    assert "only on" not in said and "not used yet" not in said


def test_without_a_delay_the_backup_is_used_at_the_next_check(check):
    assert f"1 new chapter(s) only on {BACKUP}; used at the next check" in check(unreachable, listing("1"), delay=0)


def test_a_very_long_delay_is_shown_too(check):
    assert "1 new chapter(s) only on" in check(unreachable, listing("1"), delay=10_000_000)


def test_nothing_new_reads_as_before(check):
    said = check(listing(), listing())
    assert "No new chapters" in said
    assert "backup source" not in said
