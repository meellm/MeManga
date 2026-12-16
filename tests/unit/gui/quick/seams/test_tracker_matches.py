"""The tracker matches seam: the tracker service's search
answers through the request router; its rows become entries whose ``ref``
is the series id, a failed search answers nothing with its reason,
cancel drops the answer and the request, and the seam is no sample. The
service is a small fake; the router is the real one. Titles and ids are
invented."""

from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest

from memanga.gui import tracker_texts as TT
from memanga.gui.quick.core.tracker_requests import TrackerRequests
from memanga.gui.quick.seams import Seams
from memanga.gui.quick.seams.tracker_matches import (
    Match,
    ServiceTrackerMatches,
    meta_line,
    to_match,
)
from quick_fakes import FakeTrackerMatches
from memanga.gui.tracker_service import Result
from memanga.trackers import importer

TITLE = "Read Along"
COVER = "https://cdn.example/a.jpg"


class Service:
    """The service's search, cancel and take; ``answer`` posts a result
    and says so to the router, as the bus would."""

    def __init__(self):
        self.calls = []
        self.mail = {}
        self.router = None
        self._rids = itertools.count(101)

    def search(self, provider, text):
        self.calls.append(("search", provider, text))
        return next(self._rids)

    def cancel(self, rid):
        self.calls.append(("cancel", rid))
        self.mail.pop(rid, None)
        return True

    def take(self, rid):
        return self.mail.pop(rid, [])

    def answer(self, rid, step, code=None, data=None):
        self.mail.setdefault(rid, []).append(
            Result(rid, "search", step, code, None, dict(data or {})))
        self.router.on_request({"request": rid})


def made():
    service = Service()
    service.router = TrackerRequests(service)
    controller = SimpleNamespace(trackers=service, tracker_requests=service.router)
    return ServiceTrackerMatches(controller), service


def row(media_id, name, form="MANGA", chapters=None, cover=None):
    """One search row as the service posts it."""
    return {"id": media_id, "titles": [name, f"{name} (alt)"], "format": form,
            "total": chapters, "cover_url": cover}


def test_a_found_answer_becomes_matches():
    seam, service = made()
    answers = []
    token = seam.find("anilist", TITLE, 12, lambda *a: answers.append(a))
    assert service.calls == [("search", "anilist", TITLE)]
    assert answers == []
    service.answer(101, "found", data={"provider": "anilist", "matches": [
        row(30001, TITLE, "MANGA", 42, COVER),
        row(30002, f"{TITLE} (Light Novel)", "NOVEL"),
        row(30003, f"{TITLE} Special", "one_shot", 1),
        row(30004, f"{TITLE} Extra", "SOMETHING_NEW", 7),
        row(30005, f"{TITLE} Other", None),
    ]})
    assert answers == [(token, [
        Match(TITLE, "Manga · 42 chapters", "30001", COVER),
        Match(f"{TITLE} (Light Novel)", "Light novel", "30002", ""),
        Match(f"{TITLE} Special", "One-shot · 1 chapter", "30003", ""),
        Match(f"{TITLE} Extra", "7 chapters", "30004", ""),
        Match(f"{TITLE} Other", "", "30005", ""),
    ])]
    assert seam.reason == ""
    for match in answers[0][1]:
        assert importer.parse_media_ref("anilist", match.ref) == int(match.ref)
    assert service.router.follows(101) is False


@pytest.mark.parametrize("kind, label", [
    ("MANGA", "Manga"), ("manga", "Manga"), ("NOVEL", "Light novel"),
    ("light_novel", "Light novel"), ("novel", "Novel"), ("ONE_SHOT", "One-shot"),
    ("one_shot", "One-shot"), ("doujinshi", "Doujinshi"), ("manhwa", "Manhwa"),
    ("manhua", "Manhua"), ("oel", "OEL"), ("MUSIC", ""), (None, ""), (5, ""),
])
def test_every_kind_has_its_label(kind, label):
    assert meta_line(kind, None) == label
    assert meta_line(kind, 3) == (f"{label} · 3 chapters" if label else "3 chapters")
    assert meta_line(kind, 0) == label
    assert meta_line(kind, True) == label


