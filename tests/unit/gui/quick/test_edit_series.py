"""Editing a series, without Qt: the draft an entry gives, the entry an
edit makes, the rename guards and the save with its rename."""

from __future__ import annotations

import threading

import pytest

from memanga.gui.quick.core import edit_series
from memanga.state_stores.library import LibraryStore

PILL = "https://mangapill.com/manga/2/one-piece"
DEX = "https://mangadex.org/title/abc/one-piece"
OTHER = "https://mangapill.com/manga/9/other"


def _library(controller, *entries):
    controller.config.set("manga", [dict(e) for e in entries])


def _entry(controller, title):
    return next(m for m in controller.config.get("manga", []) if m.get("title") == title)


def _draft(**changes):
    draft = {"title": "One Piece", "primary": PILL, "backup_on": False, "backup": "",
             "delay": 2}
    draft.update(changes)
    return draft


@pytest.fixture
def renames(monkeypatch):
    """``rename_manga_downloads`` records its arguments (and raises while
    ``fail`` is set)."""
    import memanga.downloader as downloader

    calls = []
    fail = []
    left = []

    def rename(download_dir, old, new):
        calls.append((str(download_dir), old, new))
        if fail:
            raise OSError("folder busy")
        return left

    monkeypatch.setattr(downloader, "rename_manga_downloads", rename)
    return calls, fail


# 1
def test_draft_of():
    legacy = {"title": "A", "source": "mangapill.com", "url": PILL}
    assert edit_series.draft_of(legacy) == {
        "title": "A", "chapter": "", "primary": PILL, "backup_on": False, "backup": "", "delay": 2}
    one = {"title": "B", "sources": [{"url": PILL, "source": "mangapill.com"}]}
    assert edit_series.draft_of(one)["primary"] == PILL
    assert edit_series.draft_of(one)["backup_on"] is False
    two = {"title": "C", "fallback_delay_days": 5,
           "sources": [{"url": PILL, "source": "mangapill.com"},
                       {"url": DEX, "source": "mangadex.org"}]}
    assert edit_series.draft_of(two) == {
        "title": "C", "chapter": "", "primary": PILL, "backup_on": True, "backup": DEX, "delay": 5}
    none = {"title": "D", "sources": []}
    assert edit_series.draft_of(none) == {
        "title": "D", "chapter": "", "primary": "", "backup_on": False, "backup": "", "delay": 2}


# 2
def test_apply_edit_shapes():
    legacy = {"title": "One Piece", "source": "mangapill.com", "url": PILL, "mode": "auto"}
    both = edit_series.apply_edit(legacy, _draft(backup_on=True, backup=DEX, delay=3))
    assert "source" not in both and "url" not in both
    assert both["sources"] == [{"url": PILL, "source": "mangapill.com"},
                               {"url": DEX, "source": "mangadex.org"}]
    assert both["fallback_delay_days"] == 3
    assert legacy == {"title": "One Piece", "source": "mangapill.com", "url": PILL,
                      "mode": "auto"}  # the input is not changed

    empty = {"title": "One Piece", "sources": []}
    assert edit_series.apply_edit(empty, _draft())["sources"] == [
        {"url": PILL, "source": "mangapill.com"}]

    listed = {"title": "One Piece", "fallback_delay_days": 4,
              "sources": [{"url": OTHER, "source": "mangapill.com"},
                          {"url": DEX, "source": "mangadex.org"}]}
    cut = edit_series.apply_edit(listed, _draft())
    assert cut["sources"] == [{"url": PILL, "source": "mangapill.com"}]
    assert "fallback_delay_days" not in cut

    changed = edit_series.apply_edit(legacy, _draft(primary=DEX))
    assert (changed["source"], changed["url"]) == ("mangadex.org", DEX)
    assert "sources" not in changed

    kept = edit_series.apply_edit(empty, _draft(primary="", title="Renamed"))
    assert kept == {"title": "Renamed", "sources": []}


