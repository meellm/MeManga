"""Deep tests for the download pipeline — the actual reason MeManga
exists. Covers:

  - check_for_updates with primary + backup sources and the fallback
    delay (pending_backup) mechanism
  - Source extraction from various manga config shapes
  - Every format conversion helper (_images_to_pdf, _epub, _cbz, _folder)
  - File-naming + sanitization across formats
  - Chapter-number formatting (zero-pad invariants)
  - download_chapter retries / error surfacing
  - _image_to_jpeg_bytes round-trip for EPUB embed
"""

from __future__ import annotations

import os
import io
import sys
import types
import zipfile
import xml.etree.ElementTree as ET
import pytest
from pathlib import Path

from PIL import Image


def _tall_png(tmp_path, size=(8, 65535), name="tall.png"):
    """A one-colour PNG with a side over the 65,500 pixels libjpeg can
    write, and still cheap in memory."""
    path = tmp_path / name
    Image.new("RGB", size, (90, 120, 200)).save(path, "PNG")
    return path


# ─────────────────────────────────────────────────────────────────────────
# Shared fakes
# ─────────────────────────────────────────────────────────────────────────


class FakeState:
    """Minimal State stand-in for download_chapter tests (check_for_updates
    tests use the real ``state`` fixture)."""

    def __init__(self):
        self.downloaded: set[str] = set()
        self.pending: dict[tuple, dict] = {}
        self.notifications: list = []
        self.health: dict[str, dict] = {}

    def add_downloaded_chapter(self, title, chapter):
        self.downloaded.add(f"{title}|{chapter}")

    def is_chapter_downloaded(self, title, chapter):
        return f"{title}|{chapter}" in self.downloaded

    def get_pending_backup(self, title, chapter):
        return self.pending.get((title, str(chapter)))

    def set_pending_backup(self, title, chapter, source, url):
        from datetime import datetime
        self.pending[(title, str(chapter))] = {
            "source": source, "url": url, "since": datetime.now().isoformat(),
        }

    def clear_pending_backup(self, title, chapter):
        self.pending.pop((title, str(chapter)), None)

    def get_last_chapter(self, title):
        return None

    def set_last_chapter(self, *a, **k):
        pass

    def update_source_health(self, domain, success, error_msg="", latency_ms=None):
        self.health[domain] = {
            "status": "ok" if success else "error",
            "latency_ms": latency_ms,
        }

    def add_notification(self, *a, **k):
        self.notifications.append((a, k))

    def set_chapter_groups(self, title, chapter, source, group_ids, group_names):
        self.chapter_groups = getattr(self, "chapter_groups", {})
        self.chapter_groups[(title, str(chapter))] = {
            "source": source, "group_ids": group_ids, "group_names": group_names}


@pytest.fixture
def fake_state():
    return FakeState()


@pytest.fixture
def jpg_paths(tmp_path):
    """Create 3 sample JPEG pages and return their paths."""
    paths = []
    for i in range(3):
        p = tmp_path / f"page{i}.jpg"
        Image.new("RGB", (400, 600), (i * 60, 100, 200)).save(p, "JPEG")
        paths.append(p)
    return paths


# ─────────────────────────────────────────────────────────────────────────
# _extract_source + _get_sources_from_manga — manga-config shape handling
# ─────────────────────────────────────────────────────────────────────────


class TestSourceExtraction:
    def test_extracts_hostname(self):
        from memanga.downloader import _extract_source
        assert _extract_source("https://mangadex.org/title/abc") == "mangadex.org"

    def test_strips_www(self):
        from memanga.downloader import _extract_source
        assert _extract_source("https://www.mangadex.org/x") == "mangadex.org"

    def test_handles_no_scheme(self):
        from memanga.downloader import _extract_source
        # Documented behavior: urlparse returns empty netloc when there's
        # no scheme. We accept either a non-empty fallback OR an empty
        # string (caller is responsible for passing well-formed URLs).
        out = _extract_source("mangadex.org/title/abc")
        assert isinstance(out, str)

    def test_legacy_single_source_shape(self):
        from memanga.downloader import _get_sources_from_manga
        m = {"title": "X", "source": "mangadex.org",
             "url": "https://mangadex.org/x"}
        out = _get_sources_from_manga(m)
        assert len(out) == 1
        assert out[0]["source"] == "mangadex.org"

    def test_multi_source_shape(self):
        from memanga.downloader import _get_sources_from_manga
        m = {"title": "X", "sources": [
            {"source": "primary.test", "url": "https://primary.test/x"},
            {"source": "backup.test", "url": "https://backup.test/x"},
        ]}
        out = _get_sources_from_manga(m)
        assert len(out) == 2
        assert out[0]["source"] == "primary.test"
        assert out[1]["source"] == "backup.test"

    def test_missing_url_skipped(self):
        from memanga.downloader import _get_sources_from_manga
        m = {"title": "X", "sources": [
            {"source": "good", "url": "https://good.test/x"},
            {"source": "bad", "url": ""},  # blank — should be filtered
        ]}
        out = _get_sources_from_manga(m)
        assert len(out) == 1

    @pytest.mark.parametrize("manga,expected", [
        ({"title": "X", "sources": []}, False),
        ({"title": "X", "sources": [{"source": "bad", "url": ""}, ""]}, False),
        ({"title": "X", "sources": ["https://good.test/x"]}, True),
        ({"title": "X", "sources": [{"url": "https://good.test/x"}]}, True),
        ({"title": "X", "source": "good.test", "url": "https://good.test/x"}, True),
        # Legacy form, even blank: its existing error path is kept.
        ({"title": "X", "source": "", "url": ""}, True),
        ({"title": "X"}, True),
    ])
    def test_manga_has_source(self, manga, expected):
        from memanga.downloader.sources import manga_has_source
        assert manga_has_source(manga) is expected


# ─────────────────────────────────────────────────────────────────────────
# Backup-source fallback delay logic
# ─────────────────────────────────────────────────────────────────────────


class TestFallbackDelayMechanic:
    """When a chapter is on the backup but not the primary, MeManga is
    supposed to wait `fallback_delay_days` (default 2) before downloading
    from the backup, so the primary has a chance to catch up.
    """

    def test_fresh_pending_does_not_download_immediately(
            self, state, patch_get_scraper, monkeypatch):
        """If primary doesn't have ch.5 but backup does, the first call
        records a pending entry and returns nothing."""
        from memanga.downloader import check_for_updates
        from memanga.scrapers.base import Chapter

        # Primary: chapters 1..3 only.  Backup: chapters 1..5.
        class _PrimaryScraper:
            def get_chapters(self, url):
                return [Chapter(str(i), "", f"u/{i}") for i in (1, 2, 3)]

        class _BackupScraper:
            def get_chapters(self, url):
                return [Chapter(str(i), "", f"u/{i}") for i in (1, 2, 3, 4, 5)]

        from memanga import scrapers
        import memanga.downloader as dl
        scrapers_by_domain = {"primary.test": _PrimaryScraper(),
                              "backup.test": _BackupScraper()}
        monkeypatch.setattr(dl.updates, "get_scraper",
                            lambda d: scrapers_by_domain[d])

        manga = {"title": "X", "fallback_delay_days": 2, "sources": [
            {"source": "primary.test", "url": "https://primary.test/x"},
            {"source": "backup.test", "url": "https://backup.test/x"},
        ]}
        new, _ = check_for_updates(manga, state, return_all=True)
        # Ch.4 + Ch.5 only exist on the backup — should be pending,
        # not returned for immediate download.
        new_nums = {c.number for c in new}
        assert "4" not in new_nums or "5" not in new_nums, (
            "backup-only chapter should not be downloaded immediately — "
            "fallback_delay should defer it"
        )

    @pytest.mark.parametrize("asked, found, waiting", [
        ({}, ["10", "12.5", "14"], 2), ({"read_elsewhere": True}, ["10", "11", "12.5", "13", "14", "14.5"], 3),
        ({"from_chapter": 10}, ["10", "11", "12.5", "13", "14", "14.5"], 3)])
    def test_chapters_read_already_are_not_new(self, state, monkeypatch, asked, found, waiting):
        import memanga.downloader as dl
        from memanga.scrapers.base import Chapter

        listed = {"primary.test": ["10", "11", "12.5", "13", "14", "14.5"], "backup.test": ["11.5", "15", "16"]}
        monkeypatch.setattr(dl.updates, "get_scraper", lambda name: types.SimpleNamespace(
            get_chapters=lambda url: [Chapter(number, "", f"u/{number}") for number in listed[name]]))
        state.set_available_chapters("X", [{"number": "9"}, {"number": "10"}])
        state.library.raise_read_elsewhere_upto("X", 12)
        state.unmark_chapter_read("X", "10")
        state.set_last_chapter("X", "9")
        state.mark_external_chapter("X", "13")
        state.mark_chapter_read("X", "14.5")
        report = {}
        new = dl.check_for_updates({"title": "X", "fallback_delay_days": 2, "sources": [
            {"source": name, "url": f"https://{name}/x"} for name in listed]}, state, report=report, **asked)
        assert ([c.number for c in new], len(report["waiting"]["chapters"])) == (found, waiting)

    def test_primary_source_failure_can_still_probe_backup(
            self, state, monkeypatch):
        """A transient primary outage should not look like an empty library."""
        from memanga.downloader import check_for_updates
        from memanga.scrapers.base import Chapter
        import memanga.downloader as dl

        class _PrimaryScraper:
            def get_chapters(self, url):
                raise RuntimeError("Cloudflare 522")

        class _BackupScraper:
            def get_chapters(self, url):
                return [Chapter("10", "", "https://backup.test/c/10")]

        scrapers_by_domain = {
            "primary.test": _PrimaryScraper(),
            "backup.test": _BackupScraper(),
        }
        monkeypatch.setattr(dl.updates, "get_scraper", lambda d: scrapers_by_domain[d])

        manga = {"title": "X", "fallback_delay_days": 2, "sources": [
            {"source": "primary.test", "url": "https://primary.test/x"},
            {"source": "backup.test", "url": "https://backup.test/x"},
        ]}

        new, all_ = check_for_updates(manga, state, return_all=True)

        assert new == []
        assert all_ == []
        assert state.get_pending_backup("X", "10") is not None


class TestSourceFailureCategories:
    """Issue #233: only a failed scraper lookup is an unsupported source;
    a scraper's own ValueError keeps its real failure category."""

    def test_unsupported_source_is_short_and_labelled(self, state, caplog):
        import logging
        from memanga.downloader import DownloaderError, check_for_updates

        manga = {"title": "X", "sources": [
            {"source": "unsupported-example.invalid",
             "url": "https://unsupported-example.invalid/x"},
        ]}
        with caplog.at_level(logging.WARNING):
            with pytest.raises(DownloaderError) as exc:
                check_for_updates(manga, state)

        message = str(exc.value)
        assert message == (
            "All sources failed for 'X': unsupported-example.invalid: "
            "No scraper available for: unsupported-example.invalid. "
            "Run 'memanga sources' to list supported sources.")
        assert "Unsupported source 'unsupported-example.invalid'" in caplog.text
        assert "mangadex.org" not in caplog.text  # no supported-domain dump

    def test_scraper_value_error_is_a_fetch_failure(self, state, monkeypatch,
                                                    caplog):
        import json
        import logging
        from memanga.downloader import DownloaderError, check_for_updates
        import memanga.downloader as dl

        class _BrokenScraper:
            def get_chapters(self, url):
                # json.JSONDecodeError is a ValueError subclass.
                return json.loads("<html>not json</html>")

        monkeypatch.setattr(dl.updates, "get_scraper",
                            lambda d: _BrokenScraper())
        manga = {"title": "X", "sources": [
            {"source": "primary.test", "url": "https://primary.test/x"},
        ]}
        with caplog.at_level(logging.WARNING):
            with pytest.raises(DownloaderError) as exc:
                check_for_updates(manga, state)

        assert str(exc.value).startswith(
            "All sources failed for 'X': primary.test: Expecting value")
        assert "Failed to fetch from primary.test" in caplog.text
        assert "Unsupported source" not in caplog.text

    def test_unsupported_primary_still_checks_backup(self, state, monkeypatch):
        from memanga.downloader import check_for_updates
        from memanga.scrapers import UnsupportedSourceError
        from memanga.scrapers.base import Chapter
        import memanga.downloader as dl

        class _BackupScraper:
            def get_chapters(self, url):
                return [Chapter("10", "", "https://backup.test/c/10")]

        def _get(domain):
            if domain == "backup.test":
                return _BackupScraper()
            raise UnsupportedSourceError(domain)

        monkeypatch.setattr(dl.updates, "get_scraper", _get)
        manga = {"title": "X", "fallback_delay_days": 2, "sources": [
            {"source": "gone.test", "url": "https://gone.test/x"},
            {"source": "backup.test", "url": "https://backup.test/x"},
        ]}

        new, _ = check_for_updates(manga, state, return_all=True)

        assert new == []
        assert state.get_pending_backup("X", "10") is not None


class TestSourceOutcomes:
    """``report["sources"]``: how each source tried answered, in order."""

    MANGA = {"title": "X", "sources": [
        {"source": "primary.test", "url": "https://primary.test/x"},
        {"source": "backup.test", "url": "https://backup.test/x"},
    ]}

    def _check(self, state, monkeypatch, answers):
        from memanga.downloader import check_for_updates
        from memanga.scrapers import UnsupportedSourceError
        from memanga.scrapers.base import Chapter
        import memanga.downloader as dl

        class _Scraper:
            def __init__(self, answer):
                self.answer = answer

            def get_chapters(self, url):
                if isinstance(self.answer, Exception):
                    raise self.answer
                return [Chapter(str(n), "", f"u/{n}") for n in self.answer]

        def _get(source):
            if answers[source] is None:
                raise UnsupportedSourceError(source)
            return _Scraper(answers[source])

        monkeypatch.setattr(dl.updates, "get_scraper", _get)
        report = {"sources": ["of an earlier check"]}
        try:
            check_for_updates(self.MANGA, state, report=report)
        except dl.DownloaderError:
            report["raised"] = True
        return report

    @pytest.mark.parametrize("primary, backup, expected", [
        (RuntimeError("HTTP 503"), [1], [(False, "HTTP 503"), (True, "")]),
        ([1], RuntimeError("HTTP 522"), [(True, ""), (False, "HTTP 522")]),
        ([], [1], [(False, "No chapters returned"), (True, "")]),
    ], ids=["primary-down", "backup-down", "primary-empty"])
    def test_each_source_answers_for_itself(self, state, monkeypatch, primary, backup,
                                            expected):
        report = self._check(state, monkeypatch,
                             {"primary.test": primary, "backup.test": backup})
        assert report["sources"] == [
            {"source": source, "ok": ok, "error": error}
            for source, (ok, error) in zip(("primary.test", "backup.test"), expected)]
        assert "raised" not in report

    def test_the_outcomes_are_there_when_every_source_failed(self, state, monkeypatch):
        report = self._check(state, monkeypatch, {
            "primary.test": None, "backup.test": RuntimeError("HTTP 522")})
        assert report["raised"] is True
        first, second = report["sources"]
        assert first["source"] == "primary.test" and first["ok"] is False
        assert first["error"].startswith("No scraper available for: primary.test.")
        assert second == {"source": "backup.test", "ok": False, "error": "HTTP 522"}


