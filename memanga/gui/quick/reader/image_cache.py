"""Decoded page images with a byte budget: the widget reader's
``PixmapCache`` line for line, holding ``QImage`` (the interface thread
draws them through the page provider). Interface thread only."""

from __future__ import annotations

from collections import OrderedDict

from PySide6.QtGui import QImage


class ImageCache:
    """Least recently used first out. The newest entry is always kept, even
    when it alone exceeds the budget, so the page being read is never
    evicted by itself. Keys are ``(page, width, height)``."""

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max_bytes
        self._items: OrderedDict[tuple, QImage] = OrderedDict()
        self._bytes = 0

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, key) -> bool:
        return key in self._items

    @property
    def total_bytes(self) -> int:
        return self._bytes

    def latest_item_for(self, page: int) -> tuple[tuple, QImage] | None:
        """The most recently used key and image of ``page`` at any size,
        without changing the order."""
        for key in reversed(self._items):
            if key[0] == page:
                return key, self._items[key]
        return None

    def latest_for(self, page: int) -> QImage | None:
        """The most recently used image of ``page`` at any size (a
        preview), without changing the order."""
        found = self.latest_item_for(page)
        return found[1] if found is not None else None

    def keys(self) -> list[tuple]:
        return list(self._items)

    def get(self, key) -> QImage | None:
        image = self._items.get(key)
        if image is not None:
            self._items.move_to_end(key)
        return image

    def put(self, key, image: QImage) -> None:
        old = self._items.pop(key, None)
        if old is not None:
            self._bytes -= old.sizeInBytes()
        self._items[key] = image
        self._bytes += image.sizeInBytes()
        while self._bytes > self.max_bytes and len(self._items) > 1:
            _key, evicted = self._items.popitem(last=False)
            self._bytes -= evicted.sizeInBytes()

    def clear(self) -> None:
        self._items.clear()
        self._bytes = 0
