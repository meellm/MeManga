"""The tracker dialog's link steps (S36: TR06, TR09, MO04) at 1100 x 750
in the dark theme: the series card and its pills, picking an entry,
entering an id or address, and the close button while a link job runs.
The state is real; the tracker service and the search are fakes. Titles
and ids are invented."""

from __future__ import annotations

from .test_detail_trackers_card import MAL_ID, TITLE, links  # noqa: F401
from .test_edit_series_dialog import wait_dialog
from .test_library_shelf import _activate, _click, _key, _type
from .test_settings_general import _focused
from .test_tracker_dialog import _step


def _open(qtbot, quick_window, find, links, provider):  # noqa: F811
    links.flow.watch(TITLE)
    links.flow.open(provider)
    return wait_dialog(qtbot, quick_window, find, "trackerLoader", "trackerDialog")


def _visible(dialog, find, *names):
    return {name for name in names if find(dialog, name).property("visible") is True}


# 20
def test_the_card_without_a_connection(qtbot, links, quick_window, find,  # noqa: F811
                                       assert_quiet):
    dialog = _open(qtbot, quick_window, find, links, "mal")
    body = _step(qtbot, dialog, find, "link_manage")
    assert find(dialog, "dialogTitle").property("text") == "MyAnimeList"
    assert _visible(body, find, "linkSync", "linkConnect", "linkOpen", "linkUnlink") == \
        {"linkConnect", "linkOpen", "linkUnlink"}
    assert find(body, "linkConnect").property("text") == "Connect MyAnimeList"
    assert find(body, "linkTitle").property("text") == TITLE
    assert find(body, "linkLine").property("text") == "Not read from MyAnimeList yet."
    assert find(body, "linkSynced").property("text") == f"id {MAL_ID}"
    assert find(body, "linkState").property("text") == "MyAnimeList is not connected."
    _click(quick_window, find(body, "linkOpen"))
    assert links.opened == [f"https://myanimelist.net/manga/{MAL_ID}"]
    _click(quick_window, find(body, "linkUnlink"))
    _step(qtbot, dialog, find, "link_unlink")
    assert find(dialog, "dialogTitle").property("text") == "Unlink from MyAnimeList"
    assert _visible(dialog, find, "trackerCancel", "linkUnlinkGo") == \
        {"trackerCancel", "linkUnlinkGo"}


def test_a_sample_link_has_no_synced_line(qtbot, links, quick_window, find,  # noqa: F811
                                          named_items):
    dialog = _open(qtbot, quick_window, find, links, "anilist")
    body = _step(qtbot, dialog, find, "link_pick")
    (first,) = named_items(body, "linkMatch_0")
    _click(quick_window, first)
    body = _step(qtbot, dialog, find, "link_manage")
    assert _visible(body, find, "linkSync", "linkConnect") == {"linkSync"}
    assert find(body, "linkSynced").property("visible") is False
    assert find(body, "linkLine").property("text") == "Reading"
    assert links.service.calls == []


