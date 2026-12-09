"""Finding a series by name in "Add manga": the sample seam, the name
half of the dialog's view model (lookups, the pick) and adding the pick."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from memanga.gui.quick import runtime
from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.core.nav import Nav
from memanga.gui.quick.seams import Seams
from memanga.gui.quick.seams import add_by_name as seam
from memanga.gui.quick.seams.add_by_name import FakeAddByName, SampleAddByName
from memanga.gui.quick.viewmodels import add_by_name as name_vm
from memanga.gui.quick.viewmodels.add_manga import AddMangaViewModel

PRIMARY = "https://mangadex.org/title/blue-lock"
BACKUP = "https://weebcentral.com/title/blue-lock"
PICK = {"primary": {"source": "mangadex.org", "url": PRIMARY, "reason": seam.PRIMARY_REASON},
        "backup": {"source": "weebcentral.com", "url": BACKUP, "reason": seam.BACKUP_REASON}}


def _match(title, chapters=290, sources=9):
    return {"id": seam.slug(title), "title": title, "cover_url": "", "chapters": chapters,
            "sources": sources}


@pytest.fixture
def fake():
    return FakeAddByName([_match("Blue Lock"), _match("Blue Box", 180, 1)], PICK)


@pytest.fixture
def dialogs(qapp):
    return Dialogs()


@pytest.fixture
def vm(controller, dialogs, fake, monkeypatch, caplog):
    """The dialog's view model on the fake seam; a slot error fails the test."""
    import memanga.gui.cover_fallback as cf

    monkeypatch.setattr(cf, "find_cover", lambda *args: None)
    caplog.set_level(logging.WARNING, logger="memanga.gui.quick")
    made = AddMangaViewModel(controller, Nav(), dialogs, by_name=fake)
    yield made
    made.close()
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


def _found(vm, qtbot, text):
    """Type ``text`` and wait for the answer."""
    vm.name.setQuery(text)
    qtbot.waitUntil(lambda: vm.name.state in ("matches", "none"), timeout=2000)


def _rows(vm):
    model = vm.name.matches
    return [model.get(row) for row in range(model.count)]


# ── the sample ──────────────────────────────────────────────────────


def test_the_sample_answers_after_its_delay():
    waits = []
    sample = SampleAddByName(defer=lambda ms, fn: waits.append((ms, fn)))
    answers = []
    token = sample.lookup("BLUE", lambda t, value: answers.append((t, value)))
    assert answers == []
    assert [ms for ms, _fn in waits] == [seam.LOOKUP_MS]
    waits[0][1]()
    assert answers[0][0] == token
    assert [m["title"] for m in answers[0][1]] == [
        "Blue Lock", "Blue Lock: Episode Nagi", "Blue Box", "Blue Period"]
    assert answers[0][1][0] == _match("Blue Lock")
    assert seam.matches_for("blue") == answers[0][1]


def test_the_sample_finds_nothing_for_an_unknown_name():
    assert seam.matches_for("no such series") == []
    assert seam.matches_for("   ") == []


def test_the_sample_answers_at_most_max_matches(monkeypatch):
    many = tuple((f"Series {n}", 10, 3) for n in range(seam.MAX_MATCHES + 4))
    monkeypatch.setattr(seam, "SERIES", many)
    assert [m["title"] for m in seam.matches_for("series")] == [
        f"Series {n}" for n in range(seam.MAX_MATCHES)]


def test_the_sample_picks_two_supported_sources():
    from memanga.downloader.sources import get_supported_sources

    assert set(seam.SOURCES) <= set(get_supported_sources())
    waits = []
    sample = SampleAddByName(defer=lambda ms, fn: waits.append((ms, fn)))
    answers = []
    sample.pick_sources(_match("Blue Lock"), lambda t, value: answers.append(value))
    assert waits[0][0] == seam.PICK_MS
    waits[0][1]()
    assert answers == [PICK]


def test_the_sample_falls_back_to_the_default_sources():
    sample = SampleAddByName(supported=lambda: ["a.test", "b.test", "c.test"],
                             defaults=lambda: ["c.test", "x.test", "a.test"])
    assert sample.sources() == ("c.test", "a.test")
    assert sample.pick_for({"title": "Blue Box"})["backup"]["url"] == \
        "https://a.test/title/blue-box"


