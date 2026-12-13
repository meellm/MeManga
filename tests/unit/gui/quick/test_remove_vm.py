"""The "Remove series" view model: one dialog for both entry points, the
texts and the boxes, the removal with its page and toast, and a failed
write that keeps the dialog."""

from __future__ import annotations

import logging

import pytest

from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.core.nav import Nav
from memanga.gui.quick.viewmodels import remove as rv
from memanga.gui.quick.viewmodels.remove import RemoveSeriesViewModel

from .test_remove_series import TITLE, FakeTrash, tracked  # noqa: F401  (fixture)

TEXTS = ("title", "dialogTitle", "question", "effects", "hasFiles", "filesLabel", "purgeLabel",
         "deleteFiles", "purge", "saveError")


@pytest.fixture
def nav(qapp):
    return Nav()


@pytest.fixture
def dialogs(qapp):
    return Dialogs()


@pytest.fixture
def trash(tmp_path):
    return FakeTrash(tmp_path)


@pytest.fixture
def vm(controller, nav, dialogs, trash, caplog):
    caplog.set_level(logging.WARNING, logger="memanga.gui.quick")
    made = RemoveSeriesViewModel(controller, nav, dialogs, trash=trash)
    yield made
    made.close()
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


def _p(vm, name):
    return vm.property(name)


def _texts(vm):
    return {name: _p(vm, name) for name in TEXTS}


def _titles(controller):
    return [m.get("title") for m in controller.config.get("manga", [])]


# 14 (ported)
def test_both_entry_points_show_the_same_dialog(vm, controller, tracked, nav, dialogs):
    nav.go("library")
    vm.open(TITLE)
    assert (dialogs.kind, dialogs.depth) == ("remove", 1)
    from_library = _texts(vm)
    dialogs.reject(dialogs.serial)
    nav.openDetail(TITLE)
    vm.open(TITLE)
    assert (dialogs.kind, dialogs.depth) == ("remove", 1)
    assert _texts(vm) == from_library
    assert from_library["dialogTitle"] == f"Remove {TITLE}?"
    assert from_library["question"] == (
        f"{TITLE} leaves your library. Your tracker accounts are not changed.")
    assert from_library["effects"] == f"{rv.KEPT_TEXT}\n{rv.FILES_KEPT_TEXT}"
    assert (from_library["purge"], from_library["deleteFiles"]) == (False, False)
    vm.open(TITLE)  # a second call while open does nothing
    assert dialogs.depth == 1


def test_an_unknown_series_opens_nothing(vm, controller, tracked, dialogs):
    vm.open("Gone")
    vm.open("")
    assert dialogs.depth == 0


# 15 (ported)
def test_cancel_changes_nothing(vm, controller, tracked, dialogs, trash):
    vm.open(TITLE)
    vm.setPurge(True)
    vm.setDeleteFiles(True)
    dialogs.reject(dialogs.serial)
    assert vm.is_open is False
    assert _titles(controller) == [TITLE, "Other"]
    assert controller.state.get_downloaded_chapters(TITLE) == ["1"]
    assert (tracked / TITLE / "Chapter 1.pdf").exists()
    assert trash.moved == []
    assert vm.remove() is False  # closed: nothing


# 16
def test_the_files_box_needs_downloaded_chapters_and_a_folder(vm, controller, tracked, dialogs):
    vm.open(TITLE)
    assert (_p(vm, "hasFiles"), _p(vm, "filesLabel")) == (
        True, "Also delete 1 downloaded chapter from this device")
    dialogs.reject(dialogs.serial)

    controller.state.add_downloaded_chapter(TITLE, "2")
    vm.open(TITLE)
    assert _p(vm, "filesLabel") == "Also delete 2 downloaded chapters from this device"
    dialogs.reject(dialogs.serial)

    # Recorded chapters without the folder: no box.
    (tracked / TITLE / "Chapter 1.pdf").unlink()
    (tracked / TITLE).rmdir()
    vm.open(TITLE)
    assert (_p(vm, "hasFiles"), _p(vm, "filesLabel")) == (False, "")
    vm.setDeleteFiles(True)  # ignored without the box
    assert _p(vm, "deleteFiles") is False
    dialogs.reject(dialogs.serial)

    # The folder without recorded chapters: no box either.
    (tracked / "Other" / "x").mkdir()
    for chapter in controller.state.get_downloaded_chapters("Other"):
        controller.state.remove_downloaded_chapter("Other", chapter)
    vm.open("Other")
    assert _p(vm, "hasFiles") is False


