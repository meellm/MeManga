"""Sync now in the tracker dialog (S35: TR04, ST29) at 1100 x 750 in the
dark theme over the accounts view-model with a fake tracker service: the
entry row, the dialog's width, the review's ticks and held rows, a long
list that scrolls inside six rows, Enter that never applies, and the
footer of each step. Titles are invented."""

from __future__ import annotations

import copy

import pytest

from .test_edit_series_dialog import wait_dialog
from .test_library_shelf import _activate, _click, _key, _scene
from .test_settings_general import _focused, _right
from .test_settings_trackers import connected, open_tab, trackers  # noqa: F401

PULL = [{"title": "Alpha", "local": 3, "send": 5, "provider": "anilist"}]
PUSH = [{"title": "Beta", "provider": "anilist", "remote": 2, "send": 4, "needs_pull": False,
         "seconds": 2}]
HELD = [{"key": ["last_chapter", "Gamma", "anilist"], "kind": "last_chapter", "title": "Gamma",
         "provider": "anilist", "send": 12, "remote": 11, "needs_pull": False,
         "needs_push": False, "seconds": 2},
        {"key": ["resume", "Alpha", "anilist"], "kind": "resume", "title": "Alpha",
         "provider": "anilist", "send": 5, "needs_pull": True, "needs_push": True,
         "seconds": 2}]
READ = {"read": True, "fetched_at": 1_800_000_000, "pull": PULL, "push": PUSH, "held": HELD,
        "notes": []}
FOOTER = ("syncReadAgain", "syncApply", "syncStop", "trackerCancel", "trackerDone")


def _connect(trackers):  # noqa: F811
    trackers.accounts.blocks["anilist"] = connected()
    trackers.vm.refresh()


def _open(qtbot, quick_window, find, trackers):  # noqa: F811
    _connect(trackers)
    trackers.vm.syncNow()
    return wait_dialog(qtbot, quick_window, find, "trackerLoader", "trackerDialog")


def _step(qtbot, dialog, step):
    from PySide6.QtCore import QObject

    qtbot.waitUntil(lambda: dialog.findChild(QObject, "trackerStep_" + step) is not None,
                    timeout=2000)
    return dialog.findChild(QObject, "trackerStep_" + step)


def _post(trackers, step, **data):  # noqa: F811
    rid = trackers.service.last("sync_preview")[-1]
    trackers.service.post(rid, step, kind="sync", **data)
    trackers.deliver()
    return rid


def _review(qtbot, quick_window, find, trackers, data=None):  # noqa: F811
    dialog = _open(qtbot, quick_window, find, trackers)
    _post(trackers, "preview", **copy.deepcopy(data or READ))
    return dialog, _step(qtbot, dialog, "sync_review")


def _shown(dialog, find):
    return {name for name in FOOTER if find(dialog, name).property("visible") is True}


# 15
def test_the_sync_now_row_needs_a_connected_tracker(qtbot, trackers,  # noqa: F811
                                                   quick_window, find, reveal):
    page = open_tab(qtbot, quick_window, find)
    row = find(page, "trackersSyncNowRow")
    assert row.property("visible") is False
    _connect(trackers)
    qtbot.waitUntil(lambda: row.property("visible") is True, timeout=2000)
    button = find(page, "trackerSyncNow")
    assert button.property("text") == "Sync now…"
    qtbot.waitUntil(lambda: abs(_right(button) - 1047) <= 2, timeout=2000)
    _activate(qtbot, quick_window)
    reveal(button)
    _click(quick_window, button)
    qtbot.waitUntil(lambda: trackers.vm.property("step") == "sync_reading", timeout=2000)
    assert [c[0] for c in trackers.service.calls].count("sync_preview") == 1


# 16, 20
def test_the_width_and_the_footer_of_each_step(qtbot, trackers, quick_window,  # noqa: F811
                                               find, assert_quiet):
    dialog = _open(qtbot, quick_window, find, trackers)
    panel = find(dialog, "dialogPanel")
    qtbot.waitUntil(lambda: abs(panel.property("width") - 640) <= 1, timeout=2000)
    assert _scene(panel).x() == pytest.approx(230, abs=1)
    assert find(dialog, "dialogTitle").property("text") == "Sync now"
    body = _step(qtbot, dialog, "sync_reading")
    assert _scene(body).x() == pytest.approx(258, abs=1)
    assert body.property("width") == pytest.approx(584, abs=1)
    assert _shown(dialog, find) == {"trackerCancel"}
    _post(trackers, "preview", **copy.deepcopy(READ))
    _step(qtbot, dialog, "sync_review")
    assert _shown(dialog, find) == {"syncReadAgain", "syncApply", "trackerCancel"}
    summary = find(dialog, "syncSummary")
    assert summary.property("visible") is True
    assert summary.property("text") == "Raise 1 here · send 1 · 0 of 2 held updates."
    _activate(qtbot, quick_window)
    _click(quick_window, find(dialog, "syncApply"))
    _step(qtbot, dialog, "sync_applying")
    assert _shown(dialog, find) == {"syncStop"}
    _click(quick_window, find(dialog, "syncStop"))
    qtbot.waitUntil(lambda: _shown(dialog, find) == set(), timeout=2000)
    _post(trackers, "done", pairs=[], raised=[], stopped=True)
    _step(qtbot, dialog, "sync_done")
    assert _shown(dialog, find) == {"trackerDone"}
    assert find(dialog, "trackerDone").property("text") == "Close"
    assert find(dialog, "syncResultText").property("visible") is True
    _click(quick_window, find(dialog, "trackerDone"))
    qtbot.waitUntil(lambda: quick_window.services.dialogs.depth == 0, timeout=2000)