def test_a_cancelled_sample_answer_never_comes():
    waits = []
    sample = SampleAddByName(defer=lambda ms, fn: waits.append(fn))
    answers = []
    token = sample.lookup("blue", lambda t, value: answers.append(value))
    sample.cancel(token)
    waits[0]()
    assert answers == []


def test_the_seams_name_their_samples():
    from memanga.gui.quick.seams.read_online import FakeReadOnline
    from memanga.gui.quick.seams.scraper_updates import FakeScraperUpdates

    # The seams still shipped as samples; each real backend takes its name off.
    assert Seams().stubs() == ["add_by_name", "read_online", "scraper_updates"]
    assert Seams(add_by_name=FakeAddByName(), read_online=FakeReadOnline(),
                 scraper_updates=FakeScraperUpdates()).stubs() == []
    assert runtime.stub_seams(SimpleNamespace(seams=Seams())) == ["add_by_name",
                                                                  "read_online",
                                                                  "scraper_updates"]
    assert runtime.stub_seams(SimpleNamespace(seams=None)) == []


# ── the name half ───────────────────────────────────────────────────


def test_open_is_by_name_and_open_link_by_address(vm, dialogs):
    vm.open()
    assert dialogs.kind == "add"
    assert vm.property("mode") == "name"
    assert vm.name.state == "idle"
    dialogs.reject(dialogs.serial)
    vm.openLink()
    assert vm.property("mode") == "link"
    assert not hasattr(vm, "findTip")
    assert not hasattr(vm, "findAvailable")
    assert not hasattr(AddMangaViewModel, "findTip")


def test_under_two_characters_nothing_is_asked(vm, fake, qtbot):
    vm.open()
    vm.name.setQuery(" b ")
    qtbot.wait(name_vm.DEBOUNCE_MS + 50)
    assert fake.lookups == []
    assert vm.name.state == "idle"


def test_the_lookup_waits_for_a_pause(vm, fake, qtbot):
    vm.open()
    vm.name.setQuery("bl")
    vm.name.setQuery("blu")
    vm.name.setQuery("blue")
    assert fake.lookups == []
    qtbot.waitUntil(lambda: fake.lookups == ["blue"], timeout=2000)
    assert vm.name.state == "matches"
    assert [(r["title"], r["metaText"], r["inLibrary"]) for r in _rows(vm)] == [
        ("Blue Lock", "290 chapters · found on 9 sources", False),
        ("Blue Box", "180 chapters · found on 1 source", False)]


def test_no_match_says_so(vm, fake, qtbot):
    fake.matches = []
    vm.open()
    _found(vm, qtbot, "zzz")
    assert vm.name.state == "none"
    assert vm.property("canAdd") is False


def test_a_late_answer_is_dropped(vm, fake, qtbot):
    fake.hold = True
    vm.open()
    vm.name.setQuery("blue")
    qtbot.waitUntil(lambda: len(fake.lookups) == 1, timeout=2000)
    assert vm.name.state == "searching"
    fake.matches = [_match("Berserk", 375, 8)]
    vm.name.setQuery("berserk")
    qtbot.waitUntil(lambda: len(fake.lookups) == 2, timeout=2000)
    assert fake.cancelled == [1]
    fake.release()
    assert [r["title"] for r in _rows(vm)] == ["Berserk"]
    assert vm.name.state == "matches"


def test_a_series_in_the_library_cannot_be_picked(vm, controller, fake, qtbot):
    controller.config.set("manga", [{"title": "BLUE LOCK", "url": "https://x.test/1"}])
    vm.open()
    _found(vm, qtbot, "blue")
    first = _rows(vm)[0]
    assert (first["inLibrary"], first["metaText"]) == (True, name_vm.IN_LIBRARY)
    vm.name.pickMatch(0)
    assert fake.picks == []
    assert vm.name.state == "matches"


