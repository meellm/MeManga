"""The tracker dialog (S34: D3-D12) at 1100 x 750 in the dark theme over
the accounts view-model with a fake tracker service: the panel's place,
each step's body and footer buttons, the pasted text leaving its field,
and where the focus starts on each step. Names, ids and tokens are
invented."""

from __future__ import annotations

import pytest

from .test_edit_series_dialog import wait_dialog
from .test_library_shelf import _activate, _click, _key, _scene, _type
from .test_settings_general import _focused
from .test_settings_trackers import ANILIST_ID, MAL_ID, connected, trackers  # noqa: F401

FOOTER = ("trackerCancel", "trackerSwitch", "trackerDanger", "trackerDone")


def _open(qtbot, quick_window, find, trackers, provider="anilist", how="connect"):
    vm = trackers.vm
    {"connect": vm.connectAccount, "setup": vm.setupAccount,
     "disconnect": vm.disconnectAccount}[how](provider)
    return wait_dialog(qtbot, quick_window, find, "trackerLoader", "trackerDialog")


def _step(qtbot, dialog, find, step):
    qtbot.waitUntil(lambda: dialog.findChild(_qobject(), "trackerStep_" + step) is not None,
                    timeout=2000)
    return find(dialog, "trackerStep_" + step)


def _qobject():
    from PySide6.QtCore import QObject

    return QObject


def _shown(dialog, find):
    return {name for name in FOOTER if find(dialog, name).property("visible") is True}


def _emptied(field):
    """The paste field holds no text: emptied, or already gone with the
    step it was on (the hand-over moves the dialog to "checking")."""
    from shiboken6 import isValid

    return not isValid(field) or field.property("text") == ""


def _post(trackers, rid, step, **data):
    trackers.service.post(rid, step, **data)
    trackers.deliver()


def test_the_panel_follows_the_prototype(qtbot, trackers, quick_window, find,  # noqa: F811
                                         assert_quiet):
    dialog = _open(qtbot, quick_window, find, trackers)
    panel = find(dialog, "dialogPanel")
    assert panel.property("width") == pytest.approx(540)
    assert _scene(panel).x() == pytest.approx(280, abs=1)
    title = find(dialog, "dialogTitle")
    assert title.property("text") == "AniList"
    body = _step(qtbot, dialog, find, "setup")
    qtbot.waitUntil(lambda: abs(_scene(body).x() - 308) <= 1, timeout=2000)
    assert body.property("width") == pytest.approx(484, abs=1)


# 24
def test_the_setup_step(qtbot, trackers, quick_window, find):  # noqa: F811
    dialog = _open(qtbot, quick_window, find, trackers, "mal")
    _step(qtbot, dialog, find, "setup")
    assert _shown(dialog, find) == {"trackerCancel"}
    assert find(dialog, "trackerRedirectRow").property("visible") is True
    assert find(dialog, "trackerFieldLabel").property("text") == "MyAnimeList client ID"
    assert find(dialog, "trackerPrimary").property("text") == "Save and continue"
    _click(quick_window, find(dialog, "trackerSetupCopy"))
    assert trackers.clipboard.texts == ["http://localhost:38917/oauth/callback"]


def test_saving_the_id_goes_on_to_intro(qtbot, trackers, quick_window, find):  # noqa: F811
    dialog = _open(qtbot, quick_window, find, trackers)
    _step(qtbot, dialog, find, "setup")
    _activate(qtbot, quick_window)
    field = find(dialog, "trackerField")
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerField", timeout=2000)
    _type(quick_window, ANILIST_ID)
    assert field.property("text") == ANILIST_ID
    _click(quick_window, find(dialog, "trackerPrimary"))
    _step(qtbot, dialog, find, "intro")
    assert trackers.config.get("trackers.anilist.client_id") == ANILIST_ID
    assert _shown(dialog, find) == set()
    assert find(dialog, "trackerPrimary").property("text") == "Connect AniList"
    assert find(dialog, "trackerCopyAddress").property("visible") is True
    assert find(dialog, "trackerPasteInstead").property("visible") is False
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerPrimary", timeout=2000)


def test_a_bad_id_shows_its_reason(qtbot, trackers, quick_window, find,  # noqa: F811
                                   tone_color):
    dialog = _open(qtbot, quick_window, find, trackers, "mal")
    _step(qtbot, dialog, find, "setup")
    trackers.flow.saveClientId("has spaces")
    problem = find(dialog, "trackerProblem")
    qtbot.waitUntil(lambda: problem.property("visible") is True, timeout=2000)
    assert problem.property("color") == tone_color(problem, "redSoft")


def _anilist_paste(qtbot, quick_window, find, trackers):
    trackers.page.set("trackers.anilist.client_id", ANILIST_ID)
    trackers.page.save()
    dialog = _open(qtbot, quick_window, find, trackers)
    _step(qtbot, dialog, find, "intro")
    _activate(qtbot, quick_window)
    _click(quick_window, find(dialog, "trackerPrimary"))
    _step(qtbot, dialog, find, "paste")
    return dialog


# 25, 26
def test_the_paste_step_hands_over_and_empties_the_field(qtbot, trackers,  # noqa: F811
                                                        quick_window, find, enum_value):
    dialog = _anilist_paste(qtbot, quick_window, find, trackers)
    assert len(trackers.opened) == 1
    assert _shown(dialog, find) == {"trackerCancel"}
    field = find(dialog, "trackerField")
    assert enum_value(field, "echoMode") == 2  # TextInput.Password
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerField", timeout=2000)
    _type(quick_window, "tokenone")
    _click(quick_window, find(dialog, "trackerPrimary"))
    assert trackers.service.last("connect_anilist")[1] == "tokenone"
    assert _emptied(field)
    body = _step(qtbot, dialog, find, "checking")
    assert find(body, "trackerProgress").property("visible") is True
    assert _shown(dialog, find) == {"trackerCancel"}


