"""Removing a series, without Qt (ports of the widget's TestMangaRemoval):
history and files are kept unless asked, files only ever go to the trash
(a fake one here), and a failed write changes nothing."""

from __future__ import annotations

import os

import pytest

from memanga.gui.quick.core import remove_series as rs

TITLE = "Test Manga"


class FakeTrash:
    """Records what it was given; moves it out of the folder (as the real
    trash does) unless ``refuse`` is set."""

    def __init__(self, tmp_path, name="Trash"):
        self.name = name
        self.moved = []
        self.refuse = False
        self.bin = tmp_path / "bin"
        self.bin.mkdir()

    def trash_name(self):
        return self.name

    def move_to_trash(self, path):
        if self.refuse:
            raise OSError("the Trash isn't available for it")
        self.moved.append(path)
        os.rename(path, self.bin / path.name)
        return str(self.bin / path.name)


@pytest.fixture
def trash(tmp_path):
    return FakeTrash(tmp_path)


@pytest.fixture
def tracked(controller, tmp_path):
    """Two series with history and a downloaded file each."""
    downloads = tmp_path / "dl"
    controller.config.set("delivery.download_dir", str(downloads))
    controller.config.set("manga", [{"title": TITLE, "url": "https://mangapill.com/manga/1/t"},
                                    {"title": "Other"}])
    state = controller.state
    for title in (TITLE, "Other"):
        state.add_downloaded_chapter(title, "1")
        state.add_download_history(title, "1", "pdf")
        chapter = downloads / title / "Chapter 1.pdf"
        chapter.parent.mkdir(parents=True)
        chapter.write_bytes(b"pdf")
    state.mark_chapter_read(TITLE, "1")
    return downloads


@pytest.fixture
def published(controller):
    seen = []
    controller.events.subscribe("library_updated", seen.append)
    return seen


def _titles(controller):
    return [m.get("title") for m in controller.config.get("manga", [])]


def _history(controller):
    return [(h["title"], h["chapter"]) for h in controller.state.get_download_history(200)]


# 1 (ported)
def test_default_keeps_history_and_files(controller, tracked, trash, published, event_bus):
    removal, problem = rs.remove(controller, TITLE, purge=False, delete_files=False,
                                 trash=trash)
    assert problem == ""
    assert _titles(controller) == ["Other"]
    assert controller.state.get_downloaded_chapters(TITLE) == ["1"]
    assert controller.state.is_chapter_read(TITLE, "1")
    assert sorted(_history(controller)) == [("Other", "1"), (TITLE, "1")]
    assert (tracked / TITLE / "Chapter 1.pdf").exists()
    assert trash.moved == []
    event_bus.poll()
    assert published == [{"title": TITLE, "action": "remove"}]
    assert (removal.purged, removal.files) == (False, "kept")


# 2 (ported)
def test_opt_in_deletes_history_but_not_files(controller, tracked, trash):
    removal, _problem = rs.remove(controller, TITLE, purge=True, delete_files=False,
                                  trash=trash)
    assert controller.state.get_downloaded_chapters(TITLE) == []
    assert not controller.state.is_chapter_read(TITLE, "1")
    assert _history(controller) == [("Other", "1")]
    assert (tracked / TITLE / "Chapter 1.pdf").exists()
    assert (removal.purged, removal.files) == (True, "kept")


# 3 (ported)
def test_opt_in_deletes_history_logged_before_a_rename(controller, tracked, trash):
    controller.state.rename_manga(TITLE, "Renamed")
    controller.config.set("manga", [{"title": "Renamed"}, {"title": "Other"}, {"title": TITLE}])
    # A new series reuses the old title and logs its own download.
    controller.state.add_download_history(TITLE, "9", "pdf")
    rs.remove(controller, "Renamed", purge=True, delete_files=False, trash=trash)
    assert _titles(controller) == ["Other", TITLE]
    assert sorted(_history(controller)) == [("Other", "1"), (TITLE, "9")]
    assert (tracked / TITLE / "Chapter 1.pdf").exists()


