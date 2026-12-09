"""Turning and scrolling by the reading keys and the pointer (no Qt): the
widget reader's ``_page_step``, ``_smart_page``, the strip's key scrolls
and the arrows' pan (``reader_boundary`` and ``reader_input``).

A turn changes the view of a paged layout; a scroll asks the view-model
to move (``move``, the user's move, clamped). ``source`` says what asked
(a key press, a held key, the pointer); it decides nothing yet: the
chapter's edges (a panel for a press, nothing for a held key, never a
crossing for the pointer) use it with the chapter boundaries.
"""

from __future__ import annotations

from typing import Callable

KEY, REPEAT, POINTER = "key", "repeat", "pointer"
# Space / Page Down / Page Up move this share of the view, at least
# SMART_STEP_MIN_PX; Up / Down (and the arrows' pan) half of it.
SMART_STEP = 0.85
SMART_STEP_MIN_PX = 40


def smart_step(viewport_height: float) -> int:
    return max(SMART_STEP_MIN_PX, int(viewport_height * SMART_STEP))


def half_step(extent: float) -> int:
    return max(SMART_STEP_MIN_PX, int(extent) // 2)


class Turning:
    """The reading moves of one page window. ``move(x, y)`` asks for a
    place and says whether it moved; ``turned()`` follows a view change.
    Every method says whether anything moved."""

    def __init__(self, window, move: Callable[[float, float], bool],
                 turned: Callable[[], None]) -> None:
        self._window = window
        self._move = move
        self._turned = turned

    def _paged(self) -> bool:
        return bool(self._window.paged and self._window.views)

    def page_step(self, direction: int, source: str = KEY, land_bottom: bool = False) -> bool:
        """One view forward (``direction`` > 0) or back; nothing at the
        first and last views."""
        if not self._paged():
            return False
        moved = self._window.step(direction, land_bottom=land_bottom)
        if moved:
            self._turned()
        return moved

    def smart_page(self, direction: int, source: str) -> bool:
        """Scroll the view by most of a screen while it can scroll that
        way, else turn (back lands at the bottom)."""
        if not self._paged():
            return False
        window = self._window
        step = smart_step(window.viewport_height())
        if direction > 0 and window.y < window.maximum() - 0.5:
            return self._move(window.x, window.y + step)
        if direction < 0 and window.y > 0.5:
            return self._move(window.x, window.y - step)
        return self.page_step(direction, source, land_bottom=direction < 0)

    def inside(self, direction: int) -> bool:
        """Up / Down in a paged layout: half a view, never a turn."""
        window = self._window
        return self._move(window.x, window.y + direction * half_step(window.viewport_height()))

    def screen(self, direction: int, source: str) -> bool:
        """Space, Page Down and Page Up in the strip."""
        window = self._window
        return self._move(window.x, window.y + direction * smart_step(window.viewport_height()))

    def half(self, direction: int, source: str) -> bool:
        """Up and Down in the strip."""
        window = self._window
        return self._move(window.x, window.y + direction * half_step(window.viewport_height()))

    def edge(self, end: bool) -> bool:
        """Home and End in the strip."""
        window = self._window
        return self._move(window.x, window.maximum() if end else 0.0)

    def pan(self, direction: int) -> bool:
        """Left and Right in the strip: half a view sideways, only when
        the content is wider than the view."""
        window = self._window
        if window.max_x() <= 0:
            return False
        return self._move(window.x + direction * half_step(window.viewport_width()), window.y)

    def view(self, last: bool) -> bool:
        """Home and End in a paged layout."""
        if not self._paged():
            return False
        window = self._window
        moved = window.go_to_view(window.view_count() - 1 if last else 0)
        if moved:
            self._turned()
        return moved
