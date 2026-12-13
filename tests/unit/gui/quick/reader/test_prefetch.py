"""The next-chapter prefetch (the widget reader's ``_maybe_prefetch_next``,
``_resolve_next_chapter_entry``, ``_queue_prefetch``,
``_maybe_prefetch_fallback`` and ``_on_check_complete``;
``pages/test_reader_prefetch.py``)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.config import delivery_app_password
from memanga.gui.quick.core import chapter_download
from memanga.gui.quick.reader.prefetch import SKIP, Prefetch, next_entry

from ..conftest import email_on, read_on_a_thread

TITLE = "Prefetch Manga"


class Worker:
    def __init__(self, fail=False):
        self.downloads = []
        self.checks = []
        self._fail = fail

    def download_chapter(self, **kwargs):
        if self._fail:
            raise RuntimeError("broken")
        self.downloads.append(kwargs)

    def check_updates(self, manga, state, config, force=False, request_id=None):
        if self._fail:
            raise RuntimeError("broken")
        self.checks.append((manga, force, request_id))


def _avail(*numbers):
    return [{"number": str(n), "title": f"Ch {n}", "url": f"https://mock.test/c/{n}",
             "source": "mock.test", "source_url": f"https://mock.test/c/{n}", "is_backup": False}
            for n in numbers]


@pytest.fixture
def setup(config, state):
    """setup(mode="manual", available=None, downloaded=(), online=True,
    enabled=True, fail=False) -> (prefetch, manga, worker)."""
    def make(*, mode="manual", available=None, downloaded=(), online=True, enabled=True,
             fail=False, network=True):
        if enabled:
            config.set("gui.reader_prefetch_next", True)
        manga = {"title": TITLE, "url": "https://mock.test/title/pf", "source": "mock.test",
                 "status": "reading", "send_to_kindle": False}
        if mode is not None:
            manga["mode"] = mode
        for number in downloaded:
            state.add_downloaded_chapter(TITLE, number)
        if available is not None:
            state.set_available_chapters(TITLE, available)
        worker = Worker(fail)
        controller = SimpleNamespace(config=config, state=state, worker=worker,
                                     network=SimpleNamespace(is_online=online) if network else None)
        return Prefetch(controller), manga, worker
    return make


def _numbers(worker):
    return [call["chapter"].number for call in worker.downloads]


# S59-22
def test_disabled_by_default_no_prefetch(setup, config):
    prefetch, manga, worker = setup(available=_avail(1, 2, 3), downloaded=["1"], enabled=False)
    assert config.reader_prefetch_enabled is False
    prefetch.run(manga, "1")
    assert worker.downloads == [] and worker.checks == []


# S59-23
@pytest.mark.parametrize("mode", ["auto", None])
def test_auto_mode_never_prefetches(setup, mode):
    prefetch, manga, worker = setup(mode=mode, available=_avail(1, 2, 3), downloaded=["1"])
    prefetch.run(manga, "1")
    assert worker.downloads == [] and worker.checks == []


# S59-24
def test_manual_mode_prefetches_immediate_next(setup):
    prefetch, manga, worker = setup(available=_avail(1, 2, 3, 4, 5), downloaded=["1", "2"])
    prefetch.run(manga, "2")
    assert _numbers(worker) == ["3"]
    assert worker.checks == []


# S59-25 (test_next_already_downloaded_is_skipped)
def test_the_next_chapter_already_downloaded_does_nothing(setup):
    prefetch, manga, worker = setup(available=_avail(1, 2, 3), downloaded=["1", "2"])
    prefetch.run(manga, "1")
    assert worker.downloads == [] and worker.checks == []


# S59-26 (test_stale_cache_forces_lookup_then_prefetches_successor,
# test_missing_cache_forces_one_correlated_lookup,
# test_matching_fallback_queues_newly_cached_successor)
def test_stale_cache_forces_lookup_then_prefetches_successor(setup, state):
    prefetch, manga, worker = setup(available=_avail(1, 2, 3, 4, 5), downloaded=["5"])
    prefetch.run(manga, "5")
    assert worker.downloads == []
    assert worker.checks == [([manga], True, f"{TITLE}:5")]
    state.set_available_chapters(TITLE, _avail(1, 2, 3, 4, 5, 6))
    assert prefetch.on_check_complete({"request_id": f"{TITLE}:5", "title": TITLE}, manga,
                                      "5") is True
    assert _numbers(worker) == ["6"]
    (call,) = worker.downloads
    assert call["explicit"] is False and call["delete_after_send"] is False
    # Answered: the same completion again is not this reader's any more.
    assert prefetch.on_check_complete({"request_id": f"{TITLE}:5"}, manga, "5") is False


def test_a_missing_cache_forces_the_lookup(setup):
    prefetch, manga, worker = setup(available=None)
    prefetch.run(manga, "1")
    assert worker.checks == [([manga], True, f"{TITLE}:1")]


# S59-27 (test_stale_cache_fallback_not_retried_after_empty_completion)
def test_a_check_of_someone_else_is_ignored(setup):
    prefetch, manga, worker = setup(available=_avail(1), downloaded=["1"])
    prefetch.run(manga, "1")
    assert prefetch.on_check_complete({"request_id": "other:1"}, manga, "1") is False
    assert prefetch.on_check_complete({}, manga, "1") is False
    assert prefetch.on_check_complete(None, manga, "1") is False
    assert worker.downloads == []
    prefetch.run(manga, "2")  # the reader's own still waits: no second check
    assert len(worker.checks) == 1
    # The reader's own, with nothing new: answered, nothing requested and
    # the same chapter never checks again.
    assert prefetch.on_check_complete({"request_id": f"{TITLE}:1"}, manga, "1") is True
    prefetch.run(manga, "1")
    assert worker.downloads == [] and len(worker.checks) == 1


# S59-28 (test_prefetch_twice_queues_once, test_failed_fallback_is_not_retried_for_same_chapter)
def test_prefetch_twice_queues_once(setup):
    prefetch, manga, worker = setup(available=None)
    prefetch.run(manga, "1")
    prefetch.run(manga, "1")
    assert len(worker.checks) == 1


def test_one_check_waits_at_a_time(setup):
    prefetch, manga, worker = setup(available=None)
    prefetch.run(manga, "1")
    prefetch.run(manga, "2")  # the first check has not answered yet
    assert len(worker.checks) == 1


# S59-29 (test_offline_no_ops_prefetch, test_offline_no_ops_fallback_lookup)
@pytest.mark.parametrize("available", [_avail(1, 2), None])
def test_offline_no_ops_prefetch(setup, available):
    prefetch, manga, worker = setup(available=available, downloaded=["1"], online=False)
    prefetch.run(manga, "1")
    assert worker.downloads == [] and worker.checks == []


def test_no_network_object_means_online(setup):
    prefetch, manga, worker = setup(available=_avail(1, 2), downloaded=["1"], network=False)
    prefetch.run(manga, "1")
    assert _numbers(worker) == ["2"]


# S59-30
def test_prefetch_resolves_labelled_successor(setup):
    prefetch, manga, worker = setup(available=_avail("1", "2 Part 1", "Chapter 3"),
                                    downloaded=["1"])
    prefetch.run(manga, "1")
    assert _numbers(worker) == ["2 Part 1"]


def test_prefetch_resolves_labelled_current_chapter(setup):
    prefetch, manga, worker = setup(available=_avail("Chapter 1", "Chapter 2"),
                                    downloaded=["Chapter 1"])
    prefetch.run(manga, "Chapter 1")
    assert _numbers(worker) == ["Chapter 2"]


def test_unparseable_current_chapter_skips(setup, state):
    prefetch, manga, worker = setup(available=_avail("1", "2"), downloaded=["Extra"])
    assert next_entry(state, TITLE, "Extra") is SKIP
    prefetch.run(manga, "Extra")
    assert worker.downloads == [] and worker.checks == []


def test_next_entry():
    available, downloaded = [], []
    state = SimpleNamespace(get_available_chapters=lambda _title: available,
                            get_downloaded_chapters=lambda _title: downloaded)
    assert next_entry(state, TITLE, "1") is None  # no list
    available[:] = [*_avail(1, 4, 3), "junk", {"number": "Extra"}, {"title": "no number"}]
    assert next_entry(state, TITLE, "1")["number"] == "3"
    assert next_entry(state, TITLE, "4") is None  # it ends there: maybe stale
    downloaded.append("3")
    assert next_entry(state, TITLE, "1") is SKIP


# S59-31
def test_prefetch_uses_configured_delivery_settings(setup, config, state):
    config.set("delivery.output_format", "epub")
    config.set("delivery.naming_template", "custom-template")
    post = dict(enabled=True, command="echo done", fail_on_error=False)
    config.set("delivery.post_processing", post)
    config.set("partial_chapters.enabled", True)
    config.set("partial_chapters.threshold_percent", 12)
    prefetch, manga, worker = setup(available=_avail(1, 2), downloaded=["1"])
    prefetch.run(manga, "1")
    (call,) = worker.downloads
    expected = chapter_download.delivery_options(SimpleNamespace(config=config, state=state),
                                                 manga)
    expected.update(delete_after_send=False, explicit=False)
    # The password reader is a new one each time: compared on its own.
    assert expected.pop("app_password").func is delivery_app_password
    assert call["app_password"].func is delivery_app_password
    assert call["app_password"].args == (config,)
    left_out = ("manga", "chapter", "app_password")
    assert {key: value for key, value in call.items() if key not in left_out} \
        == expected
    assert call["output_format"] == "epub" and call["naming_template"] == "custom-template"
    assert call["post_processing"] == post
    assert call["allow_partial"] is True and call["partial_threshold"] == 12
    assert call["kindle_cfg"] is None and call["state"] is state
    assert call["delete_after_send"] is False and call["explicit"] is False


# S59-32
def test_prefetch_passes_shared_email_settings(setup, config):
    from memanga.email_settings import EmailSettings

    config.set("delivery.mode", "email")
    config.set("delivery.delete_after_send", True)
    config.set("email.kindle_email", "reader@example.com")
    config.set("email.sender_email", "sender@example.com")
    prefetch, manga, worker = setup(available=_avail(1, 2), downloaded=["1"])
    manga["send_to_kindle"] = True
    prefetch.run(manga, "1")
    (call,) = worker.downloads
    assert call["kindle_cfg"] == EmailSettings(
        kindle_email="reader@example.com", sender_email="sender@example.com",
        smtp_timeout=60, max_email_mb=25, app_password=None)
    assert call["delete_after_send"] is False


def test_a_prefetch_reads_no_keyring(setup, config, keyring_reads):
    email_on(config)
    prefetch, manga, worker = setup(available=_avail(1, 2), downloaded=["1"])
    manga["send_to_kindle"] = True
    prefetch.run(manga, "1")
    assert keyring_reads == []
    (call,) = worker.downloads
    assert call["kindle_cfg"].app_password is None
    read_on_a_thread(call["app_password"], keyring_reads)


# S59-33
def test_an_entry_without_a_url_is_not_requested(setup):
    entries = _avail(1, 2)
    entries[1].update(url="", source_url="")
    prefetch, manga, worker = setup(available=entries, downloaded=["1"])
    prefetch.run(manga, "1")
    assert worker.downloads == []


# S59-34
def test_a_failing_worker_never_raises(setup):
    prefetch, manga, worker = setup(available=_avail(1, 2), downloaded=["1"], fail=True)
    prefetch.run(manga, "1")
    prefetch, manga, worker = setup(available=None, fail=True)
    prefetch.run(manga, "9")
    # A check that could not start does not wait: the next chapter may try.
    assert prefetch.on_check_complete({"request_id": f"{TITLE}:9"}, manga, "9") is False


def test_no_manga_or_chapter_does_nothing(setup):
    prefetch, manga, worker = setup(available=_avail(1, 2), downloaded=["1"])
    prefetch.run(None, "1")
    prefetch.run(manga, "")
    prefetch.run(dict(manga, title=""), "1")
    assert worker.downloads == [] and worker.checks == []


# A check that answers after the reader moved on acts for the chapter being
# read then.

OTHER = "Other Manga"


def _other():
    return {"title": OTHER, "url": "https://mock.test/title/other", "source": "mock.test",
            "status": "reading", "send_to_kindle": False, "mode": "manual"}


def _done(prefetch, key, manga, chapter):
    return prefetch.on_check_complete({"request_id": key}, manga, chapter)


def test_a_late_check_asks_for_the_next_of_the_chapter_read_now(setup, state):
    prefetch, manga, worker = setup(available=None, downloaded=["1", "2", "3", "4", "5"])
    prefetch.run(manga, "1")
    prefetch.run(manga, "5")  # read on before the check answered
    assert [check[2] for check in worker.checks] == [f"{TITLE}:1"]
    state.set_available_chapters(TITLE, _avail(1, 2, 3, 4, 5, 6))
    assert _done(prefetch, f"{TITLE}:1", manga, "5") is True
    assert _numbers(worker) == ["6"]
    assert len(worker.checks) == 1


def test_a_late_check_of_another_series_gives_the_held_chapter_its_own(setup, state):
    prefetch, manga, worker = setup(available=None)
    other = _other()
    prefetch.run(manga, "1")
    prefetch.run(other, "10")  # no list: its own check waits for the first
    assert len(worker.checks) == 1
    state.set_available_chapters(OTHER, _avail(*range(1, 11)))
    assert _done(prefetch, f"{TITLE}:1", other, "10") is True
    assert worker.downloads == []  # nothing by the first series' number
    assert worker.checks[1:] == [([other], True, f"{OTHER}:10")]


def test_a_late_check_of_another_series_asks_nothing_more(setup, state):
    prefetch, manga, worker = setup(available=None)
    other = _other()
    state.set_available_chapters(OTHER, _avail(9, 10, 11))
    prefetch.run(manga, "1")
    prefetch.run(other, "10")
    assert _numbers(worker) == ["11"]
    assert _done(prefetch, f"{TITLE}:1", other, "10") is True
    assert _numbers(worker) == ["11"] and len(worker.checks) == 1


def test_a_late_check_after_the_reader_left_asks_nothing(setup, state):
    prefetch, manga, worker = setup(available=None)
    prefetch.run(manga, "1")
    state.set_available_chapters(TITLE, _avail(1, 2))
    assert _done(prefetch, f"{TITLE}:1", None, "") is True
    assert worker.downloads == []
    prefetch.run(manga, "2")  # nothing waits any more: its own check starts
    assert [check[2] for check in worker.checks] == [f"{TITLE}:1", f"{TITLE}:2"]


@pytest.mark.parametrize("change", ["setting", "auto", "offline"])
def test_a_late_check_follows_the_rules_of_now(setup, config, state, change):
    prefetch, manga, worker = setup(available=None)
    prefetch.run(manga, "1")
    state.set_available_chapters(TITLE, _avail(1, 2))
    if change == "setting":
        config.set("gui.reader_prefetch_next", False)
    elif change == "auto":
        manga = dict(manga, mode="auto")
    else:
        prefetch._controller.network.is_online = False
    assert _done(prefetch, f"{TITLE}:1", manga, "1") is True
    assert worker.downloads == []


def test_a_late_check_of_the_series_checks_the_chapter_read_now_no_more(setup, state):
    prefetch, manga, worker = setup(available=None)
    prefetch.run(manga, "1")
    prefetch.run(manga, "5")
    state.set_available_chapters(TITLE, _avail(1, 2, 3, 4, 5))  # it ends at 5
    assert _done(prefetch, f"{TITLE}:1", manga, "5") is True
    prefetch.run(manga, "5")
    assert worker.downloads == [] and len(worker.checks) == 1
