"""The tracker matches seam (S36, TR06): the sample answers after its
delay with the series and its light novel, an empty title gives none,
cancel stops an answer, and ``Seams.stubs()`` lists it. Titles are
invented."""

from __future__ import annotations

from memanga.gui.quick.seams import Seams
from memanga.gui.quick.seams import tracker_matches as seam
from memanga.gui.quick.seams.tracker_matches import (
    FakeTrackerMatches,
    Match,
    SampleTrackerMatches,
)


class Later:
    """The injected ``defer``: callbacks wait until ``run``."""

    def __init__(self):
        self.waiting = []

    def __call__(self, ms, callback):
        self.waiting.append((ms, callback))

    def run(self):
        waiting, self.waiting = self.waiting, []
        for _ms, callback in waiting:
            callback()


def test_the_sample_answers_after_its_delay():
    later, answers = Later(), []
    sample = SampleTrackerMatches(defer=later)
    token = sample.find("anilist", "Read Along", 42, lambda *a: answers.append(a))
    assert answers == [] and [ms for ms, _ in later.waiting] == [seam.FIND_MS]
    later.run()
    assert answers == [(token, [Match("Read Along", "Manga · 42 chapters"),
                                Match("Read Along (Light Novel)", "Light novel")])]
    assert all(m.ref == "" and m.cover_url == "" for m in answers[0][1])


def test_unknown_count_and_empty_title():
    assert seam.sample_matches("Read Along", None)[0].meta == "Manga"
    assert seam.sample_matches("Read Along", 0)[0].meta == "Manga"
    later, answers = Later(), []
    sample = SampleTrackerMatches(defer=later)
    token = sample.find("mal", "  ", None, lambda *a: answers.append(a))
    later.run()
    assert answers == [(token, [])]


def test_cancel_stops_the_answer():
    later, answers = Later(), []
    sample = SampleTrackerMatches(defer=later)
    first = sample.find("anilist", "Read Along", None, lambda *a: answers.append(a))
    second = sample.find("anilist", "Read Along", None, lambda *a: answers.append(a))
    assert first != second
    sample.cancel(first)
    later.run()
    assert [token for token, _ in answers] == [second]


def test_listed_as_a_sample():
    assert SampleTrackerMatches.STUB is True and FakeTrackerMatches.STUB is False
    assert "tracker_matches" in Seams().stubs()
    assert "tracker_matches" not in Seams(tracker_matches=FakeTrackerMatches()).stubs()


def test_the_fake_holds_and_releases():
    fake = FakeTrackerMatches([Match("A", "Manga", ref="123")])
    fake.hold = True
    answers = []
    token = fake.find("mal", "A", 3, lambda *a: answers.append(a))
    assert answers == [] and fake.finds == [("mal", "A", 3)]
    fake.release()
    assert answers == [(token, [Match("A", "Manga", ref="123")])]
    fake.hold = False
    dropped = fake.find("mal", "A", 3, lambda *a: answers.append(a)) + 1
    fake.cancel(dropped)
    assert fake.cancelled == [dropped]
