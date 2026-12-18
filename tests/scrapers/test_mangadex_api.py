"""JSON-fixture tests for MangaDex's official-API scraper."""

from __future__ import annotations

import json
import logging
import threading

import pytest
import requests

from memanga import __version__
from memanga.scrapers.base import BaseScraper, request_scope

from memanga.scrapers.mangadex import (_REPORT_URL, _REPORTS, USER_AGENT, MangaDexScraper,
                                       _Reports)

# What these tests run on saved or canned site responses; read by
# python -m memanga.source_docs for the sources docs.
PARSER_TESTS = {"MangaDexScraper": ("search", "chapters", "pages")}


@pytest.fixture
def scraper():
    instance = MangaDexScraper()
    yield instance
    instance.session.close()


class TestSessionHeaders:
    """Identify the API client at the outgoing transport boundary."""

    @pytest.mark.parametrize("operation,fixture,path", [
        ("search", "search.json", "/manga"),
        ("get_chapters", "feed.json", "/manga/11111111-1111-1111-1111-111111111111/feed"),
        ("get_pages", "server.json", "/at-home/server/deadbeef-1234"),
    ])
    def test_identifies_client_on_api_requests(self, scraper, load_json_fixture,
                                               operation, fixture, path):
        seen = []
        payload = load_json_fixture("mangadex", fixture)

        class Capture(requests.adapters.BaseAdapter):
            def send(self, request, **kwargs):
                seen.append(request)
                response = requests.Response()
                response.status_code = 200
                response._content = json.dumps(payload).encode()
                response.request = request
                response.url = request.url
                return response

            def close(self):
                pass

        scraper.session.trust_env = False
        scraper.session.mount("https://", Capture())
        argument = {
            "search": "chainsaw",
            "get_chapters": "https://mangadex.org/title/11111111-1111-1111-1111-111111111111",
            "get_pages": "https://mangadex.org/chapter/deadbeef-1234",
        }[operation]
        assert getattr(scraper, operation)(argument)
        assert len(seen) == 1
        request = seen[0]
        assert request.method == "GET"
        assert request.url.split("?")[0] == f"https://api.mangadex.org{path}"
        assert request.headers["Accept"] == "application/json"
        assert request.headers["User-Agent"] == (
            f"MeManga/{__version__} (+https://github.com/meellm/MeManga)"
        )
        assert not any(key.lower().startswith("sec-fetch-") for key in request.headers)

    def test_other_scrapers_keep_browser_identity(self):
        class OtherScraper(BaseScraper):
            def search(self, query):
                return []

            def get_chapters(self, manga_url):
                return []

            def get_pages(self, chapter_url):
                return []

        other = OtherScraper()
        try:
            assert "Mozilla/" in other.session.headers["User-Agent"]
            assert other.session.headers["Accept"] != "application/json"
        finally:
            other.session.close()


class TestCover:
    """The cover comes from the API; the page's og:image is a link banner
    (og.mangadex.org), not the cover."""

    ID = "11111111-1111-1111-1111-111111111111"

    def test_the_cover_art_of_the_series(self, scraper, monkeypatch):
        asked = []

        def _get_json(url, **kwargs):
            asked.append((url, kwargs))
            return {"data": {"id": self.ID, "relationships": [
                {"type": "author", "id": "a"},
                {"type": "cover_art", "attributes": {"fileName": "vol1.png"}}]}}

        monkeypatch.setattr(scraper, "_get_json", _get_json)
        assert scraper.get_cover_url(f"https://mangadex.org/title/{self.ID}/blue-lock") == \
            f"https://uploads.mangadex.org/covers/{self.ID}/vol1.png.512.jpg"
        assert asked == [(f"https://api.mangadex.org/manga/{self.ID}",
                          {"params": {"includes[]": ["cover_art"]}})]

    @pytest.mark.parametrize("answer", [
        {"data": {"relationships": [{"type": "author"}]}},
        {"data": {"relationships": [{"type": "cover_art", "attributes": {}}]}},
        {"result": "error"},
        RuntimeError("HTTP 503"),
    ])
    def test_no_cover_is_none_never_the_page_image(self, scraper, monkeypatch, answer):
        def _get_json(url, **kwargs):
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(scraper, "_get_json", _get_json)
        monkeypatch.setattr(scraper, "_get_html",
                            lambda url: pytest.fail("the page's og:image was read"))
        assert scraper.get_cover_url(f"https://mangadex.org/title/{self.ID}") is None

    def test_an_address_without_a_series_asks_nothing(self, scraper, monkeypatch):
        monkeypatch.setattr(scraper, "_get_json", lambda *a, **k: pytest.fail("asked"))
        assert scraper.get_cover_url("https://mangadex.org/foo/x") is None


