"""The reader's page window: which pages are decoded, kept and shown (the
widget reader's page-window, raster and size-correction tests). A fake
loader records the requests; results are handed in directly; deferred
passes and the resize debounce are run by the test; nothing sleeps."""

from __future__ import annotations

import logging
from dataclasses import replace

import pytest

from memanga.gui.quick.reader.layout import Anchor
from memanga.gui.quick.reader.page_files import DECODE_TOO_LARGE
from memanga.gui.quick.reader.image_cache import ImageCache
from memanga.gui.quick.reader import paged as paged_module
from memanga.gui.quick.reader import retired
from memanga.gui.quick.reader import window as window_module
from memanga.gui.quick.reader.position import PagedPlace, Saved
from memanga.gui.quick.reader.window import (EMPTY, FAILED, PREVIEW, SHARP, TOO_LARGE,
                                             PageWindow)

from .page_fakes import FakeLoader, deliver, image, pages

WIDTH, HEIGHT = 1100, 696
RASTER = (720, 1080)  # an 800 x 1200 page in the medium column, ratio 1
STATE, TILES, MESSAGE, DESCRIPTION, CAN_RETRY = 6, 7, 9, 10, 11


def key(page, raster=RASTER):
    return (page, raster[0], raster[1])


class Strip:
    """A window on a fake loader, its deferred passes and its signals."""

    def __init__(self, refs, *, cache=None, ratio=1.0, viewport=(WIDTH, HEIGHT), saved=None,
                 options=None, clock=None):
        self.loader = FakeLoader()
        self.deferred = []
        self.window = PageWindow(None, loader=self.loader, cache=cache,
                                 defer=self.deferred.append, clock=clock)
        self.scrolls = []
        self.signals = []
        self.places = []
        self.window.place_requested.connect(lambda x, y: self.places.append((x, y)))
        self.window.place_requested.connect(lambda _x, y: self.scrolls.append(y))
        self.window.place_requested.connect(lambda _x, _y: self.signals.append("scroll"))
        self.window.geometry_changed.connect(lambda: self.signals.append("geometry"))
        self.window.rows_changed.connect(lambda: self.signals.append("rows"))
        if viewport is not None:
            self.window.set_viewport(viewport[0], viewport[1], ratio)
        self.window.open(refs, saved, options=options)

    def row(self, page):
        for row in self.window.rows():
            if row[1] == page:
                return row
        return None

    def pages_kept(self):
        return [row[1] for row in self.window.rows()]

    def new_requests(self, since):
        return self.loader.requests[since:]

    def run_deferred(self):
        passes, self.deferred[:] = list(self.deferred), []
        for deferred in passes:
            deferred()


@pytest.fixture
def strip(qapp):
    made = []

    def make(refs=None, **kw):
        made.append(Strip(refs if refs is not None else pages(40), **kw))
        return made[-1]

    yield make
    for each in made:
        each.window.shutdown()


# 12
def test_open_decodes_only_the_window_visible_first(strip):
    s = strip()
    assert s.loader.requests == [key(0), key(1), key(2), key(3)]
    assert s.loader.cancels[-1] == {key(0), key(1), key(2), key(3)}
    assert s.pages_kept() == [0, 1, 2, 3, 4]
    assert s.scrolls == [0.0]
    assert (s.window.content_width, s.window.content_height) == (1100, 40 * 1080 + 40)


def test_nothing_is_requested_before_the_strip_reports_its_size(strip):
    s = strip(viewport=None)
    assert s.loader.requests == [] and s.window.rows() == []
    s.window.set_viewport(WIDTH, HEIGHT, 1.0)
    assert s.loader.requests == [key(0), key(1), key(2), key(3)]


# 13
def test_scrolling_moves_the_window_and_travel_flips_with_the_dominant_page(strip):
    s = strip()
    s.window.scrolled(0, 5 * 1080)
    # The visible page, three ahead, then one behind.
    assert s.new_requests(4) == [key(5), key(6), key(7), key(8), key(4)]
    assert s.pages_kept() == list(range(3, 10))
    # Up a little: page 5 still dominates, travel stays down (page 4 is
    # still queued; page 3 is the one behind now).
    mark = len(s.loader.requests)
    s.window.scrolled(0, 5 * 1080 - 100)
    assert s.new_requests(mark) == [key(3)]
    assert s.window.travel == 1
    # Page 4 now dominates: three behind (now ahead), one the other way.
    mark = len(s.loader.requests)
    s.window.scrolled(0, 5 * 1080 - 400)
    assert s.window.travel == -1
    assert s.new_requests(mark) == [key(2), key(1)]
    assert s.pages_kept() == list(range(0, 8))


def test_a_scroll_inside_one_page_requests_nothing(strip):
    s = strip()
    s.window.scrolled(0, 5 * 1080)
    mark, cancels = len(s.loader.requests), len(s.loader.cancels)
    s.signals.clear()
    s.window.scrolled(0, 5 * 1080 + 1)
    s.window.scrolled(0, 5 * 1080 + 200)
    assert len(s.loader.requests) == mark and len(s.loader.cancels) == cancels
    assert s.signals == []


# 14
def test_scrolling_keeps_memory_bounded(strip):
    s = strip()
    for page in range(4):
        deliver(s.window, s.loader, key(page))
    assert set(s.window.shown) == {0, 1, 2, 3}
    s.window.scrolled(0, 20 * 1080)
    assert s.loader.cancels[-1] == {key(p) for p in range(19, 24)}
    assert s.window.shown == {}
    assert s.pages_kept() == list(range(18, 25))


def test_previews_are_released_outside_the_reading_window(strip):
    s = strip()
    deliver(s.window, s.loader, key(0))
    s.window.set_viewport(WIDTH, HEIGHT, 2.0)  # now wanted at 800 x 1200
    assert s.row(0)[STATE] == PREVIEW
    s.window.scrolled(0, 30 * 1080)
    assert 0 not in s.window.shown and s.row(0) is None