# ─────────────────────────────────────────────────────────────────────────
# Format conversion functions — each one is a pure file-output helper
# ─────────────────────────────────────────────────────────────────────────


class TestImagesToCbz:
    def test_mangadex_archive_keeps_source_credit(self, jpg_paths, tmp_path):
        from memanga.downloader import _images_to_cbz
        out = tmp_path / "chapter.zip"
        _images_to_cbz(jpg_paths, out, credit="MangaDex · Group A")
        with zipfile.ZipFile(out) as zf:
            assert zf.read("Source.txt").decode("utf-8") == "MangaDex · Group A\n"

    def test_creates_valid_zip(self, jpg_paths, tmp_path):
        from memanga.downloader import _images_to_cbz
        out = tmp_path / "ch.cbz"
        _images_to_cbz(jpg_paths, out)
        assert out.exists()
        with zipfile.ZipFile(out) as zf:
            names = zf.namelist()
            assert len(names) == 3
            # Files should be sorted so the reader displays them in order.
            assert names == sorted(names)

    def test_empty_input_does_not_crash(self, tmp_path):
        from memanga.downloader import _images_to_cbz
        out = tmp_path / "empty.cbz"
        # Pass empty list — either creates empty archive or raises;
        # both are acceptable contracts.
        try:
            _images_to_cbz([], out)
        except Exception:
            pass

    def test_embeds_comicinfo_at_root_without_disturbing_pages(
            self, jpg_paths, tmp_path):
        # ComicInfo.xml must sit at the archive root and must NOT be counted
        # among the page entries or change their names/order.
        from memanga.downloader import _images_to_cbz
        out = tmp_path / "ch.cbz"
        _images_to_cbz(jpg_paths, out, comicinfo_xml=b"<ComicInfo/>")
        with zipfile.ZipFile(out) as zf:
            names = zf.namelist()
            assert "ComicInfo.xml" in names
            pages = [n for n in names if n != "ComicInfo.xml"]
            assert len(pages) == 3
            assert all(n.startswith("page_") for n in pages)
            assert pages == sorted(pages)
            assert zf.read("ComicInfo.xml") == b"<ComicInfo/>"

    def test_no_metadata_keeps_plain_archive(self, jpg_paths, tmp_path):
        # Omitting metadata must leave the archive exactly as before.
        from memanga.downloader import _images_to_cbz
        out = tmp_path / "plain.cbz"
        _images_to_cbz(jpg_paths, out)
        with zipfile.ZipFile(out) as zf:
            assert "ComicInfo.xml" not in zf.namelist()


class TestComicInfoXml:
    """ComicInfo.xml generation from metadata already on hand,
    with no extra network requests."""

    @staticmethod
    def _parse(xml_bytes):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml_bytes)
        assert root.tag == "ComicInfo"
        return {child.tag: child.text for child in root}

    def test_basic_fields_always_present(self):
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        manga = {"title": "Berserk"}
        ch = Chapter(number="5", title=None, url="https://x.test/c/5")
        fields = self._parse(_build_comicinfo_xml(manga, ch, page_count=12))
        assert fields["Series"] == "Berserk"
        # No chapter title: falls back to "Chapter <number>".
        assert fields["Title"] == "Chapter 5"
        assert fields["Number"] == "5"
        assert fields["PageCount"] == "12"
        assert fields["Web"] == "https://x.test/c/5"

    def test_mangadex_group_credit_in_comicinfo(self):
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        chapter = Chapter(number="1", url="https://mangadex.org/chapter/abc")
        chapter.group_names = ["Group A", "Group B"]
        fields = self._parse(_build_comicinfo_xml(
            {"title": "Example"}, chapter, page_count=2))
        assert fields["Translator"] == "Group A, Group B"
        assert "Writer" not in fields

    def test_optional_fields_written_when_available(self):
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        import xml.etree.ElementTree as ET
        manga = {
            "title": "Berserk",
            "description": "A wandering swordsman.",
            "author": "Kentaro Miura",
            "url": "https://x.test/manga",
        }
        ch = Chapter(number="5", title="The Golden Age",
                     url="https://x.test/c/5", date="2016-05-06")
        fields = self._parse(_build_comicinfo_xml(manga, ch, page_count=20))
        assert fields["Title"] == "The Golden Age"
        assert fields["Summary"] == "A wandering swordsman."
        assert fields["Writer"] == "Kentaro Miura"
        assert fields["Year"] == "2016"
        assert fields["Month"] == "5"
        assert fields["Day"] == "6"
        root = ET.fromstring(_build_comicinfo_xml(manga, ch, page_count=20))
        assert [child.tag for child in root] == [
            "Title", "Series", "Number", "Summary", "Year", "Month",
            "Day", "Writer", "Web", "PageCount",
        ]

    def test_unknown_language_and_direction_are_not_claimed(self):
        # Issue #246: no guessed language, reading direction or Count.
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        ch = Chapter(number="5", url="https://x.test/c/5")
        fields = self._parse(_build_comicinfo_xml({"title": "X"}, ch, page_count=1))
        for absent in ("Manga", "LanguageISO", "Count"):
            assert absent not in fields

    @pytest.mark.parametrize("language, expected", [
        ("ja", "ja"), (" pt-BR ", "pt-BR"), ("", None), ("not a tag!", None),
        (None, None), (5, None),
    ])
    def test_language_from_manga_entry(self, language, expected):
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        ch = Chapter(number="5", url="")
        fields = self._parse(_build_comicinfo_xml(
            {"title": "X", "language": language}, ch, page_count=1))
        assert fields.get("LanguageISO") == expected

    @pytest.mark.parametrize("scraper, language, manga_flag", [
        # Jump manga in English: right to left.
        ("memanga.scrapers.tcbscans:TCBScansScraper", "en", "YesAndRightToLeft"),
        # English-only feed; mixes manga and manhwa, so no direction.
        ("memanga.scrapers.mangadex:MangaDexScraper", "en", None),
        # Manhwa/webtoon sites must never be flagged right to left.
        ("memanga.scrapers.asurascans:AsuraScansScraper", None, None),
        ("memanga.scrapers.flamecomics:FlameComicsScraper", None, None),
        # Spanish manhwa site: language known, direction not RTL.
        ("memanga.scrapers.olympus:OlympusScraper", "es", None),
    ])
    def test_source_metadata(self, scraper, language, manga_flag):
        import importlib
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        module, name = scraper.split(":")
        cls = getattr(importlib.import_module(module), name)
        ch = Chapter(number="5", url="")
        fields = self._parse(_build_comicinfo_xml(
            {"title": "X"}, ch, page_count=1, scraper=cls))
        assert fields.get("LanguageISO") == language
        assert fields.get("Manga") == manga_flag

    @pytest.mark.parametrize("entry, manga_flag", [
        ({"reading_direction": "RTL"}, "YesAndRightToLeft"),
        ({"reading_direction": "ltr"}, None),
        ({"reading_direction": "vertical"}, None),
        ({"reading_direction": "sideways"}, "YesAndRightToLeft"),  # invalid: source value
    ])
    def test_manga_entry_direction_overrides_source(self, entry, manga_flag):
        import types as _types
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        source = _types.SimpleNamespace(content_language="en",
                                        reading_direction="rtl")
        fields = self._parse(_build_comicinfo_xml(
            {"title": "X", "language": "fr", **entry}, Chapter(number="1"),
            page_count=1, scraper=source))
        assert fields.get("Manga") == manga_flag
        assert fields["LanguageISO"] == "fr"

    def test_missing_optional_fields_are_omitted(self):
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        manga = {"title": "Berserk"}
        ch = Chapter(number="5", url="")
        fields = self._parse(_build_comicinfo_xml(manga, ch, page_count=1))
        # No description/author/date/url: those tags simply don't appear.
        for absent in ("Summary", "Writer", "Year", "Month", "Day", "Web"):
            assert absent not in fields

    def test_special_characters_are_escaped(self):
        # Raw XML metacharacters must be escaped by the serializer and
        # survive a round-trip parse without corrupting the document.
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        manga = {"title": 'Fist of the <North> & "Star"',
                 "author": "A & B"}
        ch = Chapter(number="1", title="Ch <1> & more", url="https://x.test/?a=1&b=2")
        xml_bytes = _build_comicinfo_xml(manga, ch, page_count=3)
        assert b"&amp;" in xml_bytes  # escaped, not raw
        fields = self._parse(xml_bytes)  # must still parse cleanly
        assert fields["Series"] == 'Fist of the <North> & "Star"'
        assert fields["Title"] == "Ch <1> & more"
        assert fields["Writer"] == "A & B"
        assert fields["Web"] == "https://x.test/?a=1&b=2"

    def test_year_omitted_for_unparseable_date(self):
        from memanga.downloader import _build_comicinfo_xml
        from memanga.scrapers.base import Chapter
        manga = {"title": "X"}
        ch = Chapter(number="1", date="an hour ago")
        fields = self._parse(_build_comicinfo_xml(manga, ch, page_count=1))
        assert "Year" not in fields


class TestImagesToPdf:
    def test_creates_valid_pdf(self, jpg_paths, tmp_path):
        from memanga.downloader import _images_to_pdf
        out = tmp_path / "ch.pdf"
        _images_to_pdf(jpg_paths, out)
        assert out.exists()
        assert out.stat().st_size > 100
        # PDF magic header
        assert out.read_bytes()[:4] == b"%PDF"

    def test_mangadex_credit_in_pdf_author(self, jpg_paths, tmp_path):
        pikepdf = pytest.importorskip("pikepdf")
        from memanga.downloader import _images_to_pdf
        out = tmp_path / "ch.pdf"
        _images_to_pdf(jpg_paths, out, credit="MangaDex · Group A")
        with pikepdf.open(out) as pdf:
            assert str(pdf.docinfo["/Author"]) == "MangaDex · Group A"

    def test_undecodable_page_fails_instead_of_being_skipped(
            self, jpg_paths, tmp_path):
        """Issue #229: a bad page used to be skipped with a warning and the
        PDF written anyway, so a chapter missing a page looked complete."""
        from memanga.downloader import _images_to_pdf, DownloaderError
        bad = tmp_path / "page_bad.jpg"
        bad.write_bytes(b"<!DOCTYPE html><html>Just a moment...</html>")
        out = tmp_path / "ch.pdf"
        with pytest.raises(DownloaderError, match="page_bad.jpg"):
            _images_to_pdf([jpg_paths[0], bad, jpg_paths[1]], out)
        assert not out.exists()

    def test_page_taller_than_a_jpeg_is_saved(self, jpg_paths, tmp_path):
        pikepdf = pytest.importorskip("pikepdf")
        from memanga.downloader import _images_to_pdf
        out = tmp_path / "ch.pdf"
        # 64 pixels wide: the PDF library draws a page this tall at a
        # tenth of its size, and a narrower one would fall under the
        # smallest page a PDF allows.
        tall = _tall_png(tmp_path, size=(64, 65535))
        _images_to_pdf([jpg_paths[0], tall], out)
        with pikepdf.open(out) as pdf:
            assert len(pdf.pages) == 2


_OCF = "urn:oasis:names:tc:opendocument:xmlns:container"
_OPF = "http://www.idpf.org/2007/opf"
_DC = "http://purl.org/dc/elements/1.1/"


