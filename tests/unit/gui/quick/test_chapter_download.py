"""One chapter's download request: the worker gets the widget series
page's arguments, and a request that cannot be made says why."""

from __future__ import annotations

import pytest

from memanga import email_settings
from memanga.gui.quick.core.chapter_download import (NUMBER_MISSING, URL_MISSING,
                                                     request_chapter)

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
    """The Kindle settings asked for, as (config, manga)."""
    asked = []

    def settings(config, manga=None):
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