class TestExtractIDs:
    def test_manga_id(self, scraper):
        assert scraper._extract_manga_id(
            "https://mangadex.org/title/abc-123/manga-name"
        ) == "abc-123"

    def test_manga_id_missing(self, scraper):
        assert scraper._extract_manga_id("https://mangadex.org/foo/x") is None

    def test_chapter_id(self, scraper):
        assert scraper._extract_chapter_id(
            "https://mangadex.org/chapter/deadbeef-1234"
        ) == "deadbeef-1234"


class TestSearch:
    def test_returns_manga_with_cover_and_description(self, scraper, patch_json, load_json_fixture):
        payload = load_json_fixture("mangadex", "search.json")
        patch_json(scraper, payload)

        results = scraper.search("chainsaw")
        assert len(results) == 2

        first = results[0]
        assert first.title == "Chainsaw Man"
        assert first.url == "https://mangadex.org/title/11111111-1111-1111-1111-111111111111"
        assert first.cover_url and first.cover_url.endswith("cover.jpg.256.jpg")
        assert "chainsaw devil" in first.description.lower()

    def test_falls_back_to_romaji_when_no_english(self, scraper, patch_json, load_json_fixture):
        payload = load_json_fixture("mangadex", "search.json")
        patch_json(scraper, payload)

        results = scraper.search("anything")
        second = results[1]
        assert second.title == "Romaji Only Title"