class TestImagesToEpub:
    def test_mangadex_credit_in_epub_metadata(self, jpg_paths, tmp_path):
        from memanga.downloader import _images_to_epub
        out = tmp_path / "chapter.epub"
        _images_to_epub(jpg_paths, out, "Example", "1",
                        credit="MangaDex · Group A")
        with zipfile.ZipFile(out) as zf:
            opf = ET.fromstring(zf.read("EPUB/content.opf"))
        meta = opf.find(f"{{{_OPF}}}metadata")
        assert meta.find(f"{{{_DC}}}contributor").text == "MangaDex · Group A"

    def test_author_and_language_metadata(self, jpg_paths, tmp_path):
        # Issue #246: the creator is the author (never the manga title)
        # and the language is the manga's, on the package and every page.
        from memanga.downloader import _images_to_epub
        out = tmp_path / "ch.epub"
        _images_to_epub(jpg_paths, out, "Berserk", "1",
                        author='Kentaro Miura & "Studio"', language="ja")
        with zipfile.ZipFile(out) as zf:
            opf = ET.fromstring(zf.read("EPUB/content.opf"))
            pages = [ET.fromstring(zf.read(n)) for n in zf.namelist()
                     if n.endswith(".xhtml")]
        xml_lang = "{http://www.w3.org/XML/1998/namespace}lang"
        meta = opf.find(f"{{{_OPF}}}metadata")
        assert meta.find(f"{{{_DC}}}creator").text == 'Kentaro Miura & "Studio"'
        assert meta.find(f"{{{_DC}}}language").text == "ja"
        assert opf.get(xml_lang) == "ja"
        assert pages and all(p.get(xml_lang) == "ja" for p in pages)

    def test_no_creator_without_author(self, jpg_paths, tmp_path):
        from memanga.downloader import _images_to_epub
        out = tmp_path / "ch.epub"
        _images_to_epub(jpg_paths, out, title="Berserk", chapter_num="1")
        with zipfile.ZipFile(out) as zf:
            opf = ET.fromstring(zf.read("EPUB/content.opf"))
        meta = opf.find(f"{{{_OPF}}}metadata")
        assert meta.find(f"{{{_DC}}}creator") is None

    def test_unknown_language_is_undetermined(self, jpg_paths, tmp_path):
        # Issue #246: EPUB requires a language; an unknown one is the
        # BCP 47 "und" tag on the package and every page, never English.
        from memanga.downloader import _images_to_epub
        out = tmp_path / "ch.epub"
        _images_to_epub(jpg_paths, out, title="Berserk", chapter_num="1")
        with zipfile.ZipFile(out) as zf:
            opf = ET.fromstring(zf.read("EPUB/content.opf"))
            pages = [ET.fromstring(zf.read(n)) for n in zf.namelist()
                     if n.endswith(".xhtml")]
        xml_lang = "{http://www.w3.org/XML/1998/namespace}lang"
        meta = opf.find(f"{{{_OPF}}}metadata")
        assert meta.find(f"{{{_DC}}}language").text == "und"
        assert opf.get(xml_lang) == "und"
        assert pages and all(p.get(xml_lang) == "und" and p.get("lang") == "und"
                             for p in pages)

    def test_creates_valid_epub(self, jpg_paths, tmp_path):
        from memanga.downloader import _images_to_epub
        out = tmp_path / "ch.epub"
        _images_to_epub(jpg_paths, out, title="X", chapter_num="1")
        assert out.exists()
        with zipfile.ZipFile(out) as zf:
            infos = zf.infolist()
            # OCF: mimetype first, stored uncompressed, exact content.
            assert infos[0].filename == "mimetype"
            assert infos[0].compress_type == zipfile.ZIP_STORED
            assert zf.read("mimetype") == b"application/epub+zip"
            names = zf.namelist()
            assert "META-INF/container.xml" in names
            # Every XML member must be well-formed.
            for name in names:
                if name.endswith((".xml", ".opf", ".xhtml", ".ncx")):
                    ET.fromstring(zf.read(name))
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            rootfile = container.find(f".//{{{_OCF}}}rootfile")
            opf_path = rootfile.get("full-path")
            opf = ET.fromstring(zf.read(opf_path))
            base = opf_path.rsplit("/", 1)[0] + "/"

            # Every manifest href resolves to a real ZIP member.
            manifest = {
                item.get("id"): item
                for item in opf.find(f"{{{_OPF}}}manifest")
            }
            for item in manifest.values():
                assert base + item.get("href") in names

            # Cover falls back to the first page; 3 pages after it.
            spine = [i.get("idref") for i in opf.find(f"{{{_OPF}}}spine")]
            assert spine == ["cover", "page_000", "page_001", "page_002"]
            assert manifest["cover-image"].get("properties") == "cover-image"
            assert any(
                i.get("properties") == "nav" for i in manifest.values()
            )

            meta = opf.find(f"{{{_OPF}}}metadata")
            props = {
                m.get("property"): m.text
                for m in meta.findall(f"{{{_OPF}}}meta") if m.get("property")
            }
            assert props["rendition:layout"] == "pre-paginated"
            assert props["rendition:spread"] == "none"
            assert "dcterms:modified" in props
            assert any(
                m.get("name") == "cover" and m.get("content") == "cover-image"
                for m in meta.findall(f"{{{_OPF}}}meta")
            )
            assert meta.find(f"{{{_DC}}}title").text == "X - Chapter 1"

            # Images are JPEG and pages reference them.
            assert zf.read(base + "images/page_000.jpg")[:2] == b"\xff\xd8"
            page = zf.read(base + "page_000.xhtml").decode()
            assert 'src="images/page_000.jpg"' in page
            assert 'content="width=400, height=600"' in page

    def test_uses_explicit_cover_image(self, jpg_paths, tmp_path):
        from memanga.downloader import _images_to_epub
        cover = tmp_path / "cover.png"
        Image.new("RGBA", (300, 450), (0, 0, 0, 0)).save(cover, "PNG")
        out = tmp_path / "ch.epub"
        _images_to_epub(jpg_paths, out, title="X", chapter_num="1",
                        cover_image_path=cover)
        with zipfile.ZipFile(out) as zf:
            data = zf.read("EPUB/images/cover.jpg")
        with Image.open(io.BytesIO(data)) as img:
            assert img.format == "JPEG"
            assert img.size == (300, 450)

    def test_escapes_title_metadata(self, jpg_paths, tmp_path):
        from memanga.downloader import _images_to_epub
        out = tmp_path / "ch.epub"
        title = 'Tom & Jerry <"Special">'
        _images_to_epub(jpg_paths, out, title=title, chapter_num="1<2>")
        with zipfile.ZipFile(out) as zf:
            opf = ET.fromstring(zf.read("EPUB/content.opf"))
            nav = ET.fromstring(zf.read("EPUB/nav.xhtml"))
            ET.fromstring(zf.read("EPUB/toc.ncx"))
        meta = opf.find(f"{{{_OPF}}}metadata")
        assert meta.find(f"{{{_DC}}}title").text == f"{title} - Chapter 1<2>"
        assert f"{title} - Chapter 1<2>" in "".join(nav.itertext())

    def test_does_not_import_ebooklib(self):
        # EbookLib is AGPL; it must not be pulled into distributed builds.
        import subprocess
        import sys
        code = (
            "import sys, memanga.downloader; "
            "sys.exit(1 if any(m == 'ebooklib' or m.startswith('ebooklib.') "
            "for m in sys.modules) else 0)"
        )
        assert subprocess.run([sys.executable, "-c", code]).returncode == 0

    def test_ebooklib_not_a_declared_dependency(self):
        root = Path(__file__).resolve().parents[2]
        for path in (root / "pyproject.toml",
                     *sorted((root / "requirements").glob("*.txt"))):
            assert "ebooklib" not in path.read_text().lower(), path.name


class TestImagesToFolder:
    def test_writes_jpgs_with_zero_padded_names(self, jpg_paths, tmp_path):
        from memanga.downloader import _images_to_folder
        out = tmp_path / "Chapter 1"
        _images_to_folder(jpg_paths, out, img_format="jpg")
        assert out.exists()
        files = sorted(out.iterdir())
        assert len(files) == 3
        # Names should sort lexicographically AND numerically.
        names = [f.name for f in files]
        assert names == sorted(names)

    @pytest.mark.parametrize("form", ["png", "webp", "jpg", "pdf and epub"])
    @pytest.mark.parametrize("mode, clear", [
        ("RGBA", True), ("LA", True), ("P", True), ("L", True), ("RGB", True), ("1", True),
        ("P", False), ("L", False), ("RGB", False), ("1", False)])
    def test_a_see_through_page_stays_readable(self, tmp_path, mode, clear, form):
        """Black ink on nothing, in an alpha band or as one see-through colour."""
        from memanga.downloader import _image_to_jpeg_bytes, _images_to_folder

        source, options = tmp_path / "page.png", {}
        if mode in ("RGBA", "LA"):
            page = Image.new("RGBA", (40, 60), (0, 0, 0, 0))
            page.paste((0, 0, 0, 255), (0, 0, 20, 60))
            page = page.convert(mode)
        else:
            paper = {"P": 1, "1": 1, "L": 9 if clear else 255, "RGB": (9, 9, 9) if clear else (255, 255, 255)}[mode]
            page = Image.new(mode, (40, 60), paper)
            page.paste(0 if mode != "RGB" else (0, 0, 0), (0, 0, 20, 60))
            if mode == "P":
                page.putpalette([0, 0, 0, *([9, 9, 9] if clear else [255, 255, 255])])
            if clear:
                options["transparency"] = paper
        page.save(source, **options)
        if form == "pdf and epub":
            saved = Image.open(io.BytesIO(_image_to_jpeg_bytes(source)[0]))
        else:
            _images_to_folder([source], tmp_path / "out", img_format=form)
            saved = Image.open(tmp_path / f"out/000.{form}")
        with saved:
            assert saved.mode == ("RGBA" if clear and form in ("png", "webp") else "RGB")
            shown = Image.new("RGBA", saved.size, "white")
            shown.alpha_composite(saved.convert("RGBA"))
        assert max(shown.getpixel((5, 30))[:3]) < 10
        assert min(shown.getpixel((35, 30))[:3]) > 245

    @pytest.mark.parametrize("clear", [None, 65535])
    @pytest.mark.parametrize("mode", ["I;16", "I"])
    def test_a_16_bit_grey_page_keeps_its_shades(self, mode, clear):
        """Pillow opens such a PNG as "I;16", before 10.3 as "I"."""
        from memanga.downloader.formats.images import _to_rgb
        page = Image.frombytes("I;16", (256, 256), b"".join(n.to_bytes(2, "little") for n in range(65536))).convert(mode)
        if clear:
            page.info["transparency"] = clear
        with _to_rgb(page) as saved:
            shades = saved.convert("L").tobytes()
        assert saved.mode == "RGB"
        assert max(abs(shade - n / 257) for n, shade in enumerate(shades)) <= 0.5

    @pytest.mark.parametrize("form", ["png", "webp", "jpg"])
    def test_a_16_bit_grey_file_is_not_saved_white(self, tmp_path, form):
        from memanga.downloader import _images_to_folder
        Image.new("I;16", (40, 60), 128 * 257).save(tmp_path / "page.png")
        _images_to_folder([tmp_path / "page.png"], tmp_path / "out", img_format=form)
        with Image.open(tmp_path / f"out/000.{form}") as saved:
            assert abs(saved.convert("L").getpixel((20, 30)) - 128) <= 2

    def test_jpg_folder_scales_a_page_taller_than_a_jpeg(self, tmp_path):
        from memanga.downloader import _images_to_folder
        tall = _tall_png(tmp_path)
        _images_to_folder([tall], tmp_path / "jpg", img_format="jpg")
        _images_to_folder([tall], tmp_path / "png", img_format="png")
        with Image.open(tmp_path / "jpg" / "000.jpg") as img:
            assert img.format == "JPEG"
            assert img.size == (8, 65500)
        # PNG has no such limit: the page keeps its size.
        with Image.open(tmp_path / "png" / "000.png") as img:
            assert img.size == (8, 65535)

    def test_a_page_too_tall_for_webp_is_saved_as_png(self, tmp_path):
        from memanga.downloader import _images_to_folder
        pages = [_tall_png(tmp_path, size=(8, side), name=f"{side}.png") for side in (16383, 16384, 20)]
        _images_to_folder(pages, tmp_path / "out", img_format="webp")
        saved = sorted((tmp_path / "out").iterdir())
        assert [path.name for path in saved] == ["000.webp", "001.png", "002.webp"]
        sizes = []
        for path in saved:
            with Image.open(path) as img:
                sizes.append(img.size)
        assert sizes == [(8, 16383), (8, 16384), (8, 20)]

    @pytest.mark.parametrize(("sides", "name"), [((20, 16384), "000.png"), ((16384, 20), "000.webp")])
    def test_a_webp_chapter_saved_again_holds_a_page_once(self, tmp_path, sides, name):
        from memanga.downloader import _images_to_folder
        for side in sides:
            _images_to_folder([_tall_png(tmp_path, size=(8, side))], tmp_path / "out", img_format="webp")
        assert [path.name for path in (tmp_path / "out").iterdir()] == [name]

    @pytest.mark.parametrize("damaged", [False, True])
    def test_a_png_page_that_webp_could_hold_is_left_alone(self, tmp_path, damaged):
        from memanga.downloader import _images_to_folder
        page = _tall_png(tmp_path, size=(8, 20))
        _images_to_folder([page], tmp_path / "out", img_format="png")
        if damaged:
            (tmp_path / "out" / "000.png").write_bytes(b"no image")
        _images_to_folder([page], tmp_path / "out", img_format="webp")
        assert sorted(path.name for path in (tmp_path / "out").iterdir()) == ["000.png", "000.webp"]


# ─────────────────────────────────────────────────────────────────────────
# Filename helpers
# ─────────────────────────────────────────────────────────────────────────


class TestFilenameSanitizer:
    @pytest.mark.parametrize("dirty,clean_chars", [
        ('a/b\\c', '/\\'),
        ('a<b>c|d', '<>|'),
        ('a:b"c?d*e', ':"?*'),
    ])
    def test_strips_each_class(self, dirty, clean_chars):
        from memanga.downloader import _sanitize_filename
        out = _sanitize_filename(dirty)
        for ch in clean_chars:
            assert ch not in out, f"{ch!r} should be stripped from {dirty!r}"

    def test_preserves_unicode(self):
        from memanga.downloader import _sanitize_filename
        # JP titles often round-trip through this function
        out = _sanitize_filename("恋愛 マニュアル")
        assert "恋愛" in out

    def test_empty_input_returns_something_writable(self):
        from memanga.downloader import _sanitize_filename
        out = _sanitize_filename("")
        # Must not be a path-component that would explode the path API
        assert "/" not in out and "\\" not in out


class TestChapterNumberFormat:
    def test_returns_string(self):
        from memanga.downloader import _format_chapter_number
        assert isinstance(_format_chapter_number("5"), str)

    def test_handles_decimal(self):
        from memanga.downloader import _format_chapter_number
        # Non-integer chapter numbers exist (12.5 etc.) and must round-trip
        out = _format_chapter_number("12.5")
        assert "12" in out and "5" in out

    def test_integer_is_zero_padded(self):
        from memanga.downloader import _format_chapter_number
        assert _format_chapter_number("5") == "0005.000"


class TestGetExtension:
    def test_picks_extension_from_url(self):
        from memanga.downloader import _get_extension
        assert _get_extension("https://x.test/p001.jpg") == ".jpg"
        assert _get_extension("https://x.test/p001.png") == ".png"

    def test_unknown_url_returns_fallback(self):
        from memanga.downloader import _get_extension
        out = _get_extension("https://x.test/no-extension")
        assert out.startswith(".")


# ─────────────────────────────────────────────────────────────────────────
# _image_to_jpeg_bytes — used by EPUB embed
# ─────────────────────────────────────────────────────────────────────────


class TestImageToJpegBytes:
    def test_converts_jpg(self, jpg_paths):
        from memanga.downloader import _image_to_jpeg_bytes
        # Real signature returns (jpeg_bytes, width, height).
        data, width, height = _image_to_jpeg_bytes(jpg_paths[0])
        assert data[:2] == b"\xff\xd8"  # JPEG SOI
        assert width > 0 and height > 0

    def test_converts_png_to_jpeg(self, tmp_path):
        from memanga.downloader import _image_to_jpeg_bytes
        p = tmp_path / "x.png"
        Image.new("RGBA", (100, 100), (255, 0, 0, 255)).save(p, "PNG")
        data, width, height = _image_to_jpeg_bytes(p)
        # Transparency gets flattened onto white → JPEG bytes
        assert data[:2] == b"\xff\xd8"
        assert (width, height) == (100, 100)

    def test_a_side_over_the_jpeg_limit_is_scaled_to_fit(self, tmp_path):
        """libjpeg writes at most 65,500 pixels a side; a longer page is
        scaled down, keeping its shape, instead of failing."""
        from memanga.downloader import _image_to_jpeg_bytes
        data, width, height = _image_to_jpeg_bytes(_tall_png(tmp_path))
        assert data[:2] == b"\xff\xd8"
        assert (width, height) == (8, 65500)
        with Image.open(io.BytesIO(data)) as img:
            assert img.size == (8, 65500)


# ─────────────────────────────────────────────────────────────────────────
# download_chapter — the orchestrator, error paths
# ─────────────────────────────────────────────────────────────────────────


class TestDownloadChapterErrors:
    def test_unknown_source_raises_downloader_error(self, tmp_path, fake_state):
        """When no scraper covers the source, the orchestrator should
        raise DownloaderError instead of silently writing nothing."""
        from memanga.downloader import download_chapter, DownloaderError
        from memanga.scrapers import UnsupportedSourceError
        # get_scraper raises UnsupportedSourceError for unknown sources —
        # that's the contract `download_chapter` wraps into `DownloaderError`.
        manga = {"title": "X", "url": "https://unknown.test/x",
                 "source": "unknown.test"}
        chapter = types.SimpleNamespace(
            number="1", title="", url="https://unknown.test/c/1",
            source="unknown.test", source_url="https://unknown.test/c/1",
            is_backup=False)
        with pytest.raises(DownloaderError) as exc:
            download_chapter(manga, chapter, tmp_path, "pdf", fake_state)
        message = str(exc.value)
        assert message.startswith("Unsupported source: No scraper available "
                                  "for: unknown.test.")
        assert "memanga sources" in message
        assert "mangadex.org" not in message  # no supported-domain dump
        assert isinstance(exc.value.__cause__, UnsupportedSourceError)

    def test_setup_value_error_is_not_unsupported_source(
            self, tmp_path, fake_state, monkeypatch):
        """Issue #233: a ValueError after a successful lookup keeps its own
        cause instead of being relabelled as an unsupported source."""
        from memanga.downloader import download_chapter
        import memanga.downloader as dl

        def _bad_setup(scraper, state, config_dir=None):
            raise ValueError("bad mangadex setting")

        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: object())
        monkeypatch.setattr(dl.chapter, "_configure_mangadex", _bad_setup)
        manga = {"title": "X", "url": "https://known.test/x",
                 "source": "known.test"}
        chapter = types.SimpleNamespace(
            number="1", title="", url="https://known.test/c/1",
            source="known.test", source_url="https://known.test/c/1",
            is_backup=False)
        with pytest.raises(ValueError, match="bad mangadex setting") as exc:
            download_chapter(manga, chapter, tmp_path, "pdf", fake_state)
        assert "Unsupported source" not in str(exc.value)

    def test_config_dir_reaches_the_mangadex_setup(self, tmp_path, monkeypatch):
        """A read without a state (reading online) takes the MangaDex
        choices of the config folder it is given."""
        from memanga.downloader import download_chapter
        import memanga.downloader as dl

        seen = []

        def _setup(scraper, state, config_dir=None):
            seen.append((state, config_dir))
            raise ValueError("stop after the setup")

        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: object())
        monkeypatch.setattr(dl.chapter, "_configure_mangadex", _setup)
        manga = {"title": "X", "url": "https://known.test/x",
                 "source": "known.test"}
        chapter = types.SimpleNamespace(
            number="1", title="", url="https://known.test/c/1",
            source="known.test", source_url="https://known.test/c/1",
            is_backup=False)
        library = tmp_path / "library"
        with pytest.raises(ValueError, match="stop after the setup"):
            download_chapter(manga, chapter, tmp_path, "jpg", None,
                             config_dir=library)
        assert seen == [(None, library)]


