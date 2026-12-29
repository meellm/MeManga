"""The cards above the shelf and the first-launch texts: the hero's series
and lines, where resuming goes, the new-chapter rows, the facts, and the
view model's actions on them."""

from __future__ import annotations

from datetime import datetime

import pytest

from memanga.gui.quick.core.nav import Nav
from memanga.gui.quick.viewmodels import library_home as home
from memanga.gui.quick.viewmodels.library import OFFLINE_TOAST, LibraryViewModel


def _chapters(*numbers):
    return [{"number": str(n), "title": "", "source": "mangapill.com", "source_url": "",
             "url": f"https://mangapill.com/chapter/{n}"} for n in numbers]


def _stamp(state, title, section, field, value):
    """Sets a stored timestamp the public setters take from the clock."""
    with state._locked() as data:
        entry = data["manga"][title]
        target = entry.setdefault(section, {}) if section else entry
        target[field] = value


def _read(state, title, chapter, when):
    state.set_reading_progress(title, chapter)
    _stamp(state, title, "reading_progress", "last_read", when)


def _created(state, title, when):
    with state._locked():
        state._ensure_manga_entry(title)
    _stamp(state, title, None, "created", when)


def _sourced(title, status="reading", source="mangapill.com"):
    return {"title": title, "status": status,
            "sources": [{"source": source, "url": f"https://{source}/{title}"}]}


# 1
def test_hero_is_the_series_read_last(state):
    library = [_sourced("Akira"), _sourced("Berserk"), _sourced("Claymore")]
    _read(state, "Akira", "3", "2026-12-01T10:00:00")
    _read(state, "Berserk", "7", "2026-12-05T10:00:00")
    _read(state, "Claymore", "1", "2026-11-01T10:00:00")
    assert home.hero(library, state)["key"] == "Berserk"
    assert [m["title"] for m in home.resume_candidates(library, state)] == [
        "Berserk", "Akira", "Claymore"]


@pytest.mark.parametrize("status", ["completed", "dropped"])
def test_hero_skips_finished_series(state, status):
    library = [_sourced("Akira"), _sourced("Berserk", status=status)]
    _read(state, "Akira", "3", "2026-12-01T10:00:00")
    _read(state, "Berserk", "7", "2026-12-05T10:00:00")
    assert home.hero(library, state)["key"] == "Akira"


def test_hero_skips_series_without_a_reading_position(state):
    library = [_sourced("Akira"), _sourced("Berserk")]
    _read(state, "Akira", "3", "2026-12-01T10:00:00")
    state.set_new_chapters("Berserk", 2)  # an entry, but no reading position
    assert home.hero(library, state)["key"] == "Akira"


def test_a_downloaded_chapter_is_not_a_reading_position(state):
    # The widget rail's rule: the download cursor is not "last read".
    state.add_downloaded_chapter("Akira", "5")
    state.set_last_chapter("Akira", "5")
    assert home.resume_candidates([_sourced("Akira")], state) == []
    assert home.hero([_sourced("Akira")], state)["eyebrow"] == "Just added"


# 2
def test_hero_line_with_a_page_position(state):
    state.set_available_chapters("Akira", _chapters(*range(1, 51)))
    _read(state, "Akira", "42", "2026-12-01T10:00:00")
    state.set_reader_position("Akira", "42", "paged", page_index=11, page_count=21)
    found = home.hero([_sourced("Akira")], state)
    assert found["line"] == "Chapter 42 · page 12 of 21"
    assert found["progress"] == pytest.approx(12 / 21)
    assert (found["eyebrow"], found["button"], found["chapter"]) == (
        "Pick up where you left off", "Resume reading", "42")


def test_hero_line_without_a_page_position_uses_the_read_chapters(state):
    state.set_available_chapters("Akira", _chapters(*range(1, 11)))
    for chapter in ("1", "2", "3"):
        state.mark_chapter_read("Akira", chapter)
    _read(state, "Akira", "42", "2026-12-01T10:00:00")
    found = home.hero([_sourced("Akira")], state)
    assert found["line"] == "Chapter 42"
    assert found["progress"] == pytest.approx(3 / 10)


