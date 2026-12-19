"""The real "Find it for me" seam: one sweep of the source search per name,
its results grouped by title, and a pick that proves its sources by their
chapter lists. The worker, the timers, the task runner and the chapter
fetch are fakes; the event bus is the real one."""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest

from memanga.gui import tracker_import_texts as texts
from memanga.gui.events import EventBus
from memanga.gui.quick.seams import add_by_name as seam
from memanga.gui.quick.seams.add_by_name import SearchAddByName

RANKS = {"mangadex.org": 1, "weebcentral.com": 2, "mangapill.com": 3, "comick.io": 4,
         "batoto.to": 5}


class Worker:
    def __init__(self):
        self.searches = []
        self.cancelled = []
        self.seq = 0
        self.answer = None  # a forced seq (offline: -1)

    def search_manga(self, query, sources, channel="search"):
        self.seq += 1
        self.searches.append((query, list(sources), channel))
        return self.answer if self.answer is not None else self.seq

    def cancel_search(self, channel="search"):
        self.cancelled.append(channel)


class Tasks:
    """Runs a job when told to, then answers as the real runner does."""

    def __init__(self):
        self.jobs = []

    def run(self, fn, done, failed=None):
        self.jobs.append((fn, done, failed))
        return len(self.jobs)

    def finish(self):
        fn, done, failed = self.jobs.pop(0)
        try:
            value = fn()
        except Exception as error:  # noqa: BLE001 (as the runner)
            failed(error)
        else:
            done(value)


class Clock:
    def __init__(self):
        self.waits = []

    def __call__(self, ms, fn):
        self.waits.append((ms, fn))

    def fire(self, ms):
        for wait in [w for w in self.waits if w[0] == ms]:
            self.waits.remove(wait)
            wait[1]()


def _issue(url):
    return None if url.startswith("https://") and ".invalid" not in url else ("bad", "bad")


@pytest.fixture
def made():
    bus, worker, tasks, clock = EventBus(), Worker(), Tasks(), Clock()
    controller = SimpleNamespace(config=object(), events=bus, worker=worker, tasks=tasks,
                                 network=SimpleNamespace(is_online=True), closing=False)
    counts = {}
    fetched = []

    def fetch(source, url):
        fetched.append(source)
        return counts.get(source)

    sources = ["mangadex.org", "weebcentral.com", "mangapill.com", "comick.io", "batoto.to"]
    by_name = SearchAddByName(controller, defer=clock, sources=lambda config: sources,
                              rank=lambda source: RANKS.get(source, 999),
                              url_issue=_issue, fetch=fetch)
    yield SimpleNamespace(seam=by_name, bus=bus, worker=worker, tasks=tasks, clock=clock,
                          controller=controller, counts=counts, fetched=fetched,
                          sources=sources)
    by_name.close()


def _send(made, name, seq=None, **data):
    made.bus.publish(f"add_by_name_{name}", {"seq": made.worker.seq if seq is None else seq,
                                             **data})
    made.bus.poll()


def _result(made, title, source, url=None, cover="", seq=None):
    _send(made, "result", seq=seq, title=title, source=source,
          url=url or f"https://{source}/series/{abs(hash(title)) % 1000}", cover_url=cover)


def _lookup(made, query="blue lock"):
    answers = []
    token = made.seam.lookup(query, lambda t, value: answers.append((t, value)))
    return token, answers


def test_one_sweep_on_its_own_channel():
    by_name = SearchAddByName(None)
    assert by_name.STUB is False and by_name.problem == ""


def test_results_of_one_title_make_one_match(made):
    token, answers = _lookup(made)
    assert made.worker.searches == [("blue lock", made.sources, "add_by_name")]
    _send(made, "started", total_sources=5)
    _result(made, "Blue Lock", "weebcentral.com", cover="https://c.test/1.jpg")
    _result(made, "BLUE  LOCK!", "mangadex.org")
    _result(made, "Blue Lock", "mangadex.org", url="https://mangadex.org/other")  # ignored
    _result(made, "Blue Lock: Episode Nagi", "comick.io")
    _send(made, "complete")
    ((answered, matches),) = answers
    assert answered == token
    assert matches[0] == {"id": "blue lock", "title": "BLUE  LOCK!",
                          "cover_url": "https://c.test/1.jpg", "chapters": 0, "sources": 2}
    assert [m["id"] for m in matches] == ["blue lock", "blue lock episode nagi"]
    assert made.seam.problem == ""
    # The sweep ended by itself: nothing to cancel.
    assert made.worker.cancelled == []


def test_an_address_the_engine_refuses_is_never_grouped(made):
    _token, answers = _lookup(made)
    _result(made, "Blue Lock", "mangadex.org", url="https://bad.invalid/1")
    _result(made, "Blue Lock", "weebcentral.com", url="ftp://weebcentral.com/1")
    _send(made, "complete")
    assert answers[0][1] == []


def test_other_sweeps_and_late_events_change_nothing(made):
    _token, answers = _lookup(made)
    seq = made.worker.seq
    _result(made, "Berserk", "mangadex.org", seq=seq + 5)
    _send(made, "complete", seq=seq + 5)
    assert answers == []
    _result(made, "Blue Lock", "mangadex.org")
    _send(made, "complete")
    _send(made, "complete", seq=seq)
    _result(made, "Blue Box", "mangadex.org", seq=seq)
    assert len(answers) == 1 and [m["title"] for m in answers[0][1]] == ["Blue Lock"]


