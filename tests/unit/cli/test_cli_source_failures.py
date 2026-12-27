"""What commands do when a source, or the disk, fails under them."""

from __future__ import annotations

import logging
import sys
import types

import pytest
import requests

from memanga import cli
from memanga.config import Config
from memanga.scrapers import UnsupportedSourceError
from memanga.scrapers.base import current_request_scope
from memanga.scrapers.mangadex import removed_group_ids
from memanga.source_failure import SourceFailed, asking
from memanga.state import StateError

URL = "https://mangadex.org/title/a/x"
FAILURES = [requests.ConnectionError("no network"), AttributeError("the page changed"), RuntimeError("refused")]


def raising(error):
    def call(*args):
        raise error

    return call


def source(monkeypatch, **calls):
    monkeypatch.setattr(cli, "get_scraper", lambda name: types.SimpleNamespace(**calls))


def test_any_failure_of_a_source_is_one_error_with_its_cause(caplog):
    caplog.set_level(logging.DEBUG, "memanga.source_failure")
    broken = KeyError("chapters")
    with pytest.raises(SourceFailed, match="example.org") as seen, asking("example.org"):
        raise broken
    assert seen.value.__cause__ is broken
    assert caplog.records[0].exc_info[1] is broken


@pytest.mark.parametrize(("error", "level"), [
    (requests.ConnectionError("no network"), logging.DEBUG),
    (RuntimeError("the site says no"), logging.DEBUG),
    (UnsupportedSourceError("example.org"), logging.DEBUG),
    (AttributeError("the page changed"), logging.INFO),
    (KeyError("chapters"), logging.INFO),
    (TypeError("a bug"), logging.INFO),
])
def test_a_scraper_that_trips_is_logged_louder_than_a_site_that_fails(caplog, error, level):
    caplog.set_level(logging.DEBUG, "memanga.source_failure")
    with pytest.raises(SourceFailed), asking("example.org"):
        raise error
    assert [record.levelno for record in caplog.records] == [level]


def test_an_interrupt_is_not_a_failed_source():
    with pytest.raises(KeyboardInterrupt), asking("example.org"):
        raise KeyboardInterrupt


@pytest.fixture
def library(monkeypatch, config):
    """Runs a command and returns the first series saved after it."""

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["memanga", *argv])
        try:
            cli.main()
        except SystemExit as stop:
            assert not stop.code
        return Config().get("manga")[0]

    return run


@pytest.mark.parametrize("error", FAILURES)
def test_a_series_is_added_without_a_cover_when_its_source_fails(monkeypatch, library, capsys, error):
    source(monkeypatch, get_cover_url=raising(error))
    entry = library("add", "--title", "One", "--url", URL)
    assert "cover_url" not in entry
    assert capsys.readouterr().err == ""


def test_a_series_is_added_with_its_cover(monkeypatch, library):
    source(monkeypatch, get_cover_url=lambda url: "https://example.org/c.jpg")
    assert library("add", "--title", "One", "--url", URL)["cover_url"] == "https://example.org/c.jpg"


@pytest.fixture
def listing(monkeypatch, config):
    """The chapters `failed retry` gets from a source that answers like ``get_chapters``."""

    def ask(get_chapters):
        source(monkeypatch, get_chapters=get_chapters)
        configured = []
        monkeypatch.setattr(cli, "_configure_mangadex", lambda scraper, state: configured.append(scraper))
        found = cli._primary_chapters({"source": "mangadex.org", "url": URL}, with_refusal=True)
        assert len(configured) == 1
        return found

    return ask


@pytest.mark.parametrize("error", FAILURES)
def test_a_retry_goes_on_without_a_source_that_fails(listing, error):
    assert listing(raising(error)) == ({}, None)


def test_a_mistake_in_our_own_setup_is_not_blamed_on_the_source(monkeypatch, config):
    source(monkeypatch, get_chapters=lambda url: [])
    monkeypatch.setattr(cli, "_configure_mangadex", raising(TypeError("a mistake")))
    with pytest.raises(TypeError):
        cli._primary_chapters({"source": "mangadex.org", "url": URL})


@pytest.mark.parametrize("value", [5, "a-group", {"a-group": 1}, None])
def test_a_wrong_list_of_blocked_groups_is_ignored(config, value):
    config.set("mangadex.removed_group_ids", value)
    assert removed_group_ids(config) == removed_group_ids()


def test_one_blocked_group_may_be_saved_without_a_list(config):
    config.set("mangadex.removed_group_ids", "1e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b")
    assert removed_group_ids(config) == removed_group_ids() | {"1e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b"}


def test_only_the_wrong_entries_of_a_list_are_ignored(config):
    config.set("mangadex.removed_group_ids", ["a-group", 5, ["b-group"]])
    assert removed_group_ids(config) == removed_group_ids() | {"a-group"}


@pytest.mark.parametrize("typed", [
    " 0E1F2A3B-4C5D-4E6F-8A9B-0C1D2E3F4A5B ", "0e1f2a3b4c5d4e6f8a9b0c1d2e3f4a5b"])
def test_a_blocked_group_is_found_however_its_id_is_typed(config, typed):
    config.set("mangadex.removed_group_ids", [typed])
    assert "0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b" in removed_group_ids(config)


def test_a_retry_goes_on_after_a_listing_it_cannot_read(listing):
    chapter = types.SimpleNamespace(number="1")
    assert listing(lambda url: [chapter, {"number": "2"}]) == ({}, None)


def test_a_retry_gets_the_first_listing_of_each_number(listing):
    first, again, other = (types.SimpleNamespace(number=number) for number in ("1", "1", "2"))
    assert listing(lambda url: [first, again, other]) == ({"1": first, "2": other}, None)


def test_a_retry_knows_that_a_source_asked_to_wait(listing):
    def refuse(url):
        current_request_scope().refusals.append(("mangadex.org", 60.0))
        raise requests.HTTPError("429")

    assert listing(refuse) == ({}, ("mangadex.org", 60.0))


@pytest.mark.parametrize("error", [OSError("disk full"), StateError("the file is damaged")])
def test_an_interrupt_reports_that_the_state_was_not_saved(monkeypatch, capsys, error):
    monkeypatch.setattr(cli, "state", types.SimpleNamespace(flush=raising(error)))
    cli._flush_state_on_interrupt()
    assert f"Could not save state: {error}" in capsys.readouterr().err


def test_a_mistake_while_saving_is_not_taken_for_a_full_disk(monkeypatch):
    monkeypatch.setattr(cli, "state", types.SimpleNamespace(flush=raising(TypeError("a mistake"))))
    with pytest.raises(TypeError):
        cli._flush_state_on_interrupt()
