""""Where should downloads go?" (S43: FR05) over the first run's
view-model and the real config: the layout, the focus and the folder,
Enter and "Use this folder", the reason a folder cannot be used, Browse,
and the ways out."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core.download_location import CONFIRMED_KEY

from .first_run_fakes import first_run  # noqa: F401
from .test_edit_series_dialog import focused, wait_depth, wait_dialog
from .test_library_shelf import _activate, _click, _key, _scene


def _open(qtbot, quick_window, find, made):
    made.start()
    return wait_dialog(qtbot, quick_window, find, "downloadLocationLoader",
                       "downloadLocationDialog")


# 14, 17
def test_the_layout_and_the_field(qtbot, first_run, quick_window, find,  # noqa: F811
                                  assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)
    panel = find(dialog, "dialogPanel")
    field = find(dialog, "folderField")
    browse = find(dialog, "folderBrowse")
    window = quick_window.window

    assert find(dialog, "dialogTitle").property("text") == "Where should downloads go?"
    assert panel.property("width") == pytest.approx(540, abs=0.5)
    left = _scene(panel).x()
    assert left == pytest.approx((window.width() - 540) / 2, abs=2)
    assert _scene(field).x() == pytest.approx(left + 28, abs=2)
    assert 80 <= browse.property("width") <= 100
    assert field.property("width") == pytest.approx(484 - 8 - browse.property("width"), abs=2)
    assert field.property("height") == pytest.approx(41, abs=2)
    assert _scene(browse).x() == pytest.approx(_scene(field).x() + field.property("width") + 8,
                                               abs=2)
    assert field.property("text") == str(first_run.config.download_dir)
    qtbot.waitUntil(lambda: focused(quick_window) == "folderField", timeout=2000)
    assert find(dialog, "folderProblem").property("visible") is False
    keep, use = find(dialog, "folderKeep"), find(dialog, "folderUse")
    assert (keep.property("text"), use.property("text")) == ("Keep current folder",
                                                             "Use this folder")
    assert _scene(use).x() + use.property("width") == pytest.approx(left + 540 - 28, abs=2)
    assert find(dialog, "folderHint").property("text") == \
        "You can change it later in Settings → General."
    assert_quiet(quick_window)


# 14
def test_enter_with_an_unusable_folder_says_why_and_stays(qtbot, first_run,  # noqa: F811
                                                          quick_window, find, tmp_path,
                                                          assert_quiet):
    from PySide6.QtCore import Qt

    a_file = tmp_path / "file.txt"
    a_file.write_text("x", encoding="utf-8")
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)
    first_run.vm.setFolderText(str(a_file))
    field = find(dialog, "folderField")
    qtbot.waitUntil(lambda: field.property("text") == str(a_file), timeout=2000)
    qtbot.waitUntil(lambda: focused(quick_window) == "folderField", timeout=2000)

    _key(quick_window, Qt.Key.Key_Return)

    problem = find(dialog, "folderProblem")
    qtbot.waitUntil(lambda: problem.property("visible") is True, timeout=2000)
    assert "not a directory" in problem.property("problem")
    assert quick_window.services.dialogs.depth == 1
    assert focused(quick_window) == "folderField"
    assert not first_run.config.get(CONFIRMED_KEY)
    assert_quiet(quick_window)


# 14
def test_use_this_folder_saves_it(qtbot, first_run, quick_window, find,  # noqa: F811
                                  tmp_path, assert_quiet):
    from memanga.config import Config

    chosen = tmp_path / "Manga"
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)
    first_run.vm.setFolderText(str(chosen))

    _click(quick_window, find(dialog, "folderUse"))

    qtbot.waitUntil(lambda: first_run.reloads == ["download folder"], timeout=2000)
    saved = Config(first_run.config.config_dir)
    assert saved.get("delivery.download_dir") == str(chosen)
    assert saved.get(CONFIRMED_KEY) is True
    assert_quiet(quick_window)


# 6, 14
def test_browse_fills_the_field(qtbot, first_run, quick_window, find,  # noqa: F811
                                tmp_path, assert_quiet):
    first_run.pickers.answers = [str(tmp_path)]
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)
    browse = find(dialog, "folderBrowse")
    assert browse.property("text") == "Browse…"

    _click(quick_window, browse)

    field = find(dialog, "folderField")
    qtbot.waitUntil(lambda: field.property("text") == str(tmp_path), timeout=2000)
    assert first_run.pickers.calls[0][:2] == ("folder", "Select Download Directory")
    assert_quiet(quick_window)


# 14
@pytest.mark.parametrize("way", ["escape", "keep", "close"])
def test_every_way_out_keeps_the_folder_and_is_recorded(qtbot, first_run,  # noqa: F811
                                                        quick_window, find, way,
                                                        assert_quiet):
    from PySide6.QtCore import Qt

    before = first_run.config.get("delivery.download_dir")
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)
    first_run.vm.setFolderText("/elsewhere")

    if way == "escape":
        qtbot.waitUntil(lambda: focused(quick_window) == "folderField", timeout=2000)
        _key(quick_window, Qt.Key.Key_Escape)
    else:
        _click(quick_window, find(dialog, "folderKeep" if way == "keep" else "dialogClose"))

    qtbot.waitUntil(lambda: first_run.config.get(CONFIRMED_KEY) is True, timeout=2000)
    assert first_run.config.get("delivery.download_dir") == before
    assert first_run.reloads == []
    # The browser question follows (the probe found the components missing).
    qtbot.waitUntil(lambda: quick_window.services.dialogs.kind == "browserAsk", timeout=2000)
    first_run.vm.skipBrowsers()
    wait_depth(qtbot, quick_window, 0)
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_dialog(qtbot, first_run, quick_window, find,  # noqa: F811
                                          dialog_walk, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, first_run)
    qtbot.waitUntil(lambda: focused(quick_window) == "folderField", timeout=2000)
    names = dialog_walk(quick_window, dialog)
    assert names[0] == "folderField"
    assert_quiet(quick_window)