# 17
@pytest.mark.parametrize("purge, files, effects", [
    (False, False, f"{rv.KEPT_TEXT}\n{rv.FILES_KEPT_TEXT}"),
    (True, False, f"{rv.purged_text(TITLE)}\n{rv.FILES_KEPT_TEXT}"),
    (False, True, f"{rv.KEPT_TEXT}\nIts downloaded files are moved to the Trash."),
    (True, True, f"{rv.purged_text(TITLE)}\nIts downloaded files are moved to the Trash."),
])
def test_effects_follow_the_boxes(vm, controller, tracked, purge, files, effects):
    vm.open(TITLE)
    vm.setPurge(purge)
    vm.setDeleteFiles(files)
    assert _p(vm, "effects") == effects
    assert rv.purged_text(TITLE) == (
        f"Read progress and download history saved under '{TITLE}' are deleted. "
        "This can't be undone.")


# 18
def test_remove_from_the_series_page_shows_the_library(vm, controller, tracked, nav):
    nav.openDetail(TITLE)
    vm.open(TITLE)
    assert vm.remove() is True
    assert nav.page == "library"


def test_remove_from_the_library_keeps_the_page(vm, controller, tracked, nav):
    nav.openDetail("Other")
    vm.open(TITLE)  # from another series' page (as the library menu would)
    assert vm.remove() is True
    assert (nav.page, nav.mangaKey) == ("detail", "Other")


# 19 (S23: the toast offers Undo; the files go when the offer ends)
def test_remove_toasts_and_closes(vm, controller, tracked, dialogs, trash):
    vm.open(TITLE)
    vm.setDeleteFiles(True)
    assert vm.remove() is True
    assert dialogs.depth == 0 and vm.is_open is False
    assert _titles(controller) == ["Other"]
    assert controller.toasts.shown == [(f"Removed '{TITLE}'.", "success")]
    assert controller.toasts.actions[0][0] == "Undo"
    assert trash.moved == []
    controller.toasts.leave()
    assert trash.moved == [tracked / TITLE]


def test_a_refused_trash_at_the_end_says_the_files_stayed(vm, controller, tracked, trash):
    trash.refuse = True
    vm.open(TITLE)
    vm.setDeleteFiles(True)
    vm.setPurge(True)
    assert vm.remove() is True
    controller.toasts.leave()
    assert controller.toasts.shown[-1] == (
        f"The files of '{TITLE}' could not be moved to the Trash and stay in your "
        "download folder.", "warning")
    assert (tracked / TITLE / "Chapter 1.pdf").exists()


@pytest.mark.parametrize("purge, files", [(False, False), (True, False), (False, True),
                                          (True, True)])
def test_undo_is_offered_for_every_removal(vm, controller, tracked, purge, files):
    vm.open(TITLE)
    vm.setPurge(purge)
    vm.setDeleteFiles(files)
    assert vm.remove() is True
    assert controller.toasts.shown == [(f"Removed '{TITLE}'.", "success")]
    assert controller.toasts.actions[0][0] == "Undo"
    assert controller.undo.pending() is True


