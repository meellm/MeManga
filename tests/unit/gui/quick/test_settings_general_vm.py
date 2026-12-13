"""The General tab's view-model (``App.settings.general``, S28: ST05, ST06,
ST07, ST08, ST09, MO07) over the real settings draft with the
application's fields, a fake config, a fake worker and fake pickers: the
format with its image types, Browse, the directory hint, the preview, the
save with its corrections and notices, the worker after a save. Ports the
General-tab tests of ``pages/test_pages.py::TestSettingsPage``."""

from __future__ import annotations

import weakref
from types import SimpleNamespace

import pytest

from memanga.gui.quick.core import settings_general as general
from memanga.gui.quick.platform.pickers import FakePickers

from .test_settings_general import GeneralConfig


class Worker:
    def __init__(self):
        self.limits = []

    def set_max_concurrent_downloads(self, value):
        self.limits.append(value)
        return value


@pytest.fixture
def made(qapp, tmp_path):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    folder = tmp_path / "Manga"
    folder.mkdir()
    config = GeneralConfig()
    config.set("delivery.download_dir", str(folder))
    toasts = []
    worker = Worker()
    controller = SimpleNamespace(
        config=config, worker=worker,
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind, duration)))
    pickers = FakePickers()
    vm = SettingsViewModel(controller, Nav(), None, pickers=pickers)
    found = SimpleNamespace(vm=vm, g=vm.general, config=config, toasts=toasts, worker=worker,
                            pickers=pickers, folder=folder, tmp=tmp_path)
    yield found
    vm.close()


# 12
def test_format_choice_groups_the_image_types(made):
    assert [c["value"] for c in made.g.formatChoices] == ["pdf", "epub", "cbz", "zip", "images"]
    assert [c["label"] for c in made.g.imageChoices] == ["JPG", "PNG", "WebP"]
    assert (made.g.formatChoice, made.g.showImageTypes) == ("pdf", False)
    made.vm.set("output_format", "png")
    assert (made.g.formatChoice, made.g.imageChoice, made.g.showImageTypes) == (
        "images", "png", True)
    made.g.setFormat("cbz")
    assert made.vm.values["output_format"] == "cbz"
    made.g.setFormat("docx")
    assert made.vm.values["output_format"] == "cbz"


# 13
def test_choosing_images_takes_the_last_image_type(made):
    made.g.setFormat("images")
    assert made.vm.values["output_format"] == "jpg"
    made.g.setImageType("webp")
    assert made.vm.values["output_format"] == "webp"
    made.g.setFormat("epub")
    assert made.g.imageChoice == "webp"
    made.g.setFormat("images")
    assert made.vm.values["output_format"] == "webp"
    made.g.setImageType("gif")
    assert made.vm.values["output_format"] == "webp"


# 14
def test_browse_drafts_the_chosen_folder(made):
    chosen = str(made.tmp / "Comics")
    made.pickers.answers = [chosen]
    made.g.browse()
    assert made.pickers.calls == [("folder", "Select the download directory",
                                   str(made.folder), "")]
    assert made.vm.values["download_dir"] == chosen
    assert made.vm.dirty is True
    assert made.config.saves == 0  # nothing is saved yet


def test_a_cancelled_browse_changes_nothing(made):
    made.g.browse()
    assert len(made.pickers.calls) == 1
    assert made.vm.values["download_dir"] == str(made.folder)
    assert made.vm.dirty is False


# 15
def test_the_directory_hint_shows_while_the_folder_differs(made):
    assert made.g.directoryHint == ""
    made.vm.set("download_dir", str(made.tmp / "Other"))
    assert made.g.directoryHint == "Chapters already downloaded stay in the old folder."
    made.vm.set("download_dir", f"  {made.folder}  ")
    assert made.g.directoryHint == ""
    made.vm.set("download_dir", str(made.tmp / "Other"))
    made.vm.discard()
    assert made.g.directoryHint == ""


# 16
def test_the_preview_follows_template_and_format(made):
    assert made.g.namingPreview == "Chainsaw Man - Chapter 0001.000.pdf"
    made.vm.set("naming_template", "{title}/{chapter}")
    made.g.setFormat("epub")
    assert made.g.namingPreview == "Chainsaw Man/0001.000.epub"
    made.vm.set("naming_template", "{nope}")
    assert made.g.namingPreview == "{nope}.epub"
    assert made.g.concurrentHint == "Chapters downloading at once, at most 2 from one source."
    assert made.g.variables == ["{title}", "{chapter}", "{source}", "{date}"]


