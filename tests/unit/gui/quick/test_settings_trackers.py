"""The Trackers tab's settings (S34: TR02, ST29): automatic sending and
the two client IDs as fields (a saved ID that fails its check is hidden
and kept by an empty field; a typed one that fails it stops the save),
the reset that turns automatic sending on again, the drain after turning
it on, and ``save_keys``, which saves one setting alone."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.gui import tracker_texts as TT
from memanga.gui.quick.core import settings_fields as sf
from memanga.gui.quick.core import settings_trackers as st
from memanga.gui.quick.core.tasks import Tasks

from .test_settings_fields import Config
from .test_settings_kindle_vm import Events, MailConfig, Notifier, Worker

FIELDS = {field.key: field for field in st.FIELDS}
ANILIST, MAL = st.CLIENT_IDS["anilist"], st.CLIENT_IDS["mal"]
GOOD = {"anilist": "24680", "mal": "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6"}
BAD = {"anilist": "not-digits", "mal": "has spaces in it"}


class Service:
    def __init__(self):
        self.drains = []

    def request_drain(self, reason):
        self.drains.append(reason)
        return True


def _config(**trackers):
    config = Config()
    if trackers:
        config.data["trackers"] = trackers
    return config


def test_fields_load_from_the_config():
    config = _config()
    assert sf.load(config, FIELDS) == {st.AUTO_SYNC: True, ANILIST: "", MAL: ""}
    config = _config(auto_sync=False, anilist={"client_id": GOOD["anilist"]},
                     mal={"client_id": GOOD["mal"]})
    assert sf.load(config, FIELDS) == {st.AUTO_SYNC: False, ANILIST: GOOD["anilist"],
                                       MAL: GOOD["mal"]}


def test_only_false_turns_automatic_sending_off():
    for stored, shown in ((False, False), (True, True), ("no", True), (0, True)):
        assert sf.load(_config(auto_sync=stored), FIELDS)[st.AUTO_SYNC] is shown


def test_an_unusable_saved_id_is_not_shown():
    config = _config(anilist={"client_id": BAD["anilist"]}, mal={"client_id": 42})
    assert sf.load(config, FIELDS)[ANILIST] == ""
    assert sf.load(config, FIELDS)[MAL] == ""
    assert st.usable_id(config, "anilist") == ""


@pytest.mark.parametrize("provider", ["anilist", "mal"])
def test_a_typed_id_that_fails_its_check_stops_the_save(provider):
    key = st.CLIENT_IDS[provider]
    draft = {st.AUTO_SYNC: True, ANILIST: "", MAL: "", key: BAD[provider]}
    refused = sf.check(draft, FIELDS)
    assert refused == {key: st.id_problem(provider, BAD[provider])}
    assert TT.label(provider) in refused[key]
    assert BAD[provider] not in refused[key]
    assert sf.check({**draft, key: ""}, FIELDS) == {}
    assert sf.check({**draft, key: f"  {GOOD[provider]} "}, FIELDS) == {}


def test_writing_ids():
    config = _config(anilist={"client_id": BAD["anilist"]}, mal={"client_id": GOOD["mal"]})
    values, _notes = sf.prepare({st.AUTO_SYNC: True, ANILIST: "", MAL: ""}, FIELDS)
    sf.write(config, values, FIELDS)
    # The empty field stands for the unusable saved ID; a usable one is cleared.
    assert config.get(ANILIST) == BAD["anilist"]
    assert config.get(MAL) == ""
    values, _notes = sf.prepare({st.AUTO_SYNC: False, ANILIST: f" {GOOD['anilist']} ",
                                 MAL: GOOD["mal"]}, FIELDS)
    sf.write(config, values, FIELDS)
    assert (config.get(ANILIST), config.get(MAL)) == (GOOD["anilist"], GOOD["mal"])
    assert config.get(st.AUTO_SYNC) is False


def test_register_adds_the_fields_once():
    st.register()
    st.register()
    for field in st.FIELDS:
        assert sf.FIELDS[field.key] is field
        assert field.tab == "trackers"


def test_reset_turns_automatic_sending_on_again():
    config = _config(auto_sync=False, anilist={"client_id": GOOD["anilist"]})
    st.reset(config)
    assert config.get(st.AUTO_SYNC) is True
    assert config.saves == 1
    assert config.get(ANILIST) == GOOD["anilist"]
    st.reset(config)
    assert config.saves == 1  # already on: nothing written


def test_drain_after_save():
    service = Service()
    controller = SimpleNamespace(trackers=service)
    assert st.drain_after_save(controller, {st.AUTO_SYNC: True}) is True
    assert st.drain_after_save(controller, {st.AUTO_SYNC: False}) is False
    assert st.drain_after_save(SimpleNamespace(), {st.AUTO_SYNC: True}) is False
    assert service.drains == [st.DRAIN_REASON]


# ── on the settings view-model ──────────────────────────────────────

MAIL = {"login": lambda *a, **k: None, "send": lambda *a, **k: "",
        "override_of": lambda: None, "stored_of": lambda config: ""}


def make_settings(config=None, service=None):
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    events, worker = Events(), Worker()
    toasts = []
    controller = SimpleNamespace(
        config=config or MailConfig(), worker=worker, tasks=Tasks(events, worker),
        notifier=Notifier(), trackers=service or Service(),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    vm = SettingsViewModel(controller, None, None, pickers=FakePickers(), mail=MAIL)
    return SimpleNamespace(vm=vm, config=controller.config, toasts=toasts,
                           service=controller.trackers)


@pytest.fixture
def made(qapp):
    found = make_settings()
    yield found
    found.vm.close()


def test_trackers_is_a_tab_between_kindle_and_advanced(made):
    values = [tab["value"] for tab in made.vm.tabs]
    assert values.index("trackers") == values.index("kindle") + 1
    assert values.index("advanced") == values.index("trackers") + 1
    assert {"value": "trackers", "label": "Trackers"} in made.vm.tabs


def test_save_keys_saves_that_setting_alone(made):
    made.vm.set("data_saver", True)
    made.vm.set(ANILIST, GOOD["anilist"])
    assert made.vm.save_keys([ANILIST]) is True
    assert made.config.get(ANILIST) == GOOD["anilist"]
    assert made.config.get("mangadex.data_saver") is False
    assert made.vm.draft()["data_saver"] is True
    assert made.vm.dirty is True
    assert made.toasts == []


def test_save_keys_refuses_a_bad_id(made):
    made.vm.set(MAL, BAD["mal"])
    assert made.vm.save_keys([MAL]) is False
    assert made.vm.errors[MAL] == st.id_problem("mal", BAD["mal"])
    assert made.config.get(MAL) is None
    made.vm.set(MAL, GOOD["mal"])
    assert made.vm.save_keys([MAL]) is True
    assert MAL not in made.vm.errors


def test_save_keys_reports_a_failed_write(made):
    made.config.fail = True
    made.vm.set(ANILIST, GOOD["anilist"])
    assert made.vm.save_keys([ANILIST]) is False
    assert made.vm.errors[ANILIST].startswith("The settings could not be saved:")


def test_save_keys_ignores_unknown_keys(made):
    assert made.vm.save_keys(["no.such.key"]) is False


def test_turning_automatic_sending_on_drains(qapp):
    config = MailConfig()
    config.set(st.AUTO_SYNC, False)
    found = make_settings(config)
    found.vm.set(st.AUTO_SYNC, True)
    assert found.vm.save() is True
    assert found.service.drains == [st.DRAIN_REASON]
    found.vm.set(st.AUTO_SYNC, False)
    found.vm.save()
    assert found.service.drains == [st.DRAIN_REASON]
    found.vm.close()


def test_reset_turns_automatic_sending_on(qapp):
    config = MailConfig()
    config.set(st.AUTO_SYNC, False)
    config.set(ANILIST, GOOD["anilist"])
    found = make_settings(config)
    found.vm.resetToDefaults()
    assert config.get(st.AUTO_SYNC) is True
    assert config.get(ANILIST) == GOOD["anilist"]
    assert found.vm.draft()[st.AUTO_SYNC] is True
    found.vm.close()