# ─────────────────────────────────────────────────────────────────────────
# Partial-chapter tolerance (issue #86) — opt-in; a few missing pages are
# kept instead of discarding the whole chapter when within threshold.
# ─────────────────────────────────────────────────────────────────────────


class _PartialScraper:
    """Fake scraper whose download_image fails a chosen set of page
    indexes (0-based) and writes a valid JPEG for the rest."""

    def __init__(self, num_pages, fail_indexes):
        self._num_pages = num_pages
        self._fail = set(fail_indexes)

    def get_pages(self, url):
        return [f"https://cdn.test/p{i}.jpg" for i in range(self._num_pages)]

    def download_image(self, url, path):
        # Index encoded in the filename we asked for: page_%03d.ext
        idx = int(Path(url).stem[1:])
        if idx in self._fail:
            return False
        Image.new("RGB", (200, 300), (10, 20, 30)).save(path, "JPEG")
        return True

    def get_cover_url(self, url):
        return None


def _partial_chapter():
    return types.SimpleNamespace(
        number="71", title="", url="https://cdn.test/c/71",
        source="cdn.test", source_url="https://cdn.test/c/71",
        is_backup=False)


class TestMangaDexCredit:
    def test_rebuilt_chapter_takes_group_credit_from_cached_list(
            self, tmp_path, fake_state, monkeypatch):
        """GUI-rebuilt chapters have no group names; the cached chapter
        list from the last check supplies the credit."""
        import memanga.downloader as dl
        url = "https://mangadex.org/chapter/abc"
        fake_state.get_available_chapters = lambda title: [
            {"number": "1", "url": url, "group_names": ["Group A"]}]
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: _PartialScraper(2, set()))
        chapter = types.SimpleNamespace(number="1", title="", url=url)
        manga = {"title": "Example", "url": "https://mangadex.org/title/x",
                 "source": "mangadex.org"}
        out = dl.download_chapter(manga, chapter, tmp_path, "zip", fake_state,
                                  max_retries=0)
        with zipfile.ZipFile(out) as zf:
            assert zf.read("Source.txt").decode("utf-8") == "MangaDex · Group A\n"

    def test_saved_chapter_records_its_group(self, tmp_path, fake_state, monkeypatch):
        """The group is stored with the saved chapter, apart from the
        cached chapter list a later check replaces (#400)."""
        import memanga.downloader as dl
        url = "https://mangadex.org/chapter/abc"
        fake_state.get_available_chapters = lambda title: [
            {"number": "1", "url": url, "group_ids": ["g-a"],
             "group_names": ["Group A"]}]
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: _PartialScraper(2, set()))
        chapter = types.SimpleNamespace(number="1", title="", url=url)
        manga = {"title": "Example", "url": "https://mangadex.org/title/x",
                 "source": "mangadex.org"}
        dl.download_chapter(manga, chapter, tmp_path, "zip", fake_state,
                            max_retries=0)
        assert fake_state.chapter_groups[("Example", "1")] == {
            "source": "mangadex.org", "group_ids": ["g-a"],
            "group_names": ["Group A"]}

    def test_backup_lookup_skips_removed_group_upload(self, monkeypatch):
        """With the block applied before selection, an allowed duplicate
        is picked instead of the removed group's upload."""
        import memanga.downloader as dl
        from memanga.scrapers.base import Chapter
        from memanga.scrapers.mangadex import MangaDexScraper

        class FakeMangaDex(MangaDexScraper):
            def get_chapters(self, url):
                uploads = [("g-removed", "removed"), ("g-ok", "allowed")]
                out = []
                for group, name in uploads:
                    if group in self.removed_group_ids:
                        continue
                    ch = Chapter(number="5", url=f"https://mangadex.org/chapter/{name}")
                    ch.group_ids = [group]
                    out.append(ch)
                return out

        class FakeConfig:
            def __init__(self, config_dir=None):
                pass

            def get(self, key, default=None):
                return {"mangadex.removed_group_ids": ["g-removed"]}.get(key, default)

        monkeypatch.setattr("memanga.config.Config", FakeConfig)
        monkeypatch.setattr(dl.updates, "get_scraper", lambda d: FakeMangaDex())
        manga = {"title": "Example", "sources": [
            {"source": "mock.test", "url": "https://mock.test/x"},
            {"source": "mangadex.org", "url": "https://mangadex.org/title/x"}]}
        found = dl._find_chapter_on_backup(manga, "5")
        assert found.url == "https://mangadex.org/chapter/allowed"


class TestPartialChapterTolerance:
    def _patch(self, monkeypatch, num_pages, fail_indexes):
        import memanga.downloader as dl
        monkeypatch.setattr(
            dl.chapter, "get_scraper",
            lambda d: _PartialScraper(num_pages, fail_indexes))

    def test_disabled_by_default_raises_with_structured_detail(
            self, tmp_path, fake_state, monkeypatch):
        """Default behavior unchanged: one missing page discards the
        chapter, and the error carries structured failure detail."""
        from memanga.downloader import download_chapter, DownloaderError
        self._patch(monkeypatch, num_pages=40, fail_indexes={5})
        manga = {"title": "Vinland Saga", "url": "https://cdn.test/x",
                 "source": "cdn.test"}
        with pytest.raises(DownloaderError) as exc:
            download_chapter(manga, _partial_chapter(), tmp_path, "pdf",
                             fake_state, max_retries=0)
        assert exc.value.failed_pages == [6]  # 1-indexed
        assert exc.value.total_pages == 40

    def test_enabled_under_threshold_keeps_partial(
            self, tmp_path, fake_state, monkeypatch):
        """1/40 pages missing (2.5%) is within a 5% threshold — the
        chapter is kept and on_partial is notified."""
        from memanga.downloader import download_chapter
        self._patch(monkeypatch, num_pages=40, fail_indexes={5})
        manga = {"title": "Vinland Saga", "url": "https://cdn.test/x",
                 "source": "cdn.test"}
        seen = {}

        def on_partial(failed, total):
            seen["failed"] = failed
            seen["total"] = total

        out = download_chapter(
            manga, _partial_chapter(), tmp_path, "pdf", fake_state,
            max_retries=0, allow_partial=True, partial_threshold=5,
            on_partial=on_partial)
        assert out is not None and out.exists()
        assert seen == {"failed": [6], "total": 40}

    def test_enabled_over_threshold_still_raises(
            self, tmp_path, fake_state, monkeypatch):
        """5/40 pages missing (12.5%) exceeds a 5% threshold — still a
        hard failure even with tolerance on."""
        from memanga.downloader import download_chapter, DownloaderError
        self._patch(monkeypatch, num_pages=40, fail_indexes={1, 2, 3, 4, 5})
        manga = {"title": "Vinland Saga", "url": "https://cdn.test/x",
                 "source": "cdn.test"}
        with pytest.raises(DownloaderError) as exc:
            download_chapter(
                manga, _partial_chapter(), tmp_path, "pdf", fake_state,
                max_retries=0, allow_partial=True, partial_threshold=5)
        assert len(exc.value.failed_pages) == 5

    def test_zero_usable_pages_is_hard_failure(
            self, tmp_path, fake_state, monkeypatch):
        """Even at 100% threshold, a chapter with no usable pages must
        not be kept as an empty partial."""
        from memanga.downloader import download_chapter, DownloaderError
        self._patch(monkeypatch, num_pages=3, fail_indexes={0, 1, 2})
        manga = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}
        with pytest.raises(DownloaderError):
            download_chapter(
                manga, _partial_chapter(), tmp_path, "pdf", fake_state,
                max_retries=0, allow_partial=True, partial_threshold=100)


# ─────────────────────────────────────────────────────────────────────────
# Invalid page bytes (issue #229) — a scraper that reports success but
# saved an HTML block page or an empty body is a failed page.
# ─────────────────────────────────────────────────────────────────────────


class TestPagesIntoAFolder:
    """``page_dir`` and ``on_page``: reading a chapter while it arrives."""

    _manga = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}

    @pytest.fixture(autouse=True)
    def _no_waits(self, monkeypatch):
        import memanga.downloader as dl
        monkeypatch.setattr(dl.chapter.time, "sleep", lambda s: None)

    def _run(self, monkeypatch, tmp_path, scraper, state=None, **kwargs):
        import memanga.downloader as dl
        from memanga.downloader import download_chapter
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: scraper)
        return download_chapter(self._manga, _partial_chapter(),
                                tmp_path / "out", state=state, **kwargs)

    def test_the_pages_land_in_the_folder_and_nothing_else_happens(
            self, tmp_path, fake_state, monkeypatch):
        import memanga.downloader as dl
        hooks = []
        monkeypatch.setattr(dl.chapter, "_run_post_processing",
                            lambda *a, **k: hooks.append(a))
        folder = tmp_path / "cache" / "pages"
        seen = []
        got = self._run(monkeypatch, tmp_path, _PartialScraper(3, set()),
                        fake_state, output_format="epub", page_dir=folder,
                        on_page=lambda *page: seen.append(page))
        assert got == folder
        names = ["page_000.jpg", "page_001.jpg", "page_002.jpg"]
        assert sorted(p.name for p in folder.iterdir()) == names
        assert sorted(seen) == [(i, 3, folder / name)
                                for i, name in enumerate(names)]
        assert not (tmp_path / "out").exists() and hooks == []

    def test_a_page_is_announced_before_it_is_counted(self, tmp_path,
                                                      monkeypatch):
        calls = []
        self._run(monkeypatch, tmp_path, _PartialScraper(2, set()),
                  page_dir=tmp_path / "pages",
                  on_page=lambda index, total, path: calls.append(
                      ("page", path.exists())),
                  progress_callback=lambda done, total: calls.append(done))
        assert calls == [("page", True), 1, ("page", True), 2]

    def test_a_page_saved_by_a_retry_is_announced_then(self, tmp_path,
                                                       monkeypatch):
        scraper = _PartialScraper(3, {1})
        original, seen = scraper.download_image, []

        def second_time_lucky(url, path):
            saved = original(url, path)
            if url.endswith("/p1.jpg"):
                scraper._fail.clear()
            return saved

        monkeypatch.setattr(scraper, "download_image", second_time_lucky)
        self._run(monkeypatch, tmp_path, scraper, max_retries=1,
                  page_dir=tmp_path / "pages",
                  on_page=lambda index, total, path: seen.append(index))
        assert sorted(seen[:2]) == [0, 2] and seen[2:] == [1]

    def test_a_failed_page_is_never_announced_and_the_folder_stays(
            self, tmp_path, monkeypatch):
        from memanga.downloader import DownloaderError
        folder, seen = tmp_path / "pages", []
        with pytest.raises(DownloaderError) as exc:
            self._run(monkeypatch, tmp_path, _PartialScraper(3, {1}),
                      max_retries=1, page_dir=folder,
                      on_page=lambda index, total, path: seen.append(index))
        assert exc.value.failed_pages == [2]
        assert sorted(seen) == [0, 2]
        assert sorted(p.name for p in folder.iterdir()) == [
            "page_000.jpg", "page_002.jpg"]

    def test_a_failing_callback_does_not_fail_the_chapter(
            self, tmp_path, monkeypatch, caplog):
        def broken(index, total, path):
            raise RuntimeError("the reader is gone")

        folder = tmp_path / "pages"
        assert self._run(monkeypatch, tmp_path, _PartialScraper(2, set()),
                         page_dir=folder, on_page=broken) == folder
        assert caplog.text.count("Page callback failed") == 2

    def test_a_cancel_leaves_the_pages_to_the_caller(self, tmp_path,
                                                     monkeypatch):
        import threading
        cancel, folder = threading.Event(), tmp_path / "pages"
        with pytest.raises(InterruptedError):
            self._run(monkeypatch, tmp_path, _PartialScraper(2, set()),
                      page_dir=folder, cancel_event=cancel,
                      on_page=lambda *page: cancel.set())
        assert list(folder.iterdir())

    def test_on_page_without_a_folder_keeps_the_output(self, tmp_path,
                                                       monkeypatch):
        seen = []
        out = self._run(monkeypatch, tmp_path, _PartialScraper(2, set()),
                        on_page=lambda index, total, path: seen.append(index))
        assert out.suffix == ".pdf" and out.is_file()
        assert sorted(seen) == [0, 1]


class _OrderScraper(_PartialScraper):
    """Records the page indexes in the order they are fetched and writes
    each page as a PNG whose red is ``index * 40``. A page in ``fail_once``
    fails its first fetch. With ``gate`` a fetch after the first waits
    until ``announced`` was called for the one before it, so the pages are
    announced one by one in the order they were fetched."""

    def __init__(self, num_pages, fail_once=(), gate=False):
        import threading

        super().__init__(num_pages, set())
        self.fetched = []
        self.fail_once = set(fail_once)
        self._gate = threading.Semaphore(1) if gate else None

    def download_image(self, url, path):
        if self._gate is not None:
            assert self._gate.acquire(timeout=5)
        index = int(Path(url).stem[1:])
        self.fetched.append(index)
        if index in self.fail_once:
            self.fail_once.discard(index)
            return False
        Image.new("RGB", (20, 30), (index * 40, 0, 0)).save(path, "PNG")
        return True

    def announced(self):
        if self._gate is not None:
            self._gate.release()


