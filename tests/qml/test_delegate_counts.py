"""How many items the long lists build: with hundreds of rows, each list
stays within its own bound instead of building an item for every row.

The chapter list and the supported-sources grid are views: their rows stay
within the viewport plus the view's cache buffer. The library shelf keeps
a light button per card but builds a card's drawn content only within its
600 px band around the viewport. The notifications list holds the newest
100 entries and the download history shows the newest 50. The reader's
strip has one item per row of its page window: the visible pages, the
prefetched ones and one page of slack on each side."""

from __future__ import annotations

import io
import math
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from .series_fakes import Config
from .test_chapter_list import PITCH, _rows, _wait_laid_out, count, online, series  # noqa: F401
from .test_downloads_history import _open as _open_downloads
from .test_downloads_history import _rows as _history_rows
from .test_downloads_history import _saved, history  # noqa: F401  (fixture)
from .test_library_shelf import _cards, _loaded, library_data, shelf  # noqa: F401  (fixtures)
from .test_notifications_page import NOW, noting  # noqa: F401  (fixture)
from .test_notifications_page import _open as _open_notifications
from .test_notifications_page import _rows as _notification_rows
from .test_reader_strip import LIBRARY, TITLE, _items
from .test_reader_strip import _open as _open_reader
from .test_sources_grid import _info
from .test_sources_page import Config as SourcesConfig
from .test_sources_page import State, Worker

LIBRARY_ROWS = 500
CHAPTERS = 300
NOTIFICATIONS = 400
HISTORY_ROWS = 200
SOURCES = 600
READER_PAGES = 200


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


# ── library ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("library_data", [
    [{"title": f"Series {i:03d}", "status": "reading"} for i in range(LIBRARY_ROWS)]])
def test_the_shelf_draws_only_the_cards_near_the_viewport(qtbot, shelf, quick_window, find,
                                                          named_items, assert_quiet):
    page = find(quick_window.window, "page_library")
    grid = find(page, "shelfGrid")
    qtbot.waitUntil(lambda: grid.property("width") > 0, timeout=2000)
    cards = _cards(named_items, page)
    assert len(cards) == LIBRARY_ROWS  # the light buttons, one per card
    qtbot.waitUntil(lambda: any(_loaded(named_items, c) for c in cards), timeout=2000)
    qtbot.wait(50)
    pitch = grid.property("cardHeight") + grid.property("gapY")
    band = grid.property("band")
    rows = math.ceil((grid.property("viewHeight") + 2 * band) / pitch) + 1
    drawn = sum(_loaded(named_items, c) for c in cards)
    assert 0 < drawn <= rows * grid.property("columns")
    assert_quiet(quick_window)


# ── chapters ────────────────────────────────────────────────────────

@pytest.mark.parametrize("count", [CHAPTERS])
def test_the_chapter_list_builds_the_viewport_and_its_cache(qtbot, series, quick_window, find,
                                                             assert_quiet):
    series.nav.openDetail("Berserk")
    slot = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    page = find(quick_window.window, "page_detail")
    qtbot.waitUntil(lambda: find(page, "detailMain").property("width") > 0, timeout=2000)
    series.vm._chapters.toggleAll()
    frame = find(page, "chapterList")
    view = find(page, "chapterRows")
    qtbot.waitUntil(lambda: frame.property("count") == CHAPTERS, timeout=2000)
    _wait_laid_out(qtbot, find, page, CHAPTERS)
    qtbot.waitUntil(lambda: len(_rows(view)) > 0, timeout=2000)
    bound = math.ceil((view.property("height") + 2 * view.property("cacheBuffer")) / PITCH) + 1
    assert len(_rows(view)) <= bound
    assert bound < CHAPTERS / 4
    assert_quiet(quick_window)


# ── notifications ───────────────────────────────────────────────────

def test_the_notifications_list_holds_the_newest_hundred(qtbot, noting, quick_window, find,
                                                         named_items, assert_quiet):
    from memanga.gui.quick.viewmodels.notifications import LIMIT

    for n in range(NOTIFICATIONS):
        noting.state.add("check", f"Found {n} new chapter{'' if n == 1 else 's'}",
                         NOW - timedelta(minutes=n), read=True)
    noting.state.log.sort(key=lambda e: e["timestamp"])
    page = _open_notifications(qtbot, quick_window, find)
    rows = _notification_rows(qtbot, named_items, page, LIMIT)
    assert len(named_items(page, "notificationRow")) == len(rows) == LIMIT < NOTIFICATIONS
    assert_quiet(quick_window)


# ── download history ────────────────────────────────────────────────

