"""The connect and disconnect steps of the tracker dialog
(``App.trackers.connectFlow``, S34: D3-D12, TR09): where a connect
starts (setup, blocked, intro), saving one client ID alone, the AniList
token and the MyAnimeList sign-in with their results and failures,
disconnecting with or without the links, and the pasted text kept
nowhere. Ports the step tests of ``components/test_tracker_dialogs.py``.
The tracker service is a fake; names, ids and tokens are invented."""

from __future__ import annotations

import logging

import pytest

from memanga.gui import tracker_texts as TT
from memanga.gui.quick.core import settings_trackers as st
from memanga.gui.quick.viewmodels import tracker_connect as tc

from .test_settings_kindle_vm import MailConfig
from .test_settings_trackers import BAD, GOOD
from .test_trackers_vm import close, connected, make, with_ids

TOKEN = "tok-8c1e-pasted-value"
ADDRESS = "http://localhost:38917/oauth/callback?code=c0de-pasted-value&state=s7"
SIGN_IN = "https://myanimelist.net/v1/oauth2/authorize?client_id=x&state=s7"


@pytest.fixture
def both(qapp):
    found = make(qapp, config=with_ids(**GOOD), settings=True)
    yield found
    close(found)


def follows(made):
    return made.controller.tracker_requests.follows(made.flow._rid) \
        if made.flow._rid is not None else False


# ── where a connect starts ──────────────────────────────────────────

def test_without_a_client_id_a_connect_starts_on_setup(qapp):
    made = make(qapp, settings=True)
    made.vm.connectAccount("anilist")
    flow = made.flow
    assert made.vm.step == "setup"
    assert flow.paragraphs == [tc.SETUP_TEXT.format("AniList")]
    assert flow.howTo and all(line for line in flow.howTo)
    assert (flow.fieldLabel, flow.fieldHint) == ("AniList client ID", TT.ID_HINTS["anilist"])
    assert flow.fieldPattern == TT.ID_PATTERNS["anilist"]
    assert (flow.fieldText, flow.primaryLabel) == ("", tc.SAVE_AND_CONTINUE)
    assert flow.copyShown is False
    assert flow.text == flow.paragraphs[0]
    close(made)


def test_myanimelist_setup_shows_the_redirect_address(qapp):
    made = make(qapp, settings=True)
    made.vm.connectAccount("mal")
    assert made.vm.step == "setup"
    assert made.flow.copyShown is True
    assert any(made.vm.redirectUri in line for line in made.flow.howTo)
    close(made)


def test_an_unsaved_edit_of_the_id_starts_on_setup_with_it(qapp):
    made = make(qapp, config=with_ids(anilist=GOOD["anilist"]), settings=True)
    made.settings.set(st.CLIENT_IDS["anilist"], "13579")
    made.vm.connectAccount("anilist")
    assert (made.vm.step, made.flow.fieldText) == ("setup", "13579")
    close(made)


def test_a_bad_redirect_address_blocks_myanimelist(qapp):
    config = with_ids(mal=GOOD["mal"])
    config.set("trackers.mal.redirect_uri", "https://example.com/callback")
    made = make(qapp, config=config, settings=True)
    made.vm.connectAccount("mal")
    assert made.vm.step == "blocked"
    assert made.flow.paragraphs == [TT.BAD_REDIRECT]
    assert made.service.calls == []
    close(made)


def test_with_a_usable_id_a_connect_starts_on_intro(both):
    both.vm.connectAccount("anilist")
    flow = both.flow
    assert both.vm.step == "intro"
    assert flow.paragraphs == [tc.INTRO_TEXT.format("AniList"), TT.connect_intro("anilist")]
    assert flow.primaryLabel == "Connect AniList"
    assert (flow.copyShown, flow.pasteInsteadShown) == (True, False)
    both.dialogs.close_top()
    both.vm.connectAccount("mal")
    assert (both.flow.copyShown, both.flow.pasteInsteadShown) == (False, True)


def test_how_to_get_a_client_id_opens_setup_whatever_is_saved(both):
    both.vm.setupAccount("anilist")
    assert (both.vm.step, both.flow.fieldText) == ("setup", GOOD["anilist"])


