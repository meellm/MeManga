"""The rules behind "Add manga": the address, the title the address
suggests, why a title cannot be used, the library entry and its write."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core import add_series

URL = "https://mangadex.org/title/abc/one-piece"
BACKUP = "https://mangapill.com/manga/2/one-piece"


class _Config:
    """A config holding ``manga``; ``save`` raises while ``fail``."""

    def __init__(self, manga=None, fail=False):
        self.data = {"manga": list(manga or [])}
        self.fail = fail
        self.saves = 0

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value

    def save(self):
        if self.fail:
            raise OSError("disk full")
        self.saves += 1


def test_judge_url():
    assert add_series.judge_url("") == ("empty", "")
    assert add_series.judge_url("   ") == ("empty", "")
    assert add_series.judge_url(URL) == ("ok", "mangadex.org")
    assert add_series.judge_url(" https://www.mangadex.org/title/x ") == ("ok", "mangadex.org")
    assert add_series.judge_url("https://foo.mangadex.org/x") == ("ok", "foo.mangadex.org")
    assert add_series.judge_url("https://not-a-real-source.test/x") == (
        "unsupported", "not-a-real-source.test")
    for text in ("mangadex.org/title/x", "ftp://mangadex.org/x",
                 "https://mangadex.org:8080/x", "https://user@mangadex.org/x",
                 "https://mangadex.org/a b"):
        assert add_series.judge_url(text) == ("invalid", ""), text


def test_derive_title():
    assert add_series.derive_title("https://mangadex.org/title/one-piece/") == "One Piece"
    assert add_series.derive_title("https://mangadex.org") == "Untitled"
    assert add_series.derive_title("") == "Untitled"


# S102
@pytest.mark.parametrize("url", [
    "https://mangadex.org/title/0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b",
    "https://mangadex.org/title/0E1F2A3B-4C5D-4E6F-8A9B-0C1D2E3F4A5B/",
    "https://mangapill.com/manga/12345",
    "https://comick.io/comic/65a3f0c2b1d94e7f8a0c",
])
def test_a_link_without_a_name_suggests_no_title(url):
    assert add_series.derive_title(url) == ""
    shown = add_series.judge_link(_Config(), {"url": url, "title": "", "backupOn": False,
                                              "backupUrl": ""})
    if shown["urlState"] == add_series.OK:
        assert (shown["shownTitle"], shown["titleProblem"], shown["canAdd"]) == (
            "", "Type the title: this link does not include one.", False)
    typed = add_series.judge_link(_Config(), {"url": url, "title": "Typed", "backupOn": False,
                                              "backupUrl": ""})
    assert typed["titleProblem"] == ""


@pytest.mark.parametrize("url, title", [
    ("https://mangadex.org/title/0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b/one-piece", "One Piece"),
    ("https://mangapill.com/manga/2/one-piece", "One Piece"),
    ("https://mangadex.org/title/cafe-babe", "Cafe Babe"),
    ("https://mangadex.org/title/deadbeef", "Deadbeef"),  # short hex: a name
])
def test_a_slug_still_gives_the_title(url, title):
    assert add_series.derive_title(url) == title


def test_title_problem_order():
    config = _Config([
        {"title": "A:B", "url": "https://mangadex.org/title/x/"},
        {"title": "Berserk", "sources": [{"url": BACKUP, "source": "mangapill.com"}]},
    ])
    assert add_series.title_problem(config, "New", "https://mangadex.org/title/x") == (
        "This address is already in your library as 'A:B'.")
    assert add_series.title_problem(config, "New", BACKUP + "/") == (
        "This address is already in your library as 'Berserk'.")
    # The address comes before the title.
    assert add_series.title_problem(config, "berserk", "https://mangadex.org/title/x/") == (
        "This address is already in your library as 'A:B'.")
    assert add_series.title_problem(config, "BERSERK", URL) == (
        "'Berserk' is already in your library.")
    assert add_series.title_problem(config, "AB", URL) == (
        "'A:B' already uses this download folder; pick another title")
    assert add_series.title_problem(config, "One Piece", URL) == ""


def test_backup_problem():
    assert add_series.backup_problem(URL, "https://not-a-real-source.test/x") == (
        "No scraper for this site yet.")
    assert add_series.backup_problem(URL, "mangapill.com/x") == (
        "Enter the full address, starting with https://.")
    assert add_series.backup_problem(URL, URL + "/") == "The backup must be a different address."
    assert add_series.backup_problem(URL, BACKUP) == ""


def test_entry_without_backup():
    entry = add_series.build_entry(title="One Piece", url="https://www.mangadex.org/title/x",
                                   status="plan")
    assert entry == {"title": "One Piece", "status": "plan", "mode": "manual",
                     "source": "mangadex.org", "url": "https://www.mangadex.org/title/x"}


def test_entry_with_backup():
    entry = add_series.build_entry(title="One Piece", url=URL, status="on-hold",
                                   backup_url=BACKUP, delay=5)
    assert entry == {
        "title": "One Piece",
        "status": "on-hold",
        "mode": "manual",
        "fallback_delay_days": 5,
        "sources": [
            {"url": URL, "source": "mangadex.org"},
            {"url": BACKUP, "source": "mangapill.com"},
        ],
    }


def test_the_chapter_is_kept_only_as_a_number():
    entry = add_series.build_entry(title="T", url=URL, status="reading", chapter="12.5")
    assert entry["external_threshold"] == "12.5"
    for text in ("", "abc", "-1", "nan", "inf"):
        entry = add_series.build_entry(title="T", url=URL, status="reading", chapter=text)
        assert "external_threshold" not in entry, text


@pytest.mark.parametrize("delay, kept", [(-3, 0), (0, 0), (2, 2), (99, 99), (500, 99)])
def test_delay_is_clamped(delay, kept):
    entry = add_series.build_entry(title="T", url=URL, status="reading", backup_url=BACKUP,
                                   delay=delay)
    assert entry["fallback_delay_days"] == kept


def test_an_unknown_status_is_reading():
    assert add_series.build_entry(title="T", url=URL, status="dropped")["status"] == "reading"


def test_add_entry_appends_and_saves():
    config = _Config([{"title": "Old"}])
    assert add_series.add_entry(config, {"title": "New"}) is None
    assert [m["title"] for m in config.get("manga")] == ["Old", "New"]
    assert config.saves == 1


def test_a_failed_save_puts_the_list_back():
    old = [{"title": "Old"}]
    config = _Config(old, fail=True)
    before = config.get("manga")
    error = add_series.add_entry(config, {"title": "New"})
    assert isinstance(error, OSError)
    assert config.get("manga") is before
    assert [m["title"] for m in config.get("manga")] == ["Old"]