# 15
def test_a_delivered_raster_makes_the_page_sharp(strip):
    s = strip()
    assert s.row(0)[STATE] == EMPTY and s.row(0)[TILES] == []
    deliver(s.window, s.loader, key(0))
    row = s.row(0)
    assert row[STATE] == SHARP and row[DESCRIPTION] == "Shown"
    serial = s.window.serial
    assert row[TILES] == [{"source": f"image://page/{serial}/0/720/1080/0",
                           "fx": 0.0, "fy": 0.0, "fw": 1.0, "fh": 1.0}]
    assert s.window.image(serial, 0, 720, 1080) is s.window.shown[0][1]
    assert s.window.image(serial + 1, 0, 720, 1080) is None
    assert s.window.image(serial, 0, 700, 1080) is None


def test_a_result_for_another_token_changes_nothing(strip):
    s = strip()
    rows = s.window.rows()
    deliver(s.window, s.loader, key(0), token=s.loader.token - 1)
    assert s.window.rows() == rows and len(s.window._cache) == 0


# 16
def test_a_cached_raster_is_shown_without_a_request(strip):
    s = strip()
    for page in range(4):
        deliver(s.window, s.loader, key(page))
    s.window.scrolled(0, 20 * 1080)
    mark = len(s.loader.requests)
    s.window.scrolled(0, 0)
    assert not set(s.new_requests(mark)) & {key(p) for p in range(4)}
    # Going up: kept are page 0 and one below it, plus the slack page.
    assert s.pages_kept() == [0, 1, 2]
    assert [s.row(p)[STATE] for p in range(3)] == [SHARP] * 3


# 17
def test_older_raster_previews_an_empty_page_only(strip):
    s2 = strip(pages(40, 2000, 3000))
    deliver(s2.window, s2.loader, key(0))
    s2.window.set_viewport(WIDTH, HEIGHT, 2.0)
    assert s2.row(0)[STATE] == PREVIEW
    assert s2.row(0)[DESCRIPTION] == "Shown, sharpening"
    assert key(0, (1440, 2160)) in s2.loader.requests
    deliver(s2.window, s2.loader, key(0, (1440, 2160)))
    assert s2.row(0)[STATE] == SHARP
    # A late result at the old raster never replaces the sharp one ...
    deliver(s2.window, s2.loader, key(0))
    assert s2.window.shown[0][0] == key(0, (1440, 2160))
    # ... but stands in for a page with nothing yet.
    assert s2.row(1)[STATE] == EMPTY
    deliver(s2.window, s2.loader, key(1))
    assert s2.row(1)[STATE] == PREVIEW
    assert s2.row(1)[TILES][0]["source"].endswith("/1/720/1080/0")


# 18
def test_failed_page_shows_placeholder_and_is_not_retried(strip):
    s = strip()
    deliver(s.window, s.loader, key(0), failed=True)
    row = s.row(0)
    assert row[STATE] == FAILED and row[TILES] == []
    assert row[MESSAGE] == "Page 1 couldn't be loaded."
    assert row[DESCRIPTION] == "Couldn't be loaded"
    s.window.scrolled(0, 5 * 1080)
    mark = len(s.loader.requests)
    s.window.scrolled(0, 0)
    assert key(0) not in s.new_requests(mark)
    assert s.row(0)[STATE] == FAILED


def test_a_failure_at_a_raster_no_longer_wanted_is_ignored(strip):
    s = strip(pages(40, 2000, 3000))
    s.window.set_viewport(WIDTH, HEIGHT, 2.0)
    deliver(s.window, s.loader, key(1), failed=True)
    assert s.row(1)[STATE] == EMPTY and 1 not in s.window.failed


def test_over_limit_page_says_it_is_too_large(strip):
    refs = pages(10)
    refs[0] = replace(refs[0], width=70000, height=70000)
    s = strip(refs)
    assert all(request[0] != 0 for request in s.loader.requests)
    row = s.row(0)
    assert row[STATE] == TOO_LARGE and row[DESCRIPTION] == "Too large to show"
    assert row[MESSAGE] == "Page 1 is too large to show (70000 x 70000 pixels)."
    assert row[4:6] == RASTER  # laid out as an unknown size
    deliver(s.window, s.loader, key(2), failed=True, reason=DECODE_TOO_LARGE)
    assert s.row(2)[STATE] == TOO_LARGE
    assert s.row(2)[MESSAGE] == "Page 3 is too large to show."


# 19
def test_real_sizes_lay_out_again_once_holding_the_position(strip):
    s = strip()
    s.window.scrolled(0, 2 * 1080 + 540)  # half way down page 3
    deliver(s.window, s.loader, key(0), natural=(1000, 1000))
    deliver(s.window, s.loader, key(1), natural=(800, 600))
    assert len(s.deferred) == 1
    assert s.window.geometry.sizes[0] == RASTER  # nothing laid out yet
    assert 0 not in s.window.shown  # the image at the wrong shape is not used
    mark, s.scrolls[:] = len(s.loader.requests), []
    s.run_deferred()
    assert s.window.geometry.sizes[:3] == ((720, 720), (720, 540), RASTER)
    assert s.scrolls == [720 + 540 + 540]
    assert key(1, (720, 540)) in s.new_requests(mark)


def test_a_correction_pass_for_an_older_chapter_does_nothing(strip):
    s = strip()
    deliver(s.window, s.loader, key(0), natural=(1000, 1000))
    s.window.open(pages(5))
    s.scrolls[:] = []
    s.run_deferred()
    assert s.scrolls == [] and s.window.geometry.sizes[0] == RASTER


# 20
def test_hidpi_raster_is_one_pixel_per_device_pixel(strip):
    s = strip(pages(40, 2000, 3000), ratio=2.0)
    assert s.loader.requests[0] == key(0, (1440, 2160))
    capped = strip(ratio=2.0)
    assert capped.loader.requests[0] == key(0, (800, 1200))


