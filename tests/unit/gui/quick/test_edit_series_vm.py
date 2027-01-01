"""The "Edit series" dialog's view model: the draft, the notes under the
addresses, when it can be saved, the save (publish, page, cover, close,
toast) and the "Find a source" step."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from memanga.gui import tracker_texts
from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.core.nav import Nav
from memanga.gui.quick.viewmodels import edit_series as es
from memanga.gui.quick.viewmodels.edit_series import EditSeriesViewModel
from memanga.gui.tracker_detail import progress_facts

PILL = "https://mangapill.com/manga/2/one-piece"
DEX = "https://mangadex.org/title/abc/one-piece"
ONE_PIECE = {"title": "One Piece", "status": "reading", "mode": "manual",
             "url": PILL, "source": "mangapill.com"}


@pytest.fixture
def nav(qapp):
    return Nav()


@pytest.fixture
def dialogs(qapp):
    return Dialogs()


@pytest.fixture
def covers(monkeypatch):
    """``find_cover`` answers ``answer`` and records its arguments."""
    import memanga.gui.cover_fallback as cf

    stub = SimpleNamespace(answer=None, calls=[])

    def find_cover(config, domain, url, title):
        stub.calls.append((domain, url, title))
        return stub.answer

    monkeypatch.setattr(cf, "find_cover", find_cover)
    return stub


@pytest.fixture
def renames(monkeypatch):
    import memanga.downloader as downloader

    calls = []
    monkeypatch.setattr(downloader, "rename_manga_downloads",
                        lambda folder, old, new: calls.append((old, new)) or [])
    return calls


@pytest.fixture
def vm(controller, nav, dialogs, covers, renames, caplog):
    """The view model on the test controller; a slot error (logged by
    ``guarded``) fails the test."""
    caplog.set_level(logging.WARNING, logger="memanga.gui.quick")
    made = EditSeriesViewModel(controller, nav, dialogs)
    yield made
    made.close()
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


def _p(vm, name):
    return vm.property(name)


def _library(controller, *entries):
    controller.config.set("manga", [dict(e) for e in entries])


def _entry(controller, title):
    return next((m for m in controller.config.get("manga", []) if m.get("title") == title), None)


def _published(event_bus, controller):
    seen = []
    controller.events.subscribe("library_updated", seen.append)
    return seen


def _find_result(vm, event_bus, url, title="One Piece", source="mangapill.com"):
    """One search in the finder answering one result; returns its seq."""
    finder = vm.finder
    finder.search()
    seq = finder._seq
    event_bus.publish("source_choice_result",
                      {"seq": seq, "title": title, "source": source, "url": url})
    event_bus.poll()
    return seq


# 9
def test_open_fills_the_draft(vm, controller, dialogs):
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    assert dialogs.kind == "edit"
    assert (_p(vm, "title"), _p(vm, "primary"), _p(vm, "backupOn")) == ("One Piece", PILL, False)
    assert (_p(vm, "backup"), _p(vm, "delay"), _p(vm, "focusField")) == ("", 2, "title")
    assert _p(vm, "canSave") is False  # nothing changed yet
    vm.open("One Piece")
    assert dialogs.depth == 1


def test_open_for_backup_turns_the_toggle_on_and_names_the_field(vm, controller, dialogs):
    _library(controller, dict(ONE_PIECE))
    vm.openForBackup("One Piece")
    assert (_p(vm, "backupOn"), _p(vm, "focusField")) == (True, "backup")
    assert (_p(vm, "backupNote"), _p(vm, "backupTone")) == (es.BACKUP_EMPTY, "ink3")
    # An empty backup is no backup: still nothing to save.
    assert _p(vm, "canSave") is False


def test_an_unknown_series_opens_nothing(vm, controller, dialogs):
    _library(controller, dict(ONE_PIECE))
    vm.open("Berserk")
    assert dialogs.depth == 0


# 10
@pytest.mark.parametrize("primary, backup, has_source, expected", [
    (PILL, "", True, ("Detected mangapill.com", "accent", es.BACKUP_EMPTY, "ink3")),
    ("https://example.org/manga/1", "", True, (es.UNSUPPORTED, "red", es.BACKUP_EMPTY, "ink3")),
    ("mangapill.com/manga/2", "", True, (es.INVALID, "red", es.BACKUP_EMPTY, "ink3")),
    ("", "", True, (es.KEEPS_SOURCE, "red", es.BACKUP_EMPTY, "ink3")),
    ("", "", False, (es.NO_SOURCE, "ink3", es.BACKUP_EMPTY, "ink3")),
    (PILL, DEX, True, ("Detected mangapill.com", "accent", "Detected mangadex.org", "accent")),
    (PILL, PILL, True, ("Detected mangapill.com", "accent",
                        "The backup must be a different address.", "red")),
    (PILL, "https://example.org/x", True, ("Detected mangapill.com", "accent",
                                           "No scraper for this site yet.", "red")),
    (PILL, "nope", True, ("Detected mangapill.com", "accent",
                          "Enter the full address, starting with https://.", "red")),
    ("", DEX, False, (es.NO_SOURCE, "ink3", es.PRIMARY_FIRST, "red")),
])
def test_notes(primary, backup, has_source, expected):
    assert (*es.primary_note(primary, has_source), *es.backup_note(primary, backup)) == expected


# 11
def test_can_save_needs_a_change_and_no_problem(vm, controller):
    _library(controller, dict(ONE_PIECE), {"title": "Berserk", "url": DEX,
                                           "source": "mangadex.org"})
    vm.open("One Piece")
    vm.setTitle("One Piece ")
    assert _p(vm, "canSave") is False  # the same once trimmed
    vm.setTitle("Berserk")
    assert _p(vm, "titleProblem") == "'Berserk' is already in your library"
    assert _p(vm, "canSave") is False
    vm.setTitle("One Piece")
    vm.setPrimary("https://example.org/manga/1")
    assert _p(vm, "canSave") is False
    vm.setPrimary(DEX)
    assert _p(vm, "canSave") is True
    vm.setPrimary(PILL)
    vm.setBackupOn(True)
    vm.setBackup(PILL)
    assert _p(vm, "canSave") is False  # the same address twice
    vm.setBackupOn(False)
    assert _p(vm, "canSave") is False  # a backup toggled off is no change
    vm.setDelay(9)
    assert _p(vm, "canSave") is False  # the delay counts only with a backup
    vm.setBackupOn(True)
    vm.setBackup(DEX)
    assert _p(vm, "canSave") is True


# 12 (ported: test_source_free_entry_shows_no_source_and_takes_a_url)
def test_source_free_entry_shows_no_source_and_takes_a_url(vm, controller, dialogs):
    _library(controller, {"title": "Planned", "status": "plan", "mode": "manual",
                          "sources": []})
    vm.open("Planned")
    assert (_p(vm, "primaryNote"), _p(vm, "primaryTone")) == (es.NO_SOURCE, "ink3")
    vm.setPrimary(DEX)
    assert (_p(vm, "primaryNote"), _p(vm, "primaryTone")) == ("Detected mangadex.org", "accent")
    assert vm.save() is True
    saved = _entry(controller, "Planned")
    assert saved["sources"] == [{"url": DEX, "source": "mangadex.org"}]
    assert "url" not in saved and "source" not in saved
    assert controller.toasts.shown == [
        ("Source set. Nothing downloads by itself: this series is on Manual.", "success")]
    assert dialogs.depth == 0


# 13 (ported: test_choose_source_writes_the_source_only)
def test_choose_source_writes_the_source_only(vm, controller, dialogs, event_bus):
    _library(controller, {"title": "Dropped", "status": "reading", "sources": []})
    controller.state.library.raise_read_elsewhere_upto("Dropped", 12)
    before = dict(_entry(controller, "Dropped"))
    vm.open("Dropped")
    vm.find("primary")
    assert (dialogs.kind, dialogs.depth) == ("finder", 2)
    _find_result(vm, event_bus, PILL, title="Dropped")
    vm.finder.choose(0)
    assert (dialogs.kind, dialogs.depth) == ("edit", 1)
    assert _p(vm, "primary") == PILL
    assert vm.save() is True
    saved = _entry(controller, "Dropped")
    assert ({k: v for k, v in saved.items() if k != "sources"}
            == {k: v for k, v in before.items() if k != "sources"})
    assert saved["sources"] == [{"url": PILL, "source": "mangapill.com"}]
    assert str(controller.state.library.get_last_chapter("Dropped")) == "12"
    assert controller.worker.checks == [] and controller.worker.downloads == []
    facts = progress_facts(saved, controller.state)
    assert controller.toasts.shown == [(tracker_texts.source_set_text(facts), "success")]


def test_the_finder_chosen_for_an_import_row_changes_no_edit_dialog(vm, controller, dialogs):
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    vm.find("primary")
    vm.finder.cancel()
    assert (dialogs.kind, dialogs.depth) == ("edit", 1)
    vm.finder.open("One Piece", "import")
    vm.finder.results.append("One Piece", "mangadex.org", DEX)
    vm.finder.choose(0)
    assert vm.finder.owner == "import"
    assert _p(vm, "primary") == PILL
    assert _p(vm, "canSave") is False


# 14
def test_an_empty_backup_field_removes_the_backup(vm, controller):
    _library(controller, {"title": "One Piece", "fallback_delay_days": 4,
                          "sources": [{"url": PILL, "source": "mangapill.com"},
                                      {"url": DEX, "source": "mangadex.org"}]})
    vm.open("One Piece")
    assert (_p(vm, "backupOn"), _p(vm, "backup"), _p(vm, "delay")) == (True, DEX, 4)
    vm.setBackup("")
    assert vm.save() is True
    saved = _entry(controller, "One Piece")
    assert saved["sources"] == [{"url": PILL, "source": "mangapill.com"}]
    assert "fallback_delay_days" not in saved


def test_toggle_off_removes_the_backup(vm, controller):
    _library(controller, {"title": "One Piece", "fallback_delay_days": 4,
                          "sources": [{"url": PILL, "source": "mangapill.com"},
                                      {"url": DEX, "source": "mangadex.org"}]})
    vm.open("One Piece")
    vm.setBackupOn(False)
    assert vm.save() is True
    saved = _entry(controller, "One Piece")
    assert saved["sources"] == [{"url": PILL, "source": "mangapill.com"}]
    assert "fallback_delay_days" not in saved


# 15
def test_save_publishes_closes_and_toasts(vm, controller, dialogs, event_bus):
    _library(controller, dict(ONE_PIECE))
    seen = _published(event_bus, controller)
    vm.open("One Piece")
    vm.setBackupOn(True)
    vm.setBackup(DEX)
    vm.setDelay(3)
    assert vm.save() is True
    event_bus.poll()
    assert seen == [{"title": "One Piece", "action": "edit"}]
    assert dialogs.depth == 0 and vm.is_open is False
    assert controller.toasts.shown == [("Changes saved", "success")]
    assert _entry(controller, "One Piece")["fallback_delay_days"] == 3


def test_a_rename_moves_the_series_page(vm, controller, nav, renames):
    _library(controller, dict(ONE_PIECE))
    nav.openDetail("One Piece")
    vm.open("One Piece")
    vm.setTitle("One Piece (2023)")
    assert vm.save() is True
    assert (nav.page, nav.mangaKey) == ("detail", "One Piece (2023)")
    assert renames == [("One Piece", "One Piece (2023)")]
    assert _entry(controller, "One Piece") is None


@pytest.mark.parametrize("names, said", [
    (["One Piece - Chapter 1.cbz"], "1 download stayed in the folder One Piece"),
    (["One Piece - Chapter 1.cbz", "Chapter 2"], "2 downloads stayed in the folder One Piece"),
])
def test_downloads_that_stay_behind_are_told(vm, controller, monkeypatch, tmp_path, names, said):
    import memanga.downloader as downloader

    monkeypatch.setattr(downloader, "rename_manga_downloads",
                        lambda folder, old, new: [tmp_path / name for name in names])
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    vm.setTitle("Renamed")
    vm.setTitle("Renamed: Again")
    assert vm.save() is True
    text, kind = controller.toasts.shown[-1]
    assert said in text and "taken in Renamed Again" in text
    assert kind == "warning"


def test_a_rename_elsewhere_leaves_the_page(vm, controller, nav):
    _library(controller, dict(ONE_PIECE))
    nav.go("library")
    vm.open("One Piece")
    vm.setTitle("Renamed")
    assert vm.save() is True
    assert nav.page == "library"


# 16
def test_the_cover_is_looked_up_again_only_without_a_cover(vm, controller, covers, event_bus):
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    vm.setTitle("Renamed")
    covers.answer = "https://x.test/cover.jpg"
    assert vm.save() is True
    event_bus.poll()
    assert covers.calls == [("mangapill.com", PILL, "Renamed")]
    assert _entry(controller, "Renamed")["cover_url"] == "https://x.test/cover.jpg"

    covers.calls.clear()
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    vm.setPrimary(DEX)
    assert vm.save() is True
    assert covers.calls == [("mangadex.org", DEX, "One Piece")]

    covers.calls.clear()
    _library(controller, dict(ONE_PIECE, cover_url="https://x.test/old.jpg"))
    vm.open("One Piece")
    vm.setTitle("Covered")
    assert vm.save() is True
    assert covers.calls == []

    _library(controller, dict(ONE_PIECE))
    controller.network.is_online = False
    vm.open("One Piece")
    vm.setTitle("Offline")
    assert vm.save() is True
    assert covers.calls == []


def test_a_delay_change_looks_up_no_cover(vm, controller, covers):
    _library(controller, {"title": "One Piece", "fallback_delay_days": 4,
                          "sources": [{"url": PILL, "source": "mangapill.com"},
                                      {"url": DEX, "source": "mangadex.org"}]})
    vm.open("One Piece")
    vm.setDelay(6)
    assert vm.save() is True
    assert covers.calls == []


# 17
def test_a_failed_save_keeps_the_dialog_open(vm, controller, dialogs, monkeypatch):
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    vm.setPrimary(DEX)

    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", fail)
    assert vm.save() is False
    assert _p(vm, "saveError") == "Could not save your library: disk full"
    assert dialogs.kind == "edit" and vm.is_open is True
    assert controller.toasts.shown == []
    assert _entry(controller, "One Piece")["url"] == PILL


def test_nothing_is_saved_without_a_change_or_while_closing(vm, controller, dialogs):
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    assert vm.save() is False
    vm.setPrimary(DEX)
    controller.closing = True
    assert vm.save() is False
    assert _entry(controller, "One Piece")["url"] == PILL


# 18
def test_pending_downloads_block_a_rename_until_they_end(vm, controller, event_bus):
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    vm.setTitle("Renamed")
    assert _p(vm, "canSave") is True
    controller.worker.unfinished.add("One Piece")
    event_bus.publish("download_queued", {"title": "One Piece"})
    event_bus.poll()
    assert _p(vm, "titleProblem") == (
        "Wait for this series' downloads to finish before renaming it.")
    assert _p(vm, "canSave") is False
    assert vm.save() is False
    # Cancelled: the job's own last event comes before it has stopped.
    event_bus.publish("download_cancelled", {"task_id": "One Piece:3"})
    event_bus.poll()
    assert _p(vm, "canSave") is False
    controller.worker.unfinished.discard("One Piece")
    event_bus.publish("download_settled", {"task_id": "One Piece:3",
                                           "title": "One Piece"})
    event_bus.poll()
    assert _p(vm, "titleProblem") == ""
    assert _p(vm, "canSave") is True


# 19
def test_a_found_address_fills_the_field_it_was_asked_for(vm, controller, dialogs, event_bus):
    _library(controller, dict(ONE_PIECE))
    filled = []
    vm.fieldFilled.connect(lambda field, url: filled.append((field, url)))
    vm.openForBackup("One Piece")
    vm.find("backup")
    assert vm.finder.property("query") == "One Piece"
    _find_result(vm, event_bus, DEX, source="mangadex.org")
    vm.finder.choose(0)
    assert filled == [("backup", DEX)]
    assert (_p(vm, "primary"), _p(vm, "backup"), _p(vm, "backupOn")) == (PILL, DEX, True)
    assert _p(vm, "canSave") is True
    assert (dialogs.kind, dialogs.depth) == ("edit", 1)


def test_find_asks_only_for_a_known_field_while_open(vm, controller, dialogs):
    _library(controller, dict(ONE_PIECE))
    vm.find("primary")
    assert dialogs.depth == 0
    vm.open("One Piece")
    vm.find("title")
    assert dialogs.depth == 1


# 20
def test_closing_the_edit_dialog_closes_the_finder(vm, controller, dialogs):
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    vm.find("primary")
    vm.finder.search()
    assert vm.finder.property("running") is True
    vm.cancel()
    assert dialogs.depth == 0
    assert vm.finder.is_open is False and vm.is_open is False
    assert controller.worker.search_cancels == ["source_choice"]


def test_close_all_closes_both(vm, controller, dialogs):
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    vm.find("primary")
    dialogs.close_all()
    assert vm.finder.is_open is False and vm.is_open is False


def test_without_a_backend_nothing_opens(qapp):
    made = EditSeriesViewModel(None, None, Dialogs())
    made.open("One Piece")
    assert made.is_open is False
    assert made.property("canSave") is False
    made.close()


# ── "Swap with primary" ─────────────────────────────────────────────

TWO = {"title": "One Piece", "status": "reading", "mode": "manual",
       "sources": [{"url": PILL, "source": "mangapill.com"},
                   {"url": DEX, "source": "mangadex.org"}], "fallback_delay_days": 3}


def test_the_draft_swap_swaps_fields_only(vm, controller, dialogs):
    _library(controller, dict(TWO))
    controller.state.set_pending_backup("One Piece", "7", "mangadex.org", DEX + "/7")
    vm.open("One Piece")
    assert _p(vm, "canSwap") is True
    filled = []
    vm.fieldFilled.connect(lambda field, url: filled.append((field, url)))
    vm.swap()
    assert (_p(vm, "primary"), _p(vm, "backup")) == (DEX, PILL)
    assert filled == [("primary", DEX), ("backup", PILL)]
    assert _entry(controller, "One Piece")["sources"][0]["url"] == PILL  # nothing written
    assert list(controller.state.get_all_pending_backups("One Piece")) == ["7"]
    assert vm.save() is True
    assert [s["url"] for s in _entry(controller, "One Piece")["sources"]] == [DEX, PILL]
    assert controller.state.get_all_pending_backups("One Piece") == {}


def test_swap_needs_the_backup_on_and_both_addresses(vm, controller):
    _library(controller, dict(ONE_PIECE))
    vm.open("One Piece")
    assert _p(vm, "canSwap") is False
    vm.setBackupOn(True)
    assert _p(vm, "canSwap") is False
    vm.setBackup(DEX)
    assert _p(vm, "canSwap") is True
    vm.setBackupOn(False)
    assert _p(vm, "canSwap") is False
    vm.swap()
    assert _p(vm, "primary") == PILL


def test_an_edit_that_keeps_the_primary_keeps_the_pending_records(vm, controller):
    _library(controller, dict(TWO))
    controller.state.set_pending_backup("One Piece", "7", "mangadex.org", DEX + "/7")
    vm.open("One Piece")
    vm.setDelay(5)
    assert vm.save() is True
    assert list(controller.state.get_all_pending_backups("One Piece")) == ["7"]


def test_the_chapter_i_am_on_is_shown_and_saved(vm, controller):
    _library(controller, {**ONE_PIECE, "external_threshold": 1350.0})
    vm.open("One Piece")
    assert (_p(vm, "chapter"), _p(vm, "canSave")) == ("1350", False)
    vm.setChapter("1350.0")
    assert _p(vm, "canSave") is False
    vm.setChapter(".")
    assert _p(vm, "canSave") is False
    vm.setTitle("Two Piece")
    assert _p(vm, "canSave") is False
    vm.setChapter("135.5")
    assert _p(vm, "canSave") is True
    assert vm.save() is True
    assert _entry(controller, "Two Piece")["external_threshold"] == 135.5


def test_the_chapter_i_am_on_can_be_cleared(vm, controller):
    _library(controller, {**ONE_PIECE, "external_threshold": 1350.0})
    vm.open("One Piece")
    vm.setChapter("")
    assert vm.save() is True
    assert _entry(controller, "One Piece") == {**ONE_PIECE, "external_threshold": 0}
    vm.open("One Piece")
    assert (_p(vm, "chapter"), _p(vm, "canSave")) == ("", False)