class TestGetChapters:
    def test_paginates_skips_external_and_dedupes(self, monkeypatch, scraper,
                                                    load_json_fixture):
        feed = load_json_fixture("mangadex", "feed.json")

        # First call returns the feed; subsequent calls return empty.
        calls = {"n": 0}
        def fake_json(url, *a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                return feed
            return {"data": []}
        monkeypatch.setattr(scraper, "_get_json", fake_json)

        chapters = scraper.get_chapters(
            "https://mangadex.org/title/11111111-1111-1111-1111-111111111111"
        )
        # 1 + 2 (external skipped, ch-dup deduped to one entry for "1")
        assert len(chapters) == 2
        numbers = sorted(c.number for c in chapters)
        assert numbers == ["1", "2"]
        assert next(c for c in chapters if c.number == "1").url.endswith("/ch-001")

    def test_invalid_manga_url_raises(self, scraper):
        with pytest.raises(ValueError):
            scraper.get_chapters("https://mangadex.org/foo/x")


class TestUnknownSeries:
    """The feed of an unknown series answers 200 with no items, like an
    empty one; only the series lookup tells them apart."""

    MANGA_ID = "11111111-2222-4333-8444-555555555555"
    URL = f"https://mangadex.org/title/{MANGA_ID}"
    LOOKUP = f"https://api.mangadex.org/manga/{MANGA_ID}"

    @staticmethod
    def _http_error(status):
        response = requests.Response()
        response.status_code = status
        return requests.HTTPError(f"{status} error", response=response)

    def _serve(self, monkeypatch, scraper, feed, lookup):
        requested = []

        def fake_json(url, *a, **k):
            requested.append(url)
            if url.endswith("/feed"):
                return feed
            assert url == self.LOOKUP
            if isinstance(lookup, Exception):
                raise lookup
            return lookup

        monkeypatch.setattr(scraper, "_get_json", fake_json)
        return requested

    def test_empty_feed_and_lookup_404_is_an_error(self, monkeypatch, scraper):
        self._serve(monkeypatch, scraper, {"result": "ok", "data": [], "total": 0},
                    self._http_error(404))
        with pytest.raises(ValueError, match="MangaDex has no series at this address."):
            scraper.get_chapters(self.URL)

    def test_empty_feed_of_a_real_series_is_empty(self, monkeypatch, scraper):
        requested = self._serve(monkeypatch, scraper, {"data": []},
                                {"result": "ok", "data": {"id": self.MANGA_ID}})
        assert scraper.get_chapters(self.URL) == []
        assert requested[-1] == self.LOOKUP

    @pytest.mark.parametrize("failure", [
        "503", requests.Timeout("timed out"), requests.ConnectionError("down"),
    ])
    def test_failed_lookup_keeps_the_empty_list(self, monkeypatch, scraper, failure):
        error = self._http_error(503) if failure == "503" else failure
        self._serve(monkeypatch, scraper, {"data": []}, error)
        assert scraper.get_chapters(self.URL) == []

    def test_feed_with_items_sends_no_lookup(self, monkeypatch, scraper,
                                             load_json_fixture):
        requested = self._serve(monkeypatch, scraper,
                                load_json_fixture("mangadex", "feed.json"),
                                pytest.fail)
        assert scraper.get_chapters(self.URL)
        assert self.LOOKUP not in requested

    def test_feed_of_only_external_chapters_sends_no_lookup(self, monkeypatch, scraper):
        external = {"data": [{"id": "ext-1", "attributes": {
            "chapter": "1", "externalUrl": "https://example.com/1", "pages": 0},
            "relationships": []}]}
        requested = self._serve(monkeypatch, scraper, external, pytest.fail)
        assert scraper.get_chapters(self.URL) == []
        assert self.LOOKUP not in requested

    def test_404_lookup_is_sent_once_through_the_session(self, scraper):
        """A 404 is not retried: one feed request, one lookup."""
        seen = []

        class Serve(requests.adapters.BaseAdapter):
            def send(self, request, **kwargs):
                seen.append(request.url.split("?")[0])
                response = requests.Response()
                if request.url.split("?")[0].endswith("/feed"):
                    response.status_code = 200
                    response._content = b'{"result":"ok","data":[],"total":0}'
                else:
                    response.status_code = 404
                    response._content = b'{"result":"error"}'
                response.request = request
                response.url = request.url
                return response

            def close(self):
                pass

        scraper.session.trust_env = False
        scraper.session.mount("https://", Serve())
        with pytest.raises(ValueError, match="no series at this address"):
            scraper.get_chapters(self.URL)
        assert seen == [f"{self.LOOKUP}/feed", self.LOOKUP]


class TestGetPages:
    def test_builds_high_quality_urls(self, scraper, patch_json, load_json_fixture):
        payload = load_json_fixture("mangadex", "server.json")
        patch_json(scraper, payload)

        pages = scraper.get_pages("https://mangadex.org/chapter/deadbeef-1234")
        assert len(pages) == 3
        assert pages[0] == "https://uploads.mangadex.org/data/abc123hash/1-page.png"
        assert all("/data/abc123hash/" in p for p in pages)

    def test_invalid_chapter_url_raises(self, scraper):
        with pytest.raises(ValueError):
            scraper.get_pages("https://mangadex.org/x/y")

    def test_data_saver_uses_data_saver_files_and_path(self, scraper, patch_json,
                                                        load_json_fixture):
        patch_json(scraper, load_json_fixture("mangadex", "server.json"))
        scraper.data_saver = True
        pages = scraper.get_pages("https://mangadex.org/chapter/deadbeef-1234")
        assert pages[0] == "https://uploads.mangadex.org/data-saver/abc123hash/1s.jpg"

    def test_removed_group_blocks_cached_chapter_at_download(self, scraper, monkeypatch):
        scraper.removed_group_ids = {"group-1"}
        calls = []

        def fake_json(url, **kwargs):
            calls.append(url)
            return {"data": {"relationships": [
                {"type": "scanlation_group", "id": "group-1"}]}}

        monkeypatch.setattr(scraper, "_get_json", fake_json)
        with pytest.raises(ValueError, match="unavailable"):
            scraper.get_pages("https://mangadex.org/chapter/deadbeef-1234")
        assert calls == ["https://api.mangadex.org/chapter/deadbeef-1234"]


class TestGroupCreditAndRemoval:
    def test_feed_keeps_credit_and_filters_removed_group(self, scraper, monkeypatch,
                                                         load_json_fixture):
        feed = load_json_fixture("mangadex", "feed.json")
        feed["data"][0]["relationships"] = [{
            "type": "scanlation_group", "id": "group-a",
            "attributes": {"name": "Group A"},
        }]
        feed["data"][1]["relationships"] = [{
            "type": "scanlation_group", "id": "group-b",
            "attributes": {"name": "Group B"},
        }]
        scraper.removed_group_ids = {"group-b"}
        monkeypatch.setattr(scraper, "_get_json", lambda *a, **k: feed)
        chapters = scraper.get_chapters("https://mangadex.org/title/abc-123")
        assert [chapter.number for chapter in chapters] == ["1"]
        assert chapters[0].group_ids == ["group-a"]
        assert chapters[0].group_names == ["Group A"]

    def test_built_in_removal_requests_apply_without_config(self, monkeypatch):
        from memanga.scrapers import mangadex

        monkeypatch.setattr(mangadex, "REMOVED_GROUP_IDS", frozenset({"group-x"}))
        instance = MangaDexScraper()
        try:
            assert instance.removed_group_ids == {"group-x"}
        finally:
            instance.session.close()

    def test_downloader_uses_selected_quality_and_blocked_groups(self, scraper, config):
        from memanga.downloader import _configure_mangadex
        from memanga.state import State

        config.set("mangadex.data_saver", True)
        config.set("mangadex.removed_group_ids", ["group-a"])
        config.save()
        _configure_mangadex(scraper, State(config_dir=config.config_dir))
        assert scraper.data_saver is True
        assert scraper.removed_group_ids == {"group-a"}

    def test_downloader_reads_the_choices_of_a_given_config_folder(
            self, scraper, config, tmp_path):
        from memanga.config import Config
        from memanga.downloader import _configure_mangadex
        from memanga.state import State

        library = Config(config_dir=tmp_path / "library")
        library.set("mangadex.data_saver", True)
        library.set("mangadex.removed_group_ids", ["group-b"])
        library.save()
        config.set("mangadex.data_saver", False)
        config.set("mangadex.removed_group_ids", ["group-a"])
        config.save()

        # No state: the folder given.
        _configure_mangadex(scraper, config_dir=library.config_dir)
        assert scraper.data_saver is True
        assert scraper.removed_group_ids == {"group-b"}
        # A state's folder wins over the one given.
        _configure_mangadex(scraper, State(config_dir=config.config_dir),
                            config_dir=library.config_dir)
        assert scraper.data_saver is False
        assert scraper.removed_group_ids == {"group-a"}
        # Neither: the default folder.
        _configure_mangadex(scraper, State(config_dir=library.config_dir))
        _configure_mangadex(scraper)
        assert scraper.data_saver is False
        assert scraper.removed_group_ids == {"group-a"}


NODE = "https://node1.mangadex.network"


@pytest.fixture
def no_sleep(monkeypatch):
    """Skip rate-limit and retry back-off waits."""
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)


