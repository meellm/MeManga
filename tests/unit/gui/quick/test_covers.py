"""The cover service: keys of cached covers, the fetch of missing ones,
the cover images rendered to files, the MangaDex repair of broken cover
URLs (issue #48), the backfill of titles without a cover and its timers.
Fake cache and worker; worker tasks and renders run inline."""

from __future__ import annotations

import hashlib

import pytest

from memanga.gui.quick.core import covers as covers_mod
from memanga.gui.quick.core.covers import Covers, hue_for, letter_for

URL = "https://covers.test/blue-lock.jpg"
_DEAD_URL = "https://cdn.readdetectiveconan.com/file/mangapill/i/580.webp"
_FALLBACK_URL = "https://uploads.mangadex.org/covers/abc/def.512.jpg"


class FakeCache:
    """``on_disk`` holds the URLs whose file exists; ``request`` refuses a
    URL it was already asked for. Calls are recorded in ``calls``."""

    def __init__(self, folder=None):
        self.on_disk = set()
        self.asked = set()
        self.calls = []
        self.folder = folder

    def path_for_key(self, key):
        return self.folder / f"{key}.jpg"

    def key_for(self, url):
        return hashlib.md5(url.encode()).hexdigest()

    def has(self, url):
        self.calls.append(("has", url))
        return url in self.on_disk

    def request(self, url, size=(170, 210)):
        self.calls.append(("request", url, size))
        if url in self.asked:
            return False
        self.asked.add(url)
        return True


class Recorder:
    def __init__(self):
        self.count = 0

    def hit(self):
        self.count += 1


@pytest.fixture
def cache():
    return FakeCache()


@pytest.fixture
def pauses():
    return []


@pytest.fixture
def covers(controller, cache, pauses):
    made = Covers(controller, cache, parent=controller, sleep=pauses.append)
    controller.cover_cache = cache
    controller.attach_covers(made)
    return made


def _key(url):
    return hashlib.md5(url.encode()).hexdigest()


# 1 and 2 of the maths list
@pytest.mark.parametrize("title, hue", [("Blue Lock", 238), ("One Piece", 167), ("", 0),
                                        ("A", 35)])
def test_hue_for(title, hue):
    assert hue_for(title) == hue


@pytest.mark.parametrize("title, letter", [("one piece", "O"), ("  [Oshi] no Ko", "O"),
                                           ("86", "8"), ("…", ""), ("ßeta", "ß")])
def test_letter_for(title, letter):
    assert letter_for(title) == letter


# 1
def test_key_of_a_cover_on_disk(covers, cache):
    cache.on_disk.add(URL)
    assert covers.key(URL) == _key(URL)
    assert ("request", URL, (170, 210)) not in cache.calls
    cache.calls.clear()
    assert covers.key(URL) == _key(URL)
    assert cache.calls == []  # known ready: the disk is not asked again


def test_key_of_a_missing_cover_asks_once(covers, cache):
    assert covers.key(URL) == ""
    assert covers.key(URL) == ""
    assert cache.calls == [("has", URL), ("request", URL, (170, 210)),
                           ("has", URL), ("request", URL, (170, 210))]
    assert cache.asked == {URL}


def test_key_of_no_url_asks_nothing(covers, cache):
    assert covers.key("") == ""
    assert cache.calls == []


# 2
def test_an_arrived_cover_is_ready_and_bumps_once(covers, cache):
    recorder = Recorder()
    covers.changed.connect(recorder.hit)
    for url in (URL, "https://covers.test/2.jpg", "https://covers.test/3.jpg"):
        covers.on_cover_loaded({"url": url})
    assert covers._bump_timer.isActive()
    assert covers._bump_timer.interval() == 50
    assert covers.property("revision") == 0
    covers._bump()
    assert covers.property("revision") == 1
    assert recorder.count == 1
    assert covers.key(URL) == _key(URL)
    assert cache.calls == []


def test_a_failed_cover_is_not_ready(covers, cache):
    covers.on_cover_loaded({"url": URL, "error": True, "offline": True})
    assert covers._bump_timer.isActive() is False
    assert covers.key(URL) == ""


