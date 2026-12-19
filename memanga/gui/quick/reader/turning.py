"""Turning and scrolling by the reading keys and the pointer (no Qt): the
widget reader's ``_page_step``, ``_smart_page``, the strip's key scrolls,
the arrows' pan and the chapter's edges (``reader_boundary`` and
``reader_input``).

A turn changes the view of a paged layout; a scroll asks the view-model
to move (``move``, the user's move, clamped). ``source`` says what asked
(a key press, a held key, the pointer): at the chapter's edges a press
shows a panel, a held key stops, and only a separate key press crosses
to the next or previous chapter. In the strip a forward key at the
bottom arms the next chapter and the next press crosses.

The chapter (``book``) marks it read, names its neighbours, crosses and
shows the arming; :class:`Book` is the one with no chapter.
"""

from __future__ import annotations

from typing import Callable

KEY, REPEAT, POINTER = "key", "repeat", "pointer"
# A crossing key press comes this long after the panel showed (or the
# strip was armed), so a burst of presses never crosses.
CROSS_DWELL_S = 0.4
# How long the strip's "press again" arming lasts.
ARM_WINDOW_S = 3.0
# Space / Page Down / Page Up move this share of the view, at least
# SMART_STEP_MIN_PX; Up / Down (and the arrows' pan) half of it.
SMART_STEP = 0.85
SMART_STEP_MIN_PX = 40


def smart_step(viewport_height: float) -> int:
    return max(SMART_STEP_MIN_PX, int(viewport_height * SMART_STEP))


def half_step(extent: float) -> int:
    return max(SMART_STEP_MIN_PX, int(extent) // 2)


class Book:
    """The chapter as the turns see it; this one has no neighbours and is
    never read."""

    def read(self) -> bool:
        """Whether the chapter is marked read."""
        return False

    def finish(self) -> None:
        """A paged turn ended: mark the chapter when the view holds its
        last page."""

    def forward_at_end(self) -> None:
        """A strip move forward ended: mark the chapter when its end is on
        screen."""

    def neighbour(self, direction: int) -> str | None:
        return None

    def cross(self, direction: int) -> None:
        """Open the next (``direction`` > 0) or previous chapter."""

    def arm(self, chapter: str) -> None:
        """Say that the next press opens ``chapter``."""

    def disarm(self) -> None:
        """Stop saying it."""

    def now(self) -> float:
        return 0.0


class Turning:
    """The reading moves of one page window. ``move(x, y)`` asks for a
    place and says whether it moved; ``turned()`` follows a view change or
    a panel shown or left. Every method says whether anything moved."""

    def __init__(self, window, move: Callable[[float, float], bool],
                 turned: Callable[[], None], book: Book | None = None) -> None:
        self._window = window
        self._move = move
        self._turned = turned
        self._book = book if book is not None else Book()
        self.reset()

    def reset(self) -> None:
        """A chapter opens: no panel time, no arming."""
        self.boundary_at = 0.0
        self.armed_at: float | None = None

    def disarm(self) -> None:
        """Drop the strip's arming (and its notice)."""
        self.armed_at = None
        self._book.disarm()

    def _paged(self) -> bool:
        return bool(self._window.paged and self._window.views)

    def page_step(self, direction: int, source: str = KEY, land_bottom: bool = False) -> bool:
        """One view forward (``direction`` > 0) or back. At the chapter's
        edges: forward on the last view marks it read and (a press, read)
        shows the end panel; back on the first view (a press, with a
        previous chapter) the start panel. On a panel, towards the chapter
        leaves it; away from it, a key press after the dwell crosses."""
        if not self._paged():
            return False
        window, book = self._window, self._book
        if window.boundary is not None:
            towards = direction < 0 if window.boundary == "end" else direction > 0
            if towards:
                moved = window.set_boundary(None, land_bottom=land_bottom)
                if moved:
                    self._turned()
                return moved
            if source == KEY and book.now() - self.boundary_at >= CROSS_DWELL_S:
                book.cross(direction)
            return False
        index, last = window.view_at(), window.view_count() - 1
        if direction > 0 and index == last:
            book.finish()
            if source != REPEAT and book.read():
                return self._show("end")
            return False
        if direction < 0 and index == 0:
            if source != REPEAT and book.neighbour(-1) is not None:
                return self._show("start")
            return False
        moved = window.step(direction, land_bottom=land_bottom)
        if moved:
            self._turned()
            book.finish()
        return moved

    def smart_page(self, direction: int, source: str) -> bool:
        """Scroll the view by most of a screen while it can scroll that
        way, else turn (back lands at the bottom). On a panel, a turn."""
        if not self._paged():
            return False
        window = self._window
        if window.boundary is not None:
            return self.page_step(direction, source, land_bottom=direction < 0)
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
        step = smart_step(self._window.viewport_height())
        return self._strip_key(direction, source, step)

    def half(self, direction: int, source: str) -> bool:
        """Up and Down in the strip."""
        step = half_step(self._window.viewport_height())
        return self._strip_key(direction, source, step)

    def edge(self, end: bool) -> bool:
        """Home and End in the strip (End marks; it never arms)."""
        window = self._window
        if not end:
            self.disarm()
        moved = self._move(window.x, window.maximum() if end else 0.0)
        if end:
            self._book.forward_at_end()
        return moved

    def pan(self, direction: int) -> bool:
        """Left and Right in the strip: half a view sideways, only when
        the content is wider than the view."""
        window = self._window
        if window.max_x() <= 0:
            return False
        return self._move(window.x + direction * half_step(window.viewport_width()), window.y)

    def view(self, last: bool) -> bool:
        """Home and End in a paged layout: they leave a panel and never
        show one."""
        if not self._paged():
            return False
        window = self._window
        moved = window.go_to_view(window.view_count() - 1 if last else 0)
        if moved:
            self._turned()
        elif not last and window.boundary is None and window.y > 0.5:
            # Already on the first page: Home shows its top.
            moved = self._move(window.x, 0.0)
        self._book.finish()
        return moved

    # ── internals ───────────────────────────────────────────────────

    def _show(self, kind: str) -> bool:
        moved = self._window.set_boundary(kind)
        if moved:
            self.boundary_at = self._book.now()
            self._turned()
        return moved

    def _strip_key(self, direction: int, source: str, step: int) -> bool:
        """A strip key's scroll. Back drops the arming. Forward marks the
        chapter when its end is on screen; a press that found the view at
        the bottom arms the next chapter, or, armed long enough, crosses."""
        window = self._window
        if direction < 0:
            self.disarm()
            return self._move(window.x, window.y - step)
        was = window.at_bottom()
        moved = self._move(window.x, window.y + step)
        book = self._book
        book.forward_at_end()
        if was and source == KEY:
            self._at_bottom()
        return moved

    def _at_bottom(self) -> None:
        book = self._book
        now = book.now()
        if self.armed_at is not None:
            age = now - self.armed_at
            if age < CROSS_DWELL_S:
                return  # too soon: stays armed
            if age <= ARM_WINDOW_S:
                self.disarm()
                book.cross(+1)
                return
        chapter = book.neighbour(+1)
        if chapter is None or not book.read():
            self.disarm()
            return
        self.armed_at = now
        book.arm(chapter)