def test_ratio_change_rerasters_and_keeps_pixels(strip):
    s = strip(pages(40, 2000, 3000))
    deliver(s.window, s.loader, key(0))
    s.window.set_viewport(WIDTH, HEIGHT, 2.0)
    assert s.row(0)[STATE] == PREVIEW
    assert s.row(0)[TILES][0]["source"].endswith("/0/720/1080/0")
    assert key(0, (1440, 2160)) in s.loader.requests


def test_a_page_at_its_natural_size_requests_nothing_on_a_ratio_change(strip):
    s = strip(pages(40, 720, 1080))
    for page in range(4):
        deliver(s.window, s.loader, key(page))
    mark = len(s.loader.requests)
    s.window.set_viewport(WIDTH, HEIGHT, 2.0)
    assert s.new_requests(mark) == []
    assert s.row(0)[STATE] == SHARP


# 21
def test_a_height_change_lays_nothing_out(strip):
    s = strip()
    geometry = s.window.geometry
    s.window.set_viewport(WIDTH, 500, 1.0)
    assert s.window.geometry is geometry
    assert not s.window._resize_timer.isActive()


def test_a_column_change_lays_out_once_after_the_debounce(strip):
    s = strip()
    s.window.scrolled(0, 2 * 1080 + 540)
    geometry = s.window.geometry
    s.window.set_viewport(600, HEIGHT, 1.0)
    assert s.window.geometry is geometry
    assert s.window._resize_timer.isActive()
    s.window._resize_timer.stop()
    s.scrolls[:] = []
    s.window._on_resize_timeout()
    assert s.window.geometry.column == 568
    assert s.window.geometry.sizes[0] == (568, 852)
    assert s.scrolls == [2 * 852 + 426]


def test_another_width_in_the_same_column_centres_at_once(strip):
    s = strip()
    s.window.set_viewport(1300, HEIGHT, 1.0)
    assert s.window.geometry.x(0) == 290
    assert not s.window._resize_timer.isActive()
    assert s.window.geometry.offsets[1] == 1080


# 22
def test_a_tall_raster_is_three_tiles(strip):
    s = strip(pages(3, 800, 9000), ratio=2.0)
    assert s.loader.requests[0] == key(0, (800, 9000))
    deliver(s.window, s.loader, key(0, (800, 9000)))
    tiles = s.row(0)[TILES]
    assert [t["source"].rsplit("/", 1)[1] for t in tiles] == ["0", "1", "2"]
    assert tiles[0]["fy"] == 0.0
    for before, after in zip(tiles, tiles[1:]):
        assert before["fy"] + before["fh"] == pytest.approx(after["fy"])
    assert tiles[-1]["fy"] + tiles[-1]["fh"] == pytest.approx(1.0)
    assert all(t["fx"] == 0.0 and t["fw"] == 1.0 for t in tiles)


# 23
def test_leaving_the_reader_releases_pages(strip):
    s = strip()
    deliver(s.window, s.loader, key(0))
    s.loader.calls.clear()
    s.window.close()
    assert s.loader.calls == ["reset"]
    assert s.window.rows() == [] and len(s.window._cache) == 0
    assert (s.window.content_width, s.window.content_height) == (0, 0)


def test_close_stops_the_page_workers(strip):
    s = strip()
    s.window.shutdown()
    assert "shutdown" in s.loader.calls


def test_previous_chapter_results_are_ignored(strip):
    s = strip()
    old = s.loader.token
    s.window.open(pages(5))
    deliver(s.window, s.loader, key(0), token=old)
    assert s.row(0)[STATE] == EMPTY
    s.window.close()
    # The closed window has no pages: the result names its size itself.
    deliver(s.window, s.loader, key(0), natural=(800, 1200), token=old + 1)
    assert s.window.rows() == []


# 24
def test_cache_budget_holds_while_reading_through(strip):
    one = image(*RASTER).sizeInBytes()
    budget = 6 * one
    s = strip(cache=ImageCache(budget))
    delivered = set()
    for page in range(40):
        s.window.scrolled(0, page * 1080)
        for wanted in list(s.loader.pending):
            if wanted not in delivered:
                delivered.add(wanted)
                deliver(s.window, s.loader, wanted)
        assert s.window._cache.total_bytes <= budget
        assert len(s.window.shown) <= len(s.window.rows()) <= 7
    assert s.row(39)[STATE] == SHARP