# 3
def test_fetch_requests_reach_the_worker(controller, covers, cache, event_bus):
    event_bus.publish("cover_fetch_request", {"url": URL, "size": (170, 210)})
    controller.pump.tick()
    assert controller.worker.covers == [(URL, (170, 210), cache)]
    controller.closing = True
    covers.on_cover_fetch_request({"url": URL})
    assert len(controller.worker.covers) == 1


def test_a_loaded_cover_on_the_bus_reaches_the_service(controller, covers, event_bus):
    event_bus.publish("cover_loaded", {"url": URL})
    controller.pump.tick()
    assert covers.key(URL) == _key(URL)


# 4: tests/unit/gui/test_app_cover_fallback.py, on the service
class TestCoverLoadFailedFallback:
    def test_dead_library_url_replaced(self, covers, config, event_bus, monkeypatch):
        config.set("manga", [{
            "title": "Blue Lock",
            "source": "mangapill.com",
            "url": "https://mangapill.com/manga/580/blue-lock",
            "cover_url": _DEAD_URL,
        }])
        import memanga.gui.cover_fallback as cf
        monkeypatch.setattr(cf, "fetch_mangadex_cover", lambda title: _FALLBACK_URL)

        updated = []
        event_bus.subscribe("library_updated", updated.append)

        covers.on_cover_loaded({"url": _DEAD_URL, "error": True})

        assert config.get("manga")[0].get("cover_url") == _FALLBACK_URL
        event_bus.poll()
        assert updated == [{"title": "Blue Lock", "action": "cover"}]

    def test_attempted_once_per_url(self, covers, config, monkeypatch):
        config.set("manga", [{"title": "Blue Lock", "cover_url": _DEAD_URL}])
        calls = []
        import memanga.gui.cover_fallback as cf
        monkeypatch.setattr(cf, "fetch_mangadex_cover",
                            lambda title: calls.append(title) or None)

        covers.on_cover_loaded({"url": _DEAD_URL, "error": True})
        assert calls == ["Blue Lock"]
        # The same broken cover repainting must not re-query MangaDex.
        covers.on_cover_loaded({"url": _DEAD_URL, "error": True})
        assert calls == ["Blue Lock"]

    def test_url_not_in_library_is_noop(self, covers, config, monkeypatch):
        # Search-result covers also flow through cover_loaded; a failed
        # one has no library entry to repair.
        config.set("manga", [{"title": "Other", "cover_url": "https://x/y.jpg"}])
        calls = []
        import memanga.gui.cover_fallback as cf
        monkeypatch.setattr(cf, "fetch_mangadex_cover",
                            lambda title: calls.append(title) or None)

        covers.on_cover_loaded({"url": _DEAD_URL, "error": True})
        assert calls == []

    def test_success_and_offline_events_ignored(self, covers):
        covers.on_cover_loaded({"url": _DEAD_URL})  # no error flag
        covers.on_cover_loaded({"url": _DEAD_URL, "error": True, "offline": True})
        assert covers._fallback_attempted == set()


def test_the_repair_is_skipped_when_the_lookup_is_not_allowed(covers, config, monkeypatch):
    config.set("manga", [{"title": "Blue Lock", "cover_url": _DEAD_URL}])
    config.set("gui.mangadex_cover_fallback", False)
    calls = []
    import memanga.gui.cover_fallback as cf
    monkeypatch.setattr(cf, "fetch_mangadex_cover", lambda title: calls.append(title))
    covers.on_cover_loaded({"url": _DEAD_URL, "error": True})
    assert calls == []
    assert covers._fallback_attempted == set()


# 5
LIBRARY = [
    {"title": "Found"},
    {"title": "Has one", "cover_url": "https://x/has.jpg"},
    {"title": "Tried before", "cover_lookup_failed": True},
    {"title": "Missing"},
]


