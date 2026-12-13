"""The cover cache's access by key, used by the Qt Quick interface: file
names, the on-disk check and the fetch request. Real CoverCache on the
test's own folder."""

from __future__ import annotations

import hashlib

import pytest

URL = "https://covers.test/blue-lock.jpg"


@pytest.fixture
def cover_cache(qapp, tmp_path, event_bus):
    from memanga.gui.cache import CoverCache

    return CoverCache(tmp_path, event_bus)


def _requests(event_bus):
    seen = []
    event_bus.subscribe("cover_fetch_request", seen.append)
    return seen


def test_key_for_is_the_md5_hex_digest(cover_cache):
    assert cover_cache.key_for(URL) == hashlib.md5(URL.encode()).hexdigest()


def test_path_for_key_is_where_the_cover_is_saved(cover_cache, event_bus):
    cover_cache.save_to_disk(URL, b"\x89PNG not really")
    path = cover_cache.path_for_key(cover_cache.key_for(URL))
    assert path == cover_cache._disk_path(URL)
    assert path.read_bytes() == b"\x89PNG not really"
    assert path.name == f"{cover_cache.key_for(URL)}.jpg"


def test_has_follows_the_file_and_touches_it_at_most_once_an_interval(
        cover_cache, monkeypatch):
    from memanga.gui import cache as cache_mod

    touched = []
    monkeypatch.setattr(cache_mod.os, "utime", lambda path, times: touched.append(path))
    assert cover_cache.has(URL) is False
    assert touched == []
    cover_cache.save_to_disk(URL, b"bytes")
    assert cover_cache.has(URL) is True
    assert cover_cache.has(URL) is True
    assert touched == [cover_cache._disk_path(URL)]


def test_request_publishes_once_with_the_size(cover_cache, event_bus):
    seen = _requests(event_bus)
    assert cover_cache.request(URL, (170, 210)) is True
    assert cover_cache.request(URL, (170, 210)) is False
    event_bus.poll()
    assert seen == [{"url": URL, "size": (170, 210)}]


def test_request_refuses_a_failed_url(cover_cache, event_bus):
    seen = _requests(event_bus)
    cover_cache.mark_failed(URL)
    assert cover_cache.request(URL) is False
    event_bus.poll()
    assert seen == []


def test_get_cover_still_asks_once_for_a_missing_cover(cover_cache, event_bus):
    seen = _requests(event_bus)
    cover_cache.get_cover(URL, (50, 60))
    cover_cache.get_cover(URL, (50, 60))
    event_bus.poll()
    assert seen == [{"url": URL, "size": (50, 60)}]