@pytest.mark.parametrize("raw", [
    row(0, TITLE), row(-4, TITLE), {**row(1, TITLE), "id": True}, {**row(1, TITLE), "id": "5"},
    {k: v for k, v in row(1, TITLE).items() if k != "id"}, {**row(1, TITLE), "titles": []},
    {**row(1, TITLE), "titles": [""]}, {**row(1, TITLE), "titles": None}, "30001", None,
])
def test_rows_that_cannot_be_linked_are_left_out(raw):
    assert to_match(raw) is None
    seam, service = made()
    answers = []
    seam.find("mal", TITLE, None, lambda *a: answers.append(a))
    service.answer(101, "found", data={"provider": "mal",
                                       "matches": [raw, row(40001, TITLE, "manga")]})
    assert [m.ref for m in answers[0][1]] == ["40001"]
    assert to_match({**row(40001, TITLE), "cover_url": 5}).cover_url == ""


FAILURES = ["not_connected", "sign_in", "settings", "try_later", "unreachable", "busy",
            "request_failed", "internal"]


@pytest.mark.parametrize("code", FAILURES)
@pytest.mark.parametrize("provider", ["anilist", "mal"])
def test_a_failed_search_answers_nothing_with_its_reason(code, provider):
    seam, service = made()
    answers = []
    token = seam.find(provider, TITLE, None, lambda *a: answers.append(a))
    data = {"provider": provider, "error": "RateLimited"}
    service.answer(101, "failed", code, data)
    assert answers == [(token, [])]
    assert seam.reason == TT.search_failure_text(code, provider, data)
    assert seam.reason and "available" not in seam.reason
    # A later search that works clears it.
    again = seam.find(provider, TITLE, None, lambda *a: answers.append(a))
    service.answer(102, "found", data={"provider": provider, "matches": []})
    assert answers[-1] == (again, []) and seam.reason == ""


def test_cancel_drops_the_answer_and_cancels_the_request():
    seam, service = made()
    answers = []
    first = seam.find("anilist", TITLE, None, lambda *a: answers.append(a))
    second = seam.find("anilist", TITLE, None, lambda *a: answers.append(a))
    assert first != second
    seam.cancel(first)
    assert service.calls[-1] == ("cancel", 101)
    assert service.router.follows(101) is False and service.router.follows(102) is True
    service.answer(101, "found", data={"matches": [row(30001, TITLE)]})
    assert answers == []
    service.answer(102, "found", data={"matches": [row(30002, TITLE)]})
    assert answers == [(second, [Match(TITLE, "Manga", "30002", "")])]
    calls = list(service.calls)
    seam.cancel(first)  # cancelled already
    seam.cancel(second)  # answered already
    seam.cancel(99)  # never given
    assert service.calls == calls


def test_two_searches_answer_their_own_tokens():
    seam, service = made()
    answers = []
    first = seam.find("anilist", TITLE, None, lambda *a: answers.append(a))
    second = seam.find("mal", TITLE, None, lambda *a: answers.append(a))
    service.answer(102, "found", data={"matches": [row(40002, "Second")]})
    service.answer(101, "found", data={"matches": [row(30001, "First")]})
    assert [(token, [m.ref for m in found]) for token, found in answers] == [
        (second, ["40002"]), (first, ["30001"])]


def test_without_a_service_it_answers_at_once_with_a_reason():
    seam = ServiceTrackerMatches()
    answers = []
    token = seam.find("anilist", TITLE, None, lambda *a: answers.append(a))
    assert answers == [(token, [])]
    assert seam.reason == TT.search_failure_text("internal", "anilist", {})
    seam.cancel(token)  # nothing to cancel


def test_not_listed_as_a_sample():
    assert ServiceTrackerMatches.STUB is False and FakeTrackerMatches.STUB is False
    assert Seams().stubs() == []
    assert isinstance(Seams().tracker_matches, ServiceTrackerMatches)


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