@pytest.fixture
def lookups(monkeypatch):
    import memanga.gui.cover_fallback as cf

    seen = []

    def lookup(title):
        seen.append(title)
        return _FALLBACK_URL if title == "Found" else None

    monkeypatch.setattr(cf, "fetch_mangadex_cover", lookup)
    return seen


def _entry(config, title):
    return next(m for m in config.get("manga") if m["title"] == title)


def test_backfill_looks_up_titles_without_a_cover(covers, config, event_bus, lookups,
                                                  pauses):
    config.set("manga", [dict(m) for m in LIBRARY])
    updated = []
    event_bus.subscribe("library_updated", updated.append)
    covers.backfill()
    assert lookups == ["Found", "Missing"]
    assert _entry(config, "Found")["cover_url"] == _FALLBACK_URL
    assert _entry(config, "Missing")["cover_lookup_failed"] is True
    assert "cover_url" not in _entry(config, "Missing")
    event_bus.poll()
    assert updated == [{"title": "Found"}]
    assert pauses == [1.0, 1.0]


_BANNER = "https://og.mangadex.org/og-image/manga/11111111-1111-1111-1111-111111111111"
_SERIES = "https://mangadex.org/title/11111111-1111-1111-1111-111111111111"


def test_backfill_replaces_a_stored_mangadex_link_banner(covers, config, event_bus, lookups,
                                                         pauses, monkeypatch):
    # Older versions stored the series page's og:image, a banner with the
    # title as text: it counts as no cover, and the series' own MangaDex
    # address gives the real one.
    import memanga.gui.cover_fallback as cf

    found = []

    def find_cover(config_, domain, url, title):
        found.append((domain, url, title))
        return _FALLBACK_URL if title == "Blue Lock" else None

    monkeypatch.setattr(cf, "find_cover", find_cover)
    config.set("manga", [
        {"title": "Blue Lock", "cover_url": _BANNER, "source": "mangapill.com",
         "sources": [{"source": "mangapill.com", "url": "https://mangapill.com/manga/1"},
                     {"source": "mangadex.org", "url": _SERIES}]},
        {"title": "Akira", "cover_url": _BANNER, "source": "mangadex.org", "url": _SERIES},
        {"title": "Kept", "cover_url": "https://x/kept.jpg"},
    ])
    updated = []
    event_bus.subscribe("library_updated", updated.append)
    covers.backfill()
    assert found == [("mangadex.org", _SERIES, "Blue Lock"), ("mangadex.org", _SERIES, "Akira")]
    assert lookups == []
    assert _entry(config, "Blue Lock")["cover_url"] == _FALLBACK_URL
    # Nothing better found: the banner stays, and is not asked again.
    assert _entry(config, "Akira")["cover_url"] == _BANNER
    assert _entry(config, "Akira")["cover_lookup_failed"] is True
    assert _entry(config, "Kept")["cover_url"] == "https://x/kept.jpg"
    event_bus.poll()
    assert updated == [{"title": "Blue Lock"}]


def _turn_the_lookup_off(config, how):
    if how == "source":
        config.set("sources.disabled", ["mangadex.org", "other.test"])
    else:
        config.set("gui.mangadex_cover_fallback", False)


@pytest.fixture
def turning_off(monkeypatch, config):
    """A MangaDex lookup that turns the lookup off right after its first
    call, as if the user flipped the switch during the pass."""
    import memanga.gui.cover_fallback as cf

    seen = []
    how = []

    def lookup(title):
        seen.append(title)
        _turn_the_lookup_off(config, how[0])
        return None

    monkeypatch.setattr(cf, "fetch_mangadex_cover", lookup)
    return seen, how


@pytest.mark.parametrize("how", ["source", "setting"])
def test_a_backfill_waiting_its_turn_stops_when_the_lookup_is_turned_off(
        controller, covers, config, lookups, how):
    config.set("manga", [{"title": "A"}, {"title": "B"}])
    controller.worker.inline = False
    covers.backfill()
    assert len(controller.worker.jobs_submitted) == 1
    _turn_the_lookup_off(config, how)
    controller.worker.jobs_submitted[0]()
    assert lookups == []
    assert all("cover_lookup_failed" not in m for m in config.get("manga"))


