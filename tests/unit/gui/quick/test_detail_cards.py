"""The series page's cards: the sources with their health and the backup
rule, the mode (with where automatic downloads start), Kindle delivery,
the reader layout, and checking the series from its page."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from memanga.gui import tracker_texts
from memanga.gui.quick.viewmodels import detail_facts as df
from memanga.gui.quick.viewmodels.detail import DetailViewModel
from memanga.gui.tracker_detail import progress_facts
from memanga.state_stores.library import LibraryStore

from .conftest import FakeNav, email_on

NOW = datetime(2026, 12, 8, 15, 30)
LIBRARY = [
    {"title": "Berserk", "status": "reading",
     "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/berserk"},
                 {"source": "mangakakalot.com"}], "fallback_delay_days": 3},
    {"title": "Claymore", "status": "plan", "mode": "manual",
     "sources": [{"source": "mangadex.org"}]},
]


@pytest.fixture
def nav():
    return FakeNav()


@pytest.fixture
def make_vm(controller, nav):
    made = []

    def make(library=LIBRARY, key="Berserk"):
        controller.config.set("manga", [dict(m) for m in library])
        vm = DetailViewModel(controller, nav)
        made.append(vm)
        nav.open(key)
        return vm

    yield make
    for vm in made:
        vm.close()


def _entry(controller, title):
    return next(m for m in controller.config.get("manga") if m["title"] == title)


def _count_changes(vm):
    seen = []
    vm.changed.connect(lambda: seen.append(1))
    return seen


def _fail_saves(controller, monkeypatch):
    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", fail)


def _handler(vm, event):
    (handler,) = [h for e, h in vm._subscriptions if e == event]
    return handler


# 17
@pytest.mark.parametrize("manga, pair", [
    ({"sources": [{"source": "mangadex.org"}]}, ("mangadex.org", "")),
    ({"sources": [{"source": "a.org"}, {"source": "b.org"}]}, ("a.org", "b.org")),
    ({"sources": [{"url": "https://a.org/x"}]}, ("https://a.org/x", "")),
    ({"source": "legacy.org"}, ("legacy.org", "")),
    ({}, ("", "")),
])
def test_source_pair(manga, pair):
    assert df.source_pair(manga) == pair


# 18
def test_health_line():
    ok = {"status": "ok", "last_success": (NOW - timedelta(hours=2)).isoformat()}
    assert df.health_line(ok, NOW) == ("Working · checked 2 h ago", "ink3")
    warning = {"status": "warning", "last_success": (NOW - timedelta(days=2)).isoformat(),
               "last_error": (NOW - timedelta(minutes=5)).isoformat()}
    assert df.health_line(warning, NOW) == ("Slow or failing · checked 5 min ago", "amber")
    assert df.health_line({"status": "error", "last_error": "bad"}, NOW) == ("Failing", "red")
    assert df.health_line({}, NOW) == ("Not checked yet", "ink3")
    assert df.health_line({"status": "odd"}, NOW) == ("Not checked yet", "ink3")


def test_sources_map():
    health = {"mangadex.org": {"status": "ok", "last_success": NOW.isoformat()}}
    card = df.sources(LIBRARY[0], lambda domain: health.get(domain, {}), NOW)
    assert card == {"primary": "mangadex.org", "primaryHealth": "Working · checked just now",
                    "primaryTone": "ink3", "hasPrimary": True, "backup": "mangakakalot.com",
                    "backupLine": "Takes over if the primary fails for 3 days in a row.",
                    "hasBackup": True, "canSwap": False}
    assert df.sources(LIBRARY[0], lambda domain: {}, NOW, True)["canSwap"] is True
    none = df.sources({}, lambda domain: {}, NOW)
    assert df.sources({}, lambda domain: {}, NOW, True)["canSwap"] is False
    assert (none["primary"], none["primaryHealth"], none["hasPrimary"], none["hasBackup"]) == (
        "No source", "Choose a source to check for chapters.", False, False)


# 19
@pytest.mark.parametrize("days, span", [
    (1, "1 day"), (4, "4 days"), (None, "2 days"), ("3", "2 days"), (0, "2 days"),
    (True, "2 days"), (2.5, "2 days"),
])
def test_backup_line(days, span):
    assert df.backup_line(days) == f"Takes over if the primary fails for {span} in a row."


def test_sources_and_layout_values_of_the_view_model(make_vm, controller):
    controller.state.update_source_health("mangadex.org", success=True, latency_ms=100)
    vm = make_vm()
    sources = vm.property("sources")
    assert (sources["primary"], sources["primaryHealth"], sources["primaryTone"]) == (
        "mangadex.org", "Working · checked just now", "ink3")
    assert sources["backupLine"] == "Takes over if the primary fails for 3 days in a row."
    assert vm.property("layoutChoices") == [
        {"value": "continuous", "label": "Scroll"}, {"value": "single", "label": "Single"},
        {"value": "double", "label": "Spread"}]
    assert vm.property("modeChoices") == [{"value": "auto", "label": "Auto"},
                                          {"value": "manual", "label": "Manual"}]
    assert (vm.property("mode"), vm.property("checking")) == ("auto", False)


# 20
def _with_baseline(controller):
    controller.state.library.raise_read_elsewhere_upto("Claymore", 10)
    entry = _entry(controller, "Claymore")
    assert progress_facts(entry, controller.state).baseline


def test_auto_records_the_start_before_the_mode(make_vm, controller, monkeypatch):
    vm = make_vm(key="Claymore")
    _with_baseline(controller)
    order = []
    # The store has slots: its method is replaced on the class.
    real = LibraryStore.ensure_download_baseline
    monkeypatch.setattr(LibraryStore, "ensure_download_baseline",
                        lambda store, title: (order.append(("baseline", title)),
                                              real(store, title))[1])
    real_save = controller.config.save
    monkeypatch.setattr(controller.config, "save",
                        lambda: (order.append(("save", _entry(controller, "Claymore")["mode"])),
                                 real_save())[1])
    vm.setMode("Auto")
    assert order == [("baseline", "Claymore"), ("save", "auto")]
    assert vm.property("mode") == "auto"
    facts = progress_facts(_entry(controller, "Claymore"), controller.state)
    assert controller.toasts.shown == [(tracker_texts.mode_toast(facts), "info")]


def test_a_failing_start_changes_nothing(make_vm, controller, monkeypatch):
    vm = make_vm(key="Claymore")
    _with_baseline(controller)
    seen = _count_changes(vm)

    def fail(_store, _title):
        raise OSError("disk full")

    monkeypatch.setattr(LibraryStore, "ensure_download_baseline", fail)
    vm.setMode("auto")
    assert _entry(controller, "Claymore")["mode"] == "manual"
    assert vm.property("mode") == "manual"
    assert controller.toasts.shown == [("The mode was not changed (OSError).", "error")]
    assert seen == [1]


# 21
def test_set_mode(make_vm, controller, monkeypatch):
    vm = make_vm()
    vm.setMode("auto")
    assert controller.toasts.shown == []
    vm.setMode("manual")
    assert _entry(controller, "Berserk")["mode"] == "manual"
    assert vm.property("mode") == "manual"
    # No online reading here: chapters are downloaded one by one.
    assert vm.property("modeHint") == df.MANUAL_HINT
    assert controller.toasts.shown == [(tracker_texts.MANUAL_TOAST, "info")]


def test_set_mode_failing_save(make_vm, controller, monkeypatch):
    vm = make_vm()
    seen = _count_changes(vm)
    _fail_saves(controller, monkeypatch)
    vm.setMode("manual")
    assert "mode" not in _entry(controller, "Berserk")
    assert vm.property("mode") == "auto"
    assert controller.toasts.shown == [("The mode was not changed (OSError).", "error")]
    assert seen == [1]


# 22
def _kindle_on(controller):
    email_on(controller.config).set("email.app_password", "file-pw")


@pytest.mark.parametrize("fmt, note", [
    ("pdf", "Each download is emailed as PDF."),
    ("epub", "Each download is emailed as EPUB."),
    ("cbz", "CBZ files can't be sent to Kindle; only PDF and EPUB can."),
    ("jpg", "Image folders (JPG) can't be sent to Kindle; only PDF and EPUB can."),
])
def test_kindle_note_says_what_happens_to_a_download(make_vm, controller, fmt, note):
    _kindle_on(controller)
    controller.config.set("delivery.output_format", fmt)
    vm = make_vm()
    assert vm.property("kindle")["note"] == note
    vm.setKindle(False)
    assert vm.property("kindle")["note"] == "Downloads are saved, not emailed."


def test_kindle_note_follows_the_format(make_vm, controller):
    _kindle_on(controller)
    controller.config.set("delivery.output_format", "pdf")
    vm = make_vm()
    controller.config.set("delivery.output_format", "epub")
    vm.refresh()
    assert vm.property("kindle")["note"] == "Each download is emailed as EPUB."


def _note(vm):
    return vm.property("kindle")["note"]


NO_PASSWORD = ("There is no usable app password, so downloads are saved, not emailed. "
               "Set it in Settings → Kindle & email.")
NO_SENDER = ("There is no address to send from, so downloads are saved, not emailed. "
             "Set it in Settings → Kindle & email.")
EMAILED = "Each download is emailed as PDF."


def test_kindle_note_says_that_no_password_is_saved(make_vm, controller, event_bus, nav,
                                                    memory_keyring):
    email_on(controller.config)
    vm = make_vm()
    event_bus.poll()
    assert _note(vm) == NO_PASSWORD
    nav.leave("settings")
    memory_keyring.values[("memanga", "app_password")] = "keyring-pw"
    nav.open("Berserk")
    event_bus.poll()
    assert _note(vm) == EMAILED


def test_kindle_note_never_reads_the_keyring_on_the_interface_thread(
        make_vm, controller, event_bus, keyring_reads):
    email_on(controller.config)
    controller.worker.inline = False
    vm = make_vm()
    assert keyring_reads == []
    assert _note(vm) == EMAILED
    for job in controller.worker.jobs_submitted:
        job()
    event_bus.poll()
    assert len(keyring_reads) == 1
    assert _note(vm) == EMAILED


def test_kindle_note_keeps_its_promise_while_the_keyring_is_locked(
        make_vm, controller, event_bus, monkeypatch):
    import keyring
    from keyring.errors import KeyringLocked

    def locked(*args):
        raise KeyringLocked("Failed to unlock the collection!")
    monkeypatch.setattr(keyring, "get_password", locked)
    email_on(controller.config)
    vm = make_vm()
    event_bus.poll()
    assert _note(vm) == EMAILED


def test_kindle_note_stays_when_the_keyring_locks_afterwards(
        make_vm, controller, event_bus, nav, monkeypatch):
    import keyring
    from keyring.errors import KeyringLocked

    def locked(*args):
        raise KeyringLocked("Failed to unlock the collection!")
    email_on(controller.config)
    vm = make_vm()
    event_bus.poll()
    monkeypatch.setattr(keyring, "get_password", locked)
    nav.leave()
    nav.open("Berserk")
    event_bus.poll()
    assert _note(vm) == NO_PASSWORD


def test_a_keyring_that_may_ask_is_not_read_for_the_card(
        make_vm, controller, event_bus, nav, keyring_reads, monkeypatch):
    from memanga import keyring_access

    monkeypatch.setattr(keyring_access, "may_ask", lambda: True)
    email_on(controller.config)
    vm = make_vm()
    event_bus.poll()
    assert (keyring_reads, _note(vm)) == ([], EMAILED)
    controller.config.set("email.app_password", "")
    vm._no_password = True
    vm.reload()
    event_bus.poll()
    assert (keyring_reads, _note(vm)) == ([], NO_PASSWORD)


def test_kindle_note_says_that_no_sender_is_set(make_vm, controller, event_bus):
    _kindle_on(controller)
    controller.config.set("email.sender_email", " ")
    vm = make_vm()
    event_bus.poll()
    assert _note(vm) == NO_SENDER


def test_a_replaced_library_is_looked_at_for_a_password_again(make_vm, controller, event_bus):
    _kindle_on(controller)
    vm = make_vm()
    event_bus.poll()
    controller.config.set("email.app_password", "")
    vm.reload()
    event_bus.poll()
    assert _note(vm) == NO_PASSWORD


def test_only_the_latest_password_look_counts(make_vm, controller, event_bus, nav):
    email_on(controller.config)
    controller.worker.inline = False
    vm = make_vm()
    for job in controller.worker.jobs_submitted:
        job()
    controller.worker.jobs_submitted.clear()
    controller.config.set("email.app_password", "file-pw")
    nav.leave("settings")
    nav.open("Berserk")
    seen = _count_changes(vm)
    event_bus.poll()
    assert (_note(vm), seen) == (EMAILED, [])


def test_a_password_look_answered_after_the_close_changes_nothing(make_vm, controller, event_bus):
    email_on(controller.config)
    controller.worker.inline = False
    vm = make_vm()
    seen = _count_changes(vm)
    vm.close()
    for job in controller.worker.jobs_submitted:
        job()
    event_bus.poll()
    assert (_note(vm), seen) == (EMAILED, [])


def test_no_password_is_looked_for_without_email_delivery(make_vm, controller, event_bus,
                                                          keyring_reads):
    make_vm()
    event_bus.poll()
    assert keyring_reads == []


def _kindle_choice(vm):
    kindle = vm.property("kindle")
    return kindle["available"], kindle["on"]


def test_set_kindle(make_vm, controller):
    _kindle_on(controller)
    vm = make_vm()
    assert _kindle_choice(vm) == (True, True)
    vm.setKindle(False)
    assert _entry(controller, "Berserk")["send_to_kindle"] is False
    assert _kindle_choice(vm) == (True, False)
    vm.setKindle(True)
    assert _entry(controller, "Berserk")["send_to_kindle"] is True
    assert controller.toasts.shown == [("Kindle delivery disabled", "warning"),
                                       ("Kindle delivery enabled", "info")]


def test_set_kindle_without_delivery_is_ignored(make_vm, controller):
    vm = make_vm()
    assert _kindle_choice(vm) == (False, False)
    vm.setKindle(True)
    assert "send_to_kindle" not in _entry(controller, "Berserk")
    assert controller.toasts.shown == []


def test_kindle_follows_the_scope_without_a_choice(make_vm, controller):
    _kindle_on(controller)
    vm = make_vm()
    assert vm.property("kindle")["on"] is True
    controller.config.set("email.kindle_scope", "selected")
    vm.refresh()
    assert vm.property("kindle")["on"] is False


def test_set_kindle_failing_save(make_vm, controller, monkeypatch):
    _kindle_on(controller)
    vm = make_vm()
    seen = _count_changes(vm)
    _fail_saves(controller, monkeypatch)
    vm.setKindle(False)
    assert "send_to_kindle" not in _entry(controller, "Berserk")
    assert controller.toasts.shown == [("Kindle delivery was not changed (OSError).", "error")]
    assert seen == [1]


# 23
def test_set_layout(make_vm, controller):
    vm = make_vm()
    assert vm.property("layout") == "continuous"
    vm.setLayout("double")
    assert _entry(controller, "Berserk")["reader_mode"] == "double"
    assert vm.property("layout") == "double"
    assert controller.toasts.shown == [("Reader layout: Two-up", "info")]
    vm.setLayout("book")
    assert _entry(controller, "Berserk")["reader_mode"] == "double"
    assert len(controller.toasts.shown) == 1


@pytest.mark.parametrize("stored, entry, layout", [
    ({"gui.reader_view_mode": "single"}, {}, "single"),
    ({"gui.reader_dual_page": True}, {}, "double"),
    ({"gui.reader_view_mode": "single"}, {"reader_mode": "double"}, "double"),
    ({}, {"reader_mode": "book"}, "continuous"),
])
def test_default_layout(make_vm, controller, stored, entry, layout):
    for key, value in stored.items():
        controller.config.set(key, value)
    vm = make_vm([{**LIBRARY[0], **entry}])
    assert vm.property("layout") == layout


def test_set_layout_failing_save(make_vm, controller, monkeypatch):
    vm = make_vm()
    _fail_saves(controller, monkeypatch)
    vm.setLayout("single")
    assert "reader_mode" not in _entry(controller, "Berserk")
    assert controller.toasts.shown == [("The reader layout was not changed (OSError).",
                                        "error")]


def test_open_kindle_settings(make_vm, nav):
    make_vm().openKindleSettings()
    assert nav.calls == [("openSettings", "kindle")]


# 24
def test_check_now_offline(make_vm, controller, nav):
    vm = make_vm()
    controller.network.is_online = False
    vm.checkNow()
    assert controller.worker.checks == []
    assert controller.toasts.shown == [("You're offline. Connect to download new chapters.",
                                        "warning")]
    assert vm.property("checking") is False
    assert nav.calls == []


def test_check_now_on_an_auto_series(make_vm, controller, nav):
    vm = make_vm()
    vm.checkNow()
    (manga, state, config, options), = controller.worker.checks
    assert [m["title"] for m in manga] == ["Berserk"]
    assert (state, config, options) == (controller.state, controller.config, {"force": True})
    assert vm.property("checking") is True
    assert controller.toasts.shown == [("Checking for updates...", "info")]
    assert nav.calls == [("go", "downloads")]
    vm.checkNow()
    assert len(controller.worker.checks) == 1


def test_checking_ends_with_its_check(make_vm, controller, nav):
    vm = make_vm(key="Claymore")
    vm.checkNow()
    assert nav.calls == []  # a manual series stays
    assert vm.property("checking") is True
    complete = _handler(vm, "check_complete")
    complete({"results": [{"manga": {"title": "Berserk"}}]})
    vm.refresh()
    assert vm.property("checking") is True
    complete({"results": [{"manga": {"title": "Claymore"}}]})
    vm._on_refresh_timeout()
    assert vm.property("checking") is False

    vm.checkNow()
    _handler(vm, "check_error")({"title": "Claymore", "error": "timeout"})
    vm._on_refresh_timeout()
    assert vm.property("checking") is False