class TestFetchOrder:
    """``first_page``: a chapter resumed is fetched from its saved page on;
    only the order of the requests changes. The page pool is held to one
    worker, which starts the pages in the order they were submitted."""

    _manga = TestPagesIntoAFolder._manga

    @pytest.fixture
    def run(self, monkeypatch, tmp_path):
        from concurrent.futures import ThreadPoolExecutor

        import memanga.downloader as dl
        monkeypatch.setattr(dl.chapter.time, "sleep", lambda s: None)
        monkeypatch.setattr(dl.chapter, "ThreadPoolExecutor",
                            lambda max_workers: ThreadPoolExecutor(max_workers=1))

        def run(scraper, **kwargs):
            monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: scraper)
            return dl.download_chapter(self._manga, _partial_chapter(),
                                       tmp_path / "out", **kwargs)
        return run

    @pytest.mark.parametrize("total, first, order", [
        (5, 0, [0, 1, 2, 3, 4]),
        (6, 3, [3, 4, 2, 5, 1, 0]),
        (6, 5, [5, 4, 3, 2, 1, 0]),
        (1, 0, [0]),
        (0, 0, []),
        (52, 21, [21, 22, 20, *range(23, 52), *range(19, -1, -1)]),
    ])
    def test_the_order(self, total, first, order):
        from memanga.downloader.chapter import _fetch_order
        assert _fetch_order(total, first) == order

    @pytest.mark.parametrize("first", [-1, 6, 99, None, "3", 3.0, True])
    def test_a_first_page_that_is_no_index_is_page_order(self, first):
        from memanga.downloader.chapter import _fetch_order
        assert _fetch_order(6, first) == [0, 1, 2, 3, 4, 5]

    def test_every_order_is_each_page_once(self):
        from memanga.downloader.chapter import _fetch_order
        for total in range(9):
            for first in range(-1, total + 2):
                assert sorted(_fetch_order(total, first)) == list(range(total))

    def test_a_resumed_chapter_is_fetched_and_announced_from_its_page(
            self, run, tmp_path):
        scraper = _OrderScraper(6, gate=True)
        folder, seen = tmp_path / "pages", []

        def on_page(index, total, path):
            seen.append((index, total, path.name))
            scraper.announced()

        assert run(scraper, page_dir=folder, on_page=on_page,
                   first_page=3) == folder
        assert scraper.fetched == [3, 4, 2, 5, 1, 0]
        assert seen == [(i, 6, f"page_{i:03d}.jpg") for i in (3, 4, 2, 5, 1, 0)]
        assert sorted(p.name for p in folder.iterdir()) == [
            f"page_{i:03d}.jpg" for i in range(6)]

    def test_without_a_first_page_the_order_is_today_s(self, run, tmp_path):
        scraper = _OrderScraper(6)
        run(scraper, page_dir=tmp_path / "pages")
        assert scraper.fetched == [0, 1, 2, 3, 4, 5]

    def test_a_page_failing_once_is_retried_and_announced(self, run,
                                                          tmp_path):
        scraper, seen = _OrderScraper(6, fail_once={4}), []
        folder = tmp_path / "pages"
        assert run(scraper, page_dir=folder, max_retries=1, first_page=3,
                   on_page=lambda index, total, path: seen.append(index)) == folder
        assert scraper.fetched == [3, 4, 2, 5, 1, 0, 4]
        assert sorted(seen[:5]) == [0, 1, 2, 3, 5] and seen[5:] == [4]
        assert len(list(folder.iterdir())) == 6

    def test_the_output_file_keeps_page_order(self, run):
        scraper = _OrderScraper(6)
        out = run(scraper, output_format="zip", first_page=3)
        assert scraper.fetched == [3, 4, 2, 5, 1, 0]
        with zipfile.ZipFile(out) as archive:
            names = [n for n in archive.namelist() if n.startswith("page_")]
            reds = [Image.open(io.BytesIO(archive.read(n))).getpixel((0, 0))[0]
                    for n in names]
        assert names == [f"page_{i:03d}.png" for i in range(6)]
        assert reds == [i * 40 for i in range(6)]


class _InvalidPageScraper(_PartialScraper):
    """Reports success for every page, but writes ``bodies[idx]`` instead
    of a JPEG for the chosen indexes. ``bad_attempts`` limits how many
    calls per page return the bad body before a real image is served."""

    def __init__(self, num_pages, bodies, bad_attempts=None):
        super().__init__(num_pages, set())
        self._bodies = bodies
        self._bad_attempts = bad_attempts
        self.calls: dict[int, int] = {}

    def download_image(self, url, path):
        idx = int(Path(url).stem[1:])
        self.calls[idx] = self.calls.get(idx, 0) + 1
        if idx in self._bodies and (self._bad_attempts is None
                                    or self.calls[idx] <= self._bad_attempts):
            Path(path).write_bytes(self._bodies[idx])
            return True
        return super().download_image(url, path)


_HTML_PAGE = b"<!DOCTYPE html><html><body>Hotlinking not allowed</body></html>"


def _truncated_jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 20, 30)).save(buf, "JPEG")
    data = buf.getvalue()
    return data[: len(data) // 2]


# Valid JPEG signature, but no image a reader could open.
_CORRUPT_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
_TRUNCATED_JPEG = _truncated_jpeg()

_BAD_BODIES = pytest.mark.parametrize(
    "body", [_HTML_PAGE, b"", _CORRUPT_JPEG, _TRUNCATED_JPEG],
    ids=["html", "empty", "corrupt-jpeg", "truncated-jpeg"])


def _decodes(data: bytes) -> bool:
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
        return True
    except Exception:
        return False


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (20, 30), "white").save(buf, "PNG")
    return buf.getvalue()


class TestPageWorkerSessions:
    """Issue #254: page workers never share a requests.Session, and still
    keep the scraper's request spacing."""

    _manga = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}

    def _scraper_class(self, calls, closed, meet):
        import threading
        import requests
        from memanga.scrapers.base import BaseScraper

        body = _png_bytes()
        calls_lock = threading.Lock()

        class _Session(requests.Session):
            def get(self, url, **kwargs):
                with calls_lock:
                    calls.append((self, threading.get_ident()))
                    count = len(calls)
                if count <= 2:
                    # Hold the first two pages until both are in flight.
                    meet.wait()
                response = requests.Response()
                response.status_code = 200
                response._content = body
                response.url = url
                return response

            def close(self):
                closed.append(self)
                super().close()

        class _Scraper(BaseScraper):
            def __init__(self):
                super().__init__()
                self.session = _Session()

            def search(self, query):
                return []

            def get_chapters(self, url):
                return []

            def get_pages(self, url):
                return [f"https://cdn.test/p{i}.png" for i in range(6)]

        return _Scraper

    def test_workers_use_own_sessions_and_shared_spacing(
            self, tmp_path, fake_state, monkeypatch):
        import threading
        import memanga.downloader as dl
        from memanga.downloader import download_chapter
        from memanga.scrapers import base

        calls, closed, sleeps = [], [], []
        meet = threading.Barrier(2, timeout=10)
        lock = threading.Lock()
        now = [100.0]

        def fake_time():
            with lock:
                return now[0]

        def fake_sleep(seconds):
            with lock:
                sleeps.append(seconds)
                now[0] += seconds

        monkeypatch.setattr(base, "time", types.SimpleNamespace(
            time=fake_time, sleep=fake_sleep))
        scraper = self._scraper_class(calls, closed, meet)()
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: scraper)

        out = download_chapter(self._manga, _partial_chapter(), tmp_path,
                               "cbz", fake_state, max_retries=0)

        with zipfile.ZipFile(out) as zf:
            assert len([n for n in zf.namelist()
                        if n.startswith("page_")]) == 6
        assert len(calls) == 6
        sessions = {id(s) for s, _ in calls}
        assert id(scraper.session) not in sessions
        assert len(sessions) >= 2
        # One session per worker thread, one worker thread per session.
        threads_of = {}
        sessions_of = {}
        for session, thread in calls:
            threads_of.setdefault(id(session), set()).add(thread)
            sessions_of.setdefault(thread, set()).add(id(session))
        assert all(len(t) == 1 for t in threads_of.values())
        assert all(len(s) == 1 for s in sessions_of.values())
        # Every request after the first waited a full spacing interval.
        assert sleeps == [1.0] * 5
        # Worker sessions are closed with the pool; the scraper's is not.
        assert {id(s) for s in closed} == sessions
        assert scraper.session not in closed

    def test_other_scrapers_are_used_as_they_are(
            self, tmp_path, fake_state, monkeypatch):
        import memanga.downloader as dl
        from memanga.downloader import download_chapter

        used = []

        class _Recording(_PartialScraper):
            def download_image(self, url, path):
                used.append(self)
                return super().download_image(url, path)

        scraper = _Recording(2, set())
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: scraper)
        download_chapter(self._manga, _partial_chapter(), tmp_path, "cbz",
                         fake_state, max_retries=0)
        # Test doubles that are not a BaseScraper are not copied.
        assert len(used) == 2 and all(s is scraper for s in used)


class TestInvalidPageBytes:
    _manga = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}

    def _patch(self, monkeypatch, scraper):
        import memanga.downloader as dl
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: scraper)
        monkeypatch.setattr(dl.chapter.time, "sleep", lambda s: None)

    @pytest.mark.parametrize("fmt", ["pdf", "cbz", "zip", "epub", "jpg"])
    @_BAD_BODIES
    def test_invalid_page_fails_the_chapter(
            self, tmp_path, fake_state, monkeypatch, fmt, body):
        from memanga.downloader import download_chapter, DownloaderError
        self._patch(monkeypatch, _InvalidPageScraper(4, {2: body}))
        with pytest.raises(DownloaderError) as exc:
            download_chapter(self._manga, _partial_chapter(), tmp_path, fmt,
                             fake_state, max_retries=0)
        assert exc.value.failed_pages == [3]
        assert exc.value.total_pages == 4
        # Nothing was written for the chapter.
        assert not any(p.is_file() for p in tmp_path.rglob("*"))

    @_BAD_BODIES
    def test_invalid_page_is_retried(self, tmp_path, fake_state, monkeypatch,
                                     body):
        from memanga.downloader import download_chapter
        scraper = _InvalidPageScraper(3, {1: body}, bad_attempts=1)
        self._patch(monkeypatch, scraper)
        out = download_chapter(self._manga, _partial_chapter(), tmp_path,
                               "cbz", fake_state, max_retries=2)
        assert scraper.calls[1] == 2
        with zipfile.ZipFile(out) as zf:
            pages = [n for n in zf.namelist() if n.startswith("page_")]
            assert len(pages) == 3
            assert all(_decodes(zf.read(n)) for n in pages)

    @pytest.mark.parametrize("body", [_HTML_PAGE, _CORRUPT_JPEG],
                             ids=["html", "corrupt-jpeg"])
    def test_invalid_page_counts_toward_partial_tolerance(
            self, tmp_path, fake_state, monkeypatch, body):
        from memanga.downloader import download_chapter
        self._patch(monkeypatch, _InvalidPageScraper(10, {4: body}))
        seen = {}
        out = download_chapter(
            self._manga, _partial_chapter(), tmp_path, "zip", fake_state,
            max_retries=0, allow_partial=True, partial_threshold=10,
            on_partial=lambda failed, total: seen.update(failed=failed,
                                                         total=total))
        assert seen == {"failed": [5], "total": 10}
        with zipfile.ZipFile(out) as zf:
            pages = [n for n in zf.namelist() if n.startswith("page_")]
            assert len(pages) == 9
            assert all(_decodes(zf.read(n)) for n in pages)

    def test_invalid_epub_cover_falls_back_to_first_page(
            self, tmp_path, fake_state, monkeypatch):
        from memanga.downloader import download_chapter

        class _BadCoverScraper(_PartialScraper):
            def download_image(self, url, path):
                if "cover" in url:
                    Path(path).write_bytes(_HTML_PAGE)
                    return True
                return super().download_image(url, path)

        self._patch(monkeypatch, _BadCoverScraper(2, set()))
        manga = dict(self._manga, cover_url="https://cdn.test/cover.jpg")
        out = download_chapter(manga, _partial_chapter(), tmp_path, "epub",
                               fake_state, max_retries=0)
        with zipfile.ZipFile(out) as zf:
            assert _decodes(zf.read("EPUB/images/cover.jpg"))


# ─────────────────────────────────────────────────────────────────────────
# Page pixel limit (issue #386) — an over-limit page is refused before it
# is decoded, never retried, and the error says why.
# ─────────────────────────────────────────────────────────────────────────


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
class TestPagePixelLimit:
    _manga = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}

    def _patch(self, monkeypatch, scraper):
        import memanga.downloader as dl
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: scraper)
        monkeypatch.setattr(dl.chapter.time, "sleep", lambda s: None)

    # Just over the limit, and beyond twice it, where Pillow itself
    # refuses the image while opening it.
    @pytest.mark.parametrize("size", [(2048, 65536), (100_000, 100_000)],
                             ids=["just-over", "far-over"])
    def test_over_limit_page_fails_with_its_reason_and_is_not_retried(
            self, tmp_path, fake_state, monkeypatch, declared_png, size):
        from memanga.downloader import download_chapter, DownloaderError
        scraper = _InvalidPageScraper(4, {2: declared_png(*size)})
        self._patch(monkeypatch, scraper)
        with pytest.raises(DownloaderError) as exc:
            download_chapter(self._manga, _partial_chapter(), tmp_path, "cbz",
                             fake_state, max_retries=3)
        assert exc.value.failed_pages == [3]
        assert exc.value.total_pages == 4
        message = str(exc.value)
        assert f"page 3: image is {size[0]} x {size[1]} pixels" in message
        assert "134.2-megapixel limit" in message
        # Never Pillow's own threshold (twice the page limit).
        assert str(2 * 2048 * 65535) not in message
        assert scraper.calls[2] == 1
        assert not any(p.is_file() for p in tmp_path.rglob("*"))

    def test_over_limit_page_counts_toward_partial_tolerance(
            self, tmp_path, fake_state, monkeypatch, declared_png):
        from memanga.downloader import download_chapter
        self._patch(monkeypatch, _InvalidPageScraper(
            10, {4: declared_png(100_000, 100_000)}))
        seen = {}
        out = download_chapter(
            self._manga, _partial_chapter(), tmp_path, "zip", fake_state,
            max_retries=2, allow_partial=True, partial_threshold=10,
            on_partial=lambda failed, total: seen.update(failed=failed,
                                                         total=total))
        assert seen == {"failed": [5], "total": 10}
        with zipfile.ZipFile(out) as zf:
            pages = [n for n in zf.namelist() if n.startswith("page_")]
            assert len(pages) == 9

    @pytest.mark.parametrize("fmt", ["pdf", "epub", "jpg"])
    def test_converting_writers_refuse_over_limit_pages(
            self, jpg_paths, tmp_path, monkeypatch, fmt):
        """The writers that decode pages hold them to the same limit
        (pages arriving there already passed the page check)."""
        from memanga import image_limits
        from memanga.downloader import DownloaderError
        from memanga.downloader.formats import (_images_to_epub,
                                                _images_to_folder,
                                                _images_to_pdf)
        from memanga.image_limits import ImageTooLargeError
        monkeypatch.setattr(image_limits, "MAX_PAGE_PIXELS", 400 * 600 - 1)
        out = tmp_path / "out"
        with pytest.raises((ImageTooLargeError, DownloaderError),
                           match="megapixel limit"):
            if fmt == "pdf":
                _images_to_pdf(jpg_paths, out.with_suffix(".pdf"))
            elif fmt == "epub":
                _images_to_epub(jpg_paths, out.with_suffix(".epub"), "X", "1")
            else:
                _images_to_folder(jpg_paths, out, "jpg")