@pytest.mark.parametrize("how", ["source", "setting"])
def test_a_backfill_stops_between_titles_when_the_lookup_is_turned_off(
        covers, config, turning_off, how):
    seen, chosen = turning_off
    chosen.append(how)
    config.set("manga", [{"title": "A"}, {"title": "B"}, {"title": "C"}])
    covers.backfill()
    assert seen == ["A"]
    a, b, c = config.get("manga")
    assert a.get("cover_lookup_failed") is True  # A really was looked up
    assert "cover_lookup_failed" not in b
    assert "cover_lookup_failed" not in c


@pytest.mark.parametrize("how", ["source", "setting"])
def test_a_repair_waiting_its_turn_stops_and_is_forgotten_when_the_lookup_is_turned_off(
        controller, covers, config, lookups, how):
    config.set("manga", [{"title": "Naruto", "cover_url": _DEAD_URL}])
    controller.worker.inline = False
    covers.on_cover_loaded({"url": _DEAD_URL, "error": True})
    assert len(controller.worker.jobs_submitted) == 1
    _turn_the_lookup_off(config, how)
    controller.worker.jobs_submitted[0]()
    assert lookups == []
    assert config.get("manga")[0]["cover_url"] == _DEAD_URL
    # Forgotten, so allowing the lookup again can still repair it.
    assert covers._fallback_attempted == set()


@pytest.mark.parametrize("how", ["source", "setting"])
def test_a_repair_stops_between_titles_when_the_lookup_is_turned_off(
        covers, config, turning_off, how):
    seen, chosen = turning_off
    chosen.append(how)
    # Two entries share one broken URL, so one task covers both.
    config.set("manga", [{"title": "A", "cover_url": _DEAD_URL},
                         {"title": "B", "cover_url": _DEAD_URL}])
    covers.on_cover_loaded({"url": _DEAD_URL, "error": True})
    assert seen == ["A"]
    assert [m["cover_url"] for m in config.get("manga")] == [_DEAD_URL] * 2


@pytest.mark.parametrize("block", ["offline", "closing", "setting", "source"])
def test_backfill_does_nothing_when_blocked(controller, covers, config, lookups, block):
    config.set("manga", [dict(m) for m in LIBRARY])
    if block == "offline":
        controller.network.is_online = False
    elif block == "closing":
        controller.closing = True
    elif block == "setting":
        config.set("gui.mangadex_cover_fallback", False)
    else:
        config.set("sources.disabled", ["mangadex.org"])
    covers.backfill()
    assert lookups == []
    assert "cover_lookup_failed" not in _entry(config, "Missing")


# 6
def test_start_arms_the_backfill_and_recovery_arms_it_sooner(controller, covers):
    controller.start()
    assert covers._start_timer.isActive()
    assert covers._start_timer.interval() == covers_mod.BACKFILL_START_MS == 5000
    covers.on_network_recovered()
    assert covers._recover_timer.isActive()
    assert covers._recover_timer.interval() == covers_mod.BACKFILL_RECOVER_MS == 500


def test_network_recovery_through_the_controller_arms_the_backfill(controller, covers,
                                                                   event_bus):
    event_bus.publish("network_online", {})
    controller.pump.tick()
    assert covers._recover_timer.isActive()


def test_stop_and_shutdown_leave_the_timers_inactive(controller, covers):
    timers = (covers._bump_timer, covers._start_timer, covers._recover_timer)
    covers.start()
    covers.on_network_recovered()
    covers.on_cover_loaded({"url": URL})
    covers.stop()
    assert not any(t.isActive() for t in timers)
    controller.start()
    covers.on_network_recovered()
    controller.shutdown()
    assert not any(t.isActive() for t in timers)
    covers.on_network_recovered()
    assert covers._recover_timer.isActive() is False


def test_timer_slots_log_instead_of_raising(covers, monkeypatch, caplog):
    def broken():
        raise RuntimeError("config broke")

    monkeypatch.setattr(covers, "backfill", broken)
    covers._backfill_slot()
    assert sum(1 for r in caplog.records if r.exc_info) == 1