# ── saving the client ID ────────────────────────────────────────────

def test_an_empty_id_is_not_saved(qapp):
    made = make(qapp, settings=True)
    made.vm.connectAccount("anilist")
    made.flow.saveClientId("   ")
    assert made.vm.step == "setup"
    assert made.flow.problem == st.id_problem("anilist", "")
    assert made.config.get(st.CLIENT_IDS["anilist"]) is None
    close(made)


def test_a_bad_id_stays_on_setup_with_its_reason(qapp):
    made = make(qapp, settings=True)
    made.vm.connectAccount("anilist")
    made.flow.saveClientId(BAD["anilist"])
    assert made.vm.step == "setup"
    assert made.flow.problem == st.id_problem("anilist", BAD["anilist"])
    assert made.flow.fieldText == BAD["anilist"]
    assert made.config.get(st.CLIENT_IDS["anilist"]) is None
    close(made)


def test_saving_the_id_saves_it_alone_and_goes_on(qapp):
    made = make(qapp, settings=True)
    made.settings.set("data_saver", True)
    made.vm.connectAccount("anilist")
    made.flow.saveClientId(f" {GOOD['anilist']} ")
    assert made.config.get(st.CLIENT_IDS["anilist"]) == GOOD["anilist"]
    assert made.config.get("mangadex.data_saver") is False
    assert made.settings.draft()["data_saver"] is True
    assert (made.vm.step, made.flow.problem) == ("intro", "")
    close(made)


def test_a_failed_write_is_the_problem(qapp):
    made = make(qapp, settings=True)
    made.vm.connectAccount("anilist")
    made.config.fail = True
    made.flow.saveClientId(GOOD["anilist"])
    assert made.vm.step == "setup"
    assert made.flow.problem.startswith("The settings could not be saved:")
    close(made)


def test_a_saved_id_with_a_bad_redirect_address_is_blocked(qapp):
    config = MailConfig()
    config.set("trackers.mal.redirect_uri", "https://example.com/callback")
    made = make(qapp, config=config, settings=True)
    made.vm.setupAccount("mal")
    made.flow.saveClientId(GOOD["mal"])
    assert made.vm.step == "blocked"
    close(made)


# ── AniList ─────────────────────────────────────────────────────────

def test_anilist_opens_its_page_and_takes_the_token(both):
    both.vm.connectAccount("anilist")
    both.flow.start()
    assert len(both.opened) == 1 and GOOD["anilist"] in both.opened[0]
    assert both.vm.step == "paste"
    flow = both.flow
    assert flow.paragraphs == [TT.ANILIST_PASTE_HINT]
    assert (flow.fieldLabel, flow.primaryLabel) == ("Token or address", "Connect")
    assert (flow.openShown, flow.copyShown, flow.restart) == (True, True, False)
    flow.submit("")
    assert both.service.calls == []
    flow.submit(TOKEN)
    rid = both.service.last("connect_anilist")[-1]
    assert both.service.last("connect_anilist")[1] == TOKEN
    assert both.vm.step == "checking"
    assert flow.paragraphs == [TT.checking_text("anilist")]
    flow.submit(TOKEN)  # one request at a time
    assert len([c for c in both.service.calls if c[0] == "connect_anilist"]) == 1
    both.service.post(rid, "confirm", old_name="Old", new_name="New", snapshots=2)
    both.deliver(rid)
    assert both.vm.step == "confirm"
    assert flow.paragraphs == [TT.switch_question("anilist", {"old_name": "Old",
                                                              "new_name": "New",
                                                              "snapshots": 2})]
    flow.switchAccount()
    assert ("confirm", rid) in both.service.calls
    both.service.post(rid, "saving")
    both.deliver(rid)
    assert both.vm.step == "saving"
    both.service.post(rid, "connected", name="New", plan="switch")
    both.deliver(rid)
    assert both.vm.step == "connected"
    assert flow.paragraphs == TT.connected_lines("anilist", {"name": "New", "plan": "switch"})
    assert both.toasts[-1] == ("AniList connected.", "success")
    assert both.controller.tracker_requests.follows(rid) is False