def _ok(content=b"image bytes"):
    response = requests.Response()
    response.status_code = 200
    response._content = content
    return response


@pytest.fixture
def reports_sent_at_once(monkeypatch):
    """The report sender posts at once on the calling thread, through
    whatever ``requests.post`` the test put in place."""
    monkeypatch.setattr(_REPORTS, "submit",
                        lambda report: _Reports._send(requests.post, report))


@pytest.mark.usefixtures("reports_sent_at_once")
class TestImageReports:
    def test_success_reports_cache_bytes_and_duration(self, scraper, monkeypatch, tmp_path):
        response = requests.Response()
        response.status_code = 200
        response._content = b"image bytes"
        response.headers["X-Cache"] = "HIT from node"
        monkeypatch.setattr(scraper.session, "get", lambda *a, **k: response)
        reports = []
        monkeypatch.setattr(requests, "post", lambda url, **kwargs: reports.append((url, kwargs)))
        url = f"{NODE}/data/hash/page.png"
        path = tmp_path / "page.png"
        assert scraper.download_image(url, path)
        assert path.read_bytes() == b"image bytes"
        assert reports[0][0] == "https://api.mangadex.network/report"
        payload = reports[0][1]["json"]
        assert payload["url"] == url
        assert payload["success"] is True
        assert payload["cached"] is True
        assert payload["bytes"] == len(b"image bytes")
        assert payload["duration"] >= 0
        assert reports[0][1]["headers"]["User-Agent"] == scraper.session.headers["User-Agent"]

    def test_transport_failure_reports_zero_bytes(self, scraper, monkeypatch, tmp_path,
                                                 no_sleep):
        def fail(*a, **k):
            raise requests.ConnectionError("offline")

        monkeypatch.setattr(scraper.session, "get", fail)
        reports = []
        monkeypatch.setattr(requests, "post", lambda url, **k: reports.append(k["json"]))
        assert not scraper.download_image(
            f"{NODE}/data-saver/hash/page.jpg", tmp_path / "page.jpg")
        # Same three-attempt budget as BaseScraper._request, one report each.
        assert len(reports) == 3
        assert all(r["success"] is False for r in reports)
        assert all(r["bytes"] == 0 for r in reports)
        assert all(r["cached"] is False for r in reports)

    def test_transient_failure_then_success_keeps_retry_budget(
            self, scraper, monkeypatch, tmp_path, no_sleep):
        attempts = []

        def get(url, **kwargs):
            attempts.append(url)
            if len(attempts) < 3:
                raise requests.ConnectionError("blip")
            return _ok()

        monkeypatch.setattr(scraper.session, "get", get)
        reports = []
        monkeypatch.setattr(requests, "post", lambda url, **k: reports.append(k["json"]))
        path = tmp_path / "page.png"
        assert scraper.download_image(f"{NODE}/data/hash/page.png", path)
        assert path.read_bytes() == b"image bytes"
        assert len(attempts) == 3
        assert [r["success"] for r in reports] == [False, False, True]
        assert all(r["url"] == f"{NODE}/data/hash/page.png" for r in reports)

    def test_failing_report_service_does_not_change_retries(
            self, scraper, monkeypatch, tmp_path, no_sleep):
        attempts = []

        def get(url, **kwargs):
            attempts.append(url)
            if len(attempts) == 1:
                raise requests.Timeout("blip")
            return _ok()

        def report(url, **kwargs):
            raise requests.ConnectionError("report service down")

        monkeypatch.setattr(scraper.session, "get", get)
        monkeypatch.setattr(requests, "post", report)
        assert scraper.download_image(f"{NODE}/data/hash/page.png",
                                      tmp_path / "page.png")
        assert len(attempts) == 2

    def test_http_failure_reports_response_bytes(self, scraper, monkeypatch, tmp_path,
                                                 no_sleep):
        response = requests.Response()
        response.status_code = 503
        response._content = b"temporary error"
        response.headers["X-Cache"] = "HIT stale"
        monkeypatch.setattr(scraper.session, "get", lambda *a, **k: response)
        reports = []
        monkeypatch.setattr(requests, "post", lambda url, **k: reports.append(k["json"]))
        assert not scraper.download_image(
            f"{NODE}/data/hash/page.jpg", tmp_path / "page.jpg")
        assert len(reports) == 3
        assert reports[0]["success"] is False
        assert reports[0]["bytes"] == len(b"temporary error")
        assert reports[0]["cached"] is True

    def test_reporting_failure_does_not_change_download_result(self, scraper, monkeypatch,
                                                               tmp_path):
        response = requests.Response()
        response.status_code = 200
        response._content = b"image bytes"
        monkeypatch.setattr(scraper.session, "get", lambda *a, **k: response)

        def fail(*a, **k):
            raise requests.Timeout("report unavailable")

        monkeypatch.setattr(requests, "post", fail)
        assert scraper.download_image(
            f"{NODE}/data/hash/page.png", tmp_path / "page.png")

    def test_mangadex_org_images_are_not_reported(self, scraper, monkeypatch, tmp_path):
        response = requests.Response()
        response.status_code = 200
        # Goes through BaseScraper.download_image, which checks the body.
        response._content = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
        monkeypatch.setattr(scraper.session, "get", lambda *a, **k: response)
        reports = []
        monkeypatch.setattr(requests, "post", lambda url, **k: reports.append(k))
        assert scraper.download_image(
            "https://uploads.mangadex.org/data/hash/page.png", tmp_path / "page.png")
        assert reports == []

    def test_failed_image_retries_on_freshly_assigned_node(self, scraper, monkeypatch,
                                                           tmp_path, no_sleep):
        new_node = "https://fresh.mangadex.network"
        servers = iter([
            {"baseUrl": NODE, "chapter": {"hash": "hash", "data": ["p.png"],
                                          "dataSaver": ["p.jpg"]}},
            {"baseUrl": new_node, "chapter": {"hash": "hash", "data": ["p.png"],
                                              "dataSaver": ["p.jpg"]}},
        ])
        monkeypatch.setattr(scraper, "_get_json", lambda url, **k: next(servers))
        [page] = scraper.get_pages("https://mangadex.org/chapter/deadbeef-1234")

        fetched = []

        def get(url, **kwargs):
            fetched.append(url)
            if url.startswith(NODE):
                raise requests.ConnectionError("node down")
            response = requests.Response()
            response.status_code = 200
            response._content = b"image bytes"
            return response

        monkeypatch.setattr(scraper.session, "get", get)
        reports = []
        monkeypatch.setattr(requests, "post", lambda url, **k: reports.append(k["json"]))
        old_url = f"{NODE}/data/hash/p.png"
        new_url = f"{new_node}/data/hash/p.png"
        assert not scraper.download_image(page, tmp_path / "p.png")
        # The downloader's retry passes the original URL again.
        assert scraper.download_image(page, tmp_path / "p.png")
        assert fetched == [old_url] * 3 + [new_url]
        assert [(r["url"], r["success"]) for r in reports] == [
            (old_url, False)] * 3 + [(new_url, True)]