def test_hero_progress_with_an_unknown_total_is_empty(state):
    _read(state, "Akira", "2", "2026-12-01T10:00:00")
    assert home.hero([_sourced("Akira")], state)["progress"] == 0.0


def test_hero_page_beyond_the_count_is_capped(state):
    _read(state, "Akira", "42", "2026-12-01T10:00:00")
    state.set_reader_position("Akira", "42", "paged", page_index=30, page_count=21)
    found = home.hero([_sourced("Akira")], state)
    assert found["line"] == "Chapter 42 · page 21 of 21"
    assert found["progress"] == pytest.approx(1.0)


# 3
def test_hero_meta(state):
    state.set_available_chapters("Akira", _chapters(*range(1, 9)))
    for chapter in ("1", "2", "3"):
        state.mark_chapter_read("Akira", chapter)
    _read(state, "Akira", "3", "2026-12-01T10:00:00")
    assert home.hero([_sourced("Akira")], state)["meta"] == "5 unread · mangapill.com"
    assert home.hero([{"title": "Akira", "status": "reading"}], state)["meta"] == "5 unread"
    single = {"title": "Akira", "status": "reading", "source": "mangadex.org"}
    assert home.hero([single], state)["meta"] == "5 unread · mangadex.org"


def test_hero_meta_with_an_unknown_total_is_the_source(state):
    _read(state, "Akira", "3", "2026-12-01T10:00:00")
    assert home.hero([_sourced("Akira")], state)["meta"] == "mangapill.com"


# 4
def test_without_a_reading_position_the_series_added_last(state):
    library = [_sourced("Akira", status="plan"), _sourced("Berserk", status="plan"),
               _sourced("Claymore", status="plan")]
    _created(state, "Akira", "2026-12-01T10:00:00")
    _created(state, "Berserk", "2026-12-07T10:00:00")
    _created(state, "Claymore", "2026-12-03T10:00:00")
    state.set_available_chapters("Berserk", _chapters(*range(1, 13)))
    found = home.hero(library, state)
    assert found["key"] == "Berserk"
    assert (found["eyebrow"], found["line"], found["button"]) == (
        "Just added", "Not started · 12 chapters", "Start reading")
    assert (found["progress"], found["chapter"]) == (0.0, "")


def test_just_added_texts_for_one_and_no_chapters(state):
    state.set_available_chapters("Akira", _chapters(1))
    assert home.hero([_sourced("Akira")], state)["line"] == "Not started · 1 chapter"
    assert home.hero([_sourced("Berserk")], state)["line"] == "Not started"


def test_just_added_series_read_elsewhere_is_started(state):
    akira = [_sourced("Akira")]
    state.library.raise_read_elsewhere_upto("Akira", 1)
    assert home.hero(akira, state)["line"] == "1 chapter read"
    state.library.raise_read_elsewhere_upto("Akira", 12)
    found = home.hero(akira, state)
    assert (found["line"], found["progress"]) == ("12 chapters read", 0.0)

    state.set_available_chapters("Akira", _chapters(*range(1, 21)))
    found = home.hero(akira, state)
    assert (found["eyebrow"], found["line"], found["button"]) == (
        "Just added", "12 chapters read", "Start reading")
    assert found["meta"] == "8 unread · mangapill.com"
    assert found["progress"] == pytest.approx(12 / 20)


def test_just_added_ties_go_to_the_last_entry(state):
    library = [_sourced("Akira"), _sourced("Berserk")]
    assert home.hero(library, state)["key"] == "Berserk"


def test_empty_library_has_no_hero(state):
    assert home.hero([], state) is None


# 5
def test_resume_target(state):
    manga = _sourced("Akira")
    state.add_downloaded_chapter("Akira", "4")
    assert home.resume_target(manga, state, "4") == ("reader", "4")
    assert home.resume_target(manga, state, "5") == ("detail", "")


