"""The tracker dialog's link steps at 1100 x 750
in the dark theme: the series card and its pills, picking an entry,
entering an id or address, Cancel on the unlink question, Done after
Continue, and the close button while a link job runs.
The state is real; the tracker service and the search are fakes. Titles
and ids are invented."""

from __future__ import annotations

from .test_detail_trackers_card import LIBRARY, MAL_ID, TITLE, links  # noqa: F401
from .test_edit_series_dialog import wait_depth, wait_dialog
from .test_library_shelf import _activate, _click, _key, _laid_out, _scene, _type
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


def test_cancel_on_the_unlink_question_returns_to_the_card(qtbot, links,  # noqa: F811
                                                            quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    dialog = _open(qtbot, quick_window, find, links, "mal")
    body = _step(qtbot, dialog, find, "link_manage")
    _activate(qtbot, quick_window)
    _click(quick_window, find(body, "linkUnlink"))
    _step(qtbot, dialog, find, "link_unlink")
    _click(quick_window, find(dialog, "trackerCancel"))
    qtbot.waitUntil(lambda: links.vm.property("step") == "link_manage", timeout=2000)
    body = _step(qtbot, dialog, find, "link_manage")
    assert dialog.property("opened") is True
    assert find(dialog, "dialogTitle").property("text") == "MyAnimeList"
    assert not any(call[0] == "unlink" for call in links.service.calls)
    # Esc on the question still closes the dialog.
    _click(quick_window, find(body, "linkUnlink"))
    _step(qtbot, dialog, find, "link_unlink")
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerCancel", timeout=2000)
    _key(quick_window, Qt.Key.Key_Escape)
    wait_depth(qtbot, quick_window, 0)
    assert not any(call[0] == "unlink" for call in links.service.calls)
    assert_quiet(quick_window)


def test_the_card_says_done_after_continue(qtbot, links, quick_window, find,  # noqa: F811
                                           assert_quiet):
    links.config.set("trackers.mal.client_id", "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6")
    dialog = _open(qtbot, quick_window, find, links, "mal")
    body = _step(qtbot, dialog, find, "link_manage")
    _activate(qtbot, quick_window)
    _click(quick_window, find(body, "linkConnect"))
    qtbot.waitUntil(lambda: links.vm.property("step") == "intro", timeout=2000)
    links.connect.start()
    rid = links.service.last("begin_mal")[-1]
    links.state.trackers.connect_account("mal", 525252, "Sentinel Name",
                                         connection_id="b" * 32, auth_state="ok")
    links.service.post(rid, "connected")
    links.deliver(rid)
    _step(qtbot, dialog, find, "connected")
    done = find(dialog, "trackerDone")
    qtbot.waitUntil(lambda: done.property("text") == "Continue", timeout=2000)
    _click(quick_window, done)
    qtbot.waitUntil(lambda: links.vm.property("step") == "link_manage", timeout=2000)
    _step(qtbot, dialog, find, "link_manage")
    qtbot.waitUntil(lambda: find(dialog, "trackerDone").property("text") == "Done",
                    timeout=2000)
    assert_quiet(quick_window)


def _link_calls(links):  # noqa: F811
    return [call for call in links.service.calls if call[0] == "link"]


def test_a_click_on_an_entry_links_it(qtbot, links, quick_window, find,  # noqa: F811
                                      named_items):
    dialog = _open(qtbot, quick_window, find, links, "anilist")
    body = _step(qtbot, dialog, find, "link_pick")
    (first,) = named_items(body, "linkMatch_0")
    _click(quick_window, first)
    _step(qtbot, dialog, find, "link_working")
    [call] = _link_calls(links)
    assert call[1:5] == (TITLE, "anilist", "30001", None)
    links.config.set("manga", [{**LIBRARY[0], "trackers": {"mal": {"id": MAL_ID},
                                                           "anilist": {"id": 30001}}}])
    links.service.post(call[-1], "linked", kind="link", changed=True)
    links.deliver()
    body = _step(qtbot, dialog, find, "link_manage")
    synced = find(body, "linkSynced")
    qtbot.waitUntil(lambda: synced.property("visible") is True, timeout=2000)
    assert synced.property("text") == "id 30001"
    assert links.toasts[-1] == ("Linked to AniList. Nothing was sent.", "success")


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
    _step(qtbot, dialog, find, "link_working")
    assert [call[3] for call in _link_calls(links)] == ["30002"]


def test_an_empty_search_shows_its_reason(qtbot, links, quick_window, find,  # noqa: F811
                                          assert_quiet):
    reason = "AniList needs a new sign-in. Reconnect it in Settings → Trackers."
    links.matches.matches = []
    links.matches.reason = reason
    dialog = _open(qtbot, quick_window, find, links, "anilist")
    body = _step(qtbot, dialog, find, "link_pick")
    note = find(body, "linkNote")
    qtbot.waitUntil(lambda: note.property("visible") is True, timeout=2000)
    assert note.property("text") == reason
    assert find(body, "linkSearching").property("visible") is False
    _activate(qtbot, quick_window)
    qtbot.waitUntil(lambda: _focused(quick_window) == "linkEnterInstead", timeout=2000)
    assert_quiet(quick_window)


def test_five_entries_fit_the_window(qtbot, links, quick_window, find,  # noqa: F811
                                     named_items):
    from memanga.gui.quick.seams.tracker_matches import Match

    links.matches.matches = [Match(f"{TITLE} {n}", "Manga · 12 chapters", ref=str(30001 + n))
                             for n in range(5)]
    dialog = _open(qtbot, quick_window, find, links, "anilist")
    body = _step(qtbot, dialog, find, "link_pick")
    _laid_out(quick_window)
    entries = [named_items(body, f"linkMatch_{n}")[0] for n in range(5)]
    instead = find(body, "linkEnterInstead")
    cancel = find(dialog, "trackerCancel")
    assert instead.property("visible") is True and cancel.property("visible") is True
    height = quick_window.window.height()
    assert _scene(entries[0]).y() >= 0
    assert _scene(instead).y() + instead.property("height") <= height
    assert _scene(cancel).y() + cancel.property("height") <= height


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
