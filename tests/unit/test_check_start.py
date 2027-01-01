"""Where the next check starts: after the highest chapter saved, in
whatever order the chapters were saved."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.downloader import updates
from memanga.scrapers.base import Chapter
from memanga.state import State

TITLE = "M"


@pytest.fixture(params=["auto", "manual"])
def series(request, tmp_path, monkeypatch):
    """The state, what the site lists and ``check``, which gives the
    numbers a check finds."""
    made = SimpleNamespace(state=State(config_dir=tmp_path), listed=range(40, 100))
    manga = {"title": TITLE, "mode": request.param,
             "sources": [{"url": "https://main.test/m", "source": "main.test"}]}
    monkeypatch.setattr(updates, "get_scraper", lambda domain: SimpleNamespace(
        get_chapters=lambda url: [Chapter(number=str(n), url=f"{url}/{n}") for n in made.listed]))

    def save(*numbers):
        for number in numbers:
            made.state.add_downloaded_chapter(TITLE, number)

    made.save = save
    made.check = lambda **options: [
        c.number for c in updates.check_for_updates(manga, made.state, **options)]
    return made


@pytest.mark.parametrize("older", ["50", "50.5", "050", "50 Part 1", "Extra"])
def test_an_old_chapter_saved_by_hand_brings_no_others(series, older):
    series.save("96", "97", "98", older)
    assert series.check() == ["99"]
    assert series.state.get_last_chapter(TITLE) == "98"
    assert older in series.state.get_downloaded_chapters(TITLE)


def test_a_newer_chapter_moves_the_start_on(series):
    series.save("96", "50", "97")
    assert series.check() == ["98", "99"]


def test_the_first_chapter_saved_is_the_start(series):
    series.save("95")
    assert series.check() == ["96", "97", "98", "99"]


def test_a_first_chapter_below_zero_is_the_start_too(series):
    series.listed = [-1, 0, 1]
    series.save("-1")
    assert series.check() == ["0", "1"]


def test_a_start_asked_for_still_reaches_back(series):
    series.save("96", "97", "98", "50")
    assert series.check(from_chapter=93) == ["93", "94", "95", "99"]


def test_saving_the_last_chapter_again_changes_nothing(series):
    series.save("98", "50", "98")
    assert series.check() == ["99"]


def test_after_the_downloads_were_cleared_the_start_is_free_again(series):
    series.save("98")
    series.state.reset_manga_progress(TITLE)
    series.save("95")
    assert series.check() == ["96", "97", "98", "99"]