def test_start_reading_opens_the_lowest_downloaded_chapter(state):
    manga = _sourced("Akira")
    assert home.resume_target(manga, state) == ("detail", "")
    for chapter in ("10", "2", "11"):
        state.add_downloaded_chapter("Akira", chapter)
    assert home.resume_target(manga, state) == ("reader", "2")
    state.mark_chapter_read("Akira", "2")
    assert home.resume_target(manga, state) == ("reader", "10"), "the first one not read"


def test_continue_reads_online_when_it_can(state):
    from quick_fakes import FakeReadOnline

    manga = _sourced("Akira")
    state.set_available_chapters("Akira", [
        {"number": str(n), "url": f"https://source.test/{n}"} for n in (3, 1, 2)])
    seam = FakeReadOnline()
    # The reading position, not on disk: read online.
    assert home.resume_target(manga, state, "2", seam) == ("reader", "2")
    assert home.resume_target(manga, state, "9", seam) == ("detail", "")
    # Not started: the first unread listed chapter, else the first listed.
    state.mark_chapter_read("Akira", "1")
    assert home.resume_target(manga, state, "", seam) == ("reader", "2")
    for n in ("2", "3"):
        state.mark_chapter_read("Akira", n)
    assert home.resume_target(manga, state, "", seam) == ("reader", "1")
    # A downloaded chapter wins; off or offline: the series page.
    seam.on = False
    assert home.resume_target(manga, state, "2", seam) == ("detail", "")
    assert home.resume_target(manga, state, "", seam) == ("detail", "")
    seam.on, seam.up = True, False
    assert home.resume_target(manga, state, "", seam) == ("detail", "")
    state.add_downloaded_chapter("Akira", "3")
    assert home.resume_target(manga, state, "", seam) == ("reader", "3")
    state.set_available_chapters("Akira", _chapters(*range(1, 6)))
    assert home.resume_target(manga, state, "", seam) == ("reader", "3")
    seam.up = True
    assert home.resume_target(manga, state, "", seam) == ("reader", "4")


def test_start_reading_goes_past_chapters_read_elsewhere(state):
    from quick_fakes import FakeReadOnline

    manga = _sourced("Akira")
    state.set_available_chapters("Akira", _chapters(*range(1, 21)))
    state.library.raise_read_elsewhere_upto("Akira", 12)
    assert home.resume_target(manga, state, "", FakeReadOnline()) == ("reader", "13")
    state.mark_chapter_read("Akira", "13")
    assert home.resume_target(manga, state, "", FakeReadOnline()) == ("reader", "14")


# 6
def test_new_chapter_rows(state):
    counts = {"Akira": 2, "Berserk": 5, "claymore": 2, "Dorohedoro": 1, "Eden": 3,
              "Fire Punch": 0}
    library = [_sourced(title) for title in counts]
    library[3] = {"title": "Dorohedoro", "status": "reading"}  # no source
    for title, count in counts.items():
        state.set_new_chapters(title, count)
    rows, total = home.new_chapters(library, state, exclude_key="Eden")
    assert [r["key"] for r in rows] == ["Berserk", "Akira", "claymore", "Dorohedoro"]
    assert total == 13
    assert rows[0]["text"] == "5 new chapters · mangapill.com"
    assert rows[3]["text"] == "1 new chapter"
    assert set(rows[0]) == {"key", "title", "coverUrl", "text"}
    rows, _total = home.new_chapters(library, state, exclude_key=None)
    assert [r["key"] for r in rows] == ["Berserk", "Eden", "Akira", "claymore"]


