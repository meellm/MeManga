"""The "Add manga" dialog's view model: the draft, what is wrong with it,
and adding it (the write, the first check, the cover, the toast), in the
"Paste a link" mode (finding by name: ``test_add_by_name.py``)."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.core.nav import Nav
from memanga.gui.quick.viewmodels.add_manga import AddMangaViewModel

URL = "https://mangapill.com/manga/2/one-piece"
OTHER = "https://mangadex.org/title/abc/berserk"
FALLBACK = "https://uploads.mangadex.org/covers/abc/def.512.jpg"


@pytest.fixture
def nav(qapp):
    return Nav()


@pytest.fixture
def dialogs(qapp):
    return Dialogs()


@pytest.fixture
def covers(monkeypatch):
    """``find_cover`` answers ``answer`` and records its arguments."""
    import memanga.gui.cover_fallback as cf

    stub = SimpleNamespace(answer=None, calls=[])

    def find_cover(config, domain, url, title):
        stub.calls.append((domain, url, title))
        return stub.answer

    monkeypatch.setattr(cf, "find_cover", find_cover)
    return stub


@pytest.fixture
def vm(controller, nav, dialogs, covers, caplog):
    """The view model on the test controller; a slot error (logged by
    ``guarded``) fails the test."""
    caplog.set_level(logging.WARNING, logger="memanga.gui.quick")
    made = AddMangaViewModel(controller, nav, dialogs)
    yield made
    made.close()
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


def _p(vm, name):
    return vm.property(name)


def _titles(controller):
    return [m.get("title") for m in controller.config.get("manga", [])]


def _library(controller, *entries):
    controller.config.set("manga", [dict(e) for e in entries])


def _deliver(event_bus):
    """Run the bus handlers (the cover task's answer, library events)."""
    event_bus.poll()


# ── opening ─────────────────────────────────────────────────────────


def test_constructs(vm):
    assert _p(vm, "url") == ""
    assert _p(vm, "title") == ""
    assert _p(vm, "backupOn") is True
    assert _p(vm, "backupUrl") == ""
    assert _p(vm, "delay") == 2
    assert _p(vm, "chapter") == ""
    assert _p(vm, "status") == "reading"
    assert _p(vm, "urlState") == "empty"
    assert _p(vm, "canAdd") is False
    assert _p(vm, "mode") == "name"
    assert _p(vm, "titlePlaceholder") == "Auto-detected from URL"
    assert [s["value"] for s in _p(vm, "statuses")] == ["reading", "plan", "on-hold"]
    assert [s["label"] for s in _p(vm, "statuses")] == ["Reading", "Plan to read", "On hold"]


def test_open_starts_clean(vm, dialogs):
    vm.openLink()
    assert dialogs.kind == "add"
    vm.setUrl(URL)
    vm.setTitle("Typed")
    vm.setBackupOn(False)
    vm.setDelay(7)
    vm.setChapter("4")
    vm.setStatus("plan")
    dialogs.reject(dialogs.serial)
    assert dialogs.depth == 0
    vm.openLink()
    assert dialogs.kind == "add"
    assert (_p(vm, "url"), _p(vm, "title"), _p(vm, "chapter")) == ("", "", "")
    assert (_p(vm, "backupOn"), _p(vm, "delay"), _p(vm, "status")) == (True, 2, "reading")


def test_a_second_open_while_open_does_nothing(vm, dialogs):
    vm.openLink()
    vm.setUrl(URL)
    vm.openLink()
    vm.openPrefilled("Other", OTHER, "mangadex.org")
    assert dialogs.depth == 1
    assert _p(vm, "url") == URL


def test_prefill_from_a_search_result(vm, dialogs):
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    assert dialogs.kind == "add"
    assert _p(vm, "title") == "One Piece"
    assert _p(vm, "url") == URL
    assert _p(vm, "urlState") == "ok"
    assert _p(vm, "host") == "mangapill.com"
    assert _p(vm, "canAdd") is True


def test_unknown_url_does_not_show_callout(vm):
    # The widget hid its "Detected" callout; here the address is refused.
    vm.openLink()
    vm.setUrl("https://not-a-real-source.test/x")
    assert _p(vm, "urlState") == "unsupported"
    assert _p(vm, "host") == "not-a-real-source.test"
    assert _p(vm, "canAdd") is False


def test_a_malformed_address_is_invalid(vm):
    vm.openLink()
    vm.setUrl("mangapill.com/manga/2/one-piece")
    assert _p(vm, "urlState") == "invalid"
    assert _p(vm, "host") == ""
    assert _p(vm, "canAdd") is False


def test_the_title_follows_the_address_until_typed(vm):
    vm.openLink()
    assert _p(vm, "shownTitle") == ""
    vm.setUrl(URL)
    assert _p(vm, "shownTitle") == "One Piece"
    vm.setUrl("https://mangapill.com/manga/3/berserk")
    assert _p(vm, "shownTitle") == "Berserk"
    vm.setTitle("My Title")
    assert _p(vm, "shownTitle") == "My Title"
    vm.setTitle("")
    assert _p(vm, "shownTitle") == "Berserk"


# S102
def test_a_link_without_a_name_asks_for_the_title(vm):
    vm.openLink()
    vm.setUrl("https://mangadex.org/title/0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b")
    assert _p(vm, "urlState") == "ok"
    assert _p(vm, "shownTitle") == ""
    assert _p(vm, "titleProblem") == "Type the title: this link does not include one."
    assert _p(vm, "canAdd") is False
    vm.setTitle("Blue Lock")
    assert (_p(vm, "titleProblem"), _p(vm, "canAdd")) == ("", True)


def test_changed_is_emitted_once_per_change(vm):
    seen = []
    vm.changed.connect(lambda: seen.append(1))
    vm.setChapter("3")
    vm.setChapter("3")
    assert seen == [1]


# ── what is wrong ───────────────────────────────────────────────────


def test_duplicates_disable_add_and_say_why(vm, controller):
    _library(controller, {"title": "A:B", "url": OTHER})
    vm.openLink()
    vm.setUrl(OTHER + "/")
    assert _p(vm, "titleProblem") == "This address is already in your library as 'A:B'."
    assert _p(vm, "canAdd") is False
    vm.setUrl(URL)
    vm.setTitle("a:b")
    assert _p(vm, "titleProblem") == "'A:B' is already in your library."
    assert _p(vm, "canAdd") is False
    vm.setTitle("AB")
    assert _p(vm, "titleProblem") == "'A:B' already uses this download folder; pick another title"
    assert _p(vm, "canAdd") is False
    vm.setTitle("One Piece")
    assert _p(vm, "titleProblem") == ""
    assert _p(vm, "canAdd") is True


def test_a_bad_backup_disables_add_only_while_the_toggle_is_on(vm):
    vm.openLink()
    vm.setUrl(URL)
    vm.setBackupUrl(URL)
    assert _p(vm, "backupProblem") == "The backup must be a different address."
    assert _p(vm, "canAdd") is False
    vm.setBackupOn(False)
    assert _p(vm, "backupProblem") == ""
    assert _p(vm, "canAdd") is True
    vm.setBackupOn(True)
    vm.setBackupUrl("https://not-a-real-source.test/x")
    assert _p(vm, "backupProblem") == "No scraper for this site yet."
    vm.setBackupUrl("nope")
    assert _p(vm, "backupProblem") == "Enter the full address, starting with https://."
    vm.setBackupUrl("")
    assert _p(vm, "backupProblem") == ""
    assert _p(vm, "canAdd") is True


def test_the_delay_and_status_stay_in_range(vm):
    vm.openLink()
    vm.setDelay(500)
    assert _p(vm, "delay") == 99
    vm.setDelay(-4)
    assert _p(vm, "delay") == 0
    vm.setStatus("dropped")
    assert _p(vm, "status") == "reading"
    vm.setStatus("on-hold")
    assert _p(vm, "status") == "on-hold"


# ── adding ──────────────────────────────────────────────────────────


def test_add_writes_the_entry_and_closes(vm, controller, dialogs, event_bus):
    published = []
    event_bus.subscribe("library_updated", published.append)
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    vm.setBackupOn(False)
    vm.setChapter("12.5")
    vm.setStatus("plan")
    assert vm.add() is True
    entry = {"title": "One Piece", "status": "plan", "mode": "manual",
             "source": "mangapill.com", "url": URL, "external_threshold": "12.5"}
    assert controller.config.get("manga") == [entry]
    _deliver(event_bus)
    assert {"title": "One Piece", "action": "add"} in published
    checks = controller.worker.checks
    assert len(checks) == 1
    assert checks[0][0] == [entry]
    assert checks[0][3] == {"force": True}
    assert dialogs.depth == 0
    assert vm.is_open is False
    assert controller.toasts.shown == [("Added One Piece · checking for chapters", "success")]
    assert controller.toasts.actions[0][0] == "Open"


def test_add_with_a_backup_writes_both_sources(vm, controller):
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    vm.setBackupUrl(OTHER)
    vm.setDelay(4)
    assert vm.add() is True
    entry = controller.config.get("manga")[0]
    assert entry["fallback_delay_days"] == 4
    assert entry["sources"] == [{"url": URL, "source": "mangapill.com"},
                                {"url": OTHER, "source": "mangadex.org"}]


def test_the_title_comes_from_the_address_when_none_is_typed(vm, controller):
    vm.openLink()
    vm.setUrl(URL)
    assert vm.add() is True
    assert _titles(controller) == ["One Piece"]


def test_the_toast_action_opens_the_series(vm, controller, nav):
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    assert vm.add() is True
    label, action = controller.toasts.actions[0]
    assert label == "Open"
    action()
    assert nav.property("page") == "detail"
    assert nav.property("mangaKey") == "One Piece"


def test_offline_adds_without_a_check(vm, controller, covers):
    controller.network.is_online = False
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    assert vm.add() is True
    assert _titles(controller) == ["One Piece"]
    assert controller.worker.checks == []
    assert covers.calls == []
    assert controller.tasks.pending() == 0
    assert controller.toasts.shown == [
        ("Added One Piece. It will be checked when you're back online.", "info")]
    assert controller.toasts.actions[0][0] == "Open"


def test_the_cover_arrives_later(vm, controller, covers, event_bus):
    covers.answer = "https://cdn.test/cover.jpg"
    published = []
    event_bus.subscribe("library_updated", published.append)
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    assert vm.add() is True
    assert covers.calls == [("mangapill.com", URL, "One Piece")]
    _deliver(event_bus)
    assert controller.config.get("manga")[0]["cover_url"] == "https://cdn.test/cover.jpg"
    assert {"title": "One Piece"} in published


def test_a_cover_already_set_is_left(vm, controller, covers, event_bus):
    covers.answer = "https://cdn.test/new.jpg"
    controller.worker.inline = False  # the lookup waits until run below
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    assert vm.add() is True
    controller.config.update_manga("One Piece", lambda m: m.update(cover_url="mine.jpg"))
    for job in controller.worker.jobs_submitted:
        job()
    _deliver(event_bus)
    assert controller.config.get("manga")[0]["cover_url"] == "mine.jpg"


def test_no_cover_changes_nothing(vm, controller, covers, event_bus):
    published = []
    event_bus.subscribe("library_updated", published.append)
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    assert vm.add() is True
    _deliver(event_bus)
    assert "cover_url" not in controller.config.get("manga")[0]
    assert {"title": "One Piece"} not in published


def test_a_failed_save_keeps_the_dialog_open(vm, controller, dialogs, monkeypatch):
    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", fail)
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    assert vm.add() is False
    assert _p(vm, "saveError").startswith("Could not save your library: ")
    assert "disk full" in _p(vm, "saveError")
    assert _titles(controller) == []
    assert controller.toasts.shown == []
    assert controller.worker.checks == []
    assert dialogs.kind == "add"
    assert vm.is_open is True


def test_add_is_refused_when_the_library_changed_meanwhile(vm, controller, dialogs):
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    assert _p(vm, "canAdd") is True
    _library(controller, {"title": "one piece", "url": OTHER})
    assert vm.add() is False
    assert _p(vm, "titleProblem") == "'one piece' is already in your library."
    assert _titles(controller) == ["one piece"]
    assert dialogs.kind == "add"


def test_a_library_change_refreshes_the_open_draft(vm, controller, event_bus):
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    _library(controller, {"title": "One Piece", "url": OTHER})
    event_bus.publish("library_updated", {"title": "One Piece"})
    _deliver(event_bus)
    assert _p(vm, "titleProblem") == "'One Piece' is already in your library."


def test_nothing_is_added_while_closing(vm, controller):
    vm.openPrefilled("One Piece", URL, "mangapill.com")
    controller.closing = True
    assert vm.add() is False
    assert _titles(controller) == []


def test_see_sources_closes_and_navigates(vm, dialogs, nav):
    vm.openLink()
    vm.setUrl("https://not-a-real-source.test/x")
    vm.seeSources()
    assert dialogs.depth == 0
    assert vm.is_open is False
    assert nav.property("page") == "sources"


def test_without_a_backend_nothing_opens(qapp):
    made = AddMangaViewModel(None, None, None)
    made.openLink()
    assert made.is_open is False
    assert made.add() is False
    made.close()


# ── the cover policy (ported from the widget dialog) ────────────────


@pytest.fixture
def lookups(monkeypatch):
    """Record MangaDex lookups instead of making them."""
    import memanga.gui.cover_fallback as cf

    calls = []
    monkeypatch.setattr(cf, "fetch_mangadex_cover",
                        lambda title: calls.append(title) or FALLBACK)
    return calls


@pytest.fixture
def scraper(monkeypatch):
    """A source scraper without a cover of its own."""
    stub = SimpleNamespace(calls=[])

    def get_cover_url(url):
        stub.calls.append(url)
        return None

    monkeypatch.setattr("memanga.scrapers.get_scraper",
                        lambda domain: SimpleNamespace(get_cover_url=get_cover_url))
    return stub


@pytest.fixture
def real_vm(controller, nav, dialogs):
    made = AddMangaViewModel(controller, nav, dialogs)
    yield made
    made.close()


def _add_one_piece(real_vm, event_bus):
    real_vm.openPrefilled("One Piece", URL, "mangapill.com")
    assert real_vm.add() is True
    _deliver(event_bus)


@pytest.mark.parametrize("how", ["source_disabled", "setting_off"])
def test_blocked_skips_mangadex(real_vm, controller, event_bus, scraper, lookups, how):
    if how == "source_disabled":
        controller.config.set("sources.disabled", ["mangadex.org", "other.test"])
    else:
        controller.config.set("gui.mangadex_cover_fallback", False)
    _add_one_piece(real_vm, event_bus)
    assert scraper.calls == [URL]
    assert lookups == []
    entry = controller.config.get("manga")[0]
    assert entry["title"] == "One Piece"
    assert "cover_url" not in entry


def test_allowed_uses_mangadex(real_vm, controller, event_bus, scraper, lookups):
    _add_one_piece(real_vm, event_bus)
    assert lookups == ["One Piece"]
    assert controller.config.get("manga")[0]["cover_url"] == FALLBACK
