"""`memanga check` when only a backup source has the new chapters."""

from __future__ import annotations

import json
import sys
import types
from datetime import datetime, timedelta

import pytest
import requests

from memanga import cli
from memanga.config import Config
from memanga.downloader import updates
from memanga.scrapers.base import Chapter

MAIN, BACKUP, SECOND = "mangadex.org", "mangapill.com", "weebcentral.com"


def listing(*numbers):
    return lambda url: [Chapter(number=number, url=f"https://example.org/{number}") for number in numbers]


def unreachable(url):
    raise requests.ConnectionError("no network")


@pytest.fixture
def check(monkeypatch, config, capsys):
    """Runs `memanga check` on one series and returns what it printed, in one line."""
    sources = [{"source": MAIN, "url": "https://mangadex.org/title/a/x"},
               {"source": BACKUP, "url": "https://mangapill.com/manga/1/x"},
               {"source": SECOND, "url": "https://weebcentral.com/series/1/x"}]

    def run(main, backup, *flags, delay=2, second=None):
        config.set("manga", [{"title": "One", "mode": "manual", "sources": sources[:3 if second else 2], "fallback_delay_days": delay}])
        config.save()
        answers = {MAIN: main, BACKUP: backup, SECOND: second}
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


def seen_first(when):
    path = Config().config_dir / "state.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    for pending in saved["manga"]["One"]["pending_backup"].values():
        pending["first_seen"] = when.isoformat()
    path.write_text(json.dumps(saved), encoding="utf-8")


def test_the_day_does_not_move_with_later_checks(check):
    check(listing("1"), listing("1", "2"))
    begun = datetime.now() - timedelta(days=1)
    seen_first(begun)
    assert f"used from {begun + timedelta(days=2):%Y-%m-%d %H:%M}" in check(listing("1"), listing("1", "2"))


def test_a_backup_whose_wait_is_over_is_not_waiting(check):
    check(unreachable, listing("1"), delay=0)
    said = check(unreachable, listing("1"), "--dry-run", delay=0)
    assert "only on" not in said and "not used yet" not in said


def test_chapters_found_on_different_days_name_the_first_and_the_last_day(check):
    check(unreachable, listing("1"))
    begun = datetime.now() - timedelta(days=1)
    seen_first(begun)
    said = check(unreachable, listing("1", "2"))
    first, last = begun + timedelta(days=2), datetime.now() + timedelta(days=2)
    assert f"2 new chapter(s) only on {BACKUP}; used from {first:%Y-%m-%d %H:%M}, the last from {last:%Y-%m-%d}" in said


def test_a_dry_run_names_no_day_for_a_wait_it_does_not_start(check):
    said = check(unreachable, listing("1", "2"), "--dry-run")
    assert f"2 new chapter(s) only on {BACKUP}; a check without --dry-run starts their wait of 2 day(s)" in said
    assert "used from" not in said


def test_a_dry_run_still_names_the_day_of_a_wait_that_runs(check):
    assert "the last from" not in check(unreachable, listing("1"))
    said = check(unreachable, listing("1", "2"), "--dry-run")
    assert f"1 new chapter(s) only on {BACKUP}; used from" in said and "the last from" not in said
    assert f"1 new chapter(s) only on {BACKUP}; a check without --dry-run starts" in said
    assert "2 chapter(s) on a backup source are not used yet" in said


def test_chapters_on_two_backups_are_counted_once_and_name_both(check):
    said = check(unreachable, listing("1", "2"), second=listing("2", "3"))
    assert f"3 new chapter(s) only on {BACKUP}, {SECOND}; used from" in said
    assert "3 chapter(s) on a backup source are not used yet" in said


def test_part_of_a_day_waits_the_whole_day(check):
    check(unreachable, listing("1"), delay=1.5)
    seen_first(datetime.now() - timedelta(days=1, hours=13))
    assert "only on" in check(unreachable, listing("1"), delay=1.5)
    seen_first(datetime.now() - timedelta(days=2))
    assert "only on" not in check(unreachable, listing("1"), delay=1.5)


def test_a_wrong_delay_does_not_stop_a_check_without_backup_chapters(check):
    assert "No new chapters" in check(listing(), listing(), delay="soon")


def test_without_a_delay_the_backup_is_used_at_the_next_check(check):
    assert f"1 new chapter(s) only on {BACKUP}; used at the next check" in check(unreachable, listing("1"), delay=0)


def test_a_very_long_delay_is_shown_too(check):
    assert "1 new chapter(s) only on" in check(unreachable, listing("1"), delay=10_000_000)


def test_nothing_new_reads_as_before(check):
    said = check(listing(), listing())
    assert "No new chapters" in said
    assert "backup source" not in said