# 7
def test_without_a_controller_nothing_happens(qapp):
    made = Covers()
    assert made.key("x") == ""
    made.on_cover_fetch_request({"url": "x"})
    made.on_cover_loaded({"url": "x"})
    made.on_cover_loaded({"url": "x", "error": True})
    made.on_network_recovered()
    made.backfill()
    made.start()
    assert made._start_timer.isActive() is False
    assert made._recover_timer.isActive() is False
    assert made.property("revision") == 0


# 8
def test_hue_and_letter_slots(qapp):
    made = Covers()
    assert made.hue("Blue Lock") == 238
    assert made.letter("one") == ord("O")
    assert made.letter("…") == 0


# ── images rendered to files ────────────────────────────────────────

PLACEHOLDER_ID = "p/0/0/0/40x60/6/100"


class InlineExecutor:
    """Runs a submitted call at once (or keeps it while ``hold``)."""

    def __init__(self):
        self.submitted = []
        self.hold = False
        self.shut_down = None

    def submit(self, fn, *args):
        self.submitted.append(args[0])
        if not self.hold:
            fn(*args)

    def shutdown(self, wait=True, cancel_futures=False):
        self.shut_down = (wait, cancel_futures)


@pytest.fixture
def executor():
    return InlineExecutor()


@pytest.fixture
def renders(tmp_path):
    return tmp_path / "cover-renders"


@pytest.fixture
def rendering(controller, tmp_path, renders, executor):
    """Covers with a render folder and the inline executor; the cache's
    folder holds a cover for ``URL``."""
    from PySide6.QtGui import QColor, QImage

    cache = FakeCache(tmp_path / "covers")
    cache.folder.mkdir()
    image = QImage(200, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("#2050a0"))
    assert image.save(str(cache.path_for_key(_key(URL))), "PNG")
    made = Covers(controller, cache, parent=controller, render_dir=renders, executor=executor)
    controller.cover_cache = cache
    controller.attach_covers(made)
    return made


def _local(url):
    from PySide6.QtCore import QUrl

    return QUrl(url).toLocalFile()


def _cover_id(url=URL, size="40x60"):
    return f"u/{_key(url)}/0/0/0/{size}/6/100"


def test_file_is_empty_until_rendered_then_a_file_url(rendering, controller, renders):
    from PySide6.QtGui import QImage

    assert rendering.file(PLACEHOLDER_ID) == ""
    controller.pump.tick()
    url = rendering.file(PLACEHOLDER_ID)
    assert url.startswith("file:")
    path = _local(url)
    assert path.startswith(str(renders))
    image = QImage(path)
    assert (image.width(), image.height()) == (40, 60)
    assert image.pixelColor(0, 0).alpha() == 0  # rounded corner
    assert image.pixelColor(20, 30).alpha() == 255
    assert [p.name for p in renders.iterdir() if p.name.endswith(".part")] == []


def test_a_cached_cover_is_rendered_from_its_file(rendering, controller):
    from PySide6.QtGui import QImage

    rendering.file(_cover_id())
    controller.pump.tick()
    image = QImage(_local(rendering.file(_cover_id())))
    colour = image.pixelColor(20, 30)
    actual = (colour.red(), colour.green(), colour.blue())
    assert all(abs(a - e) <= 1 for a, e in zip(actual, (0x20, 0x50, 0xa0))), actual


@pytest.mark.parametrize("bad", ["", "x", "p/0/0/0/40x60/99/100", "u/zz/0/0/0/40x60/6/100"])
def test_an_invalid_id_renders_nothing(rendering, executor, bad):
    assert rendering.file(bad) == ""
    assert executor.submitted == []


def test_a_pending_id_is_submitted_once(rendering, executor, controller):
    executor.hold = True
    rendering.file(PLACEHOLDER_ID)
    rendering.file(PLACEHOLDER_ID)
    assert executor.submitted == [PLACEHOLDER_ID]
    controller.pump.tick()
    assert rendering.file(PLACEHOLDER_ID) == ""  # still pending