def test_purge_after_renaming_history_without_a_state_entry(controller, tracked, trash,
                                                            monkeypatch):
    import memanga.downloader as downloader
    from memanga.gui.quick.core import edit_series

    monkeypatch.setattr(downloader, "rename_manga_downloads", lambda *args: False)
    controller.state.remove_manga(TITLE)
    assert TITLE not in controller.state.get("manga", {})
    draft = edit_series.draft_of(controller.config.get("manga")[0])
    draft["title"] = "Renamed"
    assert edit_series.save(controller, TITLE, draft)[1] == ""
    assert _titles(controller) == ["Renamed", "Other"]
    controller.state.add_download_history(TITLE, "9", "pdf")
    rs.remove(controller, "Renamed", purge=True, delete_files=False, trash=trash)
    assert sorted(_history(controller)) == [("Other", "1"), (TITLE, "9")]
    assert list(tracked.rglob("*.pdf"))


# 4 (ported, against the library view-model)
def test_library_counts_ignore_kept_history(controller, tracked, trash, qapp):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.viewmodels.library import LibraryViewModel

    rs.remove(controller, TITLE, purge=False, delete_files=False, trash=trash)
    library = LibraryViewModel(controller, Nav())
    try:
        library.refresh()
        assert library.property("total") == 1
        assert library.property("chips")[0]["count"] == "1"  # chips carry text
    finally:
        library.close()


# 5
def test_files_go_to_the_trash_and_nowhere_else(controller, tracked, trash):
    removal, _problem = rs.remove(controller, TITLE, purge=True, delete_files=True,
                                  trash=trash)
    assert trash.moved == [tracked / TITLE]
    assert (trash.bin / TITLE / "Chapter 1.pdf").read_bytes() == b"pdf"  # nothing unlinked
    assert (tracked / "Other" / "Chapter 1.pdf").exists()
    assert removal.files == "moved"
    assert rs.removed_text(removal, "Trash") == (
        f"Removed '{TITLE}', its history and its files (now in the Trash).", "success")


# 6
def test_moved_files_drop_the_downloaded_records_but_keep_progress(controller, tracked, trash):
    rs.remove(controller, TITLE, purge=False, delete_files=True, trash=trash)
    assert controller.state.get_downloaded_chapters(TITLE) == []
    assert controller.state.is_chapter_read(TITLE, "1")
    assert (TITLE, "1") in _history(controller)
    assert controller.state.get_downloaded_chapters("Other") == ["1"]


# 7
def test_a_refused_trash_keeps_the_files_and_the_removal_stands(controller, tracked, trash):
    trash.refuse = True
    removal, problem = rs.remove(controller, TITLE, purge=False, delete_files=True,
                                 trash=trash)
    assert problem == ""
    assert _titles(controller) == ["Other"]
    assert (tracked / TITLE / "Chapter 1.pdf").exists()
    assert controller.state.get_downloaded_chapters(TITLE) == ["1"]
    assert removal.files == "refused"
    assert rs.removed_text(removal, "Trash") == (
        f"Removed '{TITLE}'. Its history was kept. Its files could not be moved to the "
        "Trash and stay in your download folder.", "warning")