# 25
def test_an_error_taking_a_page_is_logged_and_kept_in(strip, monkeypatch, caplog):
    s = strip()

    def broken(*_args):
        raise RuntimeError("bad page")

    monkeypatch.setattr(s.window, "_page_ready", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        deliver(s.window, s.loader, key(0))
    assert any("could not take page" in r.getMessage() for r in caplog.records)


def _functions(tree):
    """``Class.method`` or ``function`` -> its node, nested ones by their
    full dotted name."""
    import ast

    found = {}

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                if not isinstance(child, ast.ClassDef):
                    found[name] = child
                visit(child, name + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def _called(node, name):
    """Whether ``node`` calls ``name`` (as ``name(...)`` or ``x.name(...)``)."""
    import ast

    return any(isinstance(call, ast.Call) and (
        (isinstance(call.func, ast.Name) and call.func.id == name)
        or (isinstance(call.func, ast.Attribute) and call.func.attr == name))
        for call in ast.walk(node))


def _callers(functions, name):
    return {qualified for qualified, node in functions.items()
            if qualified.rsplit(".", 1)[-1] != name and _called(node, name)}


def test_reader_never_scales_images_on_the_interface_thread():
    """Pages are decoded at their raster size on the workers; the window
    and the page provider only look images up and cut tiles. The one
    scaling call is the page loader's, and it runs on the loader's pool:
    ``scale_page`` <- ``render_page`` <- ``PageLoader._render_and_emit``
    <- ``PageLoader._run``, which is only handed to the pool's submit."""
    import ast
    from pathlib import Path

    import memanga.gui.quick as quick

    root = Path(quick.__file__).parent
    loader = root / "reader" / "page_files.py"
    sources = [*sorted((root / "reader").glob("*.py")),
               *sorted((root / "providers").glob("page*.py"))]
    assert len(sources) >= 6 and loader in sources
    for source in sources:
        if source != loader:
            assert "scaled(" not in source.read_text(encoding="utf-8"), source.name

    text = loader.read_text(encoding="utf-8")
    tree = ast.parse(text)
    functions = _functions(tree)
    scaling = [call for call in ast.walk(tree) if isinstance(call, ast.Call)
               and isinstance(call.func, ast.Attribute) and call.func.attr == "scaled"]
    assert len(scaling) == text.count("scaled(") == 1
    assert _callers(functions, "scaled") == {"scale_page"}
    assert _callers(functions, "scale_page") == {"render_page"}
    assert _callers(functions, "render_page") == {"PageLoader._render_and_emit"}
    assert _callers(functions, "_render_and_emit") == {"PageLoader._run"}
    # The loader's ``_run`` is never called directly, only given to its
    # pool, once.
    assert _callers(functions, "_run") == set()
    (page_loader,) = [node for node in tree.body
                      if isinstance(node, ast.ClassDef) and node.name == "PageLoader"]
    runs = [node for node in ast.walk(page_loader)
            if isinstance(node, ast.Attribute) and node.attr == "_run"]
    handed = [call.args[0] for call in ast.walk(functions["PageLoader.request"])
              if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
              and call.func.attr == "submit"]
    assert len(runs) == 1 and handed == runs


# ── S52: the saved place, failed slots, Retry ───────────────────────

CHAPTER_HEIGHT = 40 * 1080 + 40
MAXIMUM = CHAPTER_HEIGHT - HEIGHT


# 5
def test_continuous_resume_decodes_restored_position(strip):
    s = strip(saved=Saved(anchor=Anchor(12, 0.4)))
    y = 12 * 1080 + 0.4 * 1080
    assert s.scrolls == [pytest.approx(y)]
    assert s.signals.index("geometry") < s.signals.index("scroll")
    assert s.loader.requests[:2] == [key(12), key(13)]
    assert all(request[0] >= 11 for request in s.loader.requests)
    assert s.window.restoring is False
    assert s.window.anchor() == Anchor(12, pytest.approx(0.4))


def test_a_saved_place_past_the_range_stops_at_its_end(strip):
    s = strip(saved=Saved(anchor=Anchor(39, 0.9)))
    assert s.scrolls == [pytest.approx(MAXIMUM)]


# 6
def test_a_ratio_record_resolves_through_the_real_layout(strip):
    s = strip(viewport=None, saved=Saved(ratio=0.5))
    assert s.scrolls == []
    s.window.set_viewport(WIDTH, HEIGHT, 1.0)
    assert s.scrolls == [pytest.approx(0.5 * MAXIMUM, abs=1)]
    assert s.window.anchor().page == int(0.5 * MAXIMUM) // 1080


# 7
def test_the_user_scrolling_first_drops_the_saved_place(strip):
    s = strip(viewport=None, saved=Saved(anchor=Anchor(12, 0.4)))
    s.window.scrolled(0, 0.0, True)
    assert s.window.restoring is False
    s.window.set_viewport(WIDTH, HEIGHT, 1.0)
    assert s.scrolls == []
    assert s.loader.requests[0] == key(0)


def test_the_readers_own_scroll_keeps_the_saved_place(strip):
    s = strip(viewport=None, saved=Saved(anchor=Anchor(12, 0.4)))
    s.window.scrolled(0, 0.0, False)
    assert s.window.restoring is True


# 8
def test_anchor_is_the_saved_place_while_restoring(strip):
    s = strip(viewport=None, saved=Saved(anchor=Anchor(12, 0.4)))
    assert s.window.restoring is True
    assert s.window.anchor() == Anchor(12, 0.4)
    assert s.window.position() == (Anchor(12, 0.4), 0.0, 0.0, True)
    assert s.window.place() is None
    s.window.set_viewport(WIDTH, HEIGHT, 1.0)
    anchor, y, maximum, restoring = s.window.position()
    assert (anchor.page, restoring) == (12, False)
    assert y == pytest.approx(12 * 1080 + 432)
    assert maximum == pytest.approx(MAXIMUM)
    assert s.window.place() == (12, pytest.approx(y))


def test_a_start_at_the_top_is_no_restore(strip):
    s = strip(saved=Saved(anchor=Anchor(0, 0.0)))
    assert s.window.restoring is False
    assert s.scrolls == [0.0]


def _small_third_page():
    refs = pages(40)
    refs[3] = replace(refs[3], width=200, height=30)
    return refs


SMALL = (200, 30)
BELOW = 3 * 1080 + 30 + 1080 + 540  # half way down page 6 (index 5)


# 9
def test_failed_small_page_keeps_its_message_readable(strip):
    s = strip(_small_third_page())
    assert key(3, SMALL) in s.loader.requests
    s.window.scrolled(0, BELOW)
    s.scrolls.clear()
    deliver(s.window, s.loader, key(3, SMALL), failed=True)
    row = s.row(3)
    assert row[4:6] == (240, 96)
    assert row[STATE] == FAILED and row[CAN_RETRY] is True
    assert s.window.geometry.offsets[4] == 3 * 1080 + 96
    assert s.scrolls == [pytest.approx(BELOW + 96 - 30)]
    assert row[2] == (1100 - 240) // 2


def test_a_too_large_small_page_gets_the_smaller_slot(strip):
    s = strip(_small_third_page())
    deliver(s.window, s.loader, key(3, SMALL), failed=True, reason=DECODE_TOO_LARGE)
    row = s.row(3)
    assert row[4:6] == (240, 64)
    assert row[STATE] == TOO_LARGE and row[CAN_RETRY] is False


def test_a_failed_page_of_full_size_moves_nothing(strip):
    s = strip()
    s.window.scrolled(0, 2 * 1080)
    s.scrolls.clear()
    deliver(s.window, s.loader, key(2), failed=True)
    assert s.scrolls == []
    assert s.row(2)[4:6] == RASTER


# 10
def test_failed_page_retries_once_per_request(strip):
    s = strip(_small_third_page())
    s.window.scrolled(0, BELOW)
    deliver(s.window, s.loader, key(3, SMALL), failed=True)
    mark = len(s.loader.requests)
    s.scrolls.clear()
    assert s.window.retry(3) is True
    assert s.new_requests(mark) == [key(3, SMALL)]
    assert s.row(3)[STATE] == EMPTY and s.row(3)[4:6] == SMALL
    assert s.window.retry(3) is False
    assert s.new_requests(mark) == [key(3, SMALL)]


def test_retry_keeps_the_reading_position(strip):
    s = strip(_small_third_page())
    s.window.scrolled(0, BELOW)
    deliver(s.window, s.loader, key(3, SMALL), failed=True)
    s.scrolls.clear()
    s.window.retry(3)
    assert s.scrolls == [pytest.approx(BELOW)]
    assert s.window.geometry.offsets[4] == 3 * 1080 + 30


def test_a_too_large_page_is_never_retried(strip):
    refs = pages(10)
    refs[0] = replace(refs[0], width=70000, height=70000)
    s = strip(refs)
    mark = len(s.loader.requests)
    assert s.window.retry(0) is False
    deliver(s.window, s.loader, key(1), failed=True, reason=DECODE_TOO_LARGE)
    assert s.window.retry(1) is False
    assert s.new_requests(mark) == []
    assert s.window.retry(99) is False


# 11
def test_retry_visible_retries_only_failed_pages_on_screen(strip):
    s = strip()
    deliver(s.window, s.loader, key(0), failed=True)
    deliver(s.window, s.loader, key(1), failed=True)
    mark = len(s.loader.requests)
    assert s.window.retry_visible() == 1  # only the first page is on screen
    assert s.new_requests(mark) == [key(0)]
    assert 1 in s.window.failed and 0 not in s.window.failed


# ── S53: single pages and two-page spreads ──────────────────────────

SINGLE = {"mode": "single"}
DOUBLE = {"mode": "double"}
FITTED = (440, 660)  # an 800 x 1200 page fitted to the 1100 x 696 view


def paged_key(page, raster=FITTED):
    return (page, raster[0], raster[1])


# 11
def test_single_mode_prefetches_next_pages(strip):
    s = strip(options=SINGLE)
    assert s.loader.requests == [paged_key(0), paged_key(1), paged_key(2), paged_key(3)]
    assert s.pages_kept() == [0]
    assert (s.window.view_count(), s.window.view_at()) == (40, 0)
    assert s.row(0)[2:6] == (330, 18, 440, 660)


def test_double_mode_prefetches_whole_spreads(strip):
    s = strip(options=DOUBLE)
    assert s.window.views[:4] == [(0, 0), (1, 2), (3, 4), (5, 6)]
    assert s.loader.requests == [paged_key(page) for page in range(7)]
    assert s.pages_kept() == [0]


# 12
def test_prefetched_view_shows_at_once_on_a_visible_reader(strip):
    s = strip(options=SINGLE)
    deliver(s.window, s.loader, paged_key(1))
    assert s.pages_kept() == [0]  # decoded ahead, not shown yet
    assert s.window.step(1) is True
    assert s.pages_kept() == [1]
    assert s.row(1)[STATE] == SHARP
    assert s.window.view_at() == 1


def test_resize_then_page_turn_shows_the_page_at_once(strip):
    s = strip(options=SINGLE)
    s.window.set_viewport(WIDTH, 596, 1.0)
    assert s.window.geometry.sizes[0] == FITTED  # nothing before the debounce
    s.window._on_resize_timeout()
    small = (373, 560)
    assert s.window.geometry.sizes[0] == small
    assert paged_key(1, small) in s.loader.requests
    deliver(s.window, s.loader, paged_key(1, small))
    s.window.step(1)
    assert s.row(1)[STATE] == SHARP


def test_travel_backward_flips_the_plan_and_the_ends_stop(strip):
    s = strip(options=SINGLE)
    assert s.window.step(-1) is False
    s.window.go_to_view(10)
    mark = len(s.loader.requests)
    s.window.step(-1)
    assert s.window.travel == -1
    # View 9, then three back and one forward (view 10 is asked already).
    assert s.new_requests(mark) == [paged_key(8), paged_key(7), paged_key(6)]
    s.window.go_to_view(39)
    rows, mark = s.window.rows(), len(s.loader.requests)
    assert s.window.step(1) is False
    assert s.window.go_to_view(39) is False
    assert s.window.rows() == rows and s.new_requests(mark) == []


# 13
def test_a_turn_requests_the_reading_corner(strip):
    s = strip(viewport=(600, HEIGHT),
              options={"mode": "single", "fit": "original", "direction": "rtl"})
    assert s.places == [(236.0, 0.0)]
    s.window.step(1)
    assert s.places[-1] == (236.0, 0.0)
    s.window.step(-1, land_bottom=True)
    assert s.places[-1] == (236.0, 540.0)


# 14
def test_layout_switch_keeps_the_page(strip):
    s = strip()
    s.window.scrolled(0, 5 * 1080)
    deliver(s.window, s.loader, key(5))
    assert s.window.set_layout("single") is True
    assert s.window.current_page == 5 and s.pages_kept() == [5]
    assert s.places[-1] == (0.0, 0.0)
    # The strip's pixels stay and show until the fitted ones come.
    assert s.window._cache.get(key(5)) is not None
    assert s.row(5)[STATE] == PREVIEW
    assert s.window.set_layout("single") is False
    assert s.window.set_layout("sideways") is False
    assert s.window.set_layout("double") is True
    assert s.window.current_page == 5 and s.pages_kept() == [5, 6]
    s.window.go_to_page(7)
    assert s.window.set_layout("single") is True
    assert s.window.current_page == 7
    assert s.window.set_layout("continuous") is True
    assert s.places[-1] == (0.0, 7 * 1080.0)
    assert s.window.anchor() == Anchor(7, 0.0)
    assert s.window.view_count() == 0


# 15
def test_open_lays_out_once_at_the_final_size(strip, monkeypatch):
    calls = []
    real = paged_module.lay_out

    def counting(*args, **kwargs):
        calls.append(args[2])
        return real(*args, **kwargs)

    monkeypatch.setattr(paged_module, "lay_out", counting)
    s = strip(viewport=None, options=SINGLE)
    assert calls == [] and s.window.rows() == []
    s.window.set_viewport(WIDTH, HEIGHT, 1.0)
    assert calls == [(WIDTH, HEIGHT)]
    assert s.signals.count("geometry") == 1 and s.places == [(0.0, 0.0)]


# 16
def test_resize_refits_once_after_the_debounce(strip):
    s = strip(options={"mode": "single", "fit": "width"})
    assert s.window.geometry.sizes[0] == (1064, 1596)
    s.window.scrolled(0, 468)
    s.signals.clear()
    s.window.set_viewport(900, HEIGHT, 1.0)
    assert s.signals == [] and s.window.geometry.sizes[0] == (1064, 1596)
    s.window._on_resize_timeout()
    assert s.window.geometry.sizes[0] == (864, 1296)
    assert s.signals.count("geometry") == 1
    # The point at the centre of the view stays there.
    _x, y = s.places[-1]
    assert (y + HEIGHT / 2) / s.window.content_height == pytest.approx(0.5, abs=1 / 1332)


def test_resize_keeps_a_page_read_from_its_top(strip):
    s = strip(options={"mode": "single", "fit": "width"})
    s.window.set_viewport(900, HEIGHT, 1.0)
    s.window._on_resize_timeout()
    assert s.places[-1] == (0.0, 0.0)


# 17
def test_two_up_wide_page_is_alone_and_steps_return(strip):
    refs = pages(8)
    refs[3] = replace(refs[3], width=1600, height=1200)
    s = strip(refs, options=DOUBLE)
    assert s.window.views == [(0, 0), (1, 2), (3, 3), (4, 5), (6, 7)]
    s.window.step(1)
    s.window.step(1)
    assert s.pages_kept() == [3]
    s.window.step(1)
    assert s.pages_kept() == [4, 5]
    s.window.step(-1)
    s.window.step(-1)
    assert s.pages_kept() == [1, 2]


# 18
def test_size_correction_in_double_keeps_the_current_page_a_view_start(strip):
    s = strip(options=DOUBLE)
    s.window.go_to_page(3)
    assert s.pages_kept() == [3, 4]
    deliver(s.window, s.loader, paged_key(4), natural=(1600, 1200))
    s.run_deferred()
    assert s.window.views[:4] == [(0, 0), (1, 2), (3, 3), (4, 4)]
    assert s.window.current_page == 3 and s.pages_kept() == [3]


# 19
def test_a_paged_open_shows_the_saved_view(strip):
    s = strip(options=SINGLE, saved=Saved(anchor=Anchor(5, 0.3)))
    assert s.window.current_page == 5 and s.pages_kept() == [5]
    assert s.window.restoring is False
    assert s.window.position() == PagedPlace("single", tuple((i, i) for i in range(40)), 5)
    assert s.window.place() is None and s.window.anchor() is None
    s = strip(options=DOUBLE, saved=Saved(anchor=Anchor(6, 0.0)))
    assert s.pages_kept() == [5, 6]
    # An older ratio record maps through the strip's heights.
    s = strip(options=SINGLE, saved=Saved(ratio=0.5))
    assert s.window.current_page == 20


# ── S54: reading options ────────────────────────────────────────────

def _counting(monkeypatch, module):
    calls = []
    real = module.lay_out

    def counting(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, "lay_out", counting)
    return calls


# 5
@pytest.mark.parametrize("preset, column, page_height", [
    ("narrow", 520, 780), ("wide", 960, 1200), ("window", 1068, 1200)])
def test_presets_set_the_column_and_keep_the_place(strip, preset, column, page_height):
    s = strip()
    s.window.scrolled(0, 3 * 1080)
    s.window.set_options({"strip_width": preset})
    assert s.window.strip_width == preset
    assert s.window.geometry.column == column
    assert s.places[-1] == (0.0, 3.0 * page_height)
    assert s.window.anchor() == Anchor(3, 0.0)


def test_the_medium_column_is_the_default(strip):
    s = strip()
    assert s.window.geometry.column == 720
    s.window.set_options({"strip_width": "medium", "page_gap": "none"})
    assert s.places == [(0.0, 0.0)]


# 6
def test_gap_puts_space_between_pages_and_keeps_the_place(strip):
    s = strip()
    s.window.scrolled(0, 3 * 1080 + 540)
    s.window.set_options({"page_gap": "small"})
    geometry = s.window.geometry
    assert geometry.offsets[1] - (geometry.offsets[0] + geometry.heights[0]) == 12
    assert s.places[-1] == (0.0, 3 * 1092 + 540.0)
    assert s.window.anchor() == Anchor(3, 0.5)


# 7
def test_fit_lays_a_view_out_again_from_its_reading_corner(strip):
    s = strip(options={"mode": "single", "fit": "width"})
    s.window.scrolled(0, 468)
    s.window.set_options({"fit": "height"})
    assert s.window.fit == "height"
    assert s.row(0)[2:6] == (330, 18, 440, 660)
    assert s.places[-1] == (0.0, 0.0)
    assert paged_key(1) in s.loader.requests


def test_fit_changes_nothing_in_the_strip(strip):
    s = strip()
    geometry, rows = s.window.geometry, s.window.rows()
    s.signals.clear()
    s.window.set_options({"fit": "width"})
    assert s.window.fit == "width"
    assert s.window.geometry is geometry and s.window.rows() == rows
    assert s.signals == []


# 8
def test_direction_swaps_the_pairs_sides_and_keeps_the_view(strip):
    s = strip(options=DOUBLE)
    s.window.step(1)
    assert (s.row(2)[2], s.row(1)[2]) == (110, 550)  # right to left
    s.window.set_options({"direction": "ltr"})
    assert (s.row(1)[2], s.row(2)[2]) == (110, 550)
    assert s.pages_kept() == [1, 2] and s.window.view_at() == 1


def test_direction_lays_nothing_out_in_single_or_the_strip(strip):
    for options in (SINGLE, None):
        s = strip(options=options)
        geometry = s.window.geometry
        s.signals.clear()
        s.window.set_options({"direction": "ltr"})
        assert s.window.direction == "ltr"
        assert s.window.geometry is geometry and s.signals == []


# 9
def test_first_page_alone_keeps_the_view_start(strip):
    s = strip(options=DOUBLE)
    s.window.go_to_page(3)
    assert s.pages_kept() == [3, 4]
    s.window.set_options({"cover_alone": False})
    assert s.window.cover_alone is False
    assert s.window.views[:4] == [(0, 1), (2, 2), (3, 4), (5, 6)]
    assert s.pages_kept() == [3, 4] and s.window.current_page == 3
    assert s.places[-1] == (0.0, 0.0)


def test_first_page_alone_is_only_stored_in_single(strip):
    s = strip(options=SINGLE)
    views = list(s.window.views)
    s.window.set_options({"cover_alone": False})
    assert s.window.views == views
    assert s.window.set_layout("double") is True
    assert s.window.views[:2] == [(0, 1), (2, 3)]


# 10
def test_several_changes_lay_out_once(strip, monkeypatch):
    s = strip(options=DOUBLE)
    s.window.go_to_page(3)
    calls = _counting(monkeypatch, paged_module)
    s.signals.clear()
    s.window.set_options({"direction": "ltr", "fit": "width", "cover_alone": False})
    assert len(calls) == 1
    assert s.window.views[2] == (3, 4) and s.pages_kept() == [3, 4]
    # Fit "width", left to right: 1064 x 798 in a 1100 x 834 content.
    assert s.row(3)[2:6] == (18, 18, 532, 798)
    assert s.row(4)[2] == 18 + 532
    assert s.signals.count("geometry") == 1 and s.places[-1] == (0.0, 0.0)


def test_strip_width_and_gap_lay_out_once(strip, monkeypatch):
    s = strip()
    calls = _counting(monkeypatch, window_module)
    s.window.set_options({"strip_width": "narrow", "page_gap": "small"})
    assert len(calls) == 1
    assert s.window.geometry.column == 520 and s.window.geometry.gap == 12


def test_options_without_a_relayout_are_only_stored(strip):
    s = strip(options=SINGLE)
    geometry = s.window.geometry
    s.window.set_options({"fit": "width", "unknown": 1}, relayout=False)
    assert s.window.fit == "width" and s.window.geometry is geometry
    assert not hasattr(s.window, "unknown")


# ── the loader outlives the window (a worker may still emit) ────────

def test_shutdown_retires_the_loader_it_made(qapp):
    window = PageWindow(None)
    loader = window._loader
    assert loader.parent() is window
    window.shutdown()
    window.shutdown()
    assert loader.parent() is None
    assert sum(owner is loader for owner in retired._RETIRED) == 1


def test_a_loader_given_is_left_to_its_owner(strip):
    s = strip()
    s.window.shutdown()
    assert all(owner is not s.loader for owner in retired._RETIRED)


# ── S94: pages still to come (a chapter read online) ────────────────


def _arriving(strip, count=10, arrived=(0,), saved=None, options=None, **kw):
    """A window on ``count`` pages of which only ``arrived`` are there."""
    s = strip(pages(1), **kw)
    s.loader.requests.clear()
    s.scrolls.clear()
    refs = [ref if i in arrived else replace(ref, width=0, height=0)
            for i, ref in enumerate(pages(count))]
    s.window.open(refs, saved, options=options, pending=set(range(count)) - set(arrived))
    return s


def _sized(page, width=800, height=1200):
    return replace(pages(page + 1)[page], width=width, height=height)


def test_a_page_to_come_is_a_stand_in_and_is_not_asked_for(strip):
    s = _arriving(strip)
    assert s.loader.requests == [key(0)]
    row = s.row(1)
    assert row[4:6] == RASTER and row[STATE] == EMPTY and row[TILES] == []
    assert (row[MESSAGE], row[CAN_RETRY]) == ("", False)
    assert row[DESCRIPTION] == "Page 2 is loading"
    assert s.row(0)[DESCRIPTION] == "Loading"
    assert 1 not in s.window.failed and s.window.retry(1) is False


def test_an_arrived_page_is_asked_for_when_it_is_near(strip):
    s = _arriving(strip)
    s.window.page_arrived(2, _sized(2))
    assert s.new_requests(1) == [key(2)]
    assert s.row(2)[DESCRIPTION] == "Loading"
    s.window.page_arrived(9, _sized(9))  # far below the view
    s.window.page_arrived(2, _sized(2))  # already there
    assert s.new_requests(1) == [key(2)]
    deliver(s.window, s.loader, key(2))
    assert s.row(2)[STATE] == SHARP


def test_an_arrival_holds_the_place(strip):
    s = _arriving(strip)
    s.window.scrolled(0, 5 * 1080 + 540)
    # Above: it and the pages to come after it (the view's too) are taller.
    s.window.page_arrived(2, _sized(2, 800, 2400))
    place = 2 * 1080 + 3 * 2160 + 1080
    assert s.window.geometry.heights == (1080, 1080, *[2160] * 8)
    assert s.window.anchor() == Anchor(5, 0.5) and s.scrolls[-1] == place
    # Below: nothing on screen moves.
    s.window.page_arrived(7, _sized(7))
    assert s.window.geometry.heights[6:] == (2160, 1080, 1080, 1080)
    assert s.window.anchor() == Anchor(5, 0.5) and s.scrolls[-1] == place


def test_the_saved_place_is_held_among_pages_to_come(strip):
    s = _arriving(strip, saved=Saved(anchor=Anchor(5, 0.5)))
    assert s.scrolls[-1] == 5 * 1080 + 540 and s.window.restoring is False
    s.window.page_arrived(1, _sized(1, 800, 600))
    assert s.window.anchor() == Anchor(5, 0.5)


def test_pages_arrive_before_the_strip_reports_its_size(strip):
    s = _arriving(strip, viewport=None)
    s.window.page_arrived(1, _sized(1, 800, 600))
    assert s.loader.requests == [] and s.window.rows() == []
    s.window.set_viewport(WIDTH, HEIGHT, 1.0)
    assert s.window.geometry.heights[:3] == (1080, 540, 540)
    assert s.loader.requests == [key(0), key(1, (720, 540))]


def test_an_arrived_page_over_the_limit_says_so(strip):
    s = _arriving(strip, count=3)
    s.window.page_arrived(1, _sized(1, 70000, 70000))
    assert s.row(1)[STATE] == TOO_LARGE
    assert all(request[0] != 1 for request in s.loader.requests)
    assert s.row(2)[4:6] == RASTER


def test_a_page_that_never_arrived_fails_and_has_no_file_to_retry(strip):
    s = _arriving(strip, count=3, arrived=(0, 1))
    s.window.settle({2})
    row = s.row(2)
    assert row[STATE] == FAILED and row[CAN_RETRY] is True
    assert row[MESSAGE] == "Page 3 couldn't be loaded."
    assert s.window.pending == set() and s.window.never_arrived == {2}
    s.window.scrolled(0, s.window.page_end())  # on screen
    assert s.window.retry(2) is False and s.window.retry_visible() == 0
    assert all(request[0] != 2 for request in s.loader.requests)
    s.window.open(pages(3))
    assert s.window.never_arrived == set()


def test_the_end_is_not_read_while_pages_are_to_come(strip):
    s = _arriving(strip, count=3, arrived=(0, 2))
    s.window.scrolled(0, s.window.page_end())
    assert s.window.strip_read() is False
    s.window.page_arrived(1, _sized(1))
    assert s.window.strip_read() is True


def test_spreads_follow_the_arriving_pages(strip):
    s = _arriving(strip, count=7, options={"mode": "double", "cover_alone": True})
    assert s.window.views == [(0, 0), (1, 2), (3, 4), (5, 6)]
    s.window.go_to_view(1)
    s.window.page_arrived(2, _sized(2, 1600, 1200))  # wide: alone
    assert s.window.views[:3] == [(0, 0), (1, 1), (2, 2)]
    assert s.window.current_page == 1 and s.pages_kept() == [1]
    s.window.page_arrived(3, _sized(3))
    assert s.window.views == [(0, 0), (1, 1), (2, 2), (3, 4), (5, 6)]
    assert s.window.current_page == 1


# ── S109: a strip at its bottom stays there as pages arrive ─────────


def _shaped(strip, sizes):
    """A strip on pages of ``sizes`` (width, height); None is a page
    still to come."""
    s = strip(pages(1))
    s.scrolls.clear()
    refs = [_sized(i, *size) if size else replace(pages(i + 1)[i], width=0, height=0)
            for i, size in enumerate(sizes)]
    s.window.open(refs, pending={i for i, size in enumerate(sizes) if size is None})
    return s


def _at_bottom(s):
    return (s.window.at_bottom() and s.window.y == s.window.maximum()
            and s.scrolls[-1] == s.window.maximum())


def test_a_strip_at_its_bottom_stays_there_as_pages_of_other_shapes_arrive(strip):
    s = _shaped(strip, [(800, 600), None, None])
    s.window.scrolled(0, s.window.maximum())
    assert s.window.y > 0 and s.window.at_bottom()
    s.window.page_arrived(1, _sized(1, 800, 2400))  # page 3 stands in with it
    assert s.window.geometry.heights == (540, 2160, 2160)
    assert _at_bottom(s)
    s.window.page_arrived(2, _sized(2, 800, 1800))
    assert s.window.geometry.heights == (540, 2160, 1620)
    assert _at_bottom(s)


def test_a_strip_above_its_bottom_holds_its_top_page_as_pages_arrive(strip):
    s = _shaped(strip, [(800, 600), None, None])
    s.window.scrolled(0, 270)
    assert 0 < s.window.y < s.window.maximum()
    s.window.page_arrived(1, _sized(1, 800, 2400))
    assert s.window.anchor() == Anchor(0, 0.5) and s.scrolls[-1] == 270
    assert not s.window.at_bottom()


def test_a_chapter_shorter_than_the_view_stays_at_its_top_as_pages_arrive(strip):
    s = _shaped(strip, [(800, 200), None])
    assert s.window.maximum() == 0 and s.window.y == 0 and s.window.at_bottom()
    s.window.page_arrived(1, _sized(1, 800, 2400))
    assert s.window.maximum() > 0
    assert s.window.y == 0 and s.scrolls[-1] == 0


def test_a_strip_at_its_bottom_stays_there_when_missing_pages_take_their_slots(strip):
    # Wide pages: the slots of pages that never arrived grow to their
    # minimum height.
    s = _shaped(strip, [(800, 1200), (800, 40), None, None])
    s.window.scrolled(0, s.window.maximum())
    assert s.window.y > 0 and s.window.at_bottom()
    s.window.settle({2, 3})
    assert s.window.geometry.heights[1:] == (36, 96, 96)
    assert _at_bottom(s)