class _CancelInPause:
    """A cancel event that is set the moment the spacing pause waits on
    it; records the seconds asked for."""

    def __init__(self):
        self.waits = []

    def is_set(self):
        return bool(self.waits)

    def wait(self, seconds=None):
        self.waits.append(seconds)
        return True


@pytest.mark.usefixtures("reports_sent_at_once")
class TestImageCancel:
    @pytest.fixture
    def watched(self, scraper, monkeypatch):
        """No sleep, request, report or node refresh may happen; the
        spacing clock is put back afterwards."""
        import time

        calls = {"get": [], "reports": [], "refreshed": []}
        monkeypatch.setattr(time, "sleep", lambda s: pytest.fail(f"slept {s} s"))
        monkeypatch.setattr(scraper.session, "get",
                            lambda url, **k: calls["get"].append(url) or _ok())
        monkeypatch.setattr(requests, "post",
                            lambda url, **k: calls["reports"].append(k["json"]))
        monkeypatch.setattr(scraper, "_refresh_node",
                            lambda *a: calls["refreshed"].append(a))
        last = scraper._last_request
        yield calls
        scraper._last_request = last

    def test_a_cancel_before_the_call_sends_nothing(self, scraper, watched, tmp_path):
        cancel = threading.Event()
        cancel.set()
        path = tmp_path / "page.png"
        with request_scope(cancel=cancel):
            assert scraper.download_image(f"{NODE}/data/hash/page.png", path) is False
        assert watched == {"get": [], "reports": [], "refreshed": []}
        assert not path.exists()

    def test_a_cancel_in_the_spacing_pause_sends_nothing(self, scraper, watched, tmp_path):
        import time

        cancel = _CancelInPause()
        scraper._last_request = time.time()
        url = f"{NODE}/data/hash/page.png"
        with request_scope(cancel=cancel):
            assert scraper.download_image(url, tmp_path / "page.png") is False
        assert len(cancel.waits) == 1 and 0 < cancel.waits[0] <= scraper._rate_limit
        assert watched == {"get": [], "reports": [], "refreshed": []}
        # The rate lock was let go: the next page under a new scope is sent.
        scraper._last_request = 0.0
        with request_scope(cancel=threading.Event()):
            assert scraper.download_image(url, tmp_path / "page.png") is True
        assert watched["get"] == [url] and len(watched["reports"]) == 1
        assert watched["refreshed"] == []


