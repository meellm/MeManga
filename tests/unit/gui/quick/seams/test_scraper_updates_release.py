"""The real scraper updates seam: what the version before left (the
sources new since then), a check of the latest release on the user's
press only, and "Update now" opening that release's page. The settings,
the runner, the fetch and the opener are fakes; nothing goes online."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from memanga.gui.quick.seams import scraper_updates as su
from memanga.gui.quick.seams.scraper_updates import ReleaseScraperUpdates

NOW = datetime(2026, 12, 9, 12, 0)
REPO = "https://github.com/owner/MeManga"
PAGE = "https://github.com/owner/MeManga/releases/tag/v0.7.0"


def _info(domain, nsfw=False, language="en"):
    return SimpleNamespace(domain=domain, nsfw=nsfw, language=language)


CATALOG = [_info("mangadex.org"), _info("comick.io"), _info("lectormanga.es", language="es"),
           _info("adult.test", nsfw=True)]


class Settings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 (QSettings)
        self.values[key] = value


class Runner:
    def __init__(self):
        self.jobs = []

    def __call__(self, fn, done, failed):
        self.jobs.append((fn, done, failed))

    def finish(self):
        fn, done, failed = self.jobs.pop(0)
        try:
            value = fn()
        except Exception as error:  # noqa: BLE001 (as the runner)
            failed(error)
        else:
            done(value)


def _made(settings=None, version="0.6.0", catalog=CATALOG, answer=None, opener=None):
    fetched = []

    def fetch(url):
        fetched.append(url)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    runner = Runner()
    seam = ReleaseScraperUpdates(None, settings if settings is not None else Settings(),
                                 version=version, catalog=lambda: list(catalog),
                                 repository=REPO, fetch=fetch, opener=opener, run=runner,
                                 now=lambda: NOW)
    return seam, runner, fetched


def _check(seam, runner):
    answers = []
    seam.check(answers.append)
    assert seam.status()["state"] == "checking"
    runner.finish()
    return answers


def test_it_is_the_real_backend():
    assert ReleaseScraperUpdates.STUB is False


def test_the_first_run_remembers_and_shows_no_summary():
    settings = Settings()
    seam, _runner, fetched = _made(settings)
    assert seam.status() == {"state": "idle", "checked_at": None, "fixes": 0, "added": 0,
                             "version": ""}
    assert seam.last_summary() is None
    assert settings.values["scrapers/seen_version"] == "0.6.0"
    assert fetched == []  # nothing online at start


def test_a_new_version_lists_the_sources_it_added():
    settings = Settings({"scrapers/seen_version": "0.6.0",
                         "scrapers/seen_sources": '["mangadex.org"]'})
    seam, _runner, fetched = _made(settings, version="0.7.0")
    assert seam.status()["state"] == "done"
    assert seam.status()["added"] == 2 and seam.status()["version"] == "0.7.0"
    summary = seam.last_summary()
    # An adult source is never listed; an unchanged one is not new.
    assert summary == {"updated": 2, "fixed": [], "version": "0.7.0",
                       "added": [{"domain": "comick.io", "language": "English"},
                                 {"domain": "lectormanga.es", "language": "Spanish"}]}
    assert settings.values["scrapers/seen_version"] == "0.7.0"
    assert fetched == []
    # The next start of the same version: no "done" any more, the summary kept.
    again, _runner, _fetched = _made(settings, version="0.7.0")
    assert again.status()["state"] == "idle"
    assert again.last_summary() == summary


@pytest.mark.parametrize("tag, state", [("v0.7.0", "available"), ("0.6.1", "available"),
                                        ("v0.6.0", "uptodate"), ("v0.5.9", "uptodate"),
                                        ("nightly", "uptodate")])
def test_a_check_compares_the_latest_release(tag, state):
    seam, runner, fetched = _made(answer={"tag_name": tag, "html_url": PAGE})
    answers = _check(seam, runner)
    assert fetched == ["https://api.github.com/repos/owner/MeManga/releases/latest"]
    assert answers[0]["state"] == state and "error" not in answers[0]
    assert seam.status()["checked_at"] == NOW
    if state == "available":
        assert seam.status()["version"] == tag.lstrip("v")


def test_a_page_on_another_host_is_refused():
    settings = Settings()
    seam, runner, _fetched = _made(settings, answer={"tag_name": "v9.0.0",
                                                     "html_url": "https://evil.test/x"})
    answers = _check(seam, runner)
    assert answers[0]["state"] == "idle" and answers[0]["error"]
    assert "scrapers/latest_url" not in settings.values
    assert seam.status()["checked_at"] is None


@pytest.mark.parametrize("answer", [OSError("no route to host"), {"tag_name": 7},
                                    ["not", "a", "dict"]])
def test_a_failed_check_keeps_the_earlier_state(answer):
    seam, runner, _fetched = _made(answer=answer)
    answers = _check(seam, runner)
    assert answers[0]["state"] == "idle" and answers[0]["error"]


def test_an_unknown_release_address_raises_before_anything():
    seam = ReleaseScraperUpdates(None, Settings(), version="0.6.0", catalog=list,
                                 repository="https://example.test/x", run=Runner())
    with pytest.raises(RuntimeError):
        seam.check(lambda status: None)
    assert seam.status()["state"] == "idle"
    assert su.release_endpoint("https://github.com/a/b.git") == \
        "https://api.github.com/repos/a/b/releases/latest"
    assert su.release_endpoint("http://github.com/a/b") is None
    assert su.release_endpoint("https://github.com/a") is None


def test_update_now_opens_exactly_the_stored_page():
    opened = []
    settings = Settings()
    seam, runner, _fetched = _made(settings, answer={"tag_name": "v0.7.0", "html_url": PAGE},
                                   opener=lambda url: opened.append(url) or True)
    _check(seam, runner)
    answers = []
    seam.apply(answers.append)
    assert opened == [PAGE]
    assert answers[0]["opened"] is True and answers[0]["state"] == "available"
    # Nothing is installed or remembered as seen.
    assert settings.values["scrapers/seen_version"] == "0.6.0"


def test_update_now_without_a_newer_release_does_nothing():
    opened = []
    seam, _runner, _fetched = _made(opener=lambda url: opened.append(url) or True)
    seam.apply(lambda status: opened.append("answered"))
    assert opened == []


def test_a_page_that_does_not_open_raises():
    seam, runner, _fetched = _made(answer={"tag_name": "v0.7.0", "html_url": PAGE},
                                   opener=lambda url: False)
    _check(seam, runner)
    with pytest.raises(RuntimeError):
        seam.apply(lambda status: None)


def test_a_stored_newer_release_is_available_at_start():
    settings = Settings({"scrapers/seen_version": "0.6.0", "scrapers/seen_sources": "[]",
                         "scrapers/latest_version": "0.7.0", "scrapers/latest_url": PAGE,
                         "scrapers/checked_at": "2026-12-08T10:00:00"})
    seam, _runner, _fetched = _made(settings)
    assert seam.status()["state"] == "available"
    assert seam.status()["checked_at"] == datetime(2026, 12, 8, 10, 0)


def test_an_answer_after_close_is_dropped():
    seam, runner, _fetched = _made(answer={"tag_name": "v0.7.0", "html_url": PAGE})
    answers = []
    seam.check(answers.append)
    seam.close()
    runner.finish()
    assert answers == []
