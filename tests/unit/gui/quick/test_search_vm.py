"""The Search page's view-model (S17): the query, streaming results, the
stale-result guard, progress and summary, offline, chapter counts, the
library flag, Add and the Sources pill."""

from __future__ import annotations

import pytest

from memanga.gui.quick.viewmodels.search import EMPTY_HINT, HINT, NO_SOURCES, OFFLINE
from memanga.search import compute_search_sources

from .conftest import FakeNav


@pytest.fixture
def search(controller):
    """make(): a SearchViewModel on the ``controller`` fixture with a fake
    nav; closed after the test."""
    from memanga.gui.quick.viewmodels.search import SearchViewModel

    made = []

    def make(nav=None):
        vm = SearchViewModel(controller, nav or FakeNav())
        made.append(vm)
        return vm

    yield make
    for vm in made:
        vm.close()


def _send(controller, event, **data):
    controller.events.publish(event, data)
    controller.events.poll()


def _result(controller, seq, title, source="mangadex.org", url=None):
    _send(controller, "search_result", title=title, source=source,
          url=url or f"https://{source}/{title}", cover_url="", description="", seq=seq)


def _titles(vm):
    return [row[1] for row in vm.model.rows()]


def _started(controller, vm, query="one piece", total=14):
    vm.search(query)
    seq = controller.worker.search_seq
    _send(controller, "search_started", query=query, total_sources=total, seq=seq)
    return seq


# 7 (TestSearchPage::test_empty_query_does_nothing)
def test_an_empty_query_does_nothing(controller, search):
    vm = search()
    vm.search("   ")
    assert controller.worker.searches == []
    assert vm.state == "idle" and vm.messageText == HINT


# 8
def test_a_search_asks_the_enabled_sources(controller, search):
    vm = search()
    sources = compute_search_sources(controller.config)
    vm.search("  one piece ")
    assert controller.worker.searches == [("one piece", sources)]
    assert vm.state == "busy" and vm.query == "one piece"
    assert vm.busyText == f"Searching {len(sources)} sources…"
    assert vm.sourcesText.startswith(f"{len(sources)} of ")


# 9
def test_results_stream_in_and_count(controller, search):
    vm = search()
    seq = _started(controller, vm, total=4)
    assert vm.progress == pytest.approx(0.0)
    for title in ("A", "B", "C"):
        _result(controller, seq, title)
    assert _titles(vm) == ["A", "B", "C"]
    _send(controller, "search_source_done", source="mangadex.org", count=3, seq=seq)
    assert vm.progress == pytest.approx(0.25)
    assert vm.progressLabel == "1 of 4 sources answered"
    assert vm.state == "busy"


# 10 (stale events of an older search; no seq and -1 always count)
def test_stale_results_are_dropped(controller, search):
    vm = search()
    old = _started(controller, vm, "oshi no ko")
    seq = _started(controller, vm, "one piece")
    assert seq != old
    _result(controller, old, "Oshi")
    _send(controller, "search_source_done", source="x", count=1, seq=old)
    assert _titles(vm) == [] and vm.progress == pytest.approx(0.0)
    _result(controller, None, "No seq")
    _result(controller, -1, "Minus one")
    assert _titles(vm) == ["No seq", "Minus one"]


# 11
def test_answers_between_two_searches_are_dropped(controller, search):
    vm = search()
    old = _started(controller, vm, "oshi no ko")
    vm.search("one piece")  # its search_started has not come yet
    _result(controller, old, "Oshi")
    assert _titles(vm) == []


# 12
def test_a_new_search_clears_the_old_results(controller, search):
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "A")
    _send(controller, "search_complete", query="one piece", seq=seq)
    assert vm.state == "done"
    vm.search("berserk")
    assert _titles(vm) == [] and vm.state == "busy" and vm.query == "berserk"
    assert vm.progress == pytest.approx(0.0)


# 13
def test_complete_gives_the_summary(controller, search):
    vm = search()
    seq = _started(controller, vm, total=14)
    for title in "ABCDE":
        _result(controller, seq, title)
    for _ in range(10):
        _send(controller, "search_source_done", source="s", count=1, seq=seq)
    for _ in range(2):
        _send(controller, "search_source_failed", source="f", error="boom", seq=seq)
    _send(controller, "search_complete", query="one piece", seq=seq)
    assert (vm.state, vm.headline) == ("done", "5 results")
    assert vm.summaryText == "10 of 14 sources answered"
    assert vm.failedText == "2 failed" and vm.emptyHint == ""
    seq = _started(controller, vm, total=1)
    _result(controller, seq, "A")
    _send(controller, "search_source_done", source="s", count=1, seq=seq)
    _send(controller, "search_complete", query="one piece", seq=seq)
    assert (vm.headline, vm.summaryText, vm.failedText) == (
        "1 result", "1 of 1 source answered", "")