def test_a_failed_render_is_not_retried(rendering, executor, controller, monkeypatch, renders):
    def broken(spec, path_for_key=None):
        raise RuntimeError("no font")

    monkeypatch.setattr(covers_mod.cover_maths, "render", broken)
    assert rendering.file(PLACEHOLDER_ID) == ""
    controller.pump.tick()
    assert rendering.file(PLACEHOLDER_ID) == ""
    assert executor.submitted == [PLACEHOLDER_ID]
    assert list(renders.iterdir()) == []  # no .part left


def test_several_renders_bump_once(rendering, controller):
    seen = Recorder()
    rendering.changed.connect(seen.hit)
    rendering.file(PLACEHOLDER_ID)
    rendering.file(_cover_id())
    controller.pump.tick()
    assert rendering._bump_timer.isActive()
    rendering._bump()
    assert seen.count == 1
    assert rendering.property("revision") == 1


def test_the_folder_is_emptied_at_construction(controller, tmp_path, renders, executor):
    renders.mkdir()
    (renders / "old-1.png").write_bytes(b"x")
    (renders / "old-2.png.part").write_bytes(b"x")
    Covers(controller, FakeCache(tmp_path), parent=controller, render_dir=renders,
           executor=executor)
    assert list(renders.iterdir()) == []


def test_a_cover_arriving_forgets_what_was_drawn_for_its_key(rendering, controller,
                                                             executor, tmp_path):
    other = "https://covers.test/other.jpg"
    rendering.file(_cover_id(other))
    controller.pump.tick()
    old = _local(rendering.file(_cover_id(other)))
    assert executor.submitted == [_cover_id(other)]

    rendering.on_cover_loaded({"url": other})

    assert not _exists(old)
    assert rendering.file(_cover_id(other)) == ""
    assert executor.submitted == [_cover_id(other)] * 2
    controller.pump.tick()
    assert _local(rendering.file(_cover_id(other))) != old  # a new file name


def test_a_render_pending_when_its_cover_arrives_is_drawn_again(rendering, controller,
                                                                executor):
    executor.hold = True
    rendering.file(_cover_id())
    rendering.on_cover_loaded({"url": URL})
    # The held render finishes with the old picture.
    controller.events.publish("cover_rendered", {"id": _cover_id(), "ok": True})
    controller.pump.tick()
    assert rendering.file(_cover_id()) == ""
    assert executor.submitted == [_cover_id()] * 2


def test_old_renders_beyond_the_limit_are_removed(rendering, controller, monkeypatch):
    monkeypatch.setattr(covers_mod, "RENDER_KEPT", 2)
    ids = [f"p/{hue}/0/0/40x60/6/100" for hue in (1, 2, 3)]
    for image_id in ids:
        rendering.file(image_id)
    controller.pump.tick()
    first = rendering._rendered.get(ids[0])
    assert first is None
    assert all(rendering.file(i).startswith("file:") for i in ids[1:])
    assert len(list(rendering._render_dir.iterdir())) == 2


def test_stop_shuts_the_executor_down(rendering, executor):
    rendering.stop()
    assert executor.shut_down == (False, True)
    assert rendering.file(PLACEHOLDER_ID) == ""
    assert executor.submitted == []


def test_without_a_render_folder_there_is_no_file(covers, qapp):
    assert covers.file(PLACEHOLDER_ID) == ""
    assert Covers().file(PLACEHOLDER_ID) == ""


def test_tint_is_the_first_band(qapp):
    from memanga.gui.quick.providers import cover_maths

    assert Covers().tint(238, True) == cover_maths.band_color(238, True)
    assert Covers().tint(400, False) == cover_maths.band_color(40, False)


def test_the_controller_delivers_rendered_images(rendering, controller):
    assert ("cover_rendered", rendering.on_cover_rendered) in controller._subscriptions


def _exists(path):
    import os

    return os.path.exists(path)