class TestReportSender:
    """The page worker only queues its report; one daemon thread sends
    them, a full backlog drops them, a failure is only logged."""

    @pytest.fixture
    def reports(self, monkeypatch):
        fresh = _Reports()
        monkeypatch.setattr("memanga.scrapers.mangadex._REPORTS", fresh)
        return fresh

    def test_the_image_hands_its_report_over_and_posts_nothing(self, scraper, reports,
                                                               monkeypatch, tmp_path):
        started = []
        monkeypatch.setattr(reports, "_start", lambda: started.append(True))

        def no_post(*a, **k):
            pytest.fail("a report was posted on the page worker")

        monkeypatch.setattr(requests, "post", no_post)
        monkeypatch.setattr(requests.Session, "post", no_post)
        monkeypatch.setattr(scraper.session, "get", lambda *a, **k: _ok())
        url = f"{NODE}/data/hash/page.png"
        path = tmp_path / "page.png"
        assert scraper.download_image(url, path) is True
        assert path.read_bytes() == b"image bytes"
        report = reports._queue.get_nowait()
        assert (report["url"], report["success"], report["bytes"]) == (
            url, True, len(b"image bytes"))
        assert reports._queue.empty() and started == [True]

    def test_a_silent_report_service_never_holds_the_caller(self, reports, monkeypatch):
        entered, release, drained = threading.Event(), threading.Event(), threading.Event()
        sent = []

        def send(post, report):
            sent.append(report)
            entered.set()
            release.wait(5)
            if len(sent) == 2:
                drained.set()

        monkeypatch.setattr(reports, "_send", send)
        try:
            reports.submit({"n": 1})
            thread = reports._thread
            reports.submit({"n": 2})
            assert entered.wait(5)
            # The first is on the wire, the second waits; both calls returned.
            assert sent == [{"n": 1}] and list(reports._queue.queue) == [{"n": 2}]
            assert reports._thread is thread
            assert thread.daemon is True and thread.name == "mangadex-reports"
        finally:
            release.set()
        assert drained.wait(5)
        assert sent == [{"n": 1}, {"n": 2}]

    def test_a_full_backlog_drops_the_report(self, reports, monkeypatch, caplog):
        monkeypatch.setattr(reports, "_start", lambda: None)
        for n in range(64):
            reports.submit({"n": n})
        with caplog.at_level(logging.DEBUG, logger="memanga.scrapers.mangadex"):
            assert reports.submit({"n": 64}) is None
        assert reports._queue.qsize() == 64 and reports._queue.queue[-1] == {"n": 63}
        assert "MangaDex@Home report dropped" in caplog.text

    def test_a_thread_that_cannot_start_never_raises(self, reports, monkeypatch):
        def refuse():
            raise RuntimeError("can't start new thread")

        monkeypatch.setattr(reports, "_start", refuse)
        assert reports.submit({"n": 1}) is None
        assert list(reports._queue.queue) == [{"n": 1}]

    def test_send_posts_the_report_and_only_logs_a_failure(self, caplog):
        calls = []
        assert _Reports._send(lambda url, **k: calls.append((url, k)), {"n": 1}) is None
        assert calls == [(_REPORT_URL, {"json": {"n": 1},
                                        "headers": {"User-Agent": USER_AGENT},
                                        "timeout": 5})]

        def refuse(*a, **k):
            raise requests.ConnectionError("no answer")

        with caplog.at_level(logging.DEBUG, logger="memanga.scrapers.mangadex"):
            assert _Reports._send(refuse, {"n": 2}) is None
        assert "MangaDex@Home report failed: no answer" in caplog.text

    def test_a_failing_hand_over_keeps_the_image(self, scraper, reports, monkeypatch,
                                                 tmp_path):
        def fail(report):
            raise RuntimeError("no sender")

        monkeypatch.setattr(reports, "submit", fail)
        monkeypatch.setattr(scraper.session, "get", lambda *a, **k: _ok())
        path = tmp_path / "page.png"
        assert scraper.download_image(f"{NODE}/data/hash/page.png", path) is True
        assert path.read_bytes() == b"image bytes"


