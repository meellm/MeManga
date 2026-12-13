"""The fullscreen reader's floating bars and cursor as values (the widget
reader's ``_fs_tick``): the bars show while the pointer is near the top
or bottom edge, over a shown bar or while they are pinned (a bar in use,
a chapter that cannot open), and hide a moment after none of that holds;
the cursor hides after a rest on the page. The view-model feeds it the
pointer, the presses and a tick every ``POLL_MS`` and reads ``shown`` and
``cursor_hidden``. No Qt.
"""

from __future__ import annotations

from typing import Callable

POLL_MS = 100
# The band at the top and bottom edges that shows the bars.
EDGE_PX = 48
# How long the bars stay after nothing wants them.
BARS_HIDE_S = 1.5
# How long the pointer rests on the page before the cursor hides.
CURSOR_HIDE_S = 2.5
# The bars' heights: a pointer over a shown bar keeps it.
TOP_BAR_PX = 54
BOTTOM_BAR_PX = 46
NOTICE = "Fullscreen. Esc to leave."


class Bars:
    """Whether the floating bars are shown and the cursor hidden, on the
    times of ``clock`` (seconds)."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self.shown = False
        self.cursor_hidden = False
        self._wanted_at = 0.0
        self._pointer_at = 0.0
        # The last pointer position reported (None: none yet).
        self._position: tuple[float, float] | None = None
        self._inside = False
        self._height = 0.0

    def enter(self, pinned: bool) -> None:
        """Fullscreen begins: the bars start hidden unless pinned."""
        now = self._clock()
        self._wanted_at = self._pointer_at = now
        self._position = None
        self._inside = False
        self.shown = bool(pinned)
        self.cursor_hidden = False

    def leave(self) -> None:
        self.shown = False
        self.cursor_hidden = False

    def pointer(self, x: float, y: float, inside: bool, height: float) -> None:
        """The pointer is at (``x``, ``y``) of a page ``height`` tall,
        ``inside`` it or not. A move shows the cursor at once."""
        position, inside = (float(x), float(y)), bool(inside)
        if position != self._position or inside != self._inside:
            self._pointer_at = self._clock()
            self.cursor_hidden = False
        self._position, self._inside, self._height = position, inside, float(height)

    def activity(self) -> None:
        """A press, a click or a drag: the cursor shows and rests again."""
        self._pointer_at = self._clock()
        self.cursor_hidden = False

    def tick(self, pinned: bool, held: bool) -> None:
        """Decide ``shown`` and ``cursor_hidden`` now; ``held`` is a drag
        in progress."""
        now = self._clock()
        inside, height = self._inside, self._height
        y = self._position[1] if self._position is not None else 0.0
        over_bar = (self.shown and inside
                    and (y < TOP_BAR_PX or y >= height - BOTTOM_BAR_PX))
        near_edge = inside and (y < EDGE_PX or y >= height - EDGE_PX)
        if pinned or over_bar or near_edge:
            self._wanted_at = now
            self.shown = True
        elif self.shown and now - self._wanted_at >= BARS_HIDE_S:
            self.shown = False
        self.cursor_hidden = (inside and not over_bar and not pinned and not held
                              and now - self._pointer_at >= CURSOR_HIDE_S)