# 3
def test_the_delay_follows_the_backup():
    entry = {"title": "One Piece", "sources": []}
    on = edit_series.apply_edit(entry, _draft(backup_on=True, backup=DEX, delay=250))
    assert on["fallback_delay_days"] == 99
    off = edit_series.apply_edit(on, _draft(backup_on=False, backup=DEX, delay=5))
    assert "fallback_delay_days" not in off
    assert off["sources"] == [{"url": PILL, "source": "mangapill.com"}]


def test_a_rename_without_a_cover_clears_the_failed_lookup():
    entry = {"title": "One Piece", "url": PILL, "source": "mangapill.com",
             "cover_lookup_failed": True}
    assert "cover_lookup_failed" not in edit_series.apply_edit(entry, _draft(title="New"))
    assert edit_series.apply_edit(entry, _draft())["cover_lookup_failed"] is True
    covered = dict(entry, cover_url="https://x.test/c.jpg")
    assert edit_series.apply_edit(covered, _draft(title="New"))["cover_lookup_failed"] is True


# 4
def test_title_problem_order(controller):
    _library(controller, {"title": "One Piece", "url": PILL, "source": "mangapill.com"},
             {"title": "Berserk", "url": DEX, "source": "mangadex.org"})
    problem = edit_series.title_problem
    assert problem(controller, "One Piece", "One Piece") == ""
    assert problem(controller, "One Piece", "  ") == "Title cannot be empty"

    flag = threading.Event()
    controller.worker.active_tasks["One Piece:12"] = flag
    controller.worker.unfinished.add("One Piece")
    assert problem(controller, "One Piece", "Renamed") == (
        "Wait for this series' downloads to finish before renaming it.")
    assert problem(controller, "One Piece", "One Piece") == ""
    flag.set()  # cancelled, and its job has not stopped yet
    assert problem(controller, "One Piece", "Renamed") == (
        "Wait for this series' downloads to finish before renaming it.")
    controller.worker.unfinished.discard("One Piece")  # the job is over
    assert problem(controller, "One Piece", "Renamed") == ""

    assert problem(controller, "One Piece", "BERSERK") == "'BERSERK' is already in your library"
    # A case-only rename of the series itself is no clash.
    assert problem(controller, "One Piece", "one piece") == ""

    # Ported: test_rename_onto_a_title_with_history_is_refused.
    controller.state.add_downloaded_chapter("Gone", "1")
    assert problem(controller, "One Piece", "Gone") == (
        "'Gone' still has history from an earlier manga")

    assert problem(controller, "One Piece", "Berserk?") == (
        "'Berserk' already uses this download folder; pick another title")


# 5
def test_save_renames_state_and_files(controller, renames):
    calls, _fail = renames
    _library(controller, {"title": "One Piece", "url": PILL, "source": "mangapill.com"})
    controller.state.add_downloaded_chapter("One Piece", "1")
    entry, problem = edit_series.save(controller, "One Piece", _draft(title="One Piece Remastered"))
    assert problem == ""
    assert entry["title"] == "One Piece Remastered"
    assert [m["title"] for m in controller.config.get("manga", [])] == ["One Piece Remastered"]
    assert controller.state.has_manga_history("One Piece Remastered")
    assert not controller.state.has_manga_history("One Piece")
    assert calls == [(str(controller.config.download_dir), "One Piece", "One Piece Remastered")]


def test_save_refuses_a_rename_while_downloads_are_unfinished(controller, renames):
    calls, _fail = renames
    _library(controller, {"title": "One Piece", "url": PILL, "source": "mangapill.com"})
    controller.state.add_downloaded_chapter("One Piece", "1")
    controller.worker.unfinished.add("One Piece")
    assert edit_series.save(controller, "One Piece", _draft(title="Renamed")) == (
        None, edit_series.WAIT_FOR_DOWNLOADS)
    assert [m["title"] for m in controller.config.get("manga", [])] == ["One Piece"]
    assert controller.state.has_manga_history("One Piece")
    assert calls == []
    # With the title unchanged the same draft saves.
    _saved, problem = edit_series.save(
        controller, "One Piece", _draft(delay=2, backup_on=True, backup=DEX))
    assert problem == ""