# 8
def test_an_unsafe_folder_is_never_offered_or_moved(controller, tracked, trash, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.pdf").write_bytes(b"keep")
    folder = tracked / TITLE
    (folder / "Chapter 1.pdf").unlink()
    folder.rmdir()
    folder.symlink_to(elsewhere, target_is_directory=True)
    assert rs.files_folder(controller, TITLE) is None
    removal, _problem = rs.remove(controller, TITLE, purge=False, delete_files=True,
                                  trash=trash)
    assert trash.moved == []
    assert removal.files == "kept"
    assert (elsewhere / "keep.pdf").exists() and folder.is_symlink()


def test_a_missing_folder_is_none(controller, tracked):
    assert rs.files_folder(controller, TITLE) == tracked / TITLE
    assert rs.files_folder(controller, "Nothing Here") is None


# 9
def test_a_failed_save_changes_nothing(controller, tracked, trash, published, event_bus,
                                       monkeypatch):
    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", broken)
    removal, problem = rs.remove(controller, TITLE, purge=True, delete_files=True,
                                 trash=trash)
    assert removal is None
    assert problem == "Could not save your library: disk full"
    assert _titles(controller) == [TITLE, "Other"]
    assert sorted(_history(controller)) == [("Other", "1"), (TITLE, "1")]
    assert trash.moved == []
    event_bus.poll()
    assert published == []


# 10
def test_pending_downloads_of_the_series_are_cancelled(controller, tracked, trash):
    worker = controller.worker
    worker.series_tasks = {TITLE: [f"{TITLE}:1", f"{TITLE}:3"], "Other": ["Other:1"],
                           f"{TITLE} II": [f"{TITLE} II:1"]}
    removal, _problem = rs.remove(controller, TITLE, purge=False, delete_files=False,
                                  trash=trash)
    assert worker.actions == [("cancel_download", f"{TITLE}:1"),
                              ("cancel_download", f"{TITLE}:3")]
    assert removal.cancelled == 2


def test_only_the_removed_series_downloads_are_cancelled(controller, tracked, trash):
    # Task ids are "<title>:<chapter>": the id text of "Re:Zero" chapter 1
    # starts with "Re:", yet it is not a chapter of "Re".
    controller.config.set("manga", [*controller.config.get("manga"),
                                    {"title": "Re"}, {"title": "Re:Zero"}])
    worker = controller.worker
    worker.series_tasks = {"Re": ["Re:1"], "Re:Zero": ["Re:Zero:1"]}
    removal, _problem = rs.remove(controller, "Re", purge=False, delete_files=False,
                                  trash=trash)
    assert worker.actions == [("cancel_download", "Re:1")]
    assert removal.cancelled == 1
    assert "Re:Zero" in _titles(controller)


def test_a_worker_without_the_lookup_cancels_nothing():
    from types import SimpleNamespace
    assert rs.cancel_downloads(SimpleNamespace(worker=object()), TITLE) == 0
    assert rs.cancel_downloads(SimpleNamespace(worker=None), TITLE) == 0
    assert rs.cancel_downloads(SimpleNamespace(), TITLE) == 0


# 11
def test_the_removal_carries_the_entry_and_its_place(controller, tracked, trash):
    entry = dict(controller.config.get("manga")[0])
    removal, _problem = rs.remove(controller, TITLE, purge=False, delete_files=False,
                                  trash=trash)
    assert (removal.title, removal.entry, removal.index) == (TITLE, entry, 0)
    other, _problem = rs.remove(controller, "Other", purge=False, delete_files=False,
                                trash=trash)
    assert other.index == 0


# 12
@pytest.mark.parametrize("name", ["Trash", "Recycle Bin"])
def test_removed_text(name):
    def text(purged, files):
        return rs.removed_text(rs.Removal("A", {}, 0, purged, files, 0), name)

    assert text(False, "kept") == ("Removed 'A'. Its history and files were kept.", "success")
    assert text(True, "kept") == (
        "Removed 'A' and the history saved under that title. Files were kept.", "success")
    assert text(False, "moved") == (
        f"Removed 'A'. Its files are in the {name}; its history was kept.", "success")
    assert text(True, "moved") == (
        f"Removed 'A', its history and its files (now in the {name}).", "success")
    assert text(True, "refused") == (
        f"Removed 'A' and the history saved under that title. Its files could not be moved "
        f"to the {name} and stay in your download folder.", "warning")


# 13
def test_a_series_removed_meanwhile_says_so(controller, tracked, trash):
    assert rs.remove(controller, "Gone", purge=True, delete_files=True, trash=trash) == (
        None, "This series is no longer in your library.")
    assert _titles(controller) == [TITLE, "Other"]


def test_downloaded_count(controller, tracked):
    controller.state.add_downloaded_chapter(TITLE, "2")
    assert rs.downloaded_count(controller, TITLE) == 2
    assert rs.downloaded_count(controller, "Nothing Here") == 0


# ── S23: deletions held back for Undo ──────────────────────────────

def _deferred(controller, trash, title=TITLE, purge=True, files=True):
    removal, problem = rs.remove(controller, title, purge=purge, delete_files=files,
                                 trash=trash, defer=True)
    assert problem == ""
    return removal


def test_nothing_is_deleted_while_the_offer_stands(controller, tracked, trash, published,
                                                   event_bus):
    removal = _deferred(controller, trash)
    assert _titles(controller) == ["Other"]
    assert (removal.purged, removal.files) == (False, "kept")
    assert (removal.pending_purge, removal.pending_files) == (True, True)
    assert controller.state.get_downloaded_chapters(TITLE) == ["1"]
    assert controller.state.is_chapter_read(TITLE, "1")
    assert sorted(_history(controller)) == [("Other", "1"), (TITLE, "1")]
    assert (tracked / TITLE / "Chapter 1.pdf").exists()
    assert trash.moved == []
    event_bus.poll()
    assert published == [{"title": TITLE, "action": "remove"}]


def test_finish_carries_out_the_chosen_deletions(controller, tracked, trash):
    done = rs.finish(controller, _deferred(controller, trash), trash)
    assert (done.purged, done.files) == (True, "moved")
    assert (done.pending_purge, done.pending_files) == (False, False)
    assert _history(controller) == [("Other", "1")]
    assert not controller.state.is_chapter_read(TITLE, "1")
    assert trash.moved == [tracked / TITLE]


def test_finish_with_files_only_drops_the_downloaded_records(controller, tracked, trash):
    done = rs.finish(controller, _deferred(controller, trash, purge=False), trash)
    assert (done.purged, done.files) == (False, "moved")
    assert controller.state.get_downloaded_chapters(TITLE) == []
    assert controller.state.is_chapter_read(TITLE, "1")


def test_finish_with_a_refused_trash_keeps_the_files(controller, tracked, trash):
    trash.refuse = True
    done = rs.finish(controller, _deferred(controller, trash, purge=False), trash)
    assert done.files == "refused"
    assert (tracked / TITLE / "Chapter 1.pdf").exists()


def test_pending_deletions_are_dropped_when_the_title_is_back(controller, tracked, trash):
    removal = _deferred(controller, trash)
    controller.config.set("manga", [*controller.config.get("manga"),
                                    {"title": TITLE.upper()}])
    done = rs.finish(controller, removal, trash)
    assert (done.purged, done.files, done.pending_purge, done.pending_files) == (
        False, "kept", False, False)
    assert sorted(_history(controller)) == [("Other", "1"), (TITLE, "1")]
    assert trash.moved == []


@pytest.mark.parametrize("position", [0, 1, 2])
def test_restore_puts_the_entry_back_in_its_place(controller, tracked, trash, published,
                                                  event_bus, position):
    titles = ["A", "B"]
    titles.insert(position, TITLE)
    entries = {m["title"]: m for m in controller.config.get("manga")}
    controller.config.set("manga", [dict(entries.get(t, {"title": t})) for t in titles])
    removal = _deferred(controller, trash)
    assert rs.restore(controller, removal) == (f"Restored '{TITLE}'.", "success")
    assert _titles(controller) == titles
    assert controller.config.get("manga")[position] == removal.entry
    event_bus.poll()
    assert published[-1] == {"title": TITLE, "action": "add"}


def test_restore_into_a_shorter_list_goes_last(controller, tracked, trash):
    controller.config.set("manga", [{"title": "A"}, {"title": "B"},
                                    dict(controller.config.get("manga")[0])])
    removal = _deferred(controller, trash)
    rs.remove(controller, "A", purge=False, delete_files=False, trash=trash)
    rs.remove(controller, "B", purge=False, delete_files=False, trash=trash)
    rs.restore(controller, removal)
    assert _titles(controller) == [TITLE]


def test_restore_refuses_when_the_title_is_back(controller, tracked, trash):
    removal = _deferred(controller, trash)
    controller.config.set("manga", [*controller.config.get("manga"), {"title": TITLE.lower()}])
    assert rs.restore(controller, removal) == (
        f"'{TITLE}' is already in your library again.", "warning")
    assert _titles(controller) == ["Other", TITLE.lower()]


def test_restore_with_a_failed_save_changes_nothing(controller, tracked, trash, monkeypatch):
    removal = _deferred(controller, trash)

    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", broken)
    assert rs.restore(controller, removal) == ("Could not save your library: disk full",
                                               "error")
    assert _titles(controller) == ["Other"]


def test_the_restored_series_keeps_its_progress(controller, tracked, trash):
    state = controller.state
    state.set_reading_progress(TITLE, "1")
    removal = _deferred(controller, trash)
    rs.restore(controller, removal)
    assert state.is_chapter_read(TITLE, "1")
    assert state.get_downloaded_chapters(TITLE) == ["1"]
    assert state.get_reading_progress(TITLE)["last_chapter"] == "1"
    assert (tracked / TITLE / "Chapter 1.pdf").exists()


def test_cancelled_downloads_are_named_not_restarted(controller, tracked, trash):
    worker = controller.worker
    worker.series_tasks[TITLE] = [f"{TITLE}:2"]
    removal = _deferred(controller, trash, purge=False, files=False)
    assert removal.cancelled == 1
    assert rs.restore(controller, removal) == (
        f"Restored '{TITLE}'. Its cancelled downloads were not restarted.", "success")
    assert worker.actions == [("cancel_download", f"{TITLE}:2")]
    assert worker.downloads == []
