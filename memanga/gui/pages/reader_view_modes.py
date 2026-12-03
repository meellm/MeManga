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


class ReaderViewModeMixin:
    """Layout choice, fit, page turning and per-layout page placement.

    ReaderPage initialises the state used here (``_view_mode``,
    ``_current_page``, ``_views``, ``_fit``, ``_mode_btns``, ``_images``,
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

    def _page_step(self, direction: int):
        """Advance one view: a page (single) or a spread (double)."""
        if not self._views:
            return
        index = rl.view_index(self._views, self._current_page)
        self._go_to_view(rl.step_view(self._views, index, direction))

    def _go_to_page(self, index: int):
        """Show the view holding page *index* (clamped to the chapter)."""
        if not self._images or not self._views:
            return
        index = max(0, min(len(self._images) - 1, index))
        self._go_to_view(rl.view_index(self._views, index))

    def _go_to_view(self, view_at: int):
        first = self._views[view_at][0]
        if first == self._current_page:
            if view_at == len(self._views) - 1:
                # Forward (or End) on the last view: the reader is done
                # with it, even when a layout switch brought it here.
                self._update_progress_display()
            return
        self._current_page = first
        self._clear_pending_anchor()
        if not self._scroll or not self._images:
            return
        # A page turn is laid out for the same viewport as the views it
        # prefetched; only a relayout measures the viewport again.
        self._rebuild_page_widgets(measure=False)
        self._settle_scroll()
        # Each new page starts at its top-left corner, like turning a
        # physical page — leftover scroll from a zoomed previous page
        # would otherwise open the new one mid-panel.
        self._scroll.verticalScrollBar().setValue(0)
        self._scroll.horizontalScrollBar().setValue(0)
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
        """Persist *key* in the current manga's config entry. False when
        the manga isn't in the config (e.g. removed mid-read)."""
        def _store(entry):
            entry[key] = value
        title = (self._manga or {}).get("title", "")
        return bool(title and self.app.config.update_manga(title, _store))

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

    def _set_view_mode(self, mode: str):
        """Switch layout, persist it for this manga, and re-render at the
        same place: continuous → paged opens the view holding the page
        that fills most of the window, paged → continuous puts the top of
        the view's first page at the top of the window."""
        if mode not in self.VIEW_MODES or mode == self._view_mode:
            return
        page = None
        if self._images and self._scroll is not None:
            if self._view_mode in self.PAGED_MODES:
                page = self._current_page
            else:
                page = self._dominant_page()
        self._view_mode = mode

        if not self._store_manga_value("reader_mode", mode):
            # Manga not in config (e.g. removed mid-read): fall back to
            # the global default so the choice still sticks.
            self.app.config.set("gui.reader_view_mode", mode)
            self.app.config.save()

        self._refresh_mode_btns()
        self._clear_pending_anchor()
        if not self._images:
            return
        self._views = self._build_views()
        if page is not None:
            self._current_page = self._views[
                rl.view_index(self._views, page)][0]
        if self._scroll is None:
            return
        self._rebuild_page_widgets()
        if mode in self.PAGED_MODES:
            self._settle_scroll()
            self._scroll.verticalScrollBar().setValue(0)
            self._scroll.horizontalScrollBar().setValue(0)
            # A layout switch is not reading: landing on the last view
            # (a tall last page whose end was never seen) marks nothing.
            # Turning forward from it does (_go_to_view).
            self._update_progress_display(mark=False)
        else:
            self._scroll.horizontalScrollBar().setValue(0)
            self._hold_anchor(rl.Anchor(self._current_page, 0.0)
                              if page is not None else None)
            self._update_progress_display(mark=False)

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

    # ── Fit (paged layouts) ───────────────────────────────────────────

    def _resolve_fit(self) -> str:
        """Paged fit mode for the current manga: its ``reader_fit`` when
        valid, else the built-in default. A manga not in the config keeps
        the fit chosen in this session."""
        found, fit = self._manga_entry_value("reader_fit")
        if not found:
            return rl.resolve_fit(self._fit)
        return rl.resolve_fit(fit)

    def _set_fit(self, fit: str):
        """Change the paged fit mode, remember it for this manga, and
        re-fit the view, starting at the top of its page: re-centring
        would open a page that now overflows in its middle."""
        if fit not in rl.FITS or fit == self._fit:
            return
        self._fit = fit
        self._store_manga_value("reader_fit", fit)
        if self._view_mode in self.PAGED_MODES:
            self._rebuild_images(to_page_start=True)

    def _refresh_mode_btns(self):
        """Accent-tint the active layout's toolbar button."""
        from ..assets.icons import icon as _ic
        from PySide6.QtCore import QSize
        for mode, (btn, icon_name) in self._mode_btns.items():
            color = (T.tokens()["accent.primary"] if mode == self._view_mode
                     else T.tokens()["text.t_2"])
            btn.setIcon(_ic(icon_name, color, 16))
            btn.setIconSize(QSize(16, 16))
            # The tint is visual only; say which layout is active.
            tip = btn.toolTip()
            btn.setAccessibleDescription(
                f"{tip}, current layout" if mode == self._view_mode else tip)

    def _render_images(self, measure: bool = True):
        # Issue #389: labels start as fixed-size placeholders; decoded
        # pages arrive from the loader in _on_page_ready. Sizes come from
        # the layout model, for the viewport recorded here. With
        # *measure* off (a page turn) the recorded viewport is kept, so
        # the new view gets exactly the sizes its pages were prefetched
        # and cached at; a real size change re-fits through the resize
        # debounce instead.
        self._page_slots.clear()
        self._page_targets.clear()
        self._shown_pages.clear()
        self._page_offsets = []
        self._page_heights = []
        if measure or self._layout_viewport == (0, 0):
            self._layout_viewport = self._layout_viewport_size()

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
            # Every page gets its full-size placeholder so the scroll
            # range, resume position and read rule behave as if the
            # whole chapter were loaded.
            self._page_target_w = int(self._strip_column() * self._zoom_level)
            spacing = max(0, self._image_layout.spacing())
            top = self._image_layout.contentsMargins().top()
            for index, size in enumerate(self._strip_page_sizes()):
                lbl = self._page_label(index, size)
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self._image_layout.addWidget(lbl)
                self._show_now(lbl)
                self._page_labels.append(lbl)
                self._page_offsets.append(top)
                self._page_heights.append(lbl.height())
                top += lbl.height() + spacing
            self._update_page_window()
            return

        # ── Paged layouts (issue #32): only the current view ──
        if not self._views:
            self._views = self._build_views()
        first, last = self._current_view()
        self._current_page = first
        inner, _pad = rl.paged_viewport(self._layout_viewport)
        self._page_target_w = inner[0]
        sizes = self._view_sizes((first, last))

        if first == last:
            lbl = self._page_label(first, sizes[first])
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._image_layout.addWidget(lbl)
            self._show_now(lbl)
            self._page_labels.append(lbl)
            self._update_page_window()
            return

        # ── Two-up (issues #24, #32): one spread, two pages at one
        # common height, touching, fitted as a unit. Left to right
        # for now.
        spread = QHBoxLayout()
        spread.setSpacing(0)
        spread.setContentsMargins(0, 0, 0, 0)
        spread.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for index in (first, last):
            lbl = self._page_label(index, sizes[index])
            lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter | (
                Qt.AlignmentFlag.AlignRight if index == first
                else Qt.AlignmentFlag.AlignLeft))
            spread.addWidget(lbl)
            self._page_labels.append(lbl)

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
