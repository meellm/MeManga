"""
Reader view modes (issues #24, #32): continuous scroll, single page and
two-up spreads for ReaderPage. Resolves and persists the layout and the
paged fit mode per manga, turns pages in the paged layouts and lays out
the page widgets for the active layout from the reader_layout model.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout

from .. import theme as T
from . import reader_layout as rl
from .reader_chrome import DIRECTION_NAMES

# Reading options: option → (series key, global key, built-in, choices).
# The reader keeps each one's current value in ``_<option>``.
READER_OPTIONS = {
    "direction": ("reader_direction", "reader.direction", "rtl",
                  ("rtl", "ltr")),
    "fit": ("reader_fit", "reader.fit", rl.DEFAULT_FIT, rl.FITS),
    "cover_alone": ("reader_cover_alone", "reader.cover_alone", True, ()),
    "strip_width": ("reader_strip_width", "reader.strip_width", "medium",
                    tuple(rl.STRIP_WIDTHS)),
    "page_gap": ("reader_page_gap", "reader.page_gap", "none",
                 tuple(rl.STRIP_GAPS)),
}
# Everything "Reset this series" removes: the layout and the options.
SERIES_KEYS = ("reader_mode",) + tuple(
    series for series, _g, _d, _c in READER_OPTIONS.values())


class ReaderViewModeMixin:
    """Layout choice, reading options, page turning and per-layout page
    placement.

    ReaderPage initialises the state used here (``_view_mode``,
    ``_current_page``, ``_views``, the reading options ``_direction``,
    ``_fit``, ``_cover_alone``, ``_strip_width`` and ``_page_gap``, the
    session choices, ``_mode_btns``, ``_images``,
    ``_scroll``, ``_image_layout``, ``_page_labels`` and the lazy-loading
    fields) and provides ``_rebuild_images``, ``_rebuild_page_widgets``,
    ``_page_label``, ``_view_sizes``, ``_strip_page_sizes``, the anchor
    helpers and ``_update_page_window``."""

    # Issue #32: the three reader layouts the toolbar toggle cycles
    # between. "double" is the issue-#24 two-up view, now paged.
    VIEW_MODES = ("continuous", "single", "double")
    PAGED_MODES = ("single", "double")

    # ── Page-by-page navigation (issue #32) ───────────────────────────
    # Only active in the "single" and "double" layouts. Up/Down keep
    # their scroll meaning so a zoomed-in page can still be read top to
    # bottom; Left/Right/PageUp/PageDown/Space/Home/End move between
    # views: one page, or one spread in two-up (cover, wide pages and an
    # odd last page shown alone).

    # Turning by one view (_page_step) and the chapter boundary live in
    # reader_boundary.

    def _go_to_page(self, index: int):
        """Show the view holding page *index* (clamped to the chapter)."""
        if not self._images or not self._views:
            return
        index = max(0, min(len(self._images) - 1, index))
        self._go_to_view(rl.view_index(self._views, index))

    def _go_to_view(self, view_at: int, land_bottom: bool = False):
        """Show view *view_at* (a turn, Home or End). It leaves a chapter
        panel. Arriving on the last view marks the chapter read, and so
        does End on it; a backward turn with *land_bottom* shows the view
        from its bottom."""
        first = self._views[view_at][0]
        leaving_panel = self._boundary is not None
        self._boundary = None
        if first == self._current_page and not leaving_panel:
            if view_at == len(self._views) - 1:
                # End on the last view: the reader is done with it, even
                # when a layout switch brought it here.
                self._update_progress_display()
            return
        moved = first != self._current_page
        # The prefetch follows the direction of the turn.
        self._note_travel(view_at - rl.view_index(self._views,
                                                  self._current_page))
        self._current_page = first
        if moved:
            self._note_position_change()
        self._clear_pending_anchor()
        if not self._scroll or not self._images:
            return
        # A page turn is laid out for the same viewport as the views it
        # prefetched; only a relayout measures the viewport again.
        self._rebuild_page_widgets(measure=False)
        # Each new page starts at its reading corner, like turning a
        # physical page — leftover scroll from a zoomed previous page
        # would otherwise open the new one mid-panel.
        self._place_reading_corner(bottom=land_bottom)
        self._update_progress_display()

    # ── Reader layout (issues #24, #32) ───────────────────────────────
    # Three layouts: continuous scroll, single page, two-up spreads.
    # The choice persists per manga so a webtoon can stay continuous
    # while a print manga stays single-page.

    def _manga_entry_value(self, key: str):
        """(found, value) of *key* in the current manga's config entry."""
        title = (self._manga or {}).get("title", "")
        for entry in self.app.config.get("manga", []) or []:
            if entry.get("title") == title:
                return True, entry.get(key)
        return False, None

    def _store_manga_value(self, key: str, value) -> bool:
        """Set *key* in the current manga's config entry now and write it
        a moment later, off the GUI thread (Config.save_later). False
        when the manga isn't in the config (e.g. removed mid-read)."""
        def _store(entry):
            entry[key] = value
            return False  # update_manga's "skip save": saved below
        title = (self._manga or {}).get("title", "")
        if not (title and self.app.config.update_manga(title, _store)):
            return False
        self.app.config.save_later()
        return True

    def _resolve_view_mode(self) -> str:
        """Layout for the current manga: its config entry's
        ``reader_mode``, else the global ``gui.reader_view_mode``, else
        the legacy ``gui.reader_dual_page`` boolean (issue #24)."""
        found, mode = self._manga_entry_value("reader_mode")
        if found and mode in self.VIEW_MODES:
            return mode
        mode = self.app.config.get("gui.reader_view_mode")
        if mode in self.VIEW_MODES:
            return mode
        if self.app.config.get("gui.reader_dual_page", False):
            return "double"
        return "continuous"

    def _set_view_mode(self, mode: str, store: bool = True):
        """Switch layout, persist it for this manga (unless *store* is
        off: a reset re-resolving it), and re-render at the same place:
        continuous → paged opens the view holding the page that fills
        most of the window, paged → continuous puts the top of the view's
        first page at the top of the window."""
        if mode not in self.VIEW_MODES or mode == self._view_mode:
            return
        page = None
        if self._images and self._scroll is not None:
            if self._view_mode in self.PAGED_MODES:
                page = self._current_page
            else:
                page = self._dominant_page()
        self._view_mode = mode

        if store and not self._store_manga_value("reader_mode", mode):
            # Manga not in config (e.g. removed mid-read): fall back to
            # the global default so the choice still sticks.
            self.app.config.set("gui.reader_view_mode", mode)
            self.app.config.save_later()

        self._refresh_mode_btns()
        self._clear_pending_anchor()
        # A layout switch leaves a chapter panel for the adjacent view.
        self._boundary = None
        if not self._images:
            return
        self._views = self._build_views()
        if page is not None:
            self._current_page = self._views[
                rl.view_index(self._views, page)][0]
        if self._scroll is None:
            return
        if mode == "continuous" and page is not None:
            # The strip is built first where the view will be.
            self._build_hint = rl.Anchor(self._current_page, 0.0)
        self._rebuild_page_widgets()
        if mode in self.PAGED_MODES:
            self._place_reading_corner()
            # A layout switch is not reading: landing on the last view
            # (a tall last page whose end was never seen) marks nothing.
            # Turning forward from it does (_go_to_view).
            self._update_progress_display(mark=False)
        else:
            self._scroll.horizontalScrollBar().setValue(0)
            self._hold_anchor(rl.Anchor(self._current_page, 0.0)
                              if page is not None else None)
            self._update_progress_display(mark=False)
        # The highest zoom allowed depends on the layout.
        self._show_zoom_label()

    def _dominant_page(self) -> int:
        """Continuous: the page that fills most of the viewport, or the
        held position's page while one is waiting to be applied."""
        if self._pending_anchor is not None:
            return self._pending_anchor.page
        if not self._page_offsets or self._scroll is None:
            return 0
        try:
            top = self._scroll.verticalScrollBar().value()
            viewport_h = self._viewport_height()
        except RuntimeError:
            return 0
        return rl.dominant_page(self._page_offsets, self._page_heights, top,
                                viewport_h)

    # ── Reading options (direction, fit, spreads, strip) ──────────────
    # Each resolves series value → global key → built-in; an invalid
    # value at one level falls through to the next. A series not in the
    # library keeps its choices for the session instead of a series value.

    def _option_valid(self, option: str, value) -> bool:
        _series, _global, default, choices = READER_OPTIONS[option]
        if isinstance(default, bool):
            return isinstance(value, bool)
        return isinstance(value, str) and value in choices

    def _session_values(self) -> dict:
        """In-memory choices of the series on screen when it is not in
        the library; another series starts with none."""
        title = (self._manga or {}).get("title", "")
        if self._session_title != title:
            self._session_title = title
            self._session_options = {}
        return self._session_options

    def _resolve_option(self, option: str):
        series_key, global_key, default, _choices = READER_OPTIONS[option]
        found, value = self._manga_entry_value(series_key)
        if found:
            if self._option_valid(option, value):
                return value
        else:
            session = self._session_values()
            if option in session:
                return session[option]
        value = self.app.config.get(global_key)
        if self._option_valid(option, value):
            return value
        return default

    def _resolve_options(self):
        """Resolve every reading option for the series on screen.
        Opening another series drops the session choices of the last."""
        self._session_values()
        for option in READER_OPTIONS:
            setattr(self, "_" + option, self._resolve_option(option))

    def _store_option(self, option: str, value):
        """Remember *option* for this series only: its series key, or the
        session when the series is not in the library."""
        if not self._store_manga_value(READER_OPTIONS[option][0], value):
            self._session_values()[option] = value

    def _set_option(self, option: str, value):
        """Apply a View options choice and remember it for this series.
        Every change relays the chapter out through _rebuild_images, so
        the reading position is held and nothing is marked read."""
        if option not in READER_OPTIONS or not self._option_valid(
                option, value):
            return
        if option == "fit":
            self._set_fit(value)
            return
        if value == getattr(self, "_" + option):
            return
        setattr(self, "_" + option, value)
        self._store_option(option, value)
        if option == "direction":
            if self._view_mode == "double":
                self._rebuild_images()  # the pair changes sides
            if self._view_mode in self.PAGED_MODES:
                # The seek slider mirrors with the reading direction.
                self._update_progress_display(mark=False)
                self._show_hud(DIRECTION_NAMES[value])
        elif option == "cover_alone":
            if self._view_mode == "double":
                self._rebuild_views_keeping_start()
        elif self._view_mode == "continuous":
            # Strip width or page gap.
            self._rebuild_images()

    def _rebuild_views_keeping_start(self):
        """Two-up: build the spreads again with the page on screen kept
        as a view start, then lay that view out from its top."""
        if not self._images:
            return
        self._views = self._build_views(keep_start=self._current_page)
        self._current_page = self._views[
            rl.view_index(self._views, self._current_page)][0]
        self._rebuild_images(to_page_start=True)

    def _series_has_options(self) -> bool:
        """True when this series has its own layout or reading option to
        reset."""
        title = (self._manga or {}).get("title", "")
        for entry in self.app.config.get("manga", []) or []:
            if entry.get("title") == title:
                return any(key in entry for key in SERIES_KEYS)
        return bool(self._session_values())

    def _use_as_default(self):
        """Write this series' effective layout and reading options to the
        global keys in one save. Other series' own values stay."""
        config = self.app.config
        config.set("gui.reader_view_mode", self._view_mode)
        for option, (_series, global_key, _d, _c) in READER_OPTIONS.items():
            config.set(global_key, getattr(self, "_" + option))
        config.save()
        self._show_hud("Saved as default")

    def _reset_series(self):
        """Drop this series' own layout and reading options, follow the
        global keys again and lay out at the same place."""
        title = (self._manga or {}).get("title", "")

        def _drop(entry):
            for key in SERIES_KEYS:
                entry.pop(key, None)
        if not (title and self.app.config.update_manga(title, _drop)):
            self._session_values().clear()

        before = {option: getattr(self, "_" + option)
                  for option in READER_OPTIONS}
        self._resolve_options()
        changed = {option for option in READER_OPTIONS
                   if getattr(self, "_" + option) != before[option]}
        mode = self._resolve_view_mode()
        if mode != self._view_mode:
            # Switches the way the layout buttons do, without storing.
            self._set_view_mode(mode, store=False)
        elif self._images and self._scroll is not None:
            paged = self._view_mode in self.PAGED_MODES
            if paged and "cover_alone" in changed and mode == "double":
                self._rebuild_views_keeping_start()
            elif paged and "fit" in changed:
                self._rebuild_images(to_page_start=True)
            elif changed & ({"direction"} if paged
                            else {"strip_width", "page_gap"}):
                self._rebuild_images()
        self._show_hud("Reset to default")

    # ── Fit (paged layouts) ───────────────────────────────────────────

    def _set_fit(self, fit: str):
        """Change the paged fit mode, remember it for this manga, and
        re-fit the view, starting at the top of its page: re-centring
        would open a page that now overflows in its middle."""
        if fit not in rl.FITS or fit == self._fit:
            return
        self._fit = fit
        self._store_option("fit", fit)
        if self._view_mode in self.PAGED_MODES:
            self._rebuild_images(to_page_start=True)

    def _refresh_mode_btns(self):
        """Accent-tint and check the active layout's toolbar button."""
        from ..assets.icons import icon as _ic
        from PySide6.QtCore import QSize
        for mode, (btn, icon_name) in self._mode_btns.items():
            current = mode == self._view_mode
            color = (T.tokens()["accent.primary"] if current
                     else T.tokens()["text.t_2"])
            btn.setIcon(_ic(icon_name, color, 16))
            btn.setIconSize(QSize(16, 16))
            btn.setChecked(current)
            # Say which layout is active in the description as well.
            tip = btn.toolTip()
            btn.setAccessibleDescription(
                f"{tip}, current layout" if current else tip)

    def _render_images(self, measure: bool = True):
        # Issue #389: page widgets start as fixed-size placeholders; decoded
        # pages arrive from the loader in _on_page_ready. Sizes come from
        # the layout model, for the viewport recorded here. With
        # *measure* off (a page turn) the recorded viewport is kept, so
        # the new view gets exactly the sizes its pages were prefetched
        # and cached at; a real size change re-fits through the resize
        # debounce instead.
        # Pixels a rebuild carried over (_carry) and other cached rasters
        # of a page are shown as previews until the sharp raster comes.
        # Any fill of an earlier strip stops here: this build replaces it.
        self._stop_fill()
        hint, self._build_hint = self._build_hint, None
        self._page_slots.clear()
        self._page_targets.clear()
        self._page_rasters.clear()
        self._shown_pages.clear()
        self._preview_pages.clear()
        self._page_offsets = []
        self._page_heights = []
        if measure or self._layout_viewport == (0, 0):
            self._layout_viewport = self._layout_viewport_size()
            self._layout_ratio = self._device_ratio()

        # Paged layouts center the content in the padded viewport;
        # continuous keeps everything pinned to the top of the scroll.
        paged = self._view_mode in self.PAGED_MODES
        if self._image_layout is not None:
            if paged:
                _inner, pad = rl.paged_viewport(self._layout_viewport)
                self._image_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self._image_layout.setContentsMargins(pad, pad, pad, pad)
            else:
                self._image_layout.setAlignment(
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
                if self._strip_margins is not None:
                    self._image_layout.setContentsMargins(self._strip_margins)

        if self._view_mode == "continuous":
            # ── Continuous (default): all pages stacked vertically ──
            # Every page has its exact place from this first pass, so the
            # scroll range, resume position and read rule behave as if
            # the whole chapter were loaded. The page model (sizes,
            # rasters, heights, offsets) is complete now; page widgets
            # are made for the pages around the reading position, and
            # every other page is held by a stand-in of its size that the
            # fill (or a scroll coming near it) replaces by its widget.
            self._page_target_w = int(self._strip_column() * self._zoom_level)
            self._image_layout.setSpacing(self._strip_gap())
            spacing = max(0, self._image_layout.spacing())
            top = self._image_layout.contentsMargins().top()
            sizes = self._strip_page_sizes()
            for index, size in enumerate(sizes):
                self._page_targets[index] = size
                self._page_rasters[index] = self._raster_for(index, size)
            self._page_heights = [height for _width, height in sizes]
            self._page_offsets = rl.strip_offsets(self._page_heights,
                                                  spacing, top)
            first, last = self._strip_build_window(hint)
            for index, size in enumerate(sizes):
                if first <= index <= last:
                    lbl = self._page_label(index, size)
                    self._image_layout.addWidget(lbl)
                    self._show_now(lbl)
                    self._page_labels.append(lbl)
                else:
                    self._image_layout.addItem(self._stand_in(size, spacing))
                    self._strip_unbuilt.add(index)
            # A failed page in the window may have grown for its message.
            self._recompute_page_offsets()
            # The end panel goes below the last page, in every relayout.
            # Offsets and the read rule are the pages' only.
            panel = self._end_panel
            if panel is not None:
                self._image_layout.addSpacing(T.PAD_XL)
                self._image_layout.addWidget(
                    panel, 0, Qt.AlignmentFlag.AlignHCenter)
                self._show_now(panel)
            # The window was built above, around where the view is going;
            # the scroll bar may still be at the old layout's place.
            self._update_page_window(build=False)
            if self._strip_unbuilt:
                self._start_fill()
            return

        # ── Paged layouts (issue #32): only the current view ──
        if not self._views:
            self._views = self._build_views()
        first, last = self._current_view()
        self._current_page = first
        panel = self._boundary_panel()
        if panel is not None:
            # At a chapter's edge the panel is shown instead of the view;
            # the view stays the current one underneath.
            self._image_layout.addWidget(panel)
            self._show_now(panel)
            return
        inner, _pad = rl.paged_viewport(self._layout_viewport)
        self._page_target_w = inner[0]
        sizes = self._view_sizes((first, last))

        if first == last:
            lbl = self._page_label(first, sizes[first])
            self._image_layout.addWidget(lbl)
            self._show_now(lbl)
            self._page_labels.append(lbl)
            self._update_page_window()
            return

        # ── Two-up (issues #24, #32): one spread, two pages at one
        # common height, touching, fitted as a unit. Right to left puts
        # the lower page number on the right. _page_labels stays in page
        # order; only the on-screen order follows the direction.
        spread = QHBoxLayout()
        spread.setSpacing(0)
        spread.setContentsMargins(0, 0, 0, 0)
        spread.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pair = [self._page_label(index, sizes[index])
                for index in (first, last)]
        self._page_labels.extend(pair)
        for lbl in (pair if self._direction == "ltr" else reversed(pair)):
            spread.addWidget(lbl)

        self._image_layout.addLayout(spread)
        for lbl in self._page_labels:
            self._show_now(lbl)
        self._update_page_window()

    @staticmethod
    def _show_now(label):
        """Show a page widget just added to a reader on screen at once.
        Qt otherwise shows it from a queued call, and until then the
        layout counts it as empty, so the scroll range and a held reading
        position would lag behind the layout model by an event-loop turn.
        In a reader not on screen this only clears the hidden state the
        parent's showing would clear anyway."""
        try:
            label.show()
        except RuntimeError:
            pass