def test_the_hero_s_series_has_its_row_when_it_is_the_only_one_with_new_chapters(state):
    # Left out, the card would say "You are caught up" beside "Download all".
    library = [_sourced("Eden"), _sourced("Akira")]
    state.set_new_chapters("Eden", 26)
    rows, total = home.new_chapters(library, state, exclude_key="Eden")
    assert ([r["key"] for r in rows], total) == (["Eden"], 26)
    state.set_new_chapters("Akira", 1)
    rows, total = home.new_chapters(library, state, exclude_key="Eden")
    assert ([r["key"] for r in rows], total) == (["Akira"], 27)
    state.set_new_chapters("Eden", 0)
    state.set_new_chapters("Akira", 0)
    assert home.new_chapters(library, state, exclude_key="Eden") == ([], 0)


# 7
def test_first_launch_facts(config, tmp_path):
    from memanga.downloader.sources import get_supported_sources

    config.set("delivery.download_dir", str(tmp_path / "comics"))
    facts = home.first_launch_facts(config)
    assert facts["sources"] == f"{len(get_supported_sources())} supported sources"
    assert facts["formats"] == "PDF · EPUB · CBZ · ZIP · images"
    assert facts["kindle"] == "Send to Kindle"
    assert facts["folder"] == (f"Downloads are saved to {config.download_dir}. "
                               "You can change the folder in Settings.")
    assert str(config.download_dir) in facts["folder"]


def test_first_launch_facts_without_the_source_list(config, monkeypatch):
    import memanga.downloader.sources as sources

    def broken():
        raise RuntimeError("no scrapers")

    monkeypatch.setattr(sources, "get_supported_sources", broken)
    assert home.first_launch_facts(config)["sources"] == "Many supported sources"


@pytest.mark.parametrize("value, text", [
    (None, "Not checked yet"),
    ("", "Not checked yet"),
    ("yesterday", "Not checked yet"),
    ("2026-12-08T14:05:33", "Last checked 14:05"),
    ("2026-12-08T09:07:00", "Last checked 09:07"),
    ("2026-12-07T23:59:00", "Last checked 7 Dec"),
    ("2025-01-08T10:00:00", "Last checked 8 Jan"),
])
def test_caught_up_text(value, text):
    assert home.caught_up_text(value, datetime(2026, 12, 8, 15, 0)) == text


# 8-9: the view model


class Recorder:
    def __init__(self):
        self.changed = 0

    def on_changed(self):
        self.changed += 1


@pytest.fixture
def nav(qapp):
    made = Nav()
    yield made
    made.deleteLater()


@pytest.fixture
def make_vm(controller, nav):
    made = []

    def make(library):
        controller.config.set("manga", [dict(m) for m in library])
        vm = LibraryViewModel(controller, nav)
        made.append(vm)
        return vm

    yield make
    for vm in made:
        vm.close()


def test_view_model_values_follow_a_refresh(make_vm, controller):
    state = controller.state
    vm = make_vm([_sourced("Akira"), _sourced("Berserk"), _sourced("Claymore")])
    assert vm.property("hero")["key"] == "Claymore"  # just added (a tie: the last one)
    assert vm.property("newRows") == []
    assert vm.property("newTotal") == 0
    assert vm.property("caughtUpText") == "Not checked yet"
    assert vm.property("facts")["formats"] == "PDF · EPUB · CBZ · ZIP · images"

    _read(state, "Akira", "3", "2026-12-01T10:00:00")
    state.set_new_chapters("Akira", 2)
    state.set_new_chapters("Berserk", 4)
    state.set("last_check", "2026-12-08T14:05:00")
    vm._now = lambda: datetime(2026, 12, 8, 18, 0)
    seen = Recorder()
    vm.changed.connect(seen.on_changed)
    vm.refresh()
    assert seen.changed == 1
    assert vm.property("hero")["key"] == "Akira"
    assert [r["key"] for r in vm.property("newRows")] == ["Berserk"]
    assert vm.property("newTotal") == 6
    assert vm.property("caughtUpText") == "Last checked 14:05"

    vm.refresh()
    assert seen.changed == 1  # nothing changed

    vm._now = lambda: datetime(2026, 12, 9, 8, 0)
    vm.refresh()
    assert seen.changed == 2
    assert vm.property("caughtUpText") == "Last checked 8 Dec"