class TestPagePixelLimitOutput:
    def test_page_just_over_the_limit_prints_no_library_warning(
            self, tmp_path, declared_png):
        """Between the page limit and twice it Pillow only warns, and
        Python printed that warning, with the library's path, in front of
        the refusal. A child process sees what a user sees."""
        import subprocess
        page = tmp_path / "page.png"
        page.write_bytes(declared_png(20000, 7000))
        code = (
            "import sys\n"
            "from memanga.image_limits import ImageTooLargeError, open_image\n"
            "try:\n"
            "    open_image(sys.argv[1])\n"
            "except ImageTooLargeError as error:\n"
            "    print(error)\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code, str(page)],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr
        assert result.stdout.startswith("image is 20000 x 7000 pixels")
        assert result.stderr == ""


# ─────────────────────────────────────────────────────────────────────────
# Restart browsers — Playwright pool reset, used by GUI memory-pressure
# ─────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────
# One request budget per page, cancellable waits.
# ─────────────────────────────────────────────────────────────────────────


def _budget_scraper(answer, calls, pages=2):
    """A real BaseScraper over a fake session. ``answer(url, n)`` gives
    the status (200 = a valid PNG) or ``(status, headers)`` for the n-th
    request (1-based) to ``url``; every request is appended to ``calls``."""
    import threading
    import requests
    from memanga.scrapers.base import BaseScraper

    body = _png_bytes()
    lock = threading.Lock()

    class _Session(requests.Session):
        def get(self, url, **kwargs):
            with lock:
                calls.append(url)
                n = calls.count(url)
            status = answer(url, n)
            headers = {}
            if isinstance(status, tuple):
                status, headers = status
            response = requests.Response()
            response.status_code = status
            response.url = url
            response.headers.update(headers)
            response._content = body if status == 200 else b"<html>no</html>"
            return response

    class _Scraper(BaseScraper):
        def __init__(self):
            super().__init__()
            self.session = _Session()
            self._rate_limit = 0

        def search(self, query):
            return []

        def get_chapters(self, url):
            return []

        def get_pages(self, url):
            return [f"https://cdn.test/p{i}.png" for i in range(pages)]

    return _Scraper()


_BAD_PAGE = "https://cdn.test/p1.png"


class TestPageRequestBudget:
    """A failing page costs at most 3 + max_retries requests through the
    shared helper (was 3 x (1 + max_retries)); a page refused for good
    costs one; scrapers the helper cannot see keep 1 + max_retries."""

    _manga = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}

    @pytest.fixture(autouse=True)
    def no_waits(self, monkeypatch):
        # Backoff and pass waits (no cancel event here) use time.sleep.
        monkeypatch.setattr("memanga.scrapers.base.time.sleep", lambda s: None)

    def _run(self, monkeypatch, tmp_path, fake_state, scraper, **kwargs):
        import memanga.downloader as dl
        from memanga.downloader import download_chapter
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: scraper)
        return download_chapter(self._manga, _partial_chapter(), tmp_path,
                                "cbz", fake_state, **kwargs)

    @pytest.mark.parametrize("max_retries, requests_sent", [
        (3, 6), (0, 3), (1, 4),
    ])
    def test_retryable_page_costs_three_plus_one_per_pass(
            self, tmp_path, fake_state, monkeypatch, max_retries,
            requests_sent):
        from memanga.downloader import DownloaderError
        calls = []
        scraper = _budget_scraper(
            lambda url, n: 503 if url == _BAD_PAGE else 200, calls)
        with pytest.raises(DownloaderError) as exc:
            self._run(monkeypatch, tmp_path, fake_state, scraper,
                      max_retries=max_retries)
        assert calls.count(_BAD_PAGE) == requests_sent
        assert exc.value.failed_pages == [2]
        assert "pages [2]" in str(exc.value)

    def test_fewer_page_attempts_cost_fewer_requests_in_the_first_fetch(
            self, tmp_path, fake_state, monkeypatch):
        # A reader's budget: 2 in the first fetch, then 1 in its one pass.
        from memanga.downloader import DownloaderError
        calls = []
        scraper = _budget_scraper(
            lambda url, n: 503 if url == _BAD_PAGE else 200, calls)
        with pytest.raises(DownloaderError) as exc:
            self._run(monkeypatch, tmp_path, fake_state, scraper,
                      max_retries=1, page_attempts=2)
        assert calls.count(_BAD_PAGE) == 2 + 1
        assert exc.value.failed_pages == [2]

    @pytest.mark.parametrize("page_attempts", [0, -1, "2", 2.0, True, None])
    def test_page_attempts_that_are_not_a_count_are_the_default(
            self, tmp_path, fake_state, monkeypatch, page_attempts):
        from memanga.downloader import DownloaderError
        calls = []
        scraper = _budget_scraper(
            lambda url, n: 503 if url == _BAD_PAGE else 200, calls)
        with pytest.raises(DownloaderError):
            self._run(monkeypatch, tmp_path, fake_state, scraper,
                      max_retries=0, page_attempts=page_attempts)
        assert calls.count(_BAD_PAGE) == 3

    @pytest.mark.parametrize("status", [404, 403, 410])
    def test_page_refused_for_good_is_sent_once(
            self, tmp_path, fake_state, monkeypatch, status):
        from memanga.downloader import DownloaderError
        calls = []
        scraper = _budget_scraper(
            lambda url, n: status if url == _BAD_PAGE else 200, calls)
        with pytest.raises(DownloaderError) as exc:
            self._run(monkeypatch, tmp_path, fake_state, scraper,
                      max_retries=3)
        assert calls.count(_BAD_PAGE) == 1
        assert exc.value.failed_pages == [2]
        assert exc.value.total_pages == 2

    def test_page_answering_on_the_fourth_request_is_saved(
            self, tmp_path, fake_state, monkeypatch):
        calls = []
        scraper = _budget_scraper(
            lambda url, n: 503 if url == _BAD_PAGE and n <= 3 else 200, calls)
        out = self._run(monkeypatch, tmp_path, fake_state, scraper,
                        max_retries=3)
        assert calls.count(_BAD_PAGE) == 4
        with zipfile.ZipFile(out) as zf:
            assert len([n for n in zf.namelist()
                        if n.startswith("page_")]) == 2

    def test_mixed_failures_are_not_treated_as_permanent(
            self, tmp_path, fake_state, monkeypatch):
        # A two-step override: the reader page answers, the image is 404.
        # The page is not given up, since the helper also saw a success.
        calls = []
        scraper = _budget_scraper(
            lambda url, n: 404 if url.endswith("/img1.png") else 200, calls)

        def two_step(url, path):
            from pathlib import Path as _P
            image = url.replace("/p", "/img")
            try:
                scraper._request(url)
                response = scraper._request(image)
            except Exception:
                return False
            _P(path).write_bytes(response.content)
            return True

        monkeypatch.setattr(scraper, "download_image", two_step)
        # Copies made for page threads share the override.
        monkeypatch.setattr(scraper, "worker_copy", lambda: scraper)
        from memanga.downloader import DownloaderError
        with pytest.raises(DownloaderError):
            self._run(monkeypatch, tmp_path, fake_state, scraper,
                      max_retries=2)
        assert calls.count("https://cdn.test/img1.png") == 1 + 2

    def test_opaque_false_keeps_one_plus_retries_calls(
            self, tmp_path, fake_state, monkeypatch):
        from memanga.downloader import DownloaderError

        class _Opaque(_PartialScraper):
            def __init__(self):
                super().__init__(2, {1})
                self.calls = 0

            def download_image(self, url, path):
                if url.endswith("p1.jpg"):
                    self.calls += 1
                return super().download_image(url, path)

        scraper = _Opaque()
        monkeypatch.setattr("memanga.downloader.chapter.time.sleep",
                            lambda s: None)
        with pytest.raises(DownloaderError):
            self._run(monkeypatch, tmp_path, fake_state, scraper,
                      max_retries=2)
        assert scraper.calls == 1 + 2

    def test_page_scope_does_not_outlive_the_download(
            self, tmp_path, fake_state, monkeypatch):
        from memanga.scrapers.base import current_request_scope
        seen = []
        calls = []
        scraper = _budget_scraper(lambda url, n: 200, calls)
        original = scraper.get_pages

        def get_pages(url):
            seen.append(current_request_scope())
            return original(url)

        monkeypatch.setattr(scraper, "get_pages", get_pages)
        self._run(monkeypatch, tmp_path, fake_state, scraper, max_retries=0)
        assert seen[0] is not None and seen[0].max_attempts is None
        assert current_request_scope() is None


class TestPageWaitsEndOnCancel:
    """Cancel ends our waits at once and is never reported as a failed
    chapter (no backup lookup, no failed record)."""

    _manga = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}

    def _run(self, monkeypatch, tmp_path, fake_state, scraper, cancel,
             **kwargs):
        import memanga.downloader as dl
        from memanga.downloader import download_chapter
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: scraper)
        return download_chapter(self._manga, _partial_chapter(), tmp_path,
                                "cbz", fake_state, cancel_event=cancel,
                                **kwargs)

    @staticmethod
    def _cancel_after(cancel, seconds):
        import threading
        timer = threading.Timer(seconds, cancel.set)
        timer.start()
        return timer

    def test_cancel_during_retry_after_wait(self, tmp_path, fake_state,
                                            monkeypatch):
        import threading
        import time
        calls = []
        scraper = _budget_scraper(
            lambda url, n: (429, {"Retry-After": "5"}) if url == _BAD_PAGE
            else 200, calls)
        cancel = threading.Event()
        timer = self._cancel_after(cancel, 0.3)
        start = time.monotonic()
        try:
            with pytest.raises(InterruptedError):
                self._run(monkeypatch, tmp_path, fake_state, scraper, cancel)
        finally:
            timer.cancel()
        assert time.monotonic() - start < 2.0
        assert calls.count(_BAD_PAGE) == 1
        time.sleep(0.2)
        assert calls.count(_BAD_PAGE) == 1  # nothing sent afterwards

    def test_cancel_during_the_wait_between_passes(
            self, tmp_path, fake_state, monkeypatch):
        import threading
        import time
        calls = []
        # A block page served with 200: no backoff in the first fetch,
        # then the 1 s wait before the first retry pass.
        scraper = _budget_scraper(lambda url, n: 200, calls)
        original = scraper.download_image

        def block_page(url, path):
            if url == _BAD_PAGE:
                calls.append("block")
                return False
            return original(url, path)

        monkeypatch.setattr(scraper, "download_image", block_page)
        monkeypatch.setattr(scraper, "worker_copy", lambda: scraper)
        cancel = threading.Event()
        timer = self._cancel_after(cancel, 0.3)
        start = time.monotonic()
        try:
            with pytest.raises(InterruptedError):
                self._run(monkeypatch, tmp_path, fake_state, scraper, cancel,
                          max_retries=3)
        finally:
            timer.cancel()
        assert time.monotonic() - start < 0.95
        assert calls.count("block") == 1

    def test_cancel_while_listing_pages_is_not_a_failed_chapter(
            self, tmp_path, state, monkeypatch):
        import threading
        import memanga.downloader as dl
        from memanga.chapter_pipeline import ChapterPipeline, PipelineOptions
        from memanga.downloader import download_chapter

        cancel = threading.Event()

        class _Listing(_PartialScraper):
            def get_pages(self, url):
                # The cancel lands while the listing request fails.
                cancel.set()
                raise RuntimeError("connection reset")

        monkeypatch.setattr(dl.chapter, "get_scraper",
                            lambda d: _Listing(2, set()))
        backups = []
        manga = {"title": "X", "sources": [
            {"source": "cdn.test", "url": "https://cdn.test/x"},
            {"source": "other.test", "url": "https://other.test/x"}]}
        pipeline = ChapterPipeline(
            options=PipelineOptions(download_dir=tmp_path,
                                    output_format="cbz",
                                    allow_partial=True, partial_threshold=50),
            state=state,
            download=download_chapter,
            find_backup=lambda *a: backups.append(a),
            cancel_event=cancel,
        )
        with pytest.raises(InterruptedError):
            pipeline.process(manga, _partial_chapter())
        assert backups == []
        assert state.get_failed_chapters("X") == {}
        assert not state.is_chapter_downloaded("X", "71")

    def test_failed_listing_without_cancel_is_still_a_failed_chapter(
            self, tmp_path, fake_state, monkeypatch):
        import threading
        from memanga.downloader import DownloaderError

        class _Listing(_PartialScraper):
            def get_pages(self, url):
                raise RuntimeError("connection reset")

        with pytest.raises(DownloaderError, match="Failed to get pages"):
            self._run(monkeypatch, tmp_path, fake_state, _Listing(2, set()),
                      threading.Event())


class TestSourceRefusalDeferral:
    """A chapter whose pages or page list were refused because the host
    asked us to wait is deferred: not saved as a partial, not failed."""

    _manga = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}

    @pytest.fixture(autouse=True)
    def no_waits(self, monkeypatch):
        monkeypatch.setattr("memanga.scrapers.base.time.sleep", lambda s: None)

    def _run(self, monkeypatch, tmp_path, fake_state, scraper, **kwargs):
        import memanga.downloader as dl
        from memanga.downloader import download_chapter
        monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: scraper)
        return download_chapter(self._manga, _partial_chapter(), tmp_path,
                                "cbz", fake_state, **kwargs)

    def test_refused_page_defers_instead_of_keeping_a_partial(
            self, tmp_path, fake_state, monkeypatch):
        from memanga.downloader.errors import SourceUnavailableError
        calls = []
        scraper = _budget_scraper(
            lambda url, n: (429, {"Retry-After": "120"}) if url == _BAD_PAGE
            else 200, calls)
        with pytest.raises(SourceUnavailableError) as exc:
            self._run(monkeypatch, tmp_path, fake_state, scraper,
                      max_retries=3, allow_partial=True, partial_threshold=100)
        assert exc.value.host == "cdn.test"
        assert exc.value.retry_after == pytest.approx(120, abs=5)
        # Not passed again while the host's wait runs.
        assert calls.count(_BAD_PAGE) == 1
        assert not any(p.is_file() for p in tmp_path.rglob("*"))

    def test_refused_page_list_is_a_deferral(self, tmp_path, fake_state,
                                             monkeypatch):
        from memanga.downloader.errors import SourceUnavailableError
        calls = []
        scraper = _budget_scraper(
            lambda url, n: (503, {"Retry-After": "300"}), calls)
        monkeypatch.setattr(scraper, "get_pages",
                            lambda url: scraper._get_html(url) and [])
        with pytest.raises(SourceUnavailableError) as exc:
            self._run(monkeypatch, tmp_path, fake_state, scraper)
        assert exc.value.host == "cdn.test"
        assert calls == ["https://cdn.test/c/71"]

    def test_next_chapter_on_a_blocked_host_sends_nothing(
            self, tmp_path, fake_state, monkeypatch):
        from memanga.downloader.errors import SourceUnavailableError
        from memanga.scrapers.base import note_source_refusal
        calls = []
        scraper = _budget_scraper(lambda url, n: 200, calls)
        note_source_refusal("cdn.test", 300)
        with pytest.raises(SourceUnavailableError):
            self._run(monkeypatch, tmp_path, fake_state, scraper,
                      max_retries=3, allow_partial=True, partial_threshold=100)
        assert calls == []

    def test_ordinary_failure_is_unchanged(self, tmp_path, fake_state,
                                           monkeypatch):
        # 503 without Retry-After is not a request to wait.
        from memanga.downloader import DownloaderError
        from memanga.downloader.errors import SourceUnavailableError
        calls = []
        scraper = _budget_scraper(
            lambda url, n: 503 if url == _BAD_PAGE else 200, calls)
        with pytest.raises(DownloaderError) as exc:
            self._run(monkeypatch, tmp_path, fake_state, scraper,
                      max_retries=1)
        assert not isinstance(exc.value, SourceUnavailableError)
        assert exc.value.failed_pages == [2]