def test_nothing_is_deleted_while_the_offer_stands(vm, controller, tracked, trash):
    vm.open(TITLE)
    vm.setPurge(True)
    vm.setDeleteFiles(True)
    vm.remove()
    state = controller.state
    assert state.get_downloaded_chapters(TITLE) == ["1"] and state.is_chapter_read(TITLE, "1")
    assert any(h["title"] == TITLE for h in state.get_download_history(200))
    assert (tracked / TITLE / "Chapter 1.pdf").exists()
    assert trash.moved == []


@pytest.mark.parametrize("end", ["timeout", "replaced", "flush"])
def test_the_offer_ending_carries_out_the_chosen_deletions(vm, controller, tracked, trash,
                                                           end):
    vm.open(TITLE)
    vm.setPurge(True)
    vm.setDeleteFiles(True)
    vm.remove()
    if end == "timeout":
        controller.toasts.leave()
    elif end == "replaced":
        controller.undo.offer("Another", "info", restore=lambda: "")
    else:
        controller.undo.flush()
    state = controller.state
    assert not state.is_chapter_read(TITLE, "1")
    assert all(h["title"] != TITLE for h in state.get_download_history(200))
    assert trash.moved == [tracked / TITLE]


def test_closing_carries_out_a_pending_deletion(controller, nav, dialogs, trash, tracked):
    made = RemoveSeriesViewModel(controller, nav, dialogs, trash=trash)
    made.open(TITLE)
    made.setDeleteFiles(True)
    made.remove()
    controller.shutdown()
    assert trash.moved == [tracked / TITLE]
    made.close()


def test_undo_after_both_boxes_restores_everything(vm, controller, tracked, trash, nav):
    controller.state.set_reading_progress(TITLE, "1")
    vm.open(TITLE)
    vm.setPurge(True)
    vm.setDeleteFiles(True)
    vm.remove()
    controller.toasts.act()
    assert _titles(controller) == [TITLE, "Other"]
    assert controller.toasts.shown[-1] == (f"Restored '{TITLE}'.", "success")
    state = controller.state
    assert state.is_chapter_read(TITLE, "1") and state.get_downloaded_chapters(TITLE) == ["1"]
    assert state.get_reading_progress(TITLE)["last_chapter"] == "1"
    assert any(h["title"] == TITLE for h in state.get_download_history(200))
    assert (tracked / TITLE / "Chapter 1.pdf").exists()
    controller.undo.flush()
    assert trash.moved == []


def test_a_failed_save_keeps_the_dialog_open(vm, controller, tracked, dialogs, monkeypatch):
    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", broken)
    vm.open(TITLE)
    assert vm.remove() is False
    assert _p(vm, "saveError") == "Could not save your library: disk full"
    assert dialogs.kind == "remove" and vm.is_open is True
    assert controller.toasts.shown == []
    assert _titles(controller) == [TITLE, "Other"]


# 20
def test_a_title_with_markup_is_shown_as_typed(vm, controller, tracked):
    title = "<b>Bold</b> & <i>Co</i>"
    controller.config.set("manga", [{"title": title}])
    vm.open(title)
    assert _p(vm, "dialogTitle") == f"Remove {title}?"
    assert _p(vm, "question").startswith(f"{title} leaves your library.")
    vm.setPurge(True)
    assert f"saved under '{title}'" in _p(vm, "effects")


# 21
def test_nothing_happens_while_closing(vm, controller, tracked, dialogs):
    controller.closing = True
    vm.open(TITLE)
    assert dialogs.depth == 0
    controller.closing = False
    vm.open(TITLE)
    controller.closing = True
    assert vm.remove() is False
    assert _titles(controller) == [TITLE, "Other"]


def test_without_a_backend_nothing_opens(qapp, trash):
    made = RemoveSeriesViewModel(None, None, Dialogs(), trash=trash)
    made.open(TITLE)
    assert made.is_open is False
    assert made.remove() is False
    assert made.property("effects") == f"{rv.KEPT_TEXT}\n{rv.FILES_KEPT_TEXT}"