def test_a_failed_folder_move_keeps_the_rename(controller, renames):
    calls, fail = renames
    fail.append(True)
    _library(controller, {"title": "One Piece", "url": PILL, "source": "mangapill.com"})
    entry, note = edit_series.save(controller, "One Piece", _draft(title="Renamed"))
    assert entry["title"] == "Renamed"
    assert "One Piece" in note
    assert len(calls) == 1


# 6
def test_a_failed_save_changes_nothing(controller, renames, monkeypatch):
    calls, _fail = renames
    _library(controller, {"title": "One Piece", "url": PILL, "source": "mangapill.com"})
    controller.state.add_downloaded_chapter("One Piece", "1")

    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", broken)
    entry, problem = edit_series.save(controller, "One Piece", _draft(title="Renamed"))
    assert entry is None
    assert problem == "Could not save your library: disk full"
    assert _entry(controller, "One Piece") == {"title": "One Piece", "url": PILL,
                                              "source": "mangapill.com"}
    assert controller.state.has_manga_history("One Piece")
    assert calls == []


def test_a_failed_rename_puts_the_title_back(controller, renames, monkeypatch):
    calls, _fail = renames
    _library(controller, {"title": "One Piece", "url": PILL, "source": "mangapill.com"})

    def broken(old, new):
        raise RuntimeError("state locked")

    monkeypatch.setattr(controller.state, "rename_manga", broken)
    entry, problem = edit_series.save(controller, "One Piece", _draft(title="Renamed"))
    assert entry is None
    assert problem == "The series could not be renamed: state locked"
    assert [m["title"] for m in controller.config.get("manga", [])] == ["One Piece"]
    assert calls == []


# 7
def test_the_first_source_of_an_auto_series_records_the_baseline_first(controller):
    _library(controller, {"title": "Dropped", "status": "reading", "sources": []})
    controller.state.library.raise_read_elsewhere_upto("Dropped", 12)
    assert controller.state.library.get_last_chapter("Dropped") in (None, "")
    entry, problem = edit_series.save(controller, "Dropped", _draft(title="Dropped"))
    assert problem == ""
    assert entry["sources"] == [{"url": PILL, "source": "mangapill.com"}]
    assert str(controller.state.library.get_last_chapter("Dropped")) in ("12", "12.0")


def test_a_failed_baseline_saves_nothing(controller, monkeypatch):
    _library(controller, {"title": "Dropped", "status": "reading", "sources": []})
    controller.state.library.raise_read_elsewhere_upto("Dropped", 12)

    def broken(store, title):
        raise OSError("read-only")

    # The store has __slots__: patch its class, not the instance.
    monkeypatch.setattr(LibraryStore, "ensure_download_baseline", broken)
    entry, problem = edit_series.save(controller, "Dropped", _draft(title="Dropped"))
    assert entry is None
    assert problem == ("Nothing was saved: where automatic downloads start could not be "
                       "recorded (OSError).")
    assert _entry(controller, "Dropped")["sources"] == []


def test_a_manual_series_records_no_baseline(controller, monkeypatch):
    _library(controller, {"title": "Dropped", "mode": "manual", "sources": []})
    controller.state.library.raise_read_elsewhere_upto("Dropped", 12)
    asked = []
    monkeypatch.setattr(LibraryStore, "ensure_download_baseline",
                        lambda store, title: asked.append(title))
    entry, problem = edit_series.save(controller, "Dropped", _draft(title="Dropped"))
    assert (problem, asked) == ("", [])


# 8
def test_a_series_removed_meanwhile_says_so(controller):
    _library(controller, {"title": "Berserk", "url": DEX, "source": "mangadex.org"})
    assert edit_series.save(controller, "One Piece", _draft()) == (
        None, "This series is no longer in your library.")
    assert [m["title"] for m in controller.config.get("manga", [])] == ["Berserk"]
