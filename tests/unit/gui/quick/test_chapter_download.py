"""One chapter's download request: the worker gets the widget series
page's arguments, and a request that cannot be made says why. Several
chapters' request: one download batch, the options read once, and the
counts the admission text is made of."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga import email_settings
from memanga.email_settings import AppPasswordReader
from memanga.gui.quick.core.chapter_download import (NUMBER_MISSING, URL_MISSING,
                                                     delivery_options, request_chapter,
                                                     request_many, request_summary)

from .conftest import email_on, read_on_a_thread

MANGA = {"title": "Berserk", "send_to_kindle": True}
ENTRY = {"number": "12", "title": "Eclipse", "url": "https://source.test/12",
         "source": "source.test", "source_url": "https://source.test/12/source",
         "is_backup": True, "group_ids": ["g1"], "group_names": ["Group One"]}


@pytest.fixture
def requests_made(controller):
    made = []
    controller.worker.download_chapter = lambda **kwargs: made.append(kwargs)
    return made


@pytest.fixture
def kindle(monkeypatch):
    """The Kindle settings asked for, as (config, manga); never with the
    password looked up (the worker reads it when it sends)."""
    asked = []

    def settings(config, manga=None, **options):
        assert options == {"resolve_password": False}
        asked.append((config, manga))
        return "kindle settings"

    monkeypatch.setattr(email_settings, "kindle_delivery_settings", settings)
    return asked


# 19
def test_the_worker_gets_the_widget_arguments(controller, requests_made, kindle):
    config = controller.config
    assert request_chapter(controller, MANGA, ENTRY) == ""
    (request,) = requests_made
    chapter = request.pop("chapter")
    reader = request.pop("app_password")
    assert isinstance(reader, AppPasswordReader)
    assert reader.config is config
    assert request == {
        "manga": MANGA, "output_dir": config.download_dir,
        "output_format": config.output_format, "state": controller.state,
        "kindle_cfg": "kindle settings",
        "naming_template": config.delivery.naming_template,
        "post_processing": config.get("delivery.post_processing"),
        "allow_partial": config.partial_enabled,
        "partial_threshold": config.partial_threshold,
        "delete_after_send": config.delivery.delete_after_send, "explicit": True}
    # The series' own choice and the settings' scope decide Kindle.
    assert kindle == [(config, MANGA)]
    assert (chapter.number, chapter.title, chapter.url, chapter.date) == (
        "12", "Eclipse", "https://source.test/12", None)
    assert (chapter.source, chapter.source_url, chapter.is_backup) == (
        "source.test", "https://source.test/12/source", True)
    assert (chapter.group_ids, chapter.group_names) == (["g1"], ["Group One"])


def test_the_source_address_stands_in_for_a_missing_url(controller, requests_made, kindle):
    entry = {"number": "3", "source_url": "https://source.test/3"}
    assert request_chapter(controller, MANGA, entry) == ""
    chapter = requests_made[0]["chapter"]
    assert (chapter.url, chapter.source_url, chapter.is_backup) == (
        "https://source.test/3", "https://source.test/3", False)
    assert (chapter.title, chapter.group_ids, chapter.group_names) == ("", [], [])


# 20
@pytest.mark.parametrize("entry, text", [
    ({"url": "https://source.test/1"}, NUMBER_MISSING),
    ({"number": "", "url": "https://source.test/1"}, NUMBER_MISSING),
    ({"number": "1"}, URL_MISSING),
    ({"number": "1", "url": "", "source_url": ""}, URL_MISSING),
])
def test_a_request_that_cannot_be_made(controller, requests_made, kindle, entry, text):
    assert request_chapter(controller, MANGA, entry) == text
    assert requests_made == []
    assert kindle == []


def test_the_texts_are_the_widget_pages():
    assert NUMBER_MISSING == "Chapter number missing"
    assert URL_MISSING == "Chapter URL missing — re-run Check Updates"


# ── several chapters ────────────────────────────────────────────────


def _entries(*numbers):
    return [{"number": str(n), "url": f"https://source.test/{n}", "source": "source.test"}
            for n in numbers]


@pytest.fixture
def admitting(controller):
    """A worker that admits every chapter but those in ``refused``, with an
    attempt id per call, and records (number, options)."""
    made = []
    refused = set()
    last = {}

    def download_chapter(manga, chapter, **options):
        made.append((chapter.number, options))
        task_id = f"{manga['title']}:{chapter.number}"
        last["admitted"] = None if chapter.number in refused else (task_id, len(made))

    def last_admitted_attempt(task_id=None):
        admitted = last.get("admitted")
        if admitted is None or (task_id is not None and admitted[0] != task_id):
            return None
        return admitted[1]

    controller.worker.download_chapter = download_chapter
    controller.worker.last_admitted_attempt = last_admitted_attempt
    controller.worker.is_pending = lambda task_id: False
    return SimpleNamespace(made=made, refused=refused)


@pytest.fixture
def batch_calls(controller, monkeypatch):
    """The batch calls, passed on to the real batches: (name, *arguments,
    the returned batch id when there is one)."""
    calls = []
    batches = controller.batches
    for name in ("begin_download_batch", "add_batch_member", "end_download_batch"):
        method = getattr(batches, name)

        def spy(*args, _name=name, _method=method, **kwargs):
            result = _method(*args, **kwargs)
            calls.append((_name, *args, *kwargs.values())
                         + ((result,) if result is not None else ()))
            return result

        monkeypatch.setattr(batches, name, spy)
    return calls


# 1
def test_many_chapters_read_the_options_once(controller, admitting, kindle, batch_calls):
    result = request_many(controller, MANGA, _entries(*range(1, 51)), label="Berserk")
    assert len(kindle) == 1
    assert [number for number, _ in admitting.made] == [str(n) for n in range(1, 51)]
    assert all(options["explicit"] is True for _, options in admitting.made)
    assert all(options == admitting.made[0][1] for _, options in admitting.made)
    assert result["queued"] == 50
    assert result["numbers"] == [str(n) for n in range(1, 51)]


# 2
def test_the_counts(controller, admitting, kindle, batch_calls):
    controller.state.add_downloaded_chapter("Berserk", "4")
    controller.worker.is_pending = lambda task_id: task_id == "Berserk:2"
    admitting.refused.add("3")
    entries = _entries(1, 2, 3, 4) + [{"number": "5"}]
    result = request_many(controller, MANGA, entries, label="Berserk")
    assert result == {"queued": 2, "already_queued": 1, "not_queued": 2, "again": 1,
                      "numbers": ["1", "4"], "problem": URL_MISSING}
    assert [number for number, _ in admitting.made] == ["1", "3", "4"]


# 3
def test_one_batch_for_the_request(controller, admitting, kindle, batch_calls):
    request_many(controller, MANGA, _entries(1, 2), label="Berserk")
    (begin, *members, end) = batch_calls
    batch = begin[-1]
    assert begin[0] == "begin_download_batch"
    assert members == [("add_batch_member", batch, "Berserk:1", 1),
                       ("add_batch_member", batch, "Berserk:2", 2)]
    assert end == ("end_download_batch", batch, "Berserk")


def test_the_batch_ends_when_a_request_raises(controller, admitting, kindle, batch_calls):
    def broken(manga, chapter, **options):
        raise RuntimeError("worker gone")

    controller.worker.download_chapter = broken
    with pytest.raises(RuntimeError):
        request_many(controller, MANGA, _entries(1), label="Berserk")
    assert batch_calls[-1][0::2] == ("end_download_batch", "Berserk")


# 4
def test_one_chapter_with_and_without_options(controller, requests_made, kindle):
    request_chapter(controller, MANGA, ENTRY)
    request_chapter(controller, MANGA, ENTRY, delivery_options(controller, MANGA))
    first, second = requests_made
    assert first.pop("chapter").number == second.pop("chapter").number == "12"
    # A new reader each time: equal readers, not the same one.
    assert first.pop("app_password").config == second.pop("app_password").config
    assert first == second


# ── the app password ────────────────────────────────────────────────


def test_a_download_click_reads_no_keyring(controller, requests_made, keyring_reads):
    email_on(controller.config)
    assert request_chapter(controller, MANGA, ENTRY) == ""
    assert keyring_reads == []
    (request,) = requests_made
    assert request["kindle_cfg"].app_password is None
    read_on_a_thread(request["app_password"], keyring_reads)


def test_a_range_request_reads_no_keyring(controller, admitting, keyring_reads):
    email_on(controller.config)
    request_many(controller, MANGA, _entries(1, 2, 3), label="Berserk")
    assert keyring_reads == []
    assert len(admitting.made) == 3
    for _, options in admitting.made:
        assert options["kindle_cfg"].app_password is None
        assert options["app_password"] is admitting.made[0][1]["app_password"], "one reader per request"
    read_on_a_thread(admitting.made[0][1]["app_password"], keyring_reads)


def test_a_local_series_gets_no_settings(controller, requests_made, keyring_reads):
    assert controller.config.delivery_mode == "local"
    assert request_chapter(controller, MANGA, ENTRY) == ""
    (request,) = requests_made
    assert request["kindle_cfg"] is None
    assert keyring_reads == []


@pytest.mark.parametrize("result, toast", [
    ({"queued": 3, "already_queued": 0, "not_queued": 0, "again": 0},
     ("Queued 3 chapters.", "info")),
    ({"queued": 1, "already_queued": 0, "not_queued": 0, "again": 0},
     ("Queued 1 chapter.", "info")),
    ({"queued": 2, "already_queued": 1, "not_queued": 1, "again": 0},
     ("Queued 2 chapters. 1 already in the queue, 1 not queued.", "warning")),
    ({"queued": 0, "already_queued": 0, "not_queued": 2, "again": 0, "problem": URL_MISSING},
     (URL_MISSING, "error")),
])
def test_the_summary(result, toast):
    assert request_summary({"problem": "", "numbers": [], **result}) == toast