def test_cover_fallback_uses_versioned_api_identity(monkeypatch):
    from memanga.gui import cover_fallback

    seen = []

    def fake_get(url, **kwargs):
        seen.append(kwargs["headers"])
        response = requests.Response()
        response.status_code = 200
        response._content = b'{"data": []}'
        return response

    monkeypatch.setattr(cover_fallback.requests, "get", fake_get)
    assert cover_fallback.fetch_mangadex_cover("Example") is None
    assert seen[0]["User-Agent"] == (
        f"MeManga/{__version__} (+https://github.com/meellm/MeManga)")
    assert not any(k.lower().startswith("sec-fetch-") for k in seen[0])


def test_removal_docs_match_built_in_list():
    """The sources reference must not claim removal IDs ship while none
    do, and must show how to block a group."""
    from pathlib import Path
    from memanga.scrapers.mangadex import REMOVED_GROUP_IDS

    root = Path(__file__).resolve().parents[2]
    for doc in ("docs/reference/sources.md",):
        text = " ".join((root / doc).read_text(encoding="utf-8").split())
        assert "ship with MeManga" not in text
        assert "MeManga ships those" not in text
        if not REMOVED_GROUP_IDS:
            assert "none are built in yet" in text, doc
    reference = (root / "docs/reference/sources.md").read_text(encoding="utf-8")
    assert "memanga config --mangadex-remove-group GROUP_ID" in reference