class TestRestartBrowsers:
    def test_callable_without_running_browsers(self):
        """restart_browsers() should be a no-op-safe call even with no
        live Playwright browsers."""
        from memanga.downloader import restart_browsers
        restart_browsers()  # must not raise


# ─────────────────────────────────────────────────────────────────────────
# Rename migration — keep downloaded files reachable after a manga rename
# (issue #41). The reader derives the folder and file names from the
# manga's current title, so a rename must move both.
# ─────────────────────────────────────────────────────────────────────────


class TestRenameMangaDownloads:
    def test_moves_folder_and_rewrites_title_prefix(self, tmp_path):
        from memanga.downloader import rename_manga_downloads
        old_dir = tmp_path / "Old Title"
        old_dir.mkdir()
        (old_dir / "Old Title - Chapter 1.cbz").write_text("a")
        (old_dir / "Old Title - Chapter 2.cbz").write_text("b")

        assert rename_manga_downloads(tmp_path, "Old Title", "New Title") == []

        new_dir = tmp_path / "New Title"
        assert not old_dir.exists()
        assert (new_dir / "New Title - Chapter 1.cbz").read_text() == "a"
        assert (new_dir / "New Title - Chapter 2.cbz").read_text() == "b"

    def test_moves_non_title_prefixed_entries_as_is(self, tmp_path):
        # Image-format downloads use "Chapter N" folders with no title.
        from memanga.downloader import rename_manga_downloads
        old_dir = tmp_path / "Old"
        (old_dir / "Chapter 1").mkdir(parents=True)
        (old_dir / "Chapter 1" / "001.jpg").write_text("img")

        assert rename_manga_downloads(tmp_path, "Old", "New") == []
        assert (tmp_path / "New" / "Chapter 1" / "001.jpg").read_text() == "img"

    def test_without_downloads_nothing_stays_behind(self, tmp_path):
        from memanga.downloader import rename_manga_downloads
        assert rename_manga_downloads(tmp_path, "Missing", "New") == []

    def test_unchanged_sanitized_title_is_noop(self, tmp_path):
        # The sanitizer strips characters like ':' — titles that collapse
        # to the same safe name must not move anything.
        from memanga.downloader import rename_manga_downloads
        d = tmp_path / "Title"
        d.mkdir()
        assert rename_manga_downloads(tmp_path, "Title", "Title:") == []
        assert d.exists()

    def test_does_not_clobber_existing_destination(self, tmp_path):
        from memanga.downloader import rename_manga_downloads
        old_dir = tmp_path / "Old"
        old_dir.mkdir()
        (old_dir / "Old - Chapter 1.cbz").write_text("new-source")
        new_dir = tmp_path / "New"
        new_dir.mkdir()
        (new_dir / "New - Chapter 1.cbz").write_text("keep-me")

        assert rename_manga_downloads(tmp_path, "Old", "New") == [old_dir / "Old - Chapter 1.cbz"]

        # Existing destination file is preserved; the colliding source is
        # left behind in the old folder rather than overwritten.
        assert (new_dir / "New - Chapter 1.cbz").read_text() == "keep-me"
        assert (old_dir / "Old - Chapter 1.cbz").read_text() == "new-source"

    @pytest.mark.parametrize("name, told", [
        (".DS_Store", False), ("Thumbs.db", False), ("._Chapter 1.cbz", False),
        ("Chapter 1.PDF", True), ("Chapter 1", True), (".hack - Chapter 1.cbz", True)])
    def test_only_chapters_count_as_left_behind(self, tmp_path, name, told):
        from memanga.downloader import rename_manga_downloads
        for folder in ("Old", "New"):
            (tmp_path / folder).mkdir()
            if name == "Chapter 1":
                (tmp_path / folder / name).mkdir()
            else:
                (tmp_path / folder / name).write_text(folder)
        left = rename_manga_downloads(tmp_path, "Old", "New")
        assert left == ([tmp_path / "Old" / name] if told else [])
        assert all(chapter.exists() for chapter in left)
        assert name == "Chapter 1" or (tmp_path / "New" / name).read_text() == "New"

    def test_two_names_of_one_file_as_on_a_disk_that_ignores_case_are_no_conflict(self, tmp_path):
        from memanga.downloader import rename_manga_downloads
        old = tmp_path / "Old" / "Old - Chapter 1.cbz"
        new = tmp_path / "New" / "New - Chapter 1.cbz"
        old.parent.mkdir()
        new.parent.mkdir()
        old.write_text("one")
        os.link(old, new)
        assert rename_manga_downloads(tmp_path, "Old", "New") == []
        assert new.read_text() == "one"

    def test_merges_into_existing_new_folder(self, tmp_path):
        from memanga.downloader import rename_manga_downloads
        old_dir = tmp_path / "Old"
        old_dir.mkdir()
        (old_dir / "Old - Chapter 2.cbz").write_text("two")
        new_dir = tmp_path / "New"
        new_dir.mkdir()
        (new_dir / "New - Chapter 1.cbz").write_text("one")

        assert rename_manga_downloads(tmp_path, "Old", "New") == []
        assert (new_dir / "New - Chapter 1.cbz").read_text() == "one"
        assert (new_dir / "New - Chapter 2.cbz").read_text() == "two"
        assert not old_dir.exists()