# 14
def test_no_results(controller, search):
    vm = search()
    seq = _started(controller, vm, total=2)
    _send(controller, "search_complete", query="one piece", seq=seq)
    assert (vm.state, vm.headline, vm.emptyHint) == ("done", "No results", EMPTY_HINT)


# 15
def test_a_late_complete_of_an_old_search_changes_nothing(controller, search):
    vm = search()
    old = _started(controller, vm, "oshi no ko")
    _started(controller, vm, "one piece")
    seen = []
    vm.changed.connect(lambda: seen.append(vm.state))
    _send(controller, "search_complete", query="oshi no ko", seq=old)
    assert vm.state == "busy" and seen == []


# 16
def test_offline_refuses_at_once(controller, search):
    controller.network.is_online = False
    vm = search()
    assert (vm.canSearch, vm.searchTip, vm.messageText) == (False, OFFLINE, OFFLINE)
    vm.search("one piece")
    assert controller.worker.searches == []
    assert vm.state == "idle" and vm.messageText == OFFLINE


# 17
def test_the_worker_answering_offline_says_so(controller, search):
    vm = search()
    controller.worker.search_answer = -1
    vm.search("one piece")
    _send(controller, "search_started", query="one piece", total_sources=0, seq=-1)
    _result(controller, -1, "Ghost")
    _send(controller, "search_complete", query="one piece", offline=True, seq=-1)
    assert vm.state == "idle" and vm.messageText == OFFLINE and _titles(vm) == []


# 18
def test_search_returns_with_the_connection(controller, search):
    vm = search()
    _send(controller, "network_offline")
    assert (vm.canSearch, vm.messageText) == (False, OFFLINE)
    _send(controller, "network_online")
    assert (vm.canSearch, vm.searchTip, vm.messageText) == (True, "", HINT)


def test_a_running_search_is_left_to_finish_offline(controller, search):
    vm = search()
    seq = _started(controller, vm)
    _send(controller, "network_offline")
    assert vm.state == "busy" and vm.canSearch is False
    _result(controller, seq, "A")
    assert _titles(vm) == ["A"]


# 19
def test_no_sources_says_so(controller, search):
    from memanga.scrapers import SCRAPERS

    controller.config.set("sources.disabled", list(SCRAPERS))
    vm = search()
    vm.search("one piece")
    assert controller.worker.searches == []
    assert vm.state == "idle" and vm.messageText == NO_SOURCES
    assert vm.sourcesText.startswith("0 of ")


# 20 (TestSearchPage::test_result_probes_chapter_count_by_default,
# test_result_skips_chapter_count_when_off)
def test_each_result_asks_for_its_chapter_count(controller, search):
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "A", url="https://mangadex.org/a")
    assert controller.worker.counts_asked == [("mangadex.org", "https://mangadex.org/a")]


def test_the_setting_off_asks_for_none(controller, search):
    controller.config.set("gui.search_chapter_counts", False)
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "A")
    assert controller.worker.counts_asked == []
    assert _titles(vm) == ["A"]


# 21
def test_a_chapter_count_fills_the_meta_of_its_row(controller, search):
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "A", url="https://mangadex.org/a")
    _result(controller, seq, "B", url="https://mangadex.org/b")
    changes = []
    vm.model.dataChanged.connect(lambda first, last, roles: changes.append(first.row()))
    _send(controller, "search_chapter_count", source="mangadex.org",
          url="https://mangadex.org/b", count=290)
    assert [row[3] for row in vm.model.rows()] == ["", "290 chapters"]
    assert changes == [1]
    for count in (0, -1):
        _send(controller, "search_chapter_count", source="mangadex.org",
              url="https://mangadex.org/a", count=count)
    _send(controller, "search_chapter_count", source="mangadex.org",
          url="https://mangadex.org/zzz", count=5)
    assert [row[3] for row in vm.model.rows()] == ["", "290 chapters"]
    vm.search("berserk")
    _send(controller, "search_chapter_count", source="mangadex.org",
          url="https://mangadex.org/a", count=7)
    assert vm.model.rows() == []