def test_picking_shows_the_card_then_the_sources(vm, fake, qtbot):
    fake.hold = True
    vm.open()
    vm.name.setQuery("blue")
    qtbot.waitUntil(lambda: len(fake.lookups) == 1, timeout=2000)
    fake.release()
    vm.name.pickMatch(0)
    assert vm.name.state == "picking"
    card = vm.name.pick
    assert (card["title"], card["primary"], card["hasBackup"]) == ("Blue Lock", "", False)
    assert vm.property("canAdd") is False
    fake.release()
    assert vm.name.state == "picked"
    card = vm.name.pick
    assert (card["primary"], card["primaryReason"]) == ("mangadex.org", seam.PRIMARY_REASON)
    assert (card["backup"], card["hasBackup"]) == ("weebcentral.com", True)
    assert vm.property("canAdd") is True


def test_typing_or_change_drops_the_pick(vm, qtbot):
    vm.open()
    _found(vm, qtbot, "blue")
    vm.name.pickMatch(0)
    vm.name.clearPick()
    assert vm.name.state == "matches"
    assert vm.name.pick["title"] == ""
    vm.name.pickMatch(1)
    assert vm.name.state == "picked"
    vm.name.setQuery("blue b")
    assert vm.name.pick["title"] == ""
    assert vm.property("canAdd") is False


def test_adding_the_pick_writes_both_sources(vm, controller, dialogs, qtbot):
    vm.open()
    _found(vm, qtbot, "blue")
    vm.name.pickMatch(0)
    vm.setChapter("12")
    vm.setStatus("plan")
    assert vm.add() is True
    entry = {"title": "Blue Lock", "status": "plan", "mode": "manual",
             "fallback_delay_days": 2,
             "sources": [{"url": PRIMARY, "source": "mangadex.org"},
                         {"url": BACKUP, "source": "weebcentral.com"}],
             "external_threshold": "12"}
    assert controller.config.get("manga") == [entry]
    checks = controller.worker.checks
    assert len(checks) == 1
    assert checks[0][0] == [entry]
    assert dialogs.depth == 0
    assert controller.toasts.shown == [("Added Blue Lock · checking for chapters", "success")]


def test_a_title_clash_disables_add_and_says_why(vm, controller, qtbot):
    controller.config.set("manga", [{"title": "Other", "url": PRIMARY}])
    vm.open()
    _found(vm, qtbot, "blue")
    vm.name.pickMatch(0)
    assert vm.property("canAdd") is False
    assert vm.property("titleProblem") == \
        "This address is already in your library as 'Other'."
    assert vm.add() is False


def test_choose_the_sources_myself_fills_the_link_draft(vm, qtbot):
    vm.open()
    _found(vm, qtbot, "blue")
    vm.name.pickMatch(0)
    vm.chooseMyself()
    assert vm.property("mode") == "link"
    assert (vm.property("title"), vm.property("url")) == ("Blue Lock", PRIMARY)
    assert (vm.property("backupOn"), vm.property("backupUrl")) == (True, BACKUP)
    vm.setMode("name")
    assert vm.name.state == "picked"


def test_paste_a_link_keeps_the_link_draft(vm):
    vm.open()
    vm.setMode("link")
    vm.setUrl(PRIMARY)
    vm.setMode("name")
    vm.toLink()
    assert (vm.property("mode"), vm.property("url")) == ("link", PRIMARY)
    vm.setMode("elsewhere")
    assert vm.property("mode") == "link"


def test_a_new_series_in_the_library_marks_its_row(vm, controller, event_bus, qtbot):
    vm.open()
    _found(vm, qtbot, "blue")
    controller.config.set("manga", [{"title": "Blue Box", "url": "https://x.test/2"}])
    event_bus.publish("library_updated", {"title": "Blue Box", "action": "add"})
    event_bus.poll()
    assert [r["inLibrary"] for r in _rows(vm)] == [False, True]


def test_reopening_starts_with_no_name(vm, dialogs, qtbot):
    vm.open()
    _found(vm, qtbot, "blue")
    dialogs.reject(dialogs.serial)
    vm.open()
    assert (vm.name.query, vm.name.state, vm.name.matches.count) == ("", "idle", 0)