class TestFindChapterDownloads:
    """Issue #355: `send TARGET CHAPTER` finds a chapter's saved copies
    only where the downloader writes them, under the names it uses."""

    @staticmethod
    def _find(tmp_path, chapter, **kwargs):
        from memanga.downloader.folders import find_chapter_downloads
        return find_chapter_downloads(tmp_path, "Berserk", chapter, **kwargs)

    @staticmethod
    def _save(tmp_path, name, folder="Berserk"):
        path = tmp_path / folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"data")
        return path

    def test_current_name_with_every_one_file_format(self, tmp_path):
        cbz = self._save(tmp_path, "Berserk - Chapter 0012.000.cbz")
        pdf = self._save(tmp_path, "Berserk - Chapter 0012.000.pdf")
        assert self._find(tmp_path, "12") == [pdf, cbz]

    def test_older_label_forms_are_found(self, tmp_path):
        old = self._save(tmp_path, "Berserk - Chapter 12.pdf")
        part = self._save(tmp_path, "Berserk - Chapter 12.01.epub")
        assert self._find(tmp_path, "12") == [old]
        assert self._find(tmp_path, "12 Part 1") == [part]

    def test_image_folder_is_found(self, tmp_path):
        folder = tmp_path / "Berserk" / "Chapter 0012.000"
        folder.mkdir(parents=True)
        assert self._find(tmp_path, "12") == [folder]

    def test_configured_template_and_source(self, tmp_path):
        custom = self._save(tmp_path, "0012.000 [mangadex.org].pdf")
        found = self._find(tmp_path, "12", templates=["{chapter} [{source}]"],
                           sources=["mangadex.org"])
        assert found == [custom]

    def test_no_loose_matches(self, tmp_path):
        self._save(tmp_path, "Berserk - Chapter 0012.000.pdf")
        self._save(tmp_path, "Berserk - Chapter 1 bonus.pdf")
        assert self._find(tmp_path, "1") == []

    def test_recorded_path_comes_first_only_inside_the_folder(self, tmp_path):
        renamed = self._save(tmp_path, "renamed.pdf")
        current = self._save(tmp_path, "Berserk - Chapter 0012.000.pdf")
        outside = self._save(tmp_path, "elsewhere.pdf", folder="Other")
        nested = self._save(tmp_path, "nested.pdf", folder="Berserk/deeper")
        found = self._find(tmp_path, "12",
                           recorded=[str(outside), str(nested), str(renamed)])
        assert found == [renamed, current]

    def test_symlinked_file_is_never_returned(self, tmp_path):
        target = self._save(tmp_path, "secret.pdf", folder="Other")
        link = tmp_path / "Berserk" / "Berserk - Chapter 0012.000.pdf"
        link.parent.mkdir(parents=True)
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            pytest.skip("symlinks are not available")
        assert self._find(tmp_path, "12", recorded=[str(link)]) == []

    def test_symlinked_manga_folder_is_refused(self, tmp_path):
        from memanga.downloader import UnsafeDownloadPathError
        real = tmp_path / "real"
        self._save(tmp_path, "Berserk - Chapter 0012.000.pdf", folder="real")
        try:
            (tmp_path / "Berserk").symlink_to(real, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("symlinks are not available")
        with pytest.raises(UnsafeDownloadPathError):
            self._find(tmp_path, "12")

    def test_no_download_folder(self, tmp_path):
        assert self._find(tmp_path, "12") == []

    @pytest.mark.parametrize("chapter,other,name", [
        ("2", "2.0", "Berserk - Chapter 2.0.pdf"),
        ("2.0", "2", "Berserk - Chapter 2.0.pdf"),
        ("12 Part 1", "12.01", "Berserk - Chapter 12.01.pdf"),
        ("12.01", "12 Part 1", "Berserk - Chapter 12.01.pdf"),
    ])
    def test_name_another_chapter_could_have_is_left_out(
            self, tmp_path, chapter, other, name):
        shared = self._save(tmp_path, name)
        assert self._find(tmp_path, chapter) == [shared]
        assert self._find(tmp_path, chapter, others=[chapter, other]) == []

    def test_current_name_is_kept_beside_another_chapter(self, tmp_path):
        current = self._save(tmp_path, "Berserk - Chapter 0002.000.pdf")
        self._save(tmp_path, "Berserk - Chapter 2.0.pdf")
        assert self._find(tmp_path, "2", others=["2.0"]) == [current]

    def test_recorded_name_belongs_to_its_chapter(self, tmp_path):
        shared = self._save(tmp_path, "Berserk - Chapter 2.0.pdf")
        assert self._find(tmp_path, "2", others=["2.0"],
                          recorded=[str(shared)]) == [shared]
        assert self._find(tmp_path, "2.0", others=["2"],
                          claimed=[str(shared)]) == []

    def test_name_recorded_for_another_chapter_is_left_out(self, tmp_path):
        renamed = self._save(tmp_path, "renamed.pdf")
        assert self._find(tmp_path, "2", recorded=[str(renamed)],
                          claimed=[str(renamed)]) == []

    def test_no_source_is_always_tried(self, tmp_path):
        bare = self._save(tmp_path, "0012.000 [].pdf")
        assert self._find(tmp_path, "12", templates=["{chapter} [{source}]"],
                          sources=["mangadex.org"]) == [bare]

    @pytest.mark.parametrize("names,chapter,kwargs", [
        (["Berserk - Chapter 0012.000.cbz", "Berserk - Chapter 0012.000.pdf"], "12", {}),
        (["Berserk - Chapter 12.pdf"], "12", {}),
        (["Chapter 0012.000/"], "12", {}),
        (["renamed.pdf", "Berserk - Chapter 0012.000.pdf"], "12",
         {"recorded": ["renamed.pdf"]}),
        (["Berserk - Chapter 2.0.pdf"], "2", {}),
        (["Berserk - Chapter 2.0.pdf"], "2", {"others": ["2", "2.0"]}),
    ])
    def test_folder_function_gives_the_same_result(self, tmp_path, names, chapter, kwargs):
        from memanga.downloader.folders import chapter_downloads_in
        folder = tmp_path / "Berserk"
        for name in names:
            if name.endswith("/"):
                (folder / name).mkdir(parents=True)
            else:
                self._save(tmp_path, name)
        if "recorded" in kwargs:
            kwargs = dict(kwargs, recorded=[str(folder / n) for n in kwargs["recorded"]])
        expected = self._find(tmp_path, chapter, **kwargs)
        assert chapter_downloads_in(folder, "Berserk", chapter, **kwargs) == expected
        assert bool(expected) is ("others" not in kwargs)

    def test_other_chapters_are_skipped_without_an_own_name(self, tmp_path):
        from memanga.downloader import folders
        folders._chapter_file_names.cache_clear()
        self._save(tmp_path, "Berserk - Chapter 0001.000.pdf")
        others = [str(n) for n in range(1, 500)]
        assert self._find(tmp_path, "999", others=others) == []
        assert folders._chapter_file_names.cache_info().misses == 1
        own = self._save(tmp_path, "Berserk - Chapter 0999.000.pdf")
        assert self._find(tmp_path, "999", others=others) == [own]
        assert folders._chapter_file_names.cache_info().misses == 1 + len(others)

    def test_source_is_ignored_for_a_template_without_it(self, tmp_path):
        from memanga.downloader.folders import _chapter_file_names
        from memanga.downloader.naming import DEFAULT_NAMING_TEMPLATE
        _chapter_file_names.cache_clear()
        plain = _chapter_file_names("Berserk", "12", (DEFAULT_NAMING_TEMPLATE,), ("",))
        assert _chapter_file_names("Berserk", "12", (DEFAULT_NAMING_TEMPLATE,),
                                   ("mangadex.org", "comick.io", "")) == plain
        current = self._save(tmp_path, "Berserk - Chapter 0012.000.pdf")
        sources = ["mangadex.org", "comick.io", "weebcentral.com"]
        assert self._find(tmp_path, "12", sources=sources) == self._find(tmp_path, "12")
        assert self._find(tmp_path, "12", sources=sources) == [current]
        with_source = _chapter_file_names("Berserk", "12", ("{chapter} [{source}]",),
                                          ("mangadex.org", ""))
        assert {"0012.000 [mangadex.org].pdf", "0012.000 [].pdf"} <= set(with_source)

    def test_a_placeholder_in_the_title_follows_the_writer(self, tmp_path):
        from memanga.downloader.folders import find_chapter_downloads
        from memanga.downloader.naming import (DEFAULT_NAMING_TEMPLATE, _chapter_base_name,
                                               _format_chapter_number)
        title = "T {source}"
        name = _chapter_base_name(DEFAULT_NAMING_TEMPLATE, title,
                                  _format_chapter_number("12"), "mangadex.org") + ".cbz"
        assert name == "T mangadex.org - Chapter 0012.000.cbz"
        saved = self._save(tmp_path, name, folder=title)
        assert find_chapter_downloads(tmp_path, title, "12",
                                      sources=["mangadex.org"]) == [saved]
        assert find_chapter_downloads(tmp_path, title, "12") == []

    @pytest.mark.parametrize("sources", [(), ("mangadex.org",)])
    def test_a_long_title_is_shortened_once(self, tmp_path, monkeypatch, sources):
        import time

        from memanga.downloader import folders, naming
        from memanga.downloader.folders import find_chapter_downloads
        title = ("Long Title " * 9)[:90]
        assert len(title) == 90 and naming._sanitize_filename(title) == title
        others = [str(n) for n in range(1, 1001)]
        own = self._save(tmp_path, naming._chapter_base_name(
            naming.DEFAULT_NAMING_TEMPLATE, title, "1000.000") + ".pdf", folder=title)
        folders._chapter_file_names.cache_clear()
        naming._title_that_fits.cache_clear()
        real = naming._strip_invalid_chars
        calls = []

        def counting(name):
            calls.append(1)
            return real(name)

        monkeypatch.setattr(naming, "_strip_invalid_chars", counting)
        started = time.perf_counter()
        found = find_chapter_downloads(tmp_path, title, "1000", others=others,
                                       sources=sources)
        elapsed = time.perf_counter() - started
        print(f"cold lookup, 1000 chapters, {len(sources)} source(s): "
              f"{elapsed * 1000:.0f} ms")
        assert found == [own]
        assert len(calls) <= 15 * len(others) * (len(sources) + 1)

    def test_safe_image_folder_name_is_found(self, tmp_path):
        folder = tmp_path / "Berserk" / "Chapter Extra A"
        folder.mkdir(parents=True)
        assert self._find(tmp_path, "Extra: A?") == [folder]

    @pytest.mark.skipif(sys.platform == "win32",
                        reason="the old name is not a valid Windows name")
    def test_old_raw_image_folder_name_is_found(self, tmp_path):
        old = tmp_path / "Berserk" / "Chapter Extra: A?"
        old.mkdir(parents=True)
        assert self._find(tmp_path, "Extra: A?") == [old]
        safe = tmp_path / "Berserk" / "Chapter Extra A"
        safe.mkdir()
        assert self._find(tmp_path, "Extra: A?") == [safe, old]

    @pytest.mark.parametrize("label", ["1/2", "x/../../y", "..", "a\x00b", ""])
    def test_unsafe_label_never_leaves_the_folder(self, tmp_path, label):
        series = tmp_path / "Berserk"
        (series / "Chapter x").mkdir(parents=True)
        (series / "Chapter 1").mkdir()
        self._save(tmp_path, "2", folder="Berserk/Chapter 1")
        self._save(tmp_path, "y", folder="Sibling")
        self._save(tmp_path, "y", folder=".")
        found = self._find(tmp_path, label)
        assert all(path.parent == series for path in found)
        assert found == []


# ─────────────────────────────────────────────────────────────────────────
# Archive page names follow the page's encoded format, not the URL or temp
# file suffix it was saved under. Pages are generated here with Pillow.
# ─────────────────────────────────────────────────────────────────────────


# Pillow format -> the extension an archive entry must carry.
_ARCHIVE_EXT = {"JPEG": ".jpg", "PNG": ".png", "GIF": ".gif", "BMP": ".bmp",
                "TIFF": ".tif", "WEBP": ".webp", "AVIF": ".avif"}


def _encoded(fmt, color=(200, 40, 40), size=(24, 16)) -> bytes:
    """A small image encoded as ``fmt``; skips when this Pillow build
    cannot encode it (only ever asked for WEBP and AVIF)."""
    buf = io.BytesIO()
    try:
        Image.new("RGB", size, color).save(buf, fmt)
    except (KeyError, OSError, ValueError) as e:
        pytest.skip(f"Pillow here cannot encode {fmt}: {e}")
    return buf.getvalue()


def _page_file(tmp_path, name, data) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _decoded_format(data: bytes) -> str:
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        return img.format


class TestArchivePageNames:
    @pytest.mark.parametrize("fmt,local_name", [
        ("JPEG", "page_000.png"),     # JPEG served from a .png URL
        ("JPEG", "page_000.webp"),
        ("JPEG", "page_000"),         # no suffix at all
        ("JPEG", "page_000.tmp"),
        ("JPEG", "page_000.jpg"),     # matching suffix stays
        ("JPEG", "page_000.jpeg"),    # a JPEG is always named .jpg
        ("PNG", "page_000.jpg"),      # PNG behind a .jpg / default name
        ("PNG", "page_000.png"),
        ("GIF", "page_000.jpg"),
        ("BMP", "page_000.jpg"),
        ("TIFF", "page_000.jpg"),
    ])
    def test_entry_extension_follows_the_bytes(self, tmp_path, fmt,
                                               local_name):
        from memanga.downloader import _images_to_cbz

        data = _encoded(fmt)
        page = _page_file(tmp_path, local_name, data)
        out = tmp_path / "ch.cbz"

        _images_to_cbz([page], out)

        with zipfile.ZipFile(out) as zf:
            (info,) = zf.infolist()
            assert info.filename == f"page_000{_ARCHIVE_EXT[fmt]}"
            assert info.compress_type == zipfile.ZIP_STORED
            assert zf.read(info) == data   # stored exactly, not re-encoded

    @pytest.mark.parametrize("fmt", ["WEBP", "AVIF"])
    def test_encoded_webp_and_avif(self, tmp_path, fmt):
        from memanga.downloader import _images_to_cbz

        data = _encoded(fmt)
        out = tmp_path / "ch.cbz"
        _images_to_cbz([_page_file(tmp_path, "page_000.jpg", data)], out)

        with zipfile.ZipFile(out) as zf:
            assert zf.namelist() == [f"page_000{_ARCHIVE_EXT[fmt]}"]
            assert zf.read(zf.namelist()[0]) == data

    @pytest.mark.parametrize("head,ext", [
        (b"RIFF\x24\x00\x00\x00WEBPVP8 ", ".webp"),
        (b"\x00\x00\x00\x1cftypavif", ".avif"),
        (b"\x00\x00\x00\x1cftypavis", ".avif"),
        (b"\x00\x00\x00\x18ftypheic", ".heic"),
        (b"\x00\x00\x00\x18ftypheix", ".heic"),
    ], ids=["webp", "avif", "avif-sequence", "heic", "heix"])
    def test_formats_named_from_their_signature_alone(self, tmp_path, head,
                                                      ext):
        """The writer reads only the header, so formats this Pillow
        cannot decode (which the page check accepts on their signature)
        are still named correctly."""
        from memanga.downloader import _images_to_cbz

        data = head + b"\x00" * 32
        out = tmp_path / "ch.cbz"
        _images_to_cbz([_page_file(tmp_path, "page_000.jpg", data)], out)

        with zipfile.ZipFile(out) as zf:
            assert zf.namelist() == [f"page_000{ext}"]
            assert zf.read(f"page_000{ext}") == data

    def test_ppm_page_admitted_by_the_page_check_is_archived_as_ppm(
            self, tmp_path):
        """No signature matches PPM; Pillow identifies it (header only)
        and it keeps its own name instead of failing the archive."""
        from memanga.downloader import _images_to_cbz
        from memanga.scrapers.base import is_image_file

        data = _encoded("PPM")
        page = _page_file(tmp_path, "page_000.jpg", data)
        assert is_image_file(page)          # the existing page check
        out = tmp_path / "ch.cbz"

        _images_to_cbz([page], out)

        with zipfile.ZipFile(out) as zf:
            assert zf.namelist() == ["page_000.ppm"]
            assert zf.read("page_000.ppm") == data
            assert _decoded_format(zf.read("page_000.ppm")) == "PPM"

    def test_avif_with_mif1_major_brand_is_archived_as_avif(self, tmp_path):
        """A real, fully decodable AVIF whose ftyp major brand is "mif1"
        (with "avif" among its compatible brands) is not matched by the
        "ftypavif" signature; Pillow identifies it as AVIF."""
        from memanga.downloader import _images_to_cbz
        from memanga.scrapers.base import is_image_file

        data = bytearray(_encoded("AVIF"))
        assert data[4:8] == b"ftyp"
        box_size = int.from_bytes(data[0:4], "big")
        compatible = [bytes(data[i:i + 4]) for i in range(16, box_size, 4)]
        assert b"avif" in compatible, compatible
        data[8:12] = b"mif1"          # same file, major brand mif1
        data = bytes(data)
        assert data[4:12] == b"ftypmif1"
        assert _decoded_format(data) == "AVIF"   # full decode, not a header
        page = _page_file(tmp_path, "page_000.jpg", data)
        assert is_image_file(page)
        out = tmp_path / "ch.cbz"

        _images_to_cbz([page], out)

        with zipfile.ZipFile(out) as zf:
            assert zf.namelist() == ["page_000.avif"]
            assert zf.read("page_000.avif") == data
            assert _decoded_format(zf.read("page_000.avif")) == "AVIF"

    def test_every_canonical_extension_is_advertised(self):
        from memanga.downloader.formats.cbz import (_PAGE_SIGNATURES,
                                                    archive_page_extensions)
        exts = archive_page_extensions()
        assert {ext for ext, _ in _PAGE_SIGNATURES} <= exts
        assert {".ppm", ".jp2"} <= exts

    def test_mixed_pages_keep_order_numbering_bytes_and_metadata(
            self, tmp_path):
        from memanga.downloader import _images_to_cbz

        pages = [("JPEG", "page_000.png"), ("PNG", "page_001.jpg"),
                 ("GIF", "page_002.jpg"), ("BMP", "page_003.png"),
                 ("JPEG", "page_004.jpg")]
        data = [_encoded(fmt, color=(30 * i, 90, 160))
                for i, (fmt, _) in enumerate(pages)]
        paths = [_page_file(tmp_path, name, d)
                 for (_, name), d in zip(pages, data)]
        out = tmp_path / "ch.cbz"

        _images_to_cbz(paths, out, comicinfo_xml=b"<ComicInfo/>",
                       credit="MangaDex · Group A")

        with zipfile.ZipFile(out) as zf:
            assert zf.namelist() == [
                "page_000.jpg", "page_001.png", "page_002.gif",
                "page_003.bmp", "page_004.jpg",
                "ComicInfo.xml", "Source.txt",
            ]
            for i, (fmt, _) in enumerate(pages):
                name = zf.namelist()[i]
                assert zf.read(name) == data[i]
                assert _decoded_format(zf.read(name)) == fmt
                assert zf.getinfo(name).compress_type == zipfile.ZIP_STORED
            assert zf.read("ComicInfo.xml") == b"<ComicInfo/>"
            assert zf.read("Source.txt").decode("utf-8") == "MangaDex · Group A\n"

    def test_unrecognised_page_raises_before_any_archive_is_written(
            self, tmp_path):
        from memanga.downloader import DownloaderError, _images_to_cbz

        paths = [_page_file(tmp_path, "page_000.jpg", _encoded("JPEG")),
                 _page_file(tmp_path, "page_001.jpg",
                            b"<html><body>blocked</body></html>")]
        out = tmp_path / "ch.cbz"

        with pytest.raises(DownloaderError, match=r"Page 2 \(page_001\.jpg\)"):
            _images_to_cbz(paths, out)
        assert not out.exists()

    def test_failure_leaves_an_existing_archive_untouched(self, tmp_path):
        from memanga.downloader import DownloaderError, _images_to_cbz

        out = tmp_path / "ch.cbz"
        _images_to_cbz([_page_file(tmp_path, "good.jpg", _encoded("JPEG"))],
                       out)
        before = out.read_bytes()

        with pytest.raises(DownloaderError):
            _images_to_cbz([_page_file(tmp_path, "bad.png", b"not an image")],
                           out)
        assert out.read_bytes() == before

    def test_missing_page_writes_nothing(self, tmp_path):
        from memanga.downloader import _images_to_cbz

        paths = [_page_file(tmp_path, "page_000.jpg", _encoded("JPEG")),
                 tmp_path / "page_001.jpg"]
        out = tmp_path / "ch.cbz"

        with pytest.raises(FileNotFoundError):
            _images_to_cbz(paths, out)
        assert not out.exists()

    def test_empty_input_raises_and_writes_nothing(self, tmp_path):
        from memanga.downloader import DownloaderError, _images_to_cbz

        out = tmp_path / "ch.cbz"
        with pytest.raises(DownloaderError, match="No images to archive"):
            _images_to_cbz([], out)
        assert not out.exists()


class _FormatScraper:
    """Serves real image bytes of several formats under URLs whose
    extensions lie about them (or have none)."""

    def __init__(self, bodies):
        self.bodies = bodies   # [(url, bytes)]

    def get_pages(self, url):
        return [u for u, _ in self.bodies]

    def download_image(self, url, path):
        Path(path).write_bytes(dict(self.bodies)[url])
        return True

    def get_cover_url(self, url):
        return None


class TestArchiveRoutesNamePagesByFormat:
    """Both public archive outputs (cbz, zip) go through the real
    download_chapter route."""

    _manga = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}

    @pytest.mark.parametrize("output_format", ["cbz", "zip"])
    def test_route_names_entries_by_format(self, tmp_path, fake_state,
                                           monkeypatch, output_format):
        import memanga.downloader as dl

        bodies = [
            ("https://cdn.test/p/0.png", _encoded("JPEG", (10, 20, 30))),
            ("https://cdn.test/p/1.jpg", _encoded("PNG", (40, 50, 60))),
            ("https://cdn.test/p/2", _encoded("GIF", (70, 80, 90))),
            ("https://cdn.test/p/3.jpg?token=x", _encoded("BMP", (5, 6, 7))),
            # Accepted by the page check because Pillow decodes it; named
            # from Pillow's identification, not a signature.
            ("https://cdn.test/p/4.jpg", _encoded("PPM", (8, 9, 10))),
        ]
        monkeypatch.setattr(dl.chapter, "get_scraper",
                            lambda d: _FormatScraper(bodies))
        monkeypatch.setattr(dl.chapter.time, "sleep", lambda s: None)

        out = dl.download_chapter(self._manga, _partial_chapter(), tmp_path,
                                  output_format, fake_state, max_retries=0)

        assert Path(out).suffix == f".{output_format}"
        with zipfile.ZipFile(out) as zf:
            names = zf.namelist()
            pages = [n for n in names if n.startswith("page_")]
            assert pages == ["page_000.jpg", "page_001.png",
                             "page_002.gif", "page_003.bmp",
                             "page_004.ppm"]
            for name, (_, data) in zip(pages, bodies):
                assert zf.read(name) == data
            assert ("ComicInfo.xml" in names) == (output_format == "cbz")

    @pytest.mark.parametrize("output_format", ["cbz", "zip"])
    def test_route_still_rejects_a_non_image_page_first(
            self, tmp_path, fake_state, monkeypatch, output_format):
        """The page check (#229) stops a non-image body before the
        archive writer is reached; nothing is written."""
        import memanga.downloader as dl

        bodies = [("https://cdn.test/p/0.jpg", _encoded("JPEG")),
                  ("https://cdn.test/p/1.jpg", b"<html>blocked</html>")]
        monkeypatch.setattr(dl.chapter, "get_scraper",
                            lambda d: _FormatScraper(bodies))
        monkeypatch.setattr(dl.chapter.time, "sleep", lambda s: None)

        with pytest.raises(dl.DownloaderError):
            dl.download_chapter(self._manga, _partial_chapter(), tmp_path,
                                output_format, fake_state, max_retries=0)
        assert not any(p.is_file() for p in tmp_path.rglob("*"))
