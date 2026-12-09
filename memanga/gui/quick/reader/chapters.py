"""The order of a series' downloaded chapters for the reader's previous
and next chapter (no Qt): the widget reader's
``_sync_navigation_chapters``, ``_insert_navigation_chapter`` and
``_navigation_neighbor``.

The downloaded list is the order while it holds the chapter on screen.
When that chapter is no longer downloaded (removed after reading), the
last order is kept as the anchor and the chapters downloaded since are
inserted by number, ahead of the trailing labels without a number (such
a label itself goes last; the widget reader put a higher number after
them). A neighbour is
the nearest entry that way that is downloaded now.
"""

from __future__ import annotations

from ....chapters import chapter_value


def sort_key(number) -> float | None:
    """The chapter's number, or None when it has none."""
    return chapter_value(number)


def insert(sequence: list[str], chapter: str) -> None:
    """Put ``chapter`` before the first entry with a higher number, else
    after the last numbered entry (labels without a number stay last); a
    label without a number goes at the end."""
    key = sort_key(chapter)
    if key is None:
        sequence.append(chapter)
        return
    after = 0  # just past the last numbered entry
    for index, existing in enumerate(sequence):
        existing_key = sort_key(existing)
        if existing_key is None:
            continue
        if existing_key > key:
            sequence.insert(index, chapter)
            return
        after = index + 1
    sequence.insert(after, chapter)


class Order:
    """The reader's order of one series' chapters."""

    def __init__(self) -> None:
        self._order: list[str] = []

    def reset(self) -> None:
        self._order = []

    def sync(self, downloaded: list[str], current: str) -> list[str]:
        """The order for ``current`` given the ``downloaded`` labels."""
        downloaded = [str(chapter) for chapter in downloaded]
        current = str(current)
        if current in downloaded:
            self._order = downloaded
            return self._order
        merged: list[str] = []
        for chapter in self._order:
            if chapter not in merged:
                merged.append(chapter)
        if current not in merged:
            insert(merged, current)
        for chapter in downloaded:
            if chapter not in merged:
                insert(merged, chapter)
        self._order = merged
        return self._order

    def neighbour(self, direction: int, downloaded: list[str], current: str) -> str | None:
        """The nearest downloaded chapter after (``direction`` > 0) or
        before ``current``; None at that end."""
        sequence = self.sync(downloaded, current)
        try:
            index = sequence.index(str(current))
        except ValueError:
            return None
        present = {str(chapter) for chapter in downloaded}
        step = 1 if direction > 0 else -1
        index += step
        while 0 <= index < len(sequence):
            if sequence[index] in present:
                return sequence[index]
            index += step
        return None
