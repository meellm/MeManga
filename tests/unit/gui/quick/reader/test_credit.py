"""The credit line: MangaDex and the scanlation groups for MangaDex
chapters, a removed group's chapter not shown, the saved file's own group
record first (the widget reader's test_mangadex_attribution
TestReaderPage, one test per case)."""

from __future__ import annotations

import pytest

from memanga.gui.quick.reader.credit import MANGADEX_SOURCES, Credit, chapter_credit

GROUP_A = "0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b"
GROUP_B = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
MANGA = {"title": "Test Manga", "url": "https://mangadex.org/title/abc/test-manga",
         "source": "mangadex.org", "status": "reading", "mode": "manual"}


def _entry(number, group_ids, group_names, source="mangadex.org"):
    return {"number": number, "title": "", "source": source, "source_url": "",
            "url": f"https://mangadex.org/chapter/{number}",
            "group_ids": list(group_ids), "group_names": list(group_names)}


@pytest.fixture
def credit(state, config):
    def get(manga=MANGA, chapter="1"):
        return chapter_credit(manga, chapter, state, config)
    return get


# 8
def test_mangadex_and_its_groups(state, credit):
    state.set_available_chapters("Test Manga", [_entry("1", [GROUP_A, GROUP_B],
                                                       ["Group A", "Group B"])])
    assert credit() == Credit("MangaDex · Group A, Group B", False)


def test_mangadex_without_groups(state, credit):
    state.set_available_chapters("Test Manga", [_entry("1", [], [])])
    assert credit() == Credit("MangaDex", False)
    # No record at all: the series' own source.
    assert credit(chapter="2") == Credit("MangaDex", False)
    assert MANGADEX_SOURCES == ("mangadex.org", "api.mangadex.org")


# 9
def test_a_removed_groups_chapter_is_unavailable(state, config, credit):
    config.set("mangadex.removed_group_ids", [GROUP_A])
    state.set_available_chapters("Test Manga", [_entry("1", [GROUP_A], ["Group A"])])
    assert credit() == Credit("MangaDex · Group A", True)


# 10
def _refreshed(state):
    """Chapter 1 saved from Group A, then a later check whose feed carries
    only Group B's upload of it."""
    state.add_downloaded_chapter("Test Manga", "1")
    state.set_available_chapters("Test Manga", [_entry("1", [GROUP_A], ["Group A"])])
    state.set_available_chapters("Test Manga", [_entry("1", [GROUP_B], ["Group B"])])


def test_the_saved_chapter_keeps_its_credit_after_a_refresh(state, credit):
    _refreshed(state)
    assert credit() == Credit("MangaDex · Group A", False)


def test_the_saved_chapter_stays_removed_after_a_refresh(state, config, credit):
    config.set("mangadex.removed_group_ids", [GROUP_A])
    _refreshed(state)
    assert credit() == Credit("MangaDex · Group A", True)


def test_the_saved_record_stays_removed_after_the_feed_drops_it(state, config, credit):
    config.set("mangadex.removed_group_ids", [GROUP_A])
    state.add_downloaded_chapter("Test Manga", "1")
    state.set_chapter_groups("Test Manga", "1", "mangadex.org", [GROUP_A], ["Group A"])
    state.set_available_chapters("Test Manga", [])
    assert credit().unavailable is True


# 11
def test_other_sources_have_no_credit(state, config, credit):
    manga = {"title": "Other Manga", "url": "https://mock.test/m/1", "source": "mock.test",
             "status": "reading", "mode": "manual"}
    config.set("mangadex.removed_group_ids", [GROUP_A])
    state.set_available_chapters("Other Manga", [_entry("1", [GROUP_A], ["Group A"],
                                                        source="mock.test")])
    assert credit(manga) == Credit("", False)


def test_the_chapters_own_source_wins_over_the_series(state, credit):
    state.set_available_chapters("Test Manga", [_entry("1", [GROUP_A], ["Group A"],
                                                       source="mock.test")])
    assert credit() == Credit("", False)