# 22
def test_in_library_follows_the_library(controller, search):
    controller.config.set("manga", [{"title": "Kept", "sources": [
        {"source": "mangadex.org", "url": "https://mangadex.org/kept/"}]}])
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "Kept", url="https://mangadex.org/kept")
    _result(controller, seq, "New", url="https://mangadex.org/new")
    assert [row[7] for row in vm.model.rows()] == [True, False]
    resets, changes = [], []
    vm.model.modelReset.connect(lambda: resets.append(True))
    vm.model.dataChanged.connect(lambda first, last, roles: changes.append(first.row()))
    controller.config.set("manga", [*controller.config.get("manga"), {
        "title": "New", "url": "https://mangadex.org/new/"}])
    _send(controller, "library_updated", title="New", action="added")
    assert [row[7] for row in vm.model.rows()] == [True, True]
    assert changes == [1] and resets == []
    assert vm.model.rows()[1][9].endswith(", in your library")


# 23
def test_add_emits_the_result_once(controller, search):
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "A", url="https://mangadex.org/a")
    asked = []
    vm.addRequested.connect(lambda *values: asked.append(values))
    vm.add(vm.model.rows()[0][0])
    assert asked == [("A", "https://mangadex.org/a", "mangadex.org")]
    vm.add("no such row")
    assert len(asked) == 1


def test_add_of_a_library_row_does_nothing(controller, search):
    controller.config.set("manga", [{"title": "A", "url": "https://mangadex.org/a"}])
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "A", url="https://mangadex.org/a")
    asked = []
    vm.addRequested.connect(lambda *values: asked.append(values))
    vm.add(vm.model.rows()[0][0])
    assert asked == []


# 24
def test_emptying_the_field_returns_to_idle(controller, search):
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "A")
    vm.edited("  ")
    assert (vm.state, vm.query, vm.messageText) == ("idle", "", HINT)
    assert _titles(vm) == []
    _result(controller, seq, "B")
    _send(controller, "search_complete", query="one piece", seq=seq)
    assert _titles(vm) == [] and vm.state == "idle"


# 25
def test_typing_keeps_the_results(controller, search):
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "A")
    vm.edited("one pie")
    assert _titles(vm) == ["A"] and vm.state == "busy"


# 26
def test_the_sources_text(controller, search):
    from memanga.scrapers import list_supported_sources

    nav = FakeNav()
    vm = search(nav)
    assert vm.sourcesText == ""
    enabled = len(compute_search_sources(controller.config))
    nav.hooks["search"][0]({})
    total = len(list_supported_sources())
    assert vm.sourcesText == f"{enabled} of {total}"
    assert vm.sourcesName == (f"Sources, {enabled} of {total} switched on for search. "
                              "Open Sources.")
    vm.openSources()
    assert nav.calls == [("go", "sources")]


# 27
def test_a_failing_count_request_never_raises(controller, search):
    controller.worker.counts_fail = True
    vm = search()
    seq = _started(controller, vm)
    _result(controller, seq, "A")
    assert _titles(vm) == ["A"]
    assert controller.events._last_error == ""


# 28
def test_close_unsubscribes(controller, search):
    nav = FakeNav()
    vm = search(nav)
    vm.close()
    assert vm._subscriptions == []
    assert "search" not in nav.hooks or nav.hooks["search"] == (None, None)
    _send(controller, "search_result", title="A", source="s", url="u", seq=None)
    assert _titles(vm) == []


# 29
def test_leaving_and_returning_keeps_the_search(controller, search):
    nav = FakeNav()
    vm = search(nav)
    seq = _started(controller, vm)
    _result(controller, seq, "A")
    nav.page = "library"
    nav.page = "search"
    nav.hooks["search"][0]({})
    assert _titles(vm) == ["A"] and vm.state == "busy" and vm.query == "one piece"


def test_focus_is_asked_for(search):
    vm = search()
    asked = []
    vm.focusRequested.connect(lambda: asked.append(True))
    vm.requestFocus()
    assert asked == [True]


def test_changed_only_when_a_value_differs(controller, search):
    vm = search()
    seq = _started(controller, vm)
    seen = []
    vm.changed.connect(lambda: seen.append(True))
    _send(controller, "search_started", query="one piece", total_sources=14, seq=seq)
    assert seen == []
    _result(controller, seq, "A")
    assert seen == [True]