def test_view_model_without_a_controller(qapp):
    vm = LibraryViewModel()
    assert (vm.property("hero"), vm.property("newRows"), vm.property("newTotal")) == ({}, [], 0)
    assert vm.property("facts") == {}
    vm.resume()
    vm.getNew("Akira")
    vm.getAllNew()
    vm.close()


def test_facts_follow_a_folder_change(make_vm, controller, tmp_path):
    vm = make_vm([_sourced("Akira")])
    config = controller.config
    config.set("delivery.download_dir", str(tmp_path / "elsewhere"))
    vm.refresh()
    assert str(tmp_path / "elsewhere") not in vm.property("facts")["folder"]
    handler = next(h for e, h in vm._subscriptions if e == "library_updated")
    handler({"action": "download_dir"})
    vm.refresh()
    assert str(config.download_dir) in vm.property("facts")["folder"]


def test_resume_opens_the_reader_or_the_series(make_vm, controller, nav):
    state = controller.state
    _read(state, "Akira", "3", "2026-12-01T10:00:00")
    vm = make_vm([_sourced("Akira")])
    vm.resume()
    assert (nav.page, nav.mangaKey) == ("detail", "Akira")
    controller.network.is_online = False
    vm.resume()
    assert controller.toasts.shown == [
        ("Chapter 3 is not on this device.", "info"),
        ("You're offline. Chapter 3 is not on this device.", "info")]
    state.add_downloaded_chapter("Akira", "3")
    vm.resume()
    assert (nav.page, nav.mangaKey, nav.chapter) == ("reader", "Akira", "3")
    assert len(controller.toasts.shown) == 2


def test_start_reading_opens_the_lowest_downloaded_chapter(make_vm, controller, nav):
    controller.state.add_downloaded_chapter("Akira", "2")
    vm = make_vm([_sourced("Akira")])
    assert vm.property("hero")["button"] == "Start reading"
    vm.resume()
    assert (nav.page, nav.chapter) == ("reader", "2")


def test_get_new_asks_for_the_series_and_shows_the_downloads(make_vm, controller, nav):
    controller.state.set_new_chapters("Berserk", 4)
    vm = make_vm([_sourced("Akira"), _sourced("Berserk")])
    vm.getNew("Berserk")
    (manga, state, config, options), = controller.worker.checks
    assert [m["title"] for m in manga] == ["Berserk"]
    assert (state, config) == (controller.state, controller.config)
    assert options == {"force": True, "queue_all": True}
    assert nav.page == "downloads"


def test_get_new_of_an_unknown_series_does_nothing(make_vm, controller, nav):
    vm = make_vm([_sourced("Akira")])
    vm.getNew("Nope")
    assert controller.worker.checks == []
    assert nav.page == "library"


def test_offline_get_shows_a_warning_only(make_vm, controller, nav):
    controller.state.set_new_chapters("Akira", 4)
    vm = make_vm([_sourced("Akira")])
    controller.network.is_online = False
    vm.getNew("Akira")
    vm.getAllNew()
    assert controller.worker.checks == []
    assert controller.toasts.shown == [(OFFLINE_TOAST, "warning")] * 2
    assert OFFLINE_TOAST == "You're offline. Connect to download new chapters."
    assert nav.page == "library"


def test_get_all_new_passes_every_pending_series_in_one_call(make_vm, controller, nav):
    state = controller.state
    vm = make_vm([_sourced("Akira"), _sourced("Berserk"), _sourced("Claymore")])
    vm.getAllNew()
    assert controller.worker.checks == []
    assert nav.page == "library"
    state.set_new_chapters("Akira", 1)
    state.set_new_chapters("Claymore", 3)
    vm.getAllNew()
    (manga, _state, _config, options), = controller.worker.checks
    assert [m["title"] for m in manga] == ["Akira", "Claymore"]
    assert options == {"force": True, "queue_all": True}
    assert nav.page == "downloads"