def test_a_failed_anilist_token_returns_to_paste(both):
    both.vm.connectAccount("anilist")
    both.flow.start()
    both.flow.submit(TOKEN)
    rid = both.service.last("connect_anilist")[-1]
    both.service.post(rid, "failed", code="refused", text="The token was refused.")
    both.deliver(rid)
    assert both.vm.step == "paste"
    assert both.flow.problem == "The token was refused."
    both.flow.submit(TOKEN)
    assert len([c for c in both.service.calls if c[0] == "connect_anilist"]) == 2


def test_anilist_copies_its_sign_in_address(both):
    both.vm.connectAccount("anilist")
    both.flow.copyAddress()
    assert len(both.clipboard.texts) == 1 and GOOD["anilist"] in both.clipboard.texts[0]
    assert both.toasts == [("Copied", "info")]


# ── MyAnimeList ─────────────────────────────────────────────────────

def _started(made, listening=True):
    made.vm.connectAccount("mal")
    made.flow.start()
    rid = made.service.last("begin_mal")[-1]
    made.service.post(rid, "started", url=SIGN_IN, minutes=5, listening=listening)
    made.deliver(rid)
    return rid


def test_myanimelist_waits_for_the_browser(both):
    rid = _started(both)
    assert both.service.last("begin_mal")[1] is True
    assert both.vm.step == "waiting"
    assert both.opened == [SIGN_IN]
    flow = both.flow
    assert flow.paragraphs == [tc.WAITING_TEXT, TT.waiting_text(5)]
    assert (flow.primaryLabel, flow.copyShown, flow.pasteInsteadShown) == \
        (tc.WAITING_LABEL, True, True)
    flow.start()  # opens the page again
    assert both.opened == [SIGN_IN, SIGN_IN]
    assert len([c for c in both.service.calls if c[0] == "begin_mal"]) == 1
    flow.copyAddress()
    assert both.clipboard.texts == [SIGN_IN]
    both.service.post(rid, "checking")
    both.deliver(rid)
    assert both.vm.step == "checking"


def test_myanimelist_can_take_the_address_instead(both):
    rid = _started(both)
    both.flow.pasteInstead()
    assert ("stop_listening", rid) in both.service.calls
    assert both.vm.step == "paste"
    assert both.flow.paragraphs == [TT.MAL_PASTE_HINT]
    assert both.flow.fieldLabel == "Redirected address"
    both.flow.submit(ADDRESS)
    assert ("paste_mal", rid, ADDRESS) in both.service.calls
    assert both.vm.step == "checking"


def test_paste_instead_before_a_sign_in_starts_one_without_listening(both):
    both.vm.connectAccount("mal")
    both.flow.pasteInstead()
    assert both.service.last("begin_mal")[1] is False
    assert both.vm.step == "paste"


def test_a_refused_paste_stays_on_paste(both):
    _started(both)
    both.flow.pasteInstead()
    both.service.paste_answer = False
    both.flow.submit(ADDRESS)
    assert both.vm.step == "paste"


def test_a_busy_port_falls_back_to_pasting(both):
    rid = _started(both)
    both.service.post(rid, "failed", code="port_in_use")
    both.deliver(rid)
    flow = both.flow
    assert both.vm.step == "paste"
    assert flow.problem == TT.failure_text("port_in_use", "mal", {})
    assert flow.restart is True
    assert (flow.primaryLabel, flow.paragraphs) == (tc.OPEN_PAGE, [TT.MAL_START_AGAIN])
    assert (flow.openShown, flow.copyShown) == (False, False)
    flow.start()
    assert both.service.last("begin_mal")[1] is False
    assert flow.restart is False


def test_a_sign_in_that_timed_out_returns_to_intro(both):
    rid = _started(both)
    both.service.post(rid, "failed", code="timed_out", text="The sign-in did not finish.")
    both.deliver(rid)
    assert both.vm.step == "intro"
    assert both.flow.problem == "The sign-in did not finish."
    assert follows(both) is False