def test_enter_in_the_paste_field_hands_over_too(qtbot, trackers, quick_window,  # noqa: F811
                                                 find):
    from PySide6.QtCore import Qt

    dialog = _anilist_paste(qtbot, quick_window, find, trackers)
    field = find(dialog, "trackerField")
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerField", timeout=2000)
    _type(quick_window, "tokentwo")
    _key(quick_window, Qt.Key.Key_Return)
    assert trackers.service.last("connect_anilist")[1] == "tokentwo"
    assert _emptied(field)
    _step(qtbot, dialog, find, "checking")


def test_confirm_saving_and_connected(qtbot, trackers, quick_window, find):  # noqa: F811
    dialog = _anilist_paste(qtbot, quick_window, find, trackers)
    trackers.flow.submit("tokenthree")
    rid = trackers.service.last("connect_anilist")[-1]
    _post(trackers, rid, "confirm", old_name="Old", new_name="New", snapshots=1)
    _step(qtbot, dialog, find, "confirm")
    assert _shown(dialog, find) == {"trackerCancel", "trackerSwitch"}
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerCancel", timeout=2000)
    _click(quick_window, find(dialog, "trackerSwitch"))
    assert ("confirm", rid) in trackers.service.calls
    _post(trackers, rid, "saving")
    _step(qtbot, dialog, find, "saving")
    assert _shown(dialog, find) == set()
    _post(trackers, rid, "connected", name="New")
    body = _step(qtbot, dialog, find, "connected")
    assert _shown(dialog, find) == {"trackerDone"}
    assert find(dialog, "trackerDone").property("text") == "Done"
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerDone", timeout=2000)
    assert body.property("visible") is True
    _click(quick_window, find(dialog, "trackerDone"))
    qtbot.waitUntil(lambda: quick_window.services.dialogs.depth == 0, timeout=2000)
    assert trackers.vm.property("step") == ""


def test_the_disconnect_step(qtbot, trackers, quick_window, find):  # noqa: F811
    trackers.accounts.blocks["anilist"] = connected()
    trackers.config.set("manga", [{"title": "Linked", "trackers": {"anilist": {"id": 501}}}])
    dialog = _open(qtbot, quick_window, find, trackers, "anilist", "disconnect")
    _step(qtbot, dialog, find, "disconnect")
    assert find(dialog, "dialogTitle").property("text") == "Disconnect AniList?"
    assert _shown(dialog, find) == {"trackerCancel", "trackerDanger"}
    forget = find(dialog, "trackerForget")
    assert forget.property("visible") is True
    assert forget.property("text") == "Also remove the links of 1 series"
    _activate(qtbot, quick_window)
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerCancel", timeout=2000)
    _click(quick_window, forget)
    qtbot.waitUntil(lambda: forget.property("checked") is True, timeout=2000)
    _click(quick_window, find(dialog, "trackerDanger"))
    assert trackers.service.last("disconnect")[1:3] == ("anilist", True)
    rid = trackers.service.last("disconnect")[-1]
    _post(trackers, rid, "saving", kind="disconnect")
    _step(qtbot, dialog, find, "removing")
    _post(trackers, rid, "disconnected", kind="disconnect", links=1, links_removed=True)
    _step(qtbot, dialog, find, "disconnected")
    assert _shown(dialog, find) == {"trackerDone"}


def test_a_bad_redirect_address_is_blocked(qtbot, trackers, quick_window,  # noqa: F811
                                           find):
    trackers.config.set("trackers.mal.redirect_uri", "https://example.com/callback")
    dialog = _open(qtbot, quick_window, find, trackers, "mal")
    _step(qtbot, dialog, find, "blocked")
    assert _shown(dialog, find) == {"trackerDone"}
    assert find(dialog, "trackerDone").property("text") == "Close"
    _click(quick_window, find(dialog, "trackerDone"))
    qtbot.waitUntil(lambda: quick_window.services.dialogs.depth == 0, timeout=2000)


def test_cancel_closes_and_cancels_the_request(qtbot, trackers, quick_window,  # noqa: F811
                                               find):
    trackers.page.set("trackers.mal.client_id", MAL_ID)
    trackers.page.save()
    dialog = _open(qtbot, quick_window, find, trackers, "mal")
    _step(qtbot, dialog, find, "intro")
    assert find(dialog, "trackerPasteInstead").property("visible") is True
    _activate(qtbot, quick_window)
    _click(quick_window, find(dialog, "trackerPrimary"))
    rid = trackers.service.last("begin_mal")[-1]
    _post(trackers, rid, "started", url="https://myanimelist.net/v1/oauth2/authorize?x=1",
          minutes=5, listening=True)
    _step(qtbot, dialog, find, "waiting")
    assert find(dialog, "trackerPrimary").property("text") == "Waiting…"
    assert _shown(dialog, find) == {"trackerCancel"}
    _click(quick_window, find(dialog, "trackerCancel"))
    qtbot.waitUntil(lambda: quick_window.services.dialogs.depth == 0, timeout=2000)
    assert ("cancel", rid) in trackers.service.calls


def test_the_tab_walk_stays_in_the_connect_step(qtbot, trackers, quick_window, find,  # noqa: F811
                                                dialog_walk, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, trackers)
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerField", timeout=2000)
    names = dialog_walk(quick_window, dialog)
    assert names[0] == "trackerField"
    assert "trackerCancel" in names
    assert_quiet(quick_window)
