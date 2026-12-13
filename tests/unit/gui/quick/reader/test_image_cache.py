"""The reader's decoded page cache (the widget reader's PixmapCache)."""

from __future__ import annotations

from memanga.gui.quick.reader.image_cache import ImageCache

from .page_fakes import image

ONE = image(10, 10).sizeInBytes()  # 400 bytes


# 1
def test_the_byte_budget_evicts_the_least_recent():
    cache = ImageCache(3 * ONE)
    for page in range(4):
        cache.put((page, 10, 10), image(10, 10))
    assert cache.keys() == [(1, 10, 10), (2, 10, 10), (3, 10, 10)]
    assert cache.total_bytes == 3 * ONE
    cache.put((2, 10, 10), image(10, 10))  # replaced, not counted twice
    assert cache.total_bytes == 3 * ONE and len(cache) == 3


# 2
def test_an_oversized_newest_entry_is_kept():
    cache = ImageCache(ONE)
    cache.put((0, 10, 10), image(10, 10))
    cache.put((1, 40, 40), image(40, 40))
    assert cache.keys() == [(1, 40, 40)]
    assert (1, 40, 40) in cache and (0, 10, 10) not in cache


# 3
def test_latest_for_is_the_most_recent_raster_of_a_page():
    cache = ImageCache(100 * ONE)
    small, large = image(10, 10), image(20, 20)
    cache.put((5, 10, 10), small)
    cache.put((5, 20, 20), large)
    cache.put((6, 10, 10), image(10, 10))
    assert cache.latest_for(5) is large
    cache.get((5, 10, 10))
    assert cache.latest_item_for(5) == ((5, 10, 10), small)
    assert cache.latest_for(7) is None
    assert cache.keys()[-1] == (5, 10, 10)  # latest_for left the order alone


# 4
def test_get_refreshes():
    cache = ImageCache(2 * ONE)
    cache.put((0, 10, 10), image(10, 10))
    cache.put((1, 10, 10), image(10, 10))
    assert cache.get((0, 10, 10)) is not None
    cache.put((2, 10, 10), image(10, 10))
    assert cache.keys() == [(0, 10, 10), (2, 10, 10)]
    assert cache.get((9, 10, 10)) is None
    cache.clear()
    assert len(cache) == 0 and cache.total_bytes == 0
