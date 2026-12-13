"""One import row in its editor (S38: D6, section 6.4) at 1100 x 750 in
the dark theme, over the import view-model and the engine's session over
invented lists: each control is there exactly when its flag says, each
press changes the row through the session, and the address field is
emptied once it is used."""

from __future__ import annotations

import pytest

from .import_fakes import CHOICE, LINKED, MERGED, NEW, bring, importer  # noqa: F401
from .test_import_dialog import _open, _step
from .test_library_shelf import _activate, _click
from .test_settings_general import _settled

PILL = "https://mangapill.com/manga/2/blue-lock"
CONTROLS = ("editorImport", "editorTitle", "editorSetTitle", "editorFind",
            "editorRemoveSource", "editorAddress", "editorUseAddress", "editorAuto")


def _edit(qtbot, quick_window, find, made, key):
    dialog = _open(qtbot, quick_window, find, made)
    made.vm.edit(key)
    editor = _step(qtbot, dialog, "edit")
    _settled(qtbot, editor)
    return dialog, editor


def _press(qtbot, quick_window, item):
    bring(qtbot, item)
    _click(quick_window, item)


def _shown(find, editor):
    return [name for name in CONTROLS if find(editor, name).isVisible()]


# 13
def test_a_new_row_shows_its_controls(qtbot, importer, quick_window, find,  # noqa: F811
                                      named_items, assert_quiet):
    _dialog, editor = _edit(qtbot, quick_window, find, importer, NEW)
    # Being read with no source yet: auto-download is shown, held back
    # with its reason (the engine's "blocked").
    assert importer.session.view(NEW).auto == "blocked"
    assert _shown(find, editor) == ["editorImport", "editorTitle", "editorSetTitle",
                                    "editorFind", "editorAddress", "editorUseAddress",
                                    "editorAuto"]
    view = importer.session.view(NEW)
    assert find(editor, "editorHeading").property("text") == importer.vm.editor.property(
        "heading")
    assert find(editor, "editorTitle").property("text") == view.title
    assert find(editor, "editorSourceText").property("text") == "Source: None"
    assert find(editor, "editorLink").isVisible() is False
    assert find(editor, "editorFollow").isVisible() is False
    assert find(editor, "editorMessage").isVisible() is False
    assert_quiet(quick_window)


def test_a_linked_row_shows_no_control(qtbot, importer, quick_window, find,  # noqa: F811
                                       assert_quiet):
    _dialog, editor = _edit(qtbot, quick_window, find, importer, LINKED)
    assert _shown(find, editor) == []
    assert find(editor, "editorFacts").isVisible() is True
    assert_quiet(quick_window)


def test_import_title_and_the_finder(qtbot, importer, quick_window, find,  # noqa: F811
                                     assert_quiet):
    _dialog, editor = _edit(qtbot, quick_window, find, importer, NEW)
    _activate(qtbot, quick_window)
    _press(qtbot, quick_window, find(editor, "editorImport"))
    qtbot.waitUntil(lambda: importer.session.view(NEW).select is False, timeout=2000)
    assert find(editor, "editorImport").property("checked") is False
    find(editor, "editorTitle").setProperty("text", "Blue Lock Again")
    _press(qtbot, quick_window, find(editor, "editorSetTitle"))
    qtbot.waitUntil(lambda: importer.session.view(NEW).title == "Blue Lock Again",
                    timeout=2000)
    _press(qtbot, quick_window, find(editor, "editorFind"))
    dialogs = quick_window.services.dialogs
    qtbot.waitUntil(lambda: dialogs.kind == "finder", timeout=2000)
    assert quick_window.services.edit_series.finder.owner == "import"
    dialogs.reject(dialogs.serial)
    qtbot.waitUntil(lambda: dialogs.kind == "import", timeout=2000)
    assert importer.vm.property("step") == "edit"  # the import stayed under it
    assert_quiet(quick_window)


def test_the_address_then_auto_download_then_removing_the_source(  # noqa: F811
        qtbot, importer, quick_window, find, assert_quiet):
    _dialog, editor = _edit(qtbot, quick_window, find, importer, NEW)
    _activate(qtbot, quick_window)
    address = find(editor, "editorAddress")
    address.setProperty("text", PILL)
    _press(qtbot, quick_window, find(editor, "editorUseAddress"))
    qtbot.waitUntil(lambda: importer.session.view(NEW).source_url == PILL, timeout=2000)
    assert address.property("text") == ""
    qtbot.waitUntil(lambda: find(editor, "editorSourceText").property("text")
                    == f"Source: {PILL}", timeout=2000)
    remove = find(editor, "editorRemoveSource")
    qtbot.waitUntil(remove.isVisible, timeout=2000)
    toggle = find(editor, "editorAuto")
    qtbot.waitUntil(toggle.isVisible, timeout=2000)
    _press(qtbot, quick_window, toggle)
    qtbot.waitUntil(lambda: importer.session.view(NEW).auto_download is True, timeout=2000)
    _press(qtbot, quick_window, remove)
    qtbot.waitUntil(lambda: importer.session.view(NEW).source_url is None, timeout=2000)
    assert importer.session.view(NEW).auto_download is False
    message = find(editor, "editorMessage")
    qtbot.waitUntil(message.isVisible, timeout=2000)
    assert message.property("problem") == importer.vm.editor.property("message")
    assert_quiet(quick_window)


@pytest.mark.parametrize(("key", "name"), [(CHOICE, "editorLink"), (MERGED, "editorFollow")])
def test_link_and_follow_choices(qtbot, importer, quick_window, find, named_items,  # noqa: F811
                                 key, name, assert_quiet):
    _dialog, editor = _edit(qtbot, quick_window, find, importer, key)
    group = find(editor, name)
    assert group.isVisible() is True
    choices = importer.vm.editor.property("linkChoices" if name == "editorLink"
                                          else "followChoices")
    rows = [row for i in range(len(choices)) for row in named_items(group, f"{name}_{i}")]
    assert [r.property("text") for r in rows] == [c["text"] for c in choices]
    target = next(i for i, c in enumerate(choices) if not c["current"])
    _activate(qtbot, quick_window)
    _press(qtbot, quick_window, rows[target])
    if name == "editorLink":
        wanted = choices[target]["value"] or None
        qtbot.waitUntil(lambda: importer.session.view(key).link_to == wanted, timeout=2000)
    else:
        wanted = choices[target]["value"]
        qtbot.waitUntil(lambda: importer.session.view(key).follow == wanted, timeout=2000)
    assert_quiet(quick_window)
