"""The "Find a source" view model (ports of the widget chooser's tests):
one sweep per Search on its own channel, events of other sweeps dropped,
the caps, nothing picked for the user, and the engine's address rule."""

from __future__ import annotations

import logging

import pytest

from memanga.gui import tracker_import_texts as texts
from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.viewmodels import source_finder as sf
from memanga.gui.quick.viewmodels.source_finder import SourceFinderViewModel

PILL = "https://mangapill.com/manga/2/one-piece"
DEX = "https://mangadex.org/title/abc/one-piece"


@pytest.fixture
def dialogs(qapp):
    return Dialogs()


@pytest.fixture
def finder(controller, dialogs, caplog):
    caplog.set_level(logging.WARNING, logger="memanga.gui.quick")
    made = SourceFinderViewModel(controller, dialogs)
    yield made
    made.close()
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


@pytest.fixture
def chosen(finder):
    got = []
    finder.chosen.connect(got.append)
    return got


def _p(vm, name):
    return vm.property(name)


def _send(event_bus, name, seq, **data):
    event_bus.publish(f"source_choice_{name}", {"seq": seq, **data})
    event_bus.poll()


def _result(event_bus, seq, url, source="mangapill.com", title="One Piece"):
    _send(event_bus, "result", seq, title=title, source=source, url=url)


def _rows(finder):
    model = finder.results
    return [model.get(i) for i in range(model.rowCount())]


# 21
def test_nothing_is_searched_on_opening(finder, controller, dialogs):
    finder.open("One Piece")
    assert dialogs.kind == "finder"
    assert _p(finder, "query") == "One Piece"
    assert _p(finder, "running") is False
    assert (_p(finder, "progressText"), _p(finder, "message")) == ("", "")
    assert controller.worker.searches == []


def test_search_uses_its_own_channel(finder, controller):
    finder.open("One Piece")
    finder.setQuery("  Berserk ")
    finder.search()
    assert [q for q, _sources in controller.worker.searches] == ["Berserk"]
    assert controller.worker.search_channels == ["source_choice"]
    assert _p(finder, "running") is True
    finder.search()  # one sweep at a time
    assert len(controller.worker.searches) == 1


def test_an_empty_query_searches_nothing(finder, controller):
    finder.open("   ")
    finder.search()
    assert controller.worker.searches == []


# 22
def test_one_hit_is_never_taken_for_the_user(finder, event_bus, chosen, dialogs):
    finder.open("One Piece")
    finder.search()
    seq = finder._seq
    _send(event_bus, "started", seq, total_sources=1)
    _result(event_bus, seq, PILL)
    _send(event_bus, "source_done", seq)
    _send(event_bus, "complete", seq)
    assert chosen == []
    assert dialogs.kind == "finder"
    assert _rows(finder) == [{"title": "One Piece", "source": "mangapill.com", "url": PILL}]
    assert _p(finder, "running") is False
    assert _p(finder, "progressText") == "1 of 1 sources · 1 results · 0 failed"


# 23
def test_addresses_pass_the_engine_rule(finder, event_bus, chosen, dialogs):
    finder.open("One Piece")
    finder.search()
    seq = finder._seq
    _result(event_bus, seq, "https://example.org/manga/1", source="example.org")
    _result(event_bus, seq, DEX, source="mangadex.org")
    finder.choose(0)
    assert chosen == []
    assert dialogs.kind == "finder"
    assert _p(finder, "message").startswith("That address cannot be used: ")
    assert _p(finder, "refused") is True
    finder.choose(1)
    assert chosen == [DEX]
    assert dialogs.depth == 0
    finder.choose(1)  # closed: nothing more
    assert chosen == [DEX]


def test_an_out_of_range_row_does_nothing(finder, chosen, dialogs):
    finder.open("One Piece")
    finder.choose(3)
    assert chosen == [] and dialogs.kind == "finder"


