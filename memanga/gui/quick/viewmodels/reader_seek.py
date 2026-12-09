"""The reader view-model's bottom bar: the page field, the percentage, the
seek slider and go to page (the widget reader's ``reader_seek``).

The slider never moves the reader while it is held: the held step only
changes the page field's text; the release jumps once. A jump (the
slider, go to page) is not reading: it never marks the chapter read, it
leaves a chapter panel, and it starts the autosave when the place
changed. A release that belongs to an earlier chapter does nothing.

A jump is the reader's own move (inside ``_owning``): the view's report
of it neither reads nor starts the autosave by itself.

A mixin of :class:`reader.ReaderViewModel`, which holds ``_window``,
``_session``, ``_values`` and the chapter ends (``_near_values``) and
provides ``_refresh`` and ``_owning``.
"""

from __future__ import annotations

from ...pages.reader_layout import view_index
from ..reader import seek
from ..reader.session import OPEN


class ReaderSeekMixin:
    """The bottom bar's values and slots."""

    def _seek_init(self) -> None:
        # The slider step held by the pointer, and the chapter (serial)
        # of its press; None while it is not held.
        self._held: int | None = None
        self._press_serial: int | None = None
        # (dominant page, read rule) of the strip at the last refresh.
        self._strip_pair: tuple | None = None

    def _progress(self) -> tuple[seek.Progress, int]:
        """The position's progress and the current page number (1-based,
        0 without pages)."""
        session, window = self._session, self._window
        total = len(session.pages) if session.state == OPEN else 0
        if not total or not window.pages:
            return seek.empty(), 0
        if window.paged:
            progress = seek.paged_progress(window.views, window.current_page, total)
            views = window.views
            first = views[window.view_at()][0] if views else 0
            return progress, first + 1
        dominant = window.dominant_page()
        return seek.strip_progress(dominant, total, window.strip_read()), dominant + 1

    def _seek_values(self, base: dict) -> dict:
        """The bar's values; ``base`` (the page's values) gains the place
        in its accessible name."""
        session, window = self._session, self._window
        progress, number = self._progress()
        text = progress.text
        if self._held is not None:
            held = seek.unit_text(self._held, paged=window.paged, views=window.views,
                                  total=len(window.pages))
            text = held or text
        description = progress.description
        if session.state == OPEN and description:
            base["pageName"] += ", " + description[0].lower() + description[1:]
        previous, following, _later = self._near_values()
        return {
            "pageText": text,
            "pageDescription": description,
            "percentText": f"{progress.percent}%",
            "seekUnits": progress.units,
            "seekUnit": progress.unit,
            "seekEnabled": session.state == OPEN and progress.units > 1,
            "seekMirrored": window.paged and window.direction == "rtl",
            "pageNumber": number,
            "hasPrevious": previous is not None,
            "hasNext": following is not None,
        }

    def _after_seek_scroll(self) -> None:
        """The strip's place moved: refresh when its page or the read rule
        changed (not on every scroll frame)."""
        window = self._window
        if window.paged:
            return
        pair = (window.dominant_page(), window.strip_read())
        if pair != self._strip_pair:
            self._strip_pair = pair
            self._refresh()

    # ── the slots' bodies ───────────────────────────────────────────

    def _seek_pressed(self, unit: int) -> None:
        self._press_serial = getattr(self._session, "serial", 0)
        self._held = int(unit)
        self._refresh()

    def _seek_moved(self, unit: int) -> None:
        if self._press_serial is None:
            return
        self._held = int(unit)
        self._refresh()

    def _seek_released(self, unit: int) -> None:
        serial, self._press_serial = self._press_serial, None
        if serial is None:
            return
        self._held = None
        if (serial == getattr(self._session, "serial", 0) and self._is_open()
                and self._window.pages):
            window = self._window
            with self._owning():
                moved = (window.jump_to_view(unit) if window.paged
                         else window.jump_to_page(unit))
            if moved:
                self._session.note_position_change()
        self._refresh()

    def _go_to_page(self, number: int) -> None:
        window = self._window
        if not self._is_open() or not window.pages:
            return
        page = seek.page_index(number, len(window.pages))
        with self._owning():
            moved = (window.jump_to_view(view_index(window.views, page)) if window.paged
                     else window.jump_to_page(page))
        if moved:
            self._session.note_position_change()
        self._refresh()