def test_the_history_shows_the_newest_fifty(qtbot, history, quick_window, find, named_items,
                                            assert_quiet):
    from memanga.gui.quick.viewmodels.download_history import COLLAPSED

    now = datetime.now()
    for n in range(HISTORY_ROWS):
        _saved(history.state, str(1000 - n), now - timedelta(minutes=n))
    page = _open_downloads(qtbot, quick_window, find)
    rows = _history_rows(qtbot, named_items, page, COLLAPSED)
    assert len(named_items(page, "historyRow")) == len(rows) == COLLAPSED < HISTORY_ROWS
    assert_quiet(quick_window)


# ── supported sources ───────────────────────────────────────────────

@pytest.fixture
def many_sources(quick_services, monkeypatch):
    """The Sources page's view-model over SOURCES scrapers."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core import source_list
    from memanga.gui.quick.viewmodels.sources import SourcesViewModel

    catalog = [_info(f"src{n:03d}.example") for n in range(SOURCES)]
    monkeypatch.setattr(source_list, "counts", lambda config, catalog: (SOURCES, SOURCES, 0))
    controller = SimpleNamespace(
        config=SourcesConfig({"manga": [], "sources.disabled": []}), state=State(),
        events=EventBus(), worker=Worker(), closing=False,
        network=SimpleNamespace(is_online=True), toast=lambda text, kind="info": None)
    quick_services.sources.close()
    vm = SourcesViewModel(controller, quick_services.nav, catalog=lambda: list(catalog),
                          now=lambda: NOW)
    quick_services.sources = vm
    yield vm
    vm.close()


def test_the_sources_grid_builds_the_viewport_and_its_cache(qtbot, many_sources, quick_window,
                                                            find, named_items, assert_quiet):
    quick_window.services.nav.go("sources")
    page = find(quick_window.window, "page_sources")
    grid = find(page, "sourcesGrid")
    qtbot.waitUntil(lambda: grid.property("width") > 0
                    and grid.property("count") == SOURCES, timeout=2000)
    qtbot.waitUntil(lambda: len(named_items(page, "sourceTile")) > 0, timeout=2000)
    rows = math.ceil((grid.property("height") + 2 * grid.property("cacheBuffer"))
                     / grid.property("cellHeight")) + 1
    bound = rows * grid.property("columns")
    assert len(named_items(page, "sourceTile")) <= bound
    assert bound < SOURCES / 4
    assert_quiet(quick_window)


# ── reader ──────────────────────────────────────────────────────────

@pytest.fixture
def long_reader(quick_services, tmp_path):
    """The reader over one series whose chapter 1 has READER_PAGES pages of
    800 x 1200."""
    from PIL import Image

    from memanga.gui.quick.viewmodels.reader import ReaderViewModel
    from memanga.state import State as RealState

    config = Config({"manga": [dict(m) for m in LIBRARY]})
    config.download_dir = str(tmp_path / "downloads")
    state = RealState(config_dir=tmp_path / "state")
    folder = Path(config.download_dir) / TITLE
    folder.mkdir(parents=True)
    buffer = io.BytesIO()
    Image.new("RGB", (800, 1200), (90, 120, 150)).save(buffer, "PNG")
    with zipfile.ZipFile(folder / f"{TITLE} - Chapter 1.cbz", "w") as archive:
        for i in range(READER_PAGES):
            archive.writestr(f"page{i:03d}.png", buffer.getvalue())
    state.add_downloaded_chapter(TITLE, "1")
    quick_services.reader.close()
    vm = ReaderViewModel(SimpleNamespace(config=config, state=state), quick_services.nav)
    quick_services.reader = vm
    yield vm
    vm.close()


def test_the_strip_builds_only_its_page_window(qtbot, long_reader, quick_window, find,
                                              assert_quiet):
    from memanga.gui.quick.reader.window_plan import PAGE_PREFETCH_AHEAD, PAGE_PREFETCH_BEHIND

    _activate(qtbot, quick_window)
    _page, strip = _open_reader(qtbot, quick_window, find)
    window = long_reader.window

    def bound(items):
        shortest = max(1.0, min(item.property("height") for item in items))
        visible = math.ceil(strip.property("height") / shortest) + 1
        return visible + PAGE_PREFETCH_AHEAD + PAGE_PREFETCH_BEHIND + 2

    def settled():
        items = _items(strip)
        if not items or len(items) != window.count:
            return False
        return window.count <= bound(items)

    qtbot.waitUntil(settled, timeout=5000)
    assert window.count < READER_PAGES
    long_reader.goToPage(READER_PAGES)
    qtbot.waitUntil(lambda: window.rowOf(str(READER_PAGES - 1)) >= 0 and settled(),
                    timeout=5000)
    assert window.rowOf("0") < 0
    assert_quiet(quick_window)