# 17
def test_save_writes_the_five_values(made):
    target = made.tmp / "Comics"
    made.vm.set("download_dir", str(target))
    made.g.setFormat("cbz")
    made.vm.set("data_saver", True)
    made.vm.set("max_concurrent", 5)
    made.vm.set("naming_template", "{title} {chapter}")
    assert made.vm.save() is True
    data = made.config.data
    assert data["delivery"]["download_dir"] == str(target)
    assert data["delivery"]["output_format"] == "cbz"
    assert data["mangadex"]["data_saver"] is True
    assert data["gui"]["max_concurrent_downloads"] == 5
    assert data["delivery"]["naming_template"] == "{title} {chapter}"
    assert made.config.saves == 1
    assert made.toasts[-1] == ("Settings saved", "success", None)
    assert not target.exists()  # the page creates nothing on disk


# 18
def test_save_pushes_concurrency_to_the_worker_only_when_it_changed(made):
    made.vm.set("data_saver", True)
    made.vm.save()
    assert made.worker.limits == []
    made.vm.set("max_concurrent", "6")
    made.vm.save()
    assert made.worker.limits == [6]


def test_the_first_run_folder_survives_an_unrelated_save(made):
    from memanga.gui.quick.core.download_location import CONFIRMED_KEY, FOLDER_KEY

    chosen = made.tmp / "Chosen"
    chosen.mkdir()
    # The first-run dialog's choice, saved after the draft was read.
    made.config.set(FOLDER_KEY, str(chosen))
    made.config.set(CONFIRMED_KEY, True)
    made.config.save()
    made.vm.set("data_saver", True)
    assert made.vm.save() is True
    assert made.config.get(FOLDER_KEY) == str(chosen)
    assert made.vm.values["download_dir"] == str(chosen)


# 19
def test_an_empty_directory_refuses_the_save(made):
    focus = []
    made.vm.fieldFocusRequested.connect(focus.append)
    made.vm.set("download_dir", "   ")
    assert made.vm.save() is False
    assert made.vm.errors == {"download_dir": "Choose a download directory."}
    assert focus == ["download_dir"]
    assert made.toasts[-1][:2] == (
        "Settings were not saved. Choose a download directory.", "error")
    assert made.config.saves == 0
    a_file = made.tmp / "notes.txt"
    a_file.write_text("x", encoding="utf-8")
    made.vm.set("download_dir", str(a_file))
    assert made.vm.save() is False
    assert made.vm.errors == {"download_dir": "This is a file, not a folder. Choose a folder."}


# 20
def test_a_replaced_template_is_said_in_the_toast_and_shown_in_the_field(made):
    made.vm.set("naming_template", "{source} only")
    assert made.vm.save() is True
    assert made.config.data["delivery"]["naming_template"] == general.DEFAULT_TEMPLATE
    assert made.vm.values["naming_template"] == general.DEFAULT_TEMPLATE
    assert made.toasts[-1] == ("Settings saved. " + general.TEMPLATE_REPLACED, "warning",
                               10_000)


# 21
def test_the_format_note_and_the_save_notice_for_kindle_delivery(made):
    made.g.setFormat("cbz")
    assert made.g.formatNote == ""  # saved to disk, not sent
    # The delivery mode is drafted on the Kindle & email tab; the note
    # follows the draft, not the saved config.
    made.vm.set("delivery_mode", "email")
    assert made.g.formatNote == general.kindle_notice("email", "cbz")
    made.g.setFormat("pdf")
    assert made.g.formatNote == ""
    made.g.setFormat("cbz")
    assert made.g.formatNote == general.kindle_notice("email", "cbz")
    assert made.vm.save() is True
    assert made.config.data["delivery"]["mode"] == "email"
    assert made.toasts[-1] == ("Settings saved. " + general.kindle_notice("email", "cbz"),
                               "warning", 10_000)
    made.g.setFormat("epub")
    assert made.g.formatNote == ""


# 22
def test_general_is_the_first_built_tab(made):
    assert made.vm.tabs[0] == {"value": "general", "label": "General"}
    assert (made.vm.tab, made.vm.hasFooter) == ("general", True)
    assert {"download_dir", "output_format", "data_saver", "max_concurrent",
            "naming_template"} <= set(made.vm.values)


def test_a_closed_settings_page_and_its_general_tab_go_with_the_last_reference(qapp):
    """No reference cycle keeps them (the General child holds its parent
    weakly; the draft keeps its effect and notice as weak calls)."""
    import gc

    from memanga.gui.quick.core.dialogs import Dialogs
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    controller = SimpleNamespace(config=GeneralConfig(), worker=Worker(),
                                 toast=lambda text, kind="info", duration=None: None)
    nav = Nav()
    gc.disable()
    try:
        vm = SettingsViewModel(controller, nav, Dialogs(), pickers=FakePickers(["/x"]))
        vm.general.browse()
        vm.set("max_concurrent", 4)
        vm.save()
        vm.close()
        gone = weakref.ref(vm)
        gone_general = weakref.ref(vm.general)
        del vm
        assert gone() is None
        assert gone_general() is None
    finally:
        gc.enable()