def test_results_of_another_request_are_ignored(both):
    rid = _started(both)
    both.flow._on_result(type("R", (), {"request": rid + 50, "step": "connected",
                                       "data": {}, "code": None})())
    assert both.vm.step == "waiting"


# ── disconnect ──────────────────────────────────────────────────────

def _linked(count):
    config = with_ids(**GOOD)
    config.data["manga"] = [{"title": f"Series {n}", "trackers": {"anilist": {"id": 100 + n}}}
                            for n in range(count)] + [{"title": "Unlinked"}]
    return config


def test_disconnect_with_links_offers_to_remove_them(qapp):
    made = make(qapp, config=_linked(2), blocks={"anilist": connected()})
    made.vm.disconnectAccount("anilist")
    flow = made.flow
    assert flow.paragraphs == [TT.disconnect_question("anilist", "Reader")]
    assert (flow.forgetShown, flow.forgetLabel, flow.forget) == \
        (True, "Also remove the links of 2 series", False)
    flow.setForget(True)
    flow.disconnect()
    rid = made.service.last("disconnect")[-1]
    assert made.service.last("disconnect")[1:3] == ("anilist", True)
    made.service.post(rid, "saving", kind="disconnect")
    made.deliver(rid)
    assert made.vm.step == "removing"
    data = {"snapshots": 4, "links": 2, "links_removed": True}
    made.service.post(rid, "disconnected", kind="disconnect", **data)
    made.deliver(rid)
    assert made.vm.step == "disconnected"
    assert flow.paragraphs == TT.disconnected_lines("anilist", data)
    assert made.vm.title == "AniList"
    assert made.toasts[-1] == ("AniList disconnected.", "success")
    flow.done()
    assert made.dialogs.stack == []
    assert made.vm.step == ""
    close(made)


def test_disconnect_without_links_has_no_checkbox(qapp):
    made = make(qapp, blocks={"mal": connected(name="")})
    made.vm.disconnectAccount("mal")
    assert made.flow.forgetShown is False
    assert made.flow.paragraphs == [TT.disconnect_question("mal", "")]
    made.flow.disconnect()
    assert made.service.last("disconnect")[1:3] == ("mal", False)
    close(made)


def test_a_failed_disconnect_asks_again(qapp):
    made = make(qapp, blocks={"anilist": connected()})
    made.vm.disconnectAccount("anilist")
    made.flow.disconnect()
    rid = made.service.last("disconnect")[-1]
    made.service.post(rid, "failed", kind="disconnect", code="keyring", error="OSError")
    made.deliver(rid)
    assert made.vm.step == "disconnect"
    assert made.flow.problem == (TT.failure_text("keyring", "anilist", {"error": "OSError"})
                                 or "")
    made.flow.disconnect()
    assert len([c for c in made.service.calls if c[0] == "disconnect"]) == 2
    close(made)


# ── the pasted text is kept nowhere ─────────────────────────────────

def _strings(value, seen=None):
    seen = seen if seen is not None else set()
    if id(value) in seen:
        return
    seen.add(id(value))
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key, seen)
            yield from _strings(item, seen)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _strings(item, seen)


def test_pasted_text_is_kept_nowhere(both, caplog):
    with caplog.at_level(logging.DEBUG):
        both.vm.connectAccount("anilist")
        both.flow.start()
        both.flow.submit(TOKEN)
        rid = both.service.last("connect_anilist")[-1]
        both.service.post(rid, "failed", code="refused")
        both.deliver(rid)
        both.dialogs.close_top()
        both.vm.connectAccount("mal")
        both.flow.pasteInstead()
        both.flow.submit(ADDRESS)
    for owner in (both.flow, both.vm):
        found = list(_strings(vars(owner)))
        assert not any(TOKEN in text or "c0de-pasted-value" in text for text in found)
    for text in (caplog.text, repr(both.toasts), repr(both.flow.paragraphs),
                 both.flow.problem, both.flow.fieldText):
        assert TOKEN not in text
        assert "c0de-pasted-value" not in text