# 21
def test_picking_with_the_keyboard(qtbot, links, quick_window, find,  # noqa: F811
                                   named_items):
    from PySide6.QtCore import Qt

    dialog = _open(qtbot, quick_window, find, links, "anilist")
    body = _step(qtbot, dialog, find, "link_pick")
    entries = named_items(body, "linkMatch_0") + named_items(body, "linkMatch_1")
    assert len(entries) == 2
    assert find(body, "linkPickText").property("text") == \
        "Pick the AniList entry that matches this series."
    assert _visible(dialog, find, "trackerCancel", "linkGo") == {"trackerCancel"}
    _activate(qtbot, quick_window)
    qtbot.waitUntil(lambda: _focused(quick_window) == "linkMatch_0", timeout=2000)
    _key(quick_window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: _focused(quick_window) == "linkMatch_1", timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    _step(qtbot, dialog, find, "link_manage")
    assert links.toasts[-1] == ("Linked to AniList.", "success")


def test_enter_instead_from_the_pick(qtbot, links, quick_window, find):  # noqa: F811
    dialog = _open(qtbot, quick_window, find, links, "anilist")
    body = _step(qtbot, dialog, find, "link_pick")
    _click(quick_window, find(body, "linkEnterInstead"))
    _step(qtbot, dialog, find, "link_enter")
    assert _visible(dialog, find, "trackerCancel", "linkGo") == {"trackerCancel", "linkGo"}


# 22
def test_link_and_enter_send_the_text_once(qtbot, links, quick_window, find):  # noqa: F811
    from PySide6.QtCore import Qt

    dialog = _open(qtbot, quick_window, find, links, "anilist")
    _step(qtbot, dialog, find, "link_pick")
    links.flow.enterInstead()
    body = _step(qtbot, dialog, find, "link_enter")
    field = find(body, "linkField")
    assert field.property("placeholderText") == "AniList id or page address"
    _activate(qtbot, quick_window)
    qtbot.waitUntil(lambda: _focused(quick_window) == "linkField", timeout=2000)
    _click(quick_window, find(dialog, "linkGo"))  # nothing typed: the field
    qtbot.waitUntil(lambda: _focused(quick_window) == "linkField", timeout=2000)
    assert not any(call[0] == "link" for call in links.service.calls)
    _type(quick_window, "30001")
    _click(quick_window, find(dialog, "linkGo"))
    links_calls = [call for call in links.service.calls if call[0] == "link"]
    assert [call[1:5] for call in links_calls] == [(TITLE, "anilist", "30001", None)]
    _step(qtbot, dialog, find, "link_working")
    links.service.post(links_calls[-1][-1], "failed", kind="link", code="gone")
    links.deliver()
    body = _step(qtbot, dialog, find, "link_enter")
    problem = find(body, "trackerProblem")
    qtbot.waitUntil(lambda: problem.property("visible") is True, timeout=2000)
    assert problem.property("problem") == "That series is no longer in the library."
    field = find(body, "linkField")
    assert field.property("text") == ""
    qtbot.waitUntil(lambda: _focused(quick_window) == "linkField", timeout=2000)
    _type(quick_window, "30002")
    _key(quick_window, Qt.Key.Key_Return)
    links_calls = [call for call in links.service.calls if call[0] == "link"]
    assert [call[3] for call in links_calls] == ["30001", "30002"]


# 23
def test_the_close_button_while_the_job_runs(qtbot, links, quick_window,  # noqa: F811
                                             find):
    dialog = _open(qtbot, quick_window, find, links, "anilist")
    _step(qtbot, dialog, find, "link_pick")
    links.flow.enterInstead()
    links.flow.link("30001")
    _step(qtbot, dialog, find, "link_working")
    assert _visible(dialog, find, "trackerCancel") == {"trackerCancel"}
    links.service.cancel_answer = False
    _activate(qtbot, quick_window)
    _click(quick_window, find(dialog, "dialogClose"))
    assert any(call[0] == "cancel" for call in links.service.calls)
    qtbot.waitUntil(lambda: find(dialog, "trackerCancel").property("visible") is False,
                    timeout=2000)
    assert dialog.property("opened") is True
    rid = next(call for call in links.service.calls if call[0] == "link")[-1]
    links.service.post(rid, "linked", kind="link", changed=True)
    links.deliver()
    assert links.toasts[-1] == ("Linked to AniList. Nothing was sent.", "success")


def test_the_tab_walk_stays_in_the_pick_step(qtbot, links, quick_window, find,  # noqa: F811
                                             dialog_walk, assert_quiet):
    dialog = _open(qtbot, quick_window, find, links, "anilist")
    _step(qtbot, dialog, find, "link_pick")
    _activate(qtbot, quick_window)
    qtbot.waitUntil(lambda: _focused(quick_window) == "linkMatch_0", timeout=2000)
    names = dialog_walk(quick_window, dialog)
    assert names[:2] == ["linkMatch_0", "linkMatch_1"]
    assert "trackerCancel" in names
    assert_quiet(quick_window)
