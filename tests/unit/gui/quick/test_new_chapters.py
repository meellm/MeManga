"""New-chapter badges and the "I'm on chapter N" threshold."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from quick_fakes import count_new

TITLE = "M"


@pytest.fixture
def new(controller):
    return controller.new_chapters


def _library(controller, mode="auto", **extra):
    controller.config.set("manga", [{"title": TITLE, "mode": mode,
                                     "source": "mock.test", "url": "u", **extra}])


def _chapters(*numbers):
    return [SimpleNamespace(number=n, url=n) for n in numbers]


# ── ported from tests/unit/gui/pages/test_pages.py::TestDownloadsQueueing ──

def test_manual_badge_unchanged_after_download_error(controller, sample_manga):
    manga = {**sample_manga, "mode": "manual"}
    title = manga["title"]
    controller.config.set("manga", [manga])
    count_new(controller.state, title, 2)

    controller.batches.on_download_error({
        "title": title,
        "chapter": "1",
        "task_id": f"{title}:1",
        "error": "boom",
    })

    assert controller.state.get_new_chapters(title) == 2


def test_manual_badge_unchanged_after_download_cancelled(controller, sample_manga):
    manga = {**sample_manga, "mode": "manual"}
    title = manga["title"]
    controller.config.set("manga", [manga])
    count_new(controller.state, title, 2)

    controller.batches.on_download_cancelled({
        "title": title,
        "task_id": f"{title}:1",
    })

    assert controller.state.get_new_chapters(title) == 2


def test_auto_batch_cancelled_uses_task_id_title_fallback(controller, sample_manga):
    manga = {**sample_manga, "mode": "auto"}
    title = manga["title"]
    task_id = f"{title}:1"
    controller.config.set("manga", [manga])
    count_new(controller.state, title, 1)
    controller.new_chapters.register_new_chapter_batch(title, [task_id])

    controller.batches.on_download_cancelled({"task_id": task_id})

    assert controller.state.get_new_chapters(title) == 1
    assert title not in controller.new_chapters._new_chapter_batches


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_a_download_read_elsewhere_leaves_the_badge(controller, mode):
    _library(controller, mode)
    count_new(controller.state, TITLE, 5)
    controller.state.mark_external_chapter(TITLE, "1")

    controller.batches.on_download_complete({"title": TITLE, "chapter": "1", "task_id": f"{TITLE}:1"})
    assert controller.state.get_new_chapters(TITLE) == 5
    controller.batches.on_download_complete({"title": TITLE, "chapter": "7", "task_id": f"{TITLE}:7"})
    assert controller.state.get_new_chapters(TITLE) == 4


@pytest.mark.parametrize("mode", ["manual", "auto"])
@pytest.mark.parametrize("asked, badge, found, during, after", [
    ({}, 3, ["1", "5", "6", "7"], 3, 0),
    ({}, 0, ["1", "5", "6"], 2, 0),
    ({}, 8, ["5", "6"], 8, 6),
    ({"retry_failed": True}, 3, ["1"], 3, 3),
    ({"retry_failed": True}, 3, ["5"], 3, 2),
], ids=["all", "all, never checked", "a range", "retry one read elsewhere", "retry a new one"])
def test_a_download_asked_for_counts_only_what_was_not_read_elsewhere(
        controller, mode, asked, badge, found, during, after):
    _library(controller, mode)
    manga = controller.config.get("manga")[0]
    controller.state.mark_external_chapter(TITLE, "1")
    count_new(controller.state, TITLE, badge)
    controller._handle_check_complete({"queue_all": True, **asked, "results": [
        {"manga": manga, "chapters": _chapters(*found), "all_chapters": _chapters(*"123456789")}]})
    assert controller.state.get_new_chapters(TITLE) == during
    controller.new_chapters.register_new_chapter_batch(TITLE, [f"{TITLE}:{n}" for n in found])
    for number in found:
        controller.state.add_downloaded_chapter(TITLE, number)
        controller.batches.on_download_complete(
            {"title": TITLE, "chapter": number, "task_id": f"{TITLE}:{number}"})
    assert controller.state.get_new_chapters(TITLE) == after


def test_a_chapter_read_here_is_not_found_again(controller):
    _library(controller, "manual")
    manga = controller.config.get("manga")[0]
    for number in ("5", "6"):
        controller.state.mark_chapter_read(TITLE, number)
    controller.state.unmark_chapter_read(TITLE, "6")
    results = [{"manga": manga, "chapters": _chapters("5", "6", "7"), "all_chapters": _chapters(*"123456789")}]
    controller._handle_check_complete({"results": results})
    assert [c.number for c in results[0]["chapters"]] == ["6", "7"]
    assert controller.state.get_new_chapters(TITLE) == 2


def test_one_a_tracker_reached_is_found_again_once_marked_unread(controller):
    """Neither 5 nor 6 is in the chapter list: a backup source has them."""
    _library(controller, "manual")
    manga = controller.config.get("manga")[0]
    state = controller.state
    state.set_new_chapters(TITLE, 2, [{"number": "5"}, {"number": "6"}])
    state.library.raise_read_elsewhere_upto(TITLE, 6)
    state.unmark_chapter_read(TITLE, "6")
    results = [{"manga": manga, "chapters": _chapters("5", "6", "7"), "all_chapters": []}]
    controller._handle_check_complete({"results": results})
    assert [c.number for c in results[0]["chapters"]] == ["6", "7"]


def test_a_chapter_marked_unread_after_a_check_counts_again(controller):
    _library(controller, "manual")
    manga = controller.config.get("manga")[0]

    def check():
        controller._handle_check_complete({"results": [
            {"manga": manga, "chapters": _chapters("5", "6", "7"), "all_chapters": _chapters(*"123456789")}]})
        return controller.state.get_new_chapters(TITLE)

    found = check()
    controller.state.mark_chapter_read(TITLE, "5")
    read = check()
    controller.state.unmark_chapter_read(TITLE, "5")
    assert (found, read, controller.state.get_new_chapters(TITLE)) == (3, 2, 3)


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_a_range_asked_for_leaves_the_chapters_found_before(controller, mode):
    _library(controller, mode)
    manga = controller.config.get("manga")[0]

    def check(*found, **asked):
        controller._handle_check_complete({**asked, "results": [
            {"manga": manga, "chapters": _chapters(*found), "all_chapters": _chapters(*"123456789")}]})
        return controller.state.get_new_chapters(TITLE)

    assert [check("3", "4"), check("4", "8", "9", queue_all=True)] == [2, 4]
    for number in ("8", "9"):
        controller.state.add_downloaded_chapter(TITLE, number)
        controller.batches.on_download_complete({"title": TITLE, "chapter": number, "task_id": f"{TITLE}:{number}"})
    assert controller.state.get_new_chapters(TITLE) == 2
    assert check("5") == 1, "a library check replaces what was known"


# ── register and settle ─────────────────────────────────────────────

def test_auto_batch_clears_the_badge_when_all_members_saved(controller, new):
    _library(controller)
    count_new(controller.state, TITLE, 2)
    new.register_new_chapter_batch(TITLE, ["M:1", "M:2"])
    new.settle_new_chapter_download(TITLE, "M:1", failed=False)
    assert controller.state.get_new_chapters(TITLE) == 1
    assert TITLE in new._new_chapter_batches
    new.settle_new_chapter_download(TITLE, "M:2", failed=False)
    assert controller.state.get_new_chapters(TITLE) == 0
    assert TITLE not in new._new_chapter_batches


def test_a_failed_member_leaves_the_count_of_failures(controller, new):
    _library(controller)
    count_new(controller.state, TITLE, 3)
    new.register_new_chapter_batch(TITLE, ["M:1", "M:2", "M:3"])
    new.settle_new_chapter_download(TITLE, "M:1", failed=False)
    new.settle_new_chapter_download(TITLE, "M:2", failed=True)
    new.settle_new_chapter_download(TITLE, "M:3", failed=True)
    assert controller.state.get_new_chapters(TITLE) == 2
    assert TITLE not in new._new_chapter_batches


def test_a_member_of_no_batch_task_changes_nothing(controller, new):
    _library(controller)
    count_new(controller.state, TITLE, 2)
    new.register_new_chapter_batch(TITLE, ["M:1"])
    new.settle_new_chapter_download(TITLE, "M:9", failed=False)
    new.settle_new_chapter_download(TITLE, None, failed=False)
    assert controller.state.get_new_chapters(TITLE) == 2
    assert new._new_chapter_batches[TITLE]["pending"] == {"M:1"}


def test_already_resolved_chapters_lower_the_badge_first(controller, new):
    _library(controller)
    count_new(controller.state, TITLE, 3)
    new.register_new_chapter_batch(TITLE, ["M:3"], already_resolved=2)
    assert controller.state.get_new_chapters(TITLE) == 1
    new.register_new_chapter_batch(TITLE, [], already_resolved=5)
    assert controller.state.get_new_chapters(TITLE) == 0


def test_a_manual_title_registers_no_batch(controller, new):
    _library(controller, mode="manual")
    count_new(controller.state, TITLE, 2)
    new.register_new_chapter_batch(TITLE, ["M:1"], already_resolved=1)
    assert new._new_chapter_batches == {}
    assert controller.state.get_new_chapters(TITLE) == 2


def test_manual_mode_decrements_by_one_and_never_below_zero(controller, new):
    _library(controller, mode="manual")
    count_new(controller.state, TITLE, 1)
    new.settle_new_chapter_download(TITLE, "M:1", failed=False)
    assert controller.state.get_new_chapters(TITLE) == 0
    new.settle_new_chapter_download(TITLE, "M:2", failed=False)
    assert controller.state.get_new_chapters(TITLE) == 0


def test_auto_mode_without_a_batch_takes_off_the_saved_one(controller, new):
    _library(controller)
    count_new(controller.state, TITLE, 3)
    new.settle_new_chapter_download(TITLE, "M:1", failed=True)
    assert controller.state.get_new_chapters(TITLE) == 3
    new.settle_new_chapter_download(TITLE, "M:1", failed=False)
    assert controller.state.get_new_chapters(TITLE) == 2


def test_an_empty_title_changes_nothing(controller, new):
    _library(controller)
    count_new(controller.state, TITLE, 2)
    new.settle_new_chapter_download("", "M:1", failed=False)
    new.register_new_chapter_batch("", ["M:1"])
    assert controller.state.get_new_chapters(TITLE) == 2
    assert new._new_chapter_batches == {}


def test_unknown_title_defaults_to_auto(controller, new):
    _library(controller, mode="manual")
    assert new.manga_mode(TITLE) == "manual"
    assert new.manga_mode("not in the library") == "auto"
    controller.config.set("manga", [{"title": TITLE}])
    assert new.manga_mode(TITLE) == "auto"


def test_the_config_and_state_are_read_at_each_call(controller, new, isolated_home):
    from memanga.config import Config
    from memanga.state import State

    config, state = controller.config, controller.state
    try:
        controller.config = Config(config_dir=isolated_home / "other")
        controller.state = State(config_dir=isolated_home / "other")
        controller.config.set("manga", [{"title": TITLE, "mode": "manual"}])
        count_new(controller.state, TITLE, 2)
        assert new.manga_mode(TITLE) == "manual"
        new.settle_new_chapter_download(TITLE, "M:1", failed=False)
        assert controller.state.get_new_chapters(TITLE) == 1
    finally:
        controller.config, controller.state = config, state


# ── the "I'm on chapter N" threshold ────────────────────────────────

def test_threshold_marks_earlier_chapters_read_elsewhere(controller, new):
    _library(controller, external_threshold="3")
    manga = controller.config.get("manga")[0]
    assert new.resolve_external_threshold(manga, "3", _chapters("1", "2", "2.5", "3", "4"))
    assert controller.state.get_external_chapters(TITLE) == ["1", "2", "2.5"]
    assert controller.state.get_last_chapter(TITLE) == "2.5"
    assert "external_threshold" not in controller.config.get("manga")[0]


def test_a_labelled_chapter_read_elsewhere_is_left_out(new):
    check = {"results": [{"manga": {"title": TITLE, "external_threshold": "3"},
                          "chapters": _chapters("2 Part 1", "2.5", "3", "Chapter 4")}]}
    new.leave_out_read_elsewhere(check)
    assert [c.number for c in check["results"][0]["chapters"]] == ["3", "Chapter 4"]


def test_a_new_chapter_the_trackers_progress_covers_is_left_out(controller, new):
    controller.state.set_available_chapters(TITLE, [{"number": "9"}, {"number": "10"}])
    controller.state.library.raise_read_elsewhere_upto(TITLE, 12)
    controller.state.unmark_chapter_read(TITLE, "10")
    check = {"results": [{"manga": {"title": TITLE}, "chapters": _chapters("9", "10", "11", "12.5", "13")}]}
    new.leave_out_read_elsewhere(check)
    assert [c.number for c in check["results"][0]["chapters"]] == ["10", "12.5", "13"]


def test_the_readers_own_lookup_keeps_its_chapters(new):
    result = {"manga": {"title": TITLE, "external_threshold": "3"}, "chapters": _chapters("1", "3")}
    new.leave_out_read_elsewhere({"request_id": "r1", "results": [result]})
    assert [c.number for c in result["chapters"]] == ["1", "3"]


def test_threshold_last_chapter_is_a_whole_number_when_it_is_one(controller, new):
    _library(controller, external_threshold="47")
    manga = controller.config.get("manga")[0]
    new.resolve_external_threshold(manga, 47, _chapters("45", "46", "extra", "47"))
    assert controller.state.get_last_chapter(TITLE) == "46"
    assert controller.state.get_external_chapters(TITLE) == ["45", "46"]


def test_the_stated_chapter_is_kept_until_the_source_lists_it(controller, new):
    _library(controller, external_threshold=135.0)
    state = controller.state

    def listed(*numbers):
        manga = controller.config.get("manga")[0]
        changed = new.resolve_external_threshold(manga, manga["external_threshold"], _chapters(*numbers))
        return changed, state.get_external_chapters(TITLE), state.get_last_chapter(TITLE)
    assert listed("129", "130") == (True, ["129", "130"], "130")
    state.unmark_chapter_read(TITLE, "129")
    assert listed("129", "130") == (False, ["130"], "130")
    state.unmark_chapter_read(TITLE, "130")
    assert listed("129", "130") == (False, [], "130")
    assert [new.increment_threshold_attempts(TITLE) for _ in range(3)] == [False] * 3
    assert listed("129", "130", "134") == (True, ["134"], "134")
    state.set_last_chapter(TITLE, "135")
    assert listed("129", "130", "134", "134.5") == (True, ["134", "134.5"], "135")
    assert listed("129", "130", "134", "134.5", "135", "136") == (True, ["134", "134.5"], "135")
    entry = controller.config.get("manga")[0]
    assert {key: value for key, value in entry.items() if key.startswith("external_threshold")} == {
        "external_threshold_reached": 135.0}


def test_unreadable_threshold_is_dropped(controller, new):
    _library(controller, external_threshold="soon", external_threshold_attempts=1)
    manga = controller.config.get("manga")[0]
    assert new.resolve_external_threshold(manga, "soon", _chapters("1")) is True
    entry = controller.config.get("manga")[0]
    assert "external_threshold" not in entry
    assert "external_threshold_attempts" not in entry
    assert controller.state.get_external_chapters(TITLE) == []


def test_pop_external_threshold_reports_a_change(controller, new):
    _library(controller, external_threshold="3")
    assert new.pop_external_threshold(TITLE) is True
    assert new.pop_external_threshold(TITLE) is False


def test_no_chapters_drops_the_threshold_on_the_second_attempt(controller, new):
    _library(controller, external_threshold="3")
    assert new.increment_threshold_attempts(TITLE) is True
    entry = controller.config.get("manga")[0]
    assert entry["external_threshold"] == "3"
    assert entry["external_threshold_attempts"] == 1
    assert new.increment_threshold_attempts(TITLE) is True
    entry = controller.config.get("manga")[0]
    assert "external_threshold" not in entry
    assert "external_threshold_attempts" not in entry
    assert new.increment_threshold_attempts(TITLE) is False


def test_threshold_attempts_need_a_title(controller, new):
    assert new.increment_threshold_attempts("") is False