def test_the_early_answer_needs_a_match(made):
    _token, answers = _lookup(made)
    assert sorted(ms for ms, _fn in made.clock.waits) == [seam.EARLY_MS, seam.LATEST_MS]
    made.clock.fire(seam.EARLY_MS)
    assert answers == []  # nothing found yet: it waits
    _result(made, "Blue Lock", "mangadex.org")
    made.clock.fire(seam.LATEST_MS)
    assert [m["title"] for m in answers[0][1]] == ["Blue Lock"]
    assert made.worker.cancelled == ["add_by_name"]


def test_the_early_answer_with_a_match_ends_the_sweep(made):
    _token, answers = _lookup(made)
    _result(made, "Blue Lock", "mangadex.org")
    made.clock.fire(seam.EARLY_MS)
    assert len(answers) == 1
    assert made.worker.cancelled == ["add_by_name"]
    _send(made, "complete")
    made.clock.fire(seam.LATEST_MS)
    assert len(answers) == 1


def test_a_cancelled_lookup_never_answers(made):
    token, answers = _lookup(made)
    _result(made, "Blue Lock", "mangadex.org")
    made.seam.cancel(token)
    assert made.worker.cancelled == ["add_by_name"]
    _send(made, "complete")
    made.clock.fire(seam.EARLY_MS)
    made.clock.fire(seam.LATEST_MS)
    assert answers == []


@pytest.mark.parametrize("case", ["no sources", "offline", "offline seq", "closing"])
def test_an_empty_answer_says_why(made, case):
    expected = {"no sources": texts.NO_SOURCES_TEXT, "offline": texts.OFFLINE_TEXT,
                "offline seq": texts.OFFLINE_TEXT, "closing": ""}[case]
    if case == "no sources":
        made.sources.clear()
    elif case == "offline":
        made.controller.network.is_online = False
    elif case == "offline seq":
        made.worker.answer = -1
    else:
        made.controller.closing = True
    token, answers = _lookup(made)
    assert made.seam.problem == expected
    assert answers == []  # on the next turn of the event loop
    made.clock.fire(0)
    assert answers == [(token, [])]
    if case != "offline seq":
        assert made.worker.searches == []


def test_every_source_failing_says_so(made):
    _token, answers = _lookup(made)
    _send(made, "started", total_sources=2)
    _send(made, "source_failed", source="mangadex.org", error="x")
    _send(made, "source_failed", source="weebcentral.com", error="x")
    _send(made, "complete")
    assert answers[0][1] == []
    assert made.seam.problem == seam.SEARCH_FAILED
    _lookup(made)
    assert made.seam.problem == ""


def _matched(made, *sources):
    _token, answers = _lookup(made)
    for source in sources:
        _result(made, "Blue Lock", source)
    _send(made, "complete")
    return answers[0][1][0]


def _pick(made, match):
    answers = []
    token = made.seam.pick_sources(match, lambda t, value: answers.append((t, value)))
    return token, answers


def test_the_pick_proves_two_sources_and_puts_the_longest_first(made):
    match = _matched(made, "batoto.to", "mangapill.com", "weebcentral.com", "mangadex.org")
    made.counts.update({"mangadex.org": 0, "weebcentral.com": 120, "mangapill.com": 290})
    token, answers = _pick(made, match)
    made.tasks.finish()
    # In rank order, a source with no chapter is passed over.
    assert made.fetched == ["mangadex.org", "weebcentral.com", "mangapill.com"]
    ((answered, pick),) = answers
    assert answered == token
    assert pick == {
        "primary": {"source": "mangapill.com", "url": _url(match, made, "mangapill.com"),
                    "reason": "Most complete · 290 chapters", "chapters": 290},
        "backup": {"source": "weebcentral.com", "url": _url(match, made, "weebcentral.com"),
                   "reason": "Separate site · 120 chapters", "chapters": 120}}


def _url(match, made, source):
    return next(r["url"] for r in made.seam._groups[match["id"]] if r["source"] == source)


def test_one_proven_source_has_no_backup(made):
    match = _matched(made, "mangadex.org", "weebcentral.com")
    made.counts.update({"weebcentral.com": 1})
    _token, answers = _pick(made, match)
    made.tasks.finish()
    pick = answers[0][1]
    assert pick["primary"]["reason"] == "Most complete · 1 chapter"
    assert pick["backup"] is None


def test_nothing_proven_answers_none_and_says_why(made):
    match = _matched(made, *made.sources)
    made.counts.update({"batoto.to": 50})  # the fifth: never tried
    _token, answers = _pick(made, match)
    made.tasks.finish()
    assert len(made.fetched) == seam.MAX_TRIES
    assert answers[0][1] is None
    assert made.seam.problem == seam.NOT_OPENED


def test_a_failing_fetch_job_answers_none(made):
    match = _matched(made, "mangadex.org")

    def boom(source, url):
        raise RuntimeError("down")
    made.seam._fetch = boom
    _token, answers = _pick(made, match)
    made.tasks.finish()
    assert answers[0][1] is None and made.seam.problem == seam.NOT_OPENED


def test_a_cancelled_pick_answers_nothing(made):
    match = _matched(made, "mangadex.org", "weebcentral.com")
    made.counts.update({"mangadex.org": 10, "weebcentral.com": 10})
    token, answers = _pick(made, match)
    made.seam.cancel(token)
    made.tasks.finish()
    assert answers == []
    assert made.fetched == []  # stopped before the first fetch


def test_an_unknown_match_has_no_sources(made):
    _token, answers = _pick(made, {"id": "never answered"})
    made.clock.fire(0)
    assert answers[0][1] is None and made.tasks.jobs == []


def test_no_address_is_ever_made_up():
    source = inspect.getsource(seam)
    assert 'f"https://' not in source
    assert "slug(" not in source
