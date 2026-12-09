"""The scraper updates seam: the sample walks the design's states over
the catalogue (deterministic lists, nothing changed), the fake answers at
once or fails, and a pending step stops at close."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

from memanga.gui.quick.seams.scraper_updates import (
    APPLY_MS, CHECK_MS, FakeScraperUpdates, SampleScraperUpdates, sample_lists,
)

NOW = datetime(2026, 12, 9, 12, 0)


def _info(domain, *, language="en", nsfw=False, searchable=True, default_enabled=True,
          aliases=()):
    return SimpleNamespace(domain=domain, aliases=tuple(aliases), language=language, nsfw=nsfw,
                           searchable=searchable, default_enabled=default_enabled)


CATALOG = [
    _info("mangadex.org", aliases=("www.mangadex.org",)),
    _info("weebcentral.com"),
    _info("mangapill.com"),
    _info("adult.net", nsfw=True, default_enabled=False),
    _info("template.site", searchable=False, default_enabled=False),
    _info("lectormanga.es", language="es", default_enabled=False),
    _info("comick.io", default_enabled=False),
    _info("asura.gg", default_enabled=False),
    _info("fourth.org", default_enabled=False),
    _info("toonily.me"),
]


class Config:
    def __init__(self, values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


class State:
    def __init__(self, health):
        self.health = health

    def get_all_source_health(self):
        return self.health


class Clock:
    """``defer`` keeps the steps; ``run()`` runs them, with their delays."""

    def __init__(self):
        self.waiting = []
        self.delays = []

    def defer(self, ms, callback):
        self.delays.append(ms)
        self.waiting.append(callback)

    def run(self):
        waiting, self.waiting = self.waiting, []
        for callback in waiting:
            callback()


def _sample(clock=None, controller=None, now=NOW):
    return SampleScraperUpdates(controller, catalog=lambda: list(CATALOG),
                                defer=clock.defer if clock else (lambda ms, cb: cb()),
                                now=lambda: now)


# 33
def test_the_sample_walks_the_mockup_states_with_a_timed_step():
    clock = Clock()
    answers = []
    sample = _sample(clock)
    assert sample.status() == {"state": "idle", "checked_at": NOW - timedelta(days=6),
                               "fixes": 0, "added": 0}
    assert sample.last_summary() is None
    sample.check(answers.append)
    assert sample.status()["state"] == "checking"
    assert clock.delays == [CHECK_MS]
    clock.run()
    assert answers[-1]["state"] == "available"
    assert (answers[-1]["fixes"], answers[-1]["added"]) == (6, 2)
    sample.apply(answers.append)
    assert sample.status()["state"] == "updating"
    assert clock.delays == [CHECK_MS, APPLY_MS]
    clock.run()
    assert answers[-1]["state"] == "done"
    assert answers[-1]["checked_at"] == NOW
    summary = sample.last_summary()
    assert summary["updated"] == 8
    assert len(summary["fixed"]) == 6 and len(summary["added"]) == 2
    sample.check(answers.append)
    assert sample.status()["state"] == "checking"
    clock.run()
    assert answers[-1]["state"] == "uptodate"
    assert (answers[-1]["fixes"], answers[-1]["added"]) == (0, 0)
    # The summary of the last update stays.
    assert sample.last_summary() == summary
    sample.check(answers.append)
    clock.run()
    assert answers[-1]["state"] == "uptodate"


def test_the_sample_walks_the_mockup_states_with_an_immediate_step():
    answers = []
    sample = _sample()
    sample.check(answers.append)
    sample.apply(answers.append)
    sample.check(answers.append)
    assert [a["state"] for a in answers] == ["available", "done", "uptodate"]


# 34
def test_calls_in_the_wrong_state_do_nothing():
    clock = Clock()
    answers = []
    sample = _sample(clock)
    sample.apply(answers.append)
    assert sample.status()["state"] == "idle"
    sample.check(answers.append)
    sample.check(answers.append)
    sample.apply(answers.append)
    assert clock.delays == [CHECK_MS]
    clock.run()
    sample.check(answers.append)
    assert sample.status()["state"] == "available"
    assert [a["state"] for a in answers] == ["available"]


# 35
def test_sample_data_comes_from_the_catalogue():
    config = Config({"manga": [{"title": "Berserk", "source": "toonily.me"},
                               {"title": "Akira", "source": "www.mangadex.org"},
                               {"title": "Monster", "source": "mangapill.com"}],
                     "sources.disabled": ["comick.io", "lectormanga.es", "adult.net",
                                          "template.site", "asura.gg"]})
    state = State({"toonily.me": {"status": "error"}, "www.mangadex.org": {"status": "warning"},
                   "mangapill.com": {"status": "ok"}})
    fixed, added = sample_lists(CATALOG, config, state)
    # The library's failing sources first (by domain, as their main
    # domains), then the catalogue in order without adult sources.
    assert fixed == ["toonily.me", "mangadex.org", "weebcentral.com", "mangapill.com",
                     "template.site", "lectormanga.es"]
    # Searchable, not adult, switched off now and not among the fixed.
    assert added == [{"domain": "comick.io", "language": "English"},
                     {"domain": "asura.gg", "language": "English"}]
    assert sample_lists(CATALOG, config, state) == (fixed, added)


def test_without_a_saved_selection_the_defaults_say_what_is_off():
    fixed, added = sample_lists(CATALOG)
    assert fixed == ["mangadex.org", "weebcentral.com", "mangapill.com", "template.site",
                     "lectormanga.es", "comick.io"]
    assert [a["domain"] for a in added] == ["asura.gg", "fourth.org"]


def test_three_new_sources_at_most():
    catalog = [_info(f"s{n}.org", default_enabled=False) for n in range(10)]
    fixed, added = sample_lists(catalog)
    assert fixed == [f"s{n}.org" for n in range(6)]
    assert [a["domain"] for a in added] == ["s6.org", "s7.org", "s8.org"]


# 36
def test_fewer_candidates_give_shorter_lists_and_matching_numbers():
    catalog = [_info("one.org"), _info("two.org", default_enabled=False)]
    answers = []
    sample = SampleScraperUpdates(catalog=lambda: catalog, defer=lambda ms, cb: cb(),
                                  now=lambda: NOW)
    sample.check(answers.append)
    assert (answers[-1]["fixes"], answers[-1]["added"]) == (2, 0)
    sample.apply(answers.append)
    assert sample.last_summary() == {"updated": 2, "fixed": ["one.org", "two.org"],
                                     "added": []}


def test_the_catalogue_is_read_once():
    reads = []

    def catalog():
        reads.append(1)
        return list(CATALOG)

    sample = SampleScraperUpdates(catalog=catalog, defer=lambda ms, cb: cb(), now=lambda: NOW)
    assert reads == []
    sample.check(lambda status: None)
    sample.apply(lambda status: None)
    sample.check(lambda status: None)
    assert reads == [1]


def test_the_sample_changes_nothing():
    config = Config({"sources.disabled": ["comick.io"]})
    controller = SimpleNamespace(config=config, state=State({}))
    sample = _sample(controller=controller)
    sample.check(lambda status: None)
    sample.apply(lambda status: None)
    assert config.values == {"sources.disabled": ["comick.io"]}


# 46
def test_close_stops_a_pending_step():
    clock = Clock()
    answers = []
    sample = _sample(clock)
    sample.check(answers.append)
    sample.close()
    clock.run()
    assert answers == []
    assert sample.status()["state"] == "checking"


def test_the_fake_answers_at_once_and_can_fail_or_hold():
    fake = FakeScraperUpdates(["a.org"], [{"domain": "b.org", "language": "English"}])
    answers = []
    fake.check(answers.append)
    assert answers[-1] == {"state": "available", "checked_at": None, "fixes": 1, "added": 1}
    fake.answered_at = NOW
    fake.apply(answers.append)
    assert answers[-1]["state"] == "done" and answers[-1]["checked_at"] == NOW
    assert fake.last_summary()["updated"] == 2
    fake.fail = OSError("no route")
    try:
        fake.check(answers.append)
    except OSError:
        pass
    assert fake.state == "done"
    fake.fail = None
    fake.hold = True
    fake.up_to_date = True
    fake.check(answers.append)
    assert fake.state == "checking"
    fake.release()
    assert answers[-1]["state"] == "uptodate"
    assert fake.calls == ["check", "apply", "check", "check"]
