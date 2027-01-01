"""The "Edit series" dialog at 1100 x 750 over the real view-model
with the series page's fake controller: the three ways in from the
series page, the design's boxes, when "Save changes" works, the note
under the address, the backup card, no stray window and Tab order."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .series_fakes import install
from .test_add_manga_dialog import _focus, _type
from .test_download_range import _bottom, _clear_field, _flush, _right
from .test_library_shelf import _activate, _click, _key, _scene

PILL = "https://mangapill.com/manga/2/berserk"
DEX = "https://mangadex.org/title/abc/berserk"
LIBRARY = [
    {"title": "Berserk", "status": "reading", "mode": "manual",
     "sources": [{"url": DEX, "source": "mangadex.org"}]},
]


@pytest.fixture
def editing(quick_services, tmp_path, monkeypatch):
    """The series page and the edit view-model over one fake controller,
    installed before the window is built (ask for it before
    ``quick_window``). The worker records searches and their cancels;
    background tasks are dropped."""
    import memanga.downloader as downloader
    import memanga.gui.cover_fallback as cf
    from memanga.gui.quick.viewmodels.edit_series import EditSeriesViewModel
    from memanga.state import State

    monkeypatch.setattr(cf, "find_cover", lambda *args: None)
    monkeypatch.setattr(downloader, "rename_manga_downloads", lambda *args: False)
    series = install(quick_services, State(config_dir=tmp_path / "state"), LIBRARY)
    controller = series.controller
    controller.tasks = SimpleNamespace(run=lambda fn, done, failed=None: 0)
    searches, cancels = [], []

    def search_manga(query, sources, channel="search"):
        searches.append((query, channel))
        return len(searches)

    controller.worker.search_manga = search_manga
    controller.worker.cancel_search = cancels.append
    quick_services.edit_series.close()
    vm = EditSeriesViewModel(controller, quick_services.nav, quick_services.dialogs)
    quick_services.edit_series = vm
    yield SimpleNamespace(vm=vm, series=series, controller=controller, searches=searches,
                          cancels=cancels)
    vm.close()
    series.vm.close()


@pytest.fixture
def page(qtbot, editing, quick_window, find):
    editing.series.nav.openDetail("Berserk")
    slot = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    found = find(quick_window.window, "page_detail")
    side = find(found, "detailSide")
    qtbot.waitUntil(lambda: side.property("width") > 0, timeout=2000)
    return found


def wait_dialog(qtbot, quick_window, find, loader_name, dialog_name):
    """The dialog ``dialog_name`` of ``loader_name`` once it is open."""
    from PySide6.QtCore import QObject

    loader = find(quick_window.window, loader_name)

    def ready():
        if loader.property("item") is None:
            return False
        popup = loader.findChild(QObject, dialog_name)
        return popup is not None and popup.property("opened") is True

    qtbot.waitUntil(ready, timeout=2000)
    _flush()
    return loader.findChild(QObject, dialog_name)


def open_edit(qtbot, quick_window, find, editing, backup=False):
    if backup:
        editing.vm.openForBackup("Berserk")
    else:
        editing.vm.open("Berserk")
    return wait_dialog(qtbot, quick_window, find, "editLoader", "editDialog")


def wait_depth(qtbot, quick_window, depth):
    qtbot.waitUntil(lambda: quick_window.services.dialogs.depth == depth, timeout=2000)
    _flush()


def focused(quick_window):
    return quick_window.window.activeFocusItem().objectName()


def _entry(editing):
    return editing.controller.config.entry("Berserk")


# 28
def test_change_add_one_and_edit_open_the_dialog(qtbot, editing, page, quick_window, find,
                                                 assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    change, add_one = find(page, "sourcesChange"), find(page, "sourcesAddBackup")
    # The sources card places its rows on its next polish; until then
    # "Add one" lies over "Change" and takes its click.
    qtbot.waitUntil(lambda: _scene(add_one).y() >= _bottom(change), timeout=2000)
    for name in ("sourcesChange", "detailEdit"):
        control = find(page, name)
        _click(quick_window, control)
        dialog = wait_dialog(qtbot, quick_window, find, "editLoader", "editDialog")
        assert find(dialog, "dialogTitle").property("text") == "Edit series"
        title = find(dialog, "editTitle")
        qtbot.waitUntil(lambda: title.property("activeFocus") is True, timeout=2000)
        assert title.property("text") == "Berserk"
        assert find(dialog, "editPrimary").property("text") == DEX
        assert find(dialog, "editBackupFields").property("visible") is False
        _key(quick_window, Qt.Key.Key_Escape)
        wait_depth(qtbot, quick_window, 0)
        qtbot.waitUntil(lambda: control.property("activeFocus") is True, timeout=2000)

    assert (add_one.property("visible"), add_one.property("text")) == (True, "Add one")
    _click(quick_window, add_one)
    dialog = wait_dialog(qtbot, quick_window, find, "editLoader", "editDialog")
    assert find(dialog, "editBackupToggle").property("checked") is True
    backup = find(dialog, "editBackup")
    qtbot.waitUntil(lambda: backup.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


# 29
def test_the_panel_keeps_its_measures(qtbot, editing, page, quick_window, find,
                                         assert_quiet):
    edit = find(page, "detailEdit")
    side = find(page, "detailSide")
    # "Edit" shares the row with "Remove".
    assert edit.property("width") == pytest.approx((side.property("width") - 8) / 2, abs=1)
    assert edit.property("height") == pytest.approx(35, abs=3)
    assert edit.property("text") == "Edit"

    dialog = open_edit(qtbot, quick_window, find, editing, backup=True)
    panel = find(dialog, "dialogPanel")
    assert _scene(panel).x() == pytest.approx(290, abs=1)
    assert panel.property("width") == pytest.approx(520, abs=1)
    top = _scene(panel).y()
    assert top + panel.property("height") / 2 == pytest.approx(375, abs=1)
    assert find(dialog, "dialogTitle").property("px") == pytest.approx(32)
    for name in ("editTitle", "editPrimary", "editBackupCard"):
        point = _scene(find(dialog, name))
        assert (point.x(), find(dialog, name).property("width")) == pytest.approx(
            (318, 464), abs=1), name
    title, primary = find(dialog, "editTitle"), find(dialog, "editPrimary")
    assert title.property("height") == pytest.approx(42, abs=3)
    assert primary.property("height") == pytest.approx(41, abs=3)
    note = find(dialog, "editPrimaryNote")
    assert _scene(note).y() - _bottom(primary) == pytest.approx(7, abs=1)
    assert _right(find(dialog, "editPrimaryFind")) == pytest.approx(782, abs=1)
    card = find(dialog, "editBackupCard")
    backup = find(dialog, "editBackup")
    assert (_scene(backup).x(), backup.property("width")) == pytest.approx((334, 432), abs=1)
    assert backup.property("height") == pytest.approx(39, abs=3)
    assert _right(find(dialog, "editBackupToggle")) == pytest.approx(766, abs=1)
    assert _right(card) == pytest.approx(782, abs=1)
    delay = find(dialog, "editDelay")
    assert delay.property("width") == pytest.approx(48, abs=1)
    assert delay.property("height") == pytest.approx(33, abs=3)
    cancel, save = find(dialog, "editCancel"), find(dialog, "editSave")
    assert _right(save) == pytest.approx(782, abs=1)
    assert _scene(save).x() - _right(cancel) == pytest.approx(10, abs=1)
    assert save.property("height") == pytest.approx(40, abs=3)
    assert save.property("text") == "Save changes"
    assert_quiet(quick_window)


# 30
def test_save_is_disabled_until_something_changed(qtbot, editing, page, quick_window, find,
                                                  assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = open_edit(qtbot, quick_window, find, editing)
    save, title = find(dialog, "editSave"), find(dialog, "editTitle")
    assert save.property("enabled") is False
    _key(quick_window, Qt.Key.Key_Return)  # nothing to save: the dialog stays
    _flush()
    assert quick_window.services.dialogs.kind == "edit"
    _focus(qtbot, title)
    title.setProperty("cursorPosition", len("Berserk"))
    _type(quick_window, "-2")
    qtbot.waitUntil(lambda: save.property("enabled") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    wait_depth(qtbot, quick_window, 0)
    assert [m["title"] for m in editing.controller.config.get("manga")] == ["Berserk-2"]
    assert editing.series.nav.mangaKey == "Berserk-2"
    assert editing.series.toasts == [("Changes saved", "success")]
    assert_quiet(quick_window)


def test_a_typed_wait_can_be_saved_with_a_click(qtbot, editing, page, quick_window, find,
                                                 assert_quiet):
    _activate(qtbot, quick_window)
    editing.controller.config.get("manga")[0]["sources"].append(
        {"url": PILL, "source": "mangapill.com"})
    dialog = open_edit(qtbot, quick_window, find, editing)
    save, delay = find(dialog, "editSave"), find(dialog, "editDelay")
    _clear_field(qtbot, quick_window, delay)
    assert save.property("enabled") is False
    _type(quick_window, "0")
    qtbot.waitUntil(lambda: save.property("enabled") is True, timeout=2000)
    assert editing.vm.delay == 0
    assert_quiet(quick_window)


# 31
def test_the_note_follows_the_address(qtbot, editing, page, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = open_edit(qtbot, quick_window, find, editing)
    primary, note = find(dialog, "editPrimary"), find(dialog, "editPrimaryNote")
    save = find(dialog, "editSave")
    assert (note.property("text"), note.property("tone")) == ("Detected mangadex.org", "accent")
    _clear_field(qtbot, quick_window, primary)
    qtbot.waitUntil(lambda: note.property("tone") == "red", timeout=2000)
    assert note.property("text") == "A series keeps its primary source. Enter its address."
    _type(quick_window, "https://x.test/a")
    qtbot.waitUntil(lambda: note.property("text") == "No scraper for this site.", timeout=2000)
    assert save.property("enabled") is False
    _clear_field(qtbot, quick_window, primary)
    _type(quick_window, "https://mangapill.com/manga/2/berserk")
    qtbot.waitUntil(lambda: note.property("tone") == "accent", timeout=2000)
    assert note.property("text") == "Detected mangapill.com"
    assert save.property("enabled") is True
    assert_quiet(quick_window)


# 32
def test_the_backup_fields_follow_the_toggle(qtbot, editing, page, quick_window, find,
                                             assert_quiet):
    dialog = open_edit(qtbot, quick_window, find, editing)
    card, fields = find(dialog, "editBackupCard"), find(dialog, "editBackupFields")
    short = card.property("height")
    assert fields.property("visible") is False
    _click(quick_window, find(dialog, "editBackupToggle"))
    qtbot.waitUntil(lambda: fields.property("visible") is True, timeout=2000)
    assert editing.vm.property("backupOn") is True
    qtbot.waitUntil(lambda: card.property("height") > short, timeout=2000)
    note = find(dialog, "editBackupNote")
    assert note.property("text") == "Paste the series page on a second site."
    assert note.property("tone") == "ink3"
    assert_quiet(quick_window)


# 35 (ported: test_no_stray_window_at_any_step)
def test_no_stray_window_at_any_step(qtbot, editing, page, quick_window, find, assert_quiet):
    from PySide6.QtGui import QGuiApplication

    def shown():
        return [w for w in QGuiApplication.topLevelWindows() if w.isVisible()]

    assert shown() == [quick_window.window]
    dialog = open_edit(qtbot, quick_window, find, editing)
    assert shown() == [quick_window.window]
    _click(quick_window, find(dialog, "editPrimaryFind"))
    wait_dialog(qtbot, quick_window, find, "finderLoader", "finderDialog")
    assert shown() == [quick_window.window]
    editing.vm.cancel()
    wait_depth(qtbot, quick_window, 0)
    assert shown() == [quick_window.window]
    assert_quiet(quick_window)


# 37
def test_tab_order(qtbot, editing, page, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = open_edit(qtbot, quick_window, find, editing)
    editing.vm.setBackupOn(True)
    editing.vm.setTitle("Berserk 2")  # something to save: the button takes focus
    title = find(dialog, "editTitle")
    qtbot.waitUntil(lambda: title.property("activeFocus") is True, timeout=2000)
    seen = []
    for _ in range(11):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(focused(quick_window))
    assert seen == ["editChapter", "editPrimary", "editPrimaryFind", "editBackupToggle", "editBackup",
                    "editBackupFind", "editDelay", "editCancel", "editSave", "dialogClose",
                    "editTitle"]
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_dialog(qtbot, editing, page, quick_window, find, dialog_walk,
                                          assert_quiet):
    _activate(qtbot, quick_window)
    dialog = open_edit(qtbot, quick_window, find, editing)
    editing.vm.setBackupOn(True)
    editing.vm.setTitle("Berserk 2")
    title = find(dialog, "editTitle")
    qtbot.waitUntil(lambda: title.property("activeFocus") is True, timeout=2000)
    assert dialog_walk(quick_window, dialog) == [
        "editTitle", "editChapter", "editPrimary", "editPrimaryFind", "editBackupToggle", "editBackup",
        "editBackupFind", "editDelay", "editCancel", "editSave", "dialogClose"]
    assert_quiet(quick_window)