# S45 6: the title bar switch over the window chrome rule.
TITLE_BAR = "native_title_bar"
HINT = "Takes effect the next time MeManga starts."
FAILED_HINT = ("MeManga's own title bar did not work here last time. Turn this off to try it "
               "again. Takes effect the next time MeManga starts.")
SYSTEMS = [("linux", "xcb", False), ("linux", "wayland", True), ("win32", "windows", True),
           ("darwin", "cocoa", True)]


def _page(made, /, platform="linux", session="xcb", app=None):
    """A settings page over ``made``'s config on ``platform`` under the
    window system ``session``, with ``app`` as its application
    settings."""
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    return SettingsViewModel(made.vm._controller, None, None, pickers=made.pickers,
                             app_settings=app,
                             general={"platform": platform, "session": session})


def _stored(made, /):
    return made.config.data["gui"].get(TITLE_BAR, "missing")


@pytest.mark.parametrize("platform, session, on", SYSTEMS)
def test_the_title_bar_switch_shows_the_systems_default(made, platform, session, on):
    vm = _page(made, platform, session)
    try:
        assert vm.values[TITLE_BAR] is on
        assert vm.general.titleBarHint == HINT
        # Saving another setting leaves the key missing.
        vm.set("data_saver", True)
        assert vm.save() is True
        assert _stored(made) == "missing"
        assert vm.values[TITLE_BAR] is on
    finally:
        vm.close()


@pytest.mark.parametrize("platform, session, on", SYSTEMS)
def test_moving_the_title_bar_switch_writes_the_choice(made, platform, session, on):
    vm = _page(made, platform, session)
    try:
        vm.set(TITLE_BAR, not on)
        assert vm.save() is True
        assert _stored(made) is (not on)
        assert vm.values[TITLE_BAR] is (not on)
        # Back again: the choice is written, not the key removed.
        vm.set(TITLE_BAR, on)
        assert vm.save() is True
        assert _stored(made) is on
    finally:
        vm.close()


# The key missing (X11: MeManga's bar), false or true, with a failure
# recorded.
@pytest.mark.parametrize("stored", [None, False, True])
def test_turning_the_title_bar_switch_off_forgets_a_recorded_failure(made, stored):
    from .test_chrome_select import AppSettings

    if stored is not None:
        made.config.set("gui.native_title_bar", stored)
    app = AppSettings({"chrome/failed": "move"})
    vm = _page(made, "linux", "xcb", app)
    try:
        # The system bar is what the next start uses, so the switch is on.
        assert vm.values[TITLE_BAR] is True
        assert vm.general.titleBarHint == FAILED_HINT
        vm.set("data_saver", True)  # another change keeps the failure
        assert vm.save() is True
        assert app.values == {"chrome/failed": "move"}
        assert _stored(made) == ("missing" if stored is None else stored)
        vm.set(TITLE_BAR, False)
        assert vm.save() is True
        assert _stored(made) is False
        assert app.values == {}
        assert vm.values[TITLE_BAR] is False
        assert vm.general.titleBarHint == HINT
        assert vm.dirty is False
    finally:
        vm.close()


def test_a_failure_recorded_while_the_page_is_open_is_kept(made):
    from .test_chrome_select import AppSettings

    made.config.set("gui.native_title_bar", False)
    app = AppSettings()
    vm = _page(made, "win32", "windows", app)
    try:
        assert vm.values[TITLE_BAR] is False
        # The bar fails during this run (a refused move).
        app.values["chrome/failed"] = "move"
        vm.set("data_saver", True)
        assert vm.save() is True
        assert app.values == {"chrome/failed": "move"}
        assert _stored(made) is False
        assert vm.values[TITLE_BAR] is True
    finally:
        vm.close()


def test_a_reset_removes_the_title_bar_key(made):
    made.config.set("gui.native_title_bar", True)
    vm = _page(made, "linux", "xcb")
    try:
        assert vm.values[TITLE_BAR] is True
        vm.resetToDefaults()
        assert _stored(made) == "missing"
        assert vm.values[TITLE_BAR] is False
    finally:
        vm.close()


# S45 6
@pytest.mark.parametrize("platform, shown", [("linux", True), ("win32", True),
                                             ("darwin", True), ("freebsd", False)])
def test_the_title_bar_row_is_there_only_where_a_title_bar_of_its_own_exists(
        made, platform, shown):
    from memanga.gui.quick.viewmodels.settings_general import GeneralSettings

    general_vm = GeneralSettings(made.vm, made.vm._controller, made.pickers, platform=platform)
    try:
        assert general_vm.titleBarRow is shown
        assert general_vm.titleBarHint == HINT
    finally:
        general_vm.deleteLater()