# 24
def test_failures_caps_and_late_events_change_nothing(finder, event_bus, monkeypatch):
    monkeypatch.setattr(texts, "MAX_RESULTS", 7)
    finder.open("One Piece")
    finder.search()
    seq = finder._seq
    _send(event_bus, "started", seq, total_sources=3)
    for i in range(6):
        _result(event_bus, seq, f"https://mangapill.com/manga/{i}/x")
    for i in range(3):
        _result(event_bus, seq, f"https://mangadex.org/title/{i}/x", source="mangadex.org")
    _send(event_bus, "source_failed", seq, source="weebcentral.com")
    _send(event_bus, "source_done", seq)
    # The sixth of a source and the eighth in all are counted, not shown.
    assert [r["source"] for r in _rows(finder)] == ["mangapill.com"] * 5 + ["mangadex.org"] * 2
    assert _p(finder, "progressText") == (
        "2 of 3 sources · 7 results · 1 failed · 2 more not shown")
    # An older sweep's events change nothing.
    _result(event_bus, seq - 1, DEX, source="mangadex.org")
    _send(event_bus, "complete", seq - 1)
    assert len(_rows(finder)) == 7 and _p(finder, "running") is True
    # After Stop nothing changes either.
    finder.stop()
    assert _p(finder, "message") == texts.STOPPED_TEXT
    _result(event_bus, seq, DEX, source="other.org")
    _send(event_bus, "complete", seq)
    assert len(_rows(finder)) == 7
    assert _p(finder, "message") == texts.STOPPED_TEXT


def test_a_sweep_without_results_says_so(finder, event_bus):
    finder.open("Nothing")
    finder.search()
    _send(event_bus, "complete", finder._seq)
    assert _p(finder, "message") == "No results."
    assert _p(finder, "running") is False


# 25
def test_no_sources_and_offline_say_so_and_search_nothing(finder, controller, monkeypatch):
    import memanga.search as search

    enabled = []
    real = search.compute_search_sources
    monkeypatch.setattr(search, "compute_search_sources",
                        lambda config: real(config) if enabled else [])
    finder.open("One Piece")
    finder.search()
    assert _p(finder, "message") == texts.NO_SOURCES_TEXT
    enabled.append(True)

    controller.network.is_online = False
    finder.search()
    assert _p(finder, "message") == texts.OFFLINE_TEXT
    controller.network.is_online = True

    controller.worker.search_answer = -1  # the worker answered "offline"
    finder.search()
    assert _p(finder, "message") == texts.OFFLINE_TEXT
    assert _p(finder, "running") is False
    assert len(controller.worker.searches) == 1


# 26
def test_stop_cancels_the_channel(finder, controller):
    finder.open("One Piece")
    finder.stop()  # nothing running: nothing cancelled
    assert controller.worker.search_cancels == []
    finder.search()
    finder.stop()
    assert controller.worker.search_cancels == ["source_choice"]
    assert _p(finder, "running") is False


def test_close_cancels_a_running_search(finder, controller, dialogs, event_bus):
    finder.open("One Piece")
    finder.search()
    seq = finder._seq
    dialogs.reject(dialogs.serial)  # Esc, Cancel or the close button
    assert controller.worker.search_cancels == ["source_choice"]
    assert finder.is_open is False and _p(finder, "running") is False
    _result(event_bus, seq, PILL)
    assert _rows(finder) == []
    # Opening again starts clean.
    finder.open("Again")
    assert (_p(finder, "query"), _p(finder, "progressText"), _rows(finder)) == ("Again", "", [])


# 27
def test_results_are_inserted_not_reset(finder, event_bus):
    model = finder.results
    inserted, resets = [], []
    model.rowsInserted.connect(lambda parent, first, last: inserted.append((first, last)))
    model.modelReset.connect(lambda: resets.append(True))
    finder.open("One Piece")
    finder.search()
    resets.clear()  # a new sweep starts from an empty list
    seq = finder._seq
    _result(event_bus, seq, PILL)
    _result(event_bus, seq, DEX, source="mangadex.org")
    assert inserted == [(0, 0), (1, 1)]
    assert resets == []


def test_refusal_text():
    assert sf.refusal_text("not a series page") == (
        "That address cannot be used: not a series page")