def test_the_footer_of_the_other_steps(qtbot, trackers, quick_window, find):  # noqa: F811
    dialog = _open(qtbot, quick_window, find, trackers)
    _post(trackers, "outdated", code="expired")
    _step(qtbot, dialog, "sync_outdated")
    assert _shown(dialog, find) == {"syncReadAgain", "trackerCancel"}
    _activate(qtbot, quick_window)
    qtbot.waitUntil(lambda: _focused(quick_window) == "syncReadAgain", timeout=2000)
    _click(quick_window, find(dialog, "syncReadAgain"))
    _step(qtbot, dialog, "sync_reading")
    _post(trackers, "failed", code="error", phase="read", error="OSError")
    _step(qtbot, dialog, "sync_failed")
    assert _shown(dialog, find) == {"syncReadAgain", "trackerDone"}
    _click(quick_window, find(dialog, "syncReadAgain"))
    _step(qtbot, dialog, "sync_reading")
    _post(trackers, "preview", read=True, notes=[{"code": "stopped", "provider": "anilist"}])
    body = _step(qtbot, dialog, "sync_empty")
    assert _shown(dialog, find) == {"trackerDone"}
    assert find(body, "syncNotes").property("visible") is True


def test_a_sync_step_is_wide_and_a_connect_step_is_not(qtbot, trackers,  # noqa: F811
                                                       quick_window, find):
    trackers.page.set("trackers.anilist.client_id", "24680")
    trackers.page.save()
    trackers.vm.connectAccount("anilist")
    dialog = wait_dialog(qtbot, quick_window, find, "trackerLoader", "trackerDialog")
    _step(qtbot, dialog, "intro")
    assert find(dialog, "dialogPanel").property("width") == pytest.approx(540)


# 17
def test_the_review_ticks_and_held_rows(qtbot, trackers, quick_window, find,  # noqa: F811
                                        named_items):
    dialog, body = _review(qtbot, quick_window, find, trackers)
    sync = trackers.vm._sync
    (first,) = named_items(body, "syncHeld_0")
    (second,) = named_items(body, "syncHeld_1")
    box = find(first, "syncHeldBox")
    assert box.property("checked") is False
    _activate(qtbot, quick_window)
    _click(quick_window, box)
    qtbot.waitUntil(lambda: sync.held[0]["ticked"] is True, timeout=2000)
    assert box.property("checked") is True
    _click(quick_window, find(body, "syncRaiseBox"))
    qtbot.waitUntil(lambda: sync.raiseOn is False, timeout=2000)
    # The second held row needs the raise: no tick box, its reason instead.
    qtbot.waitUntil(lambda: find(second, "syncHeldBox").property("visible") is False,
                    timeout=2000)
    need = find(second, "syncHeldNeed")
    assert (need.property("visible"), need.property("text")) == \
        (True, "Needs the raise above.")
    _click(quick_window, find(body, "syncSendBox"))
    _click(quick_window, box)
    qtbot.waitUntil(lambda: sync.canApply is False, timeout=2000)
    assert find(dialog, "syncApply").property("visible") is False
    assert find(dialog, "syncSummary").property("text") == "Nothing is selected."


# 18
def test_a_long_list_scrolls_inside_six_rows(qtbot, trackers, quick_window,  # noqa: F811
                                             find, assert_quiet):
    notes = [{"code": "stopped", "provider": "anilist"}] * 30
    _dialog, body = _review(qtbot, quick_window, find, trackers, {**READ, "notes": notes})
    box = find(body, "syncNotes")
    view = find(box, "lineListView")
    qtbot.waitUntil(lambda: view.property("contentHeight") > view.property("height"),
                    timeout=2000)
    most = box.property("maxHeight")
    assert view.property("height") == pytest.approx(most, abs=1)
    assert box.property("height") == pytest.approx(most + 20, abs=1)
    assert most == pytest.approx(6 * box.property("rowHeight") + 30, abs=1)


# 19
def test_enter_on_a_tick_toggles_and_never_applies(qtbot, trackers,  # noqa: F811
                                                   quick_window, find):
    from PySide6.QtCore import Qt

    _dialog, body = _review(qtbot, quick_window, find, trackers)
    sync = trackers.vm._sync
    _activate(qtbot, quick_window)
    qtbot.waitUntil(lambda: _focused(quick_window) == "syncRaiseBox", timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: sync.raiseOn is False, timeout=2000)
    assert find(body, "syncRaiseBox").property("checked") is False
    _key(quick_window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: sync.raiseOn is True, timeout=2000)
    assert not [c for c in trackers.service.calls if c[0] == "sync_apply"]
    assert trackers.vm.property("step") == "sync_review"
