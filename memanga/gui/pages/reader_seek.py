"""
Reader seeking for ReaderPage: the bottom bar's seek slider and page
field (go to page), the jump they make, the position autosave and the
direction of travel the page prefetch follows.
"""

from PySide6.QtCore import QEvent, QObject, QRegularExpression, Qt
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget,
)

from ..components.slider import JumpSlider
from . import reader_layout as rl

# Keys a focused seek slider passes on to the reader instead of moving
# itself: moving the handle by key would show a place the reader is not
# at. The reader's own keys then move the view, and the slider follows.
SEEK_READING_KEYS = (
    Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
    Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End,
)
SEEK_IGNORED_KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter)


class _SeekSliderKeys(QObject):
    """Filter on the seek slider: its navigation keys go to the reader,
    Return and Enter do nothing, and the wheel is ignored (it would move
    the handle without a jump). Space reaches the reader as any key the
    slider ignores does."""

    def __init__(self, reader):
        super().__init__(reader)
        self._reader = reader

    def eventFilter(self, obj, event):
        et = event.type()
        if et == QEvent.Type.Wheel:
            event.accept()
            return True
        if et != QEvent.Type.KeyPress:
            return False
        key = event.key()
        if key in SEEK_READING_KEYS:
            self._reader.keyPressEvent(event)
            return True
        if key in SEEK_IGNORED_KEYS:
            return True
        return False


class _PageEntry(QLineEdit):
    """The go-to-page field. While it is open it owns every key: Return
    or Enter go to the page, Esc cancels, and nothing reaches the reader
    or a window shortcut. Losing focus cancels."""

    def __init__(self, reader, parent=None):
        super().__init__(parent)
        self._reader = reader
        self.setValidator(QRegularExpressionValidator(
            QRegularExpression(r"\d{0,5}"), self))
        self.setAlignment(Qt.AlignmentFlag.AlignRight
                          | Qt.AlignmentFlag.AlignVCenter)
        self.setAccessibleName("Page number")

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()  # deliver it here as a key press
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._reader._close_page_entry(commit=False)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._reader._close_page_entry(commit=True)
        else:
            super().keyPressEvent(event)
        event.accept()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._reader._close_page_entry(commit=False, restore_focus=False)


class ReaderSeekMixin:
    """Seek slider, go to page, autosave and the direction of travel.

    ReaderPage initialises the state used here (``_seek_token``,
    ``_page_entry_open``, ``_autosave_timer``, ``_travel``) and provides
    ``_views``, ``_images``, ``_current_page``, ``_page_loader``,
    ``_rebuild_page_widgets``, ``_place_reading_corner``,
    ``_hold_anchor``, ``_update_progress_display``, ``_update_page_window``
    and ``save_reading_position``."""

    AUTOSAVE_MS = 2000

    # ── Bottom bar ────────────────────────────────────────────────────

    def _build_seek_bar(self, parent: QWidget, layout: QHBoxLayout):
        """Seek slider (takes the room), page field, percentage. The
        page field and the percentage have fixed slots
        (_fit_number_slots), so nothing in the bar moves."""
        slider = JumpSlider(Qt.Orientation.Horizontal)
        slider.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        slider.setAccessibleName("Reading progress")
        slider.setRange(0, 0)
        slider.setEnabled(False)
        # Only the user's own drags and clicks are listened to; the
        # reader's setValue/setRange emit none of these.
        slider.sliderPressed.connect(self._on_seek_pressed)
        slider.sliderMoved.connect(self._on_seek_moved)
        slider.sliderReleased.connect(self._on_seek_released)
        self._seek_keys = _SeekSliderKeys(self)
        slider.installEventFilter(self._seek_keys)
        self._progress_track = slider
        layout.addWidget(slider, 1)

        field = QWidget(parent)
        field_layout = QHBoxLayout(field)
        field_layout.setContentsMargins(0, 0, 0, 0)
        field_layout.setSpacing(0)
        button = QPushButton("— / —", field)
        button.setProperty("variant", "ghost")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.setAccessibleName("Go to page")
        button.setToolTip("Go to page (G)")
        button.clicked.connect(
            lambda checked=False: self._open_page_entry())
        entry = _PageEntry(self, field)
        entry.hide()
        field_layout.addWidget(button)
        field_layout.addWidget(entry)
        self._page_field = field
        self._page_indicator = button
        self._page_entry = entry
        layout.addWidget(field)

        self._progress_pct = QLabel("0%", parent)
        self._progress_pct.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._progress_pct)

    def _sync_seek(self, units: int, unit: int, enabled: bool = True):
        """The slider for the current layout: one unit per view (paged)
        or page (continuous), mirrored for right-to-left paged reading.
        The range is set before the value, and nothing is written while
        the user holds the handle."""
        slider = getattr(self, "_progress_track", None)
        if slider is None:
            return
        try:
            if slider.isSliderDown():
                return
            top = max(0, units - 1)
            mirrored = (self._view_mode in self.PAGED_MODES
                        and self._direction == "rtl")
            slider.setInvertedAppearance(mirrored)
            if bool(slider.property("mirrored")) != mirrored:
                # The theme puts the accent on the read side by this
                # property (re-polished so the rule follows at once).
                slider.setProperty("mirrored", mirrored)
                slider.style().unpolish(slider)
                slider.style().polish(slider)
                slider.update()
            if slider.minimum() != 0 or slider.maximum() != top:
                slider.setRange(0, top)
            slider.setValue(max(0, min(top, unit)))
            slider.setEnabled(enabled and units > 1)
        except RuntimeError:
            pass

    def _order_bottom_tab(self):
        """Tab order, set explicitly: the last top-bar control, then the
        page area (the Retry buttons that exist, in page order; the end
        panel's Next and Back to series; the start panel's Previous),
        then the slider and the page field. Run after every page-area
        build and when a Retry button is made. Controls that don't exist
        or aren't in the reader's window are left out; hidden ones stay
        in the chain (Tab skips them)."""
        if self._chrome is None:
            return
        try:
            window = self.window()
            chain = [self._toolbar_controls[-1]]
            for index in sorted(self._page_slots):
                page = self._page_slots[index]
                if page.has_retry_button():
                    chain.append(page.retry_button())
            chain += [self._next_footer_btn, self._back_panel_btn,
                      self._prev_panel_btn, self._progress_track,
                      self._page_indicator]
            chain = [widget for widget in chain
                     if widget is not None and widget.window() is window]
            for first, second in zip(chain, chain[1:]):
                QWidget.setTabOrder(first, second)
        except RuntimeError:
            pass

    # ── Seeking ───────────────────────────────────────────────────────

    def _on_seek_pressed(self):
        self._seek_token = self._page_loader.token
        self._preview_seek(self._progress_track.sliderPosition())

    def _on_seek_moved(self, unit: int):
        self._preview_seek(unit)

    def _preview_seek(self, unit: int):
        """While the handle is held: the page field shows the target and
        nothing else changes (no view change, no scroll, no decode)."""
        text = self._unit_text(unit)
        if text:
            try:
                self._page_indicator.setText(text)
            except RuntimeError:
                pass

    def _on_seek_released(self):
        """One jump, to where the handle was let go. A release that
        belongs to an earlier chapter (the loader token changed since the
        press) does nothing."""
        token, self._seek_token = self._seek_token, None
        unit = self._progress_track.sliderPosition()
        if (token is None or token != self._page_loader.token
                or not self._images or self._scroll is None):
            self._update_progress_display(mark=False)
            return
        if self._view_mode in self.PAGED_MODES:
            self._jump_to_view(unit)
        else:
            self._jump_to_page(unit)

    def _unit_text(self, unit: int) -> str:
        total = len(self._images)
        if not total:
            return ""
        if self._view_mode in self.PAGED_MODES:
            if not self._views:
                return ""
            first, last = self._views[max(0, min(len(self._views) - 1,
                                                 unit))]
            pages = (f"{first + 1}" if first == last
                     else f"{first + 1}–{last + 1}")
            return f"{pages} / {total}"
        page = max(0, min(total - 1, unit))
        return f"{page + 1} / {total}"

    def _jump_to_view(self, index: int):
        """Paged jump (slider, go to page): that view at its reading
        corner. A jump is not reading: it never marks the chapter read,
        also onto the last view (a forward turn from there does), and it
        leaves a chapter panel."""
        if not self._views or self._scroll is None:
            return
        index = max(0, min(len(self._views) - 1, int(index)))
        current = rl.view_index(self._views, self._current_page)
        self._boundary = None
        self._clear_pending_anchor()
        self._note_travel(index - current)
        self._current_page = self._views[index][0]
        self._rebuild_page_widgets(measure=False)
        self._place_reading_corner()
        self._update_progress_display(mark=False)
        if index != current:
            self._note_position_change()

    def _jump_to_page(self, page: int):
        """Continuous jump: the top of *page* at the top of the window,
        held like any position of ours (it replaces a waiting one,
        restarts the furthest mark and never marks). Pages are requested
        once, for the destination."""
        if not self._images or self._scroll is None:
            return
        page = max(0, min(len(self._images) - 1, int(page)))
        self._note_travel(page - self._dominant_page())
        self._hold_anchor(rl.Anchor(page, 0.0))
        self._update_page_window()
        self._update_progress_display(mark=False)
        self._note_position_change()

    # ── Go to page ────────────────────────────────────────────────────

    def _open_page_entry(self):
        """G, a click on the page field, or Space/Return/Enter on it:
        the field becomes a number entry in place, with the current page
        selected."""
        if (self._page_entry_open or not self._images
                or self._chrome is None or self._scroll is None):
            return
        self._entry_return_focus = QApplication.focusWidget()
        self._page_entry_open = True
        if self._fullscreen:
            # The field is in the bottom bar: shown before it takes focus
            # and kept (the open field pins both bars, also over a page
            # control that had focus) until the field closes.
            self._fs_wanted_at = self._clock()
            self._set_bars_shown(True)
        entry = self._page_entry
        entry.setText(str(self._current_page_number()))
        # Focus moves before the button is hidden: hiding a focused
        # widget makes Qt pass focus on as if by Tab, which would show
        # (scroll to) whatever control comes next.
        entry.show()
        entry.setFocus(Qt.FocusReason.OtherFocusReason)
        self._page_indicator.hide()
        entry.selectAll()

    def _close_page_entry(self, commit: bool, restore_focus: bool = True):
        """Close the field: go to the typed page (clamped to the chapter)
        with *commit* and a number; empty input or a cancel changes
        nothing. Focus goes back where it was before the field opened."""
        if not self._page_entry_open:
            return
        self._page_entry_open = False
        entry = self._page_entry
        text = entry.text().strip()
        target = self._entry_return_focus
        self._entry_return_focus = None
        try:
            self._page_indicator.show()
        except RuntimeError:
            return
        if restore_focus:
            # Before the field is hidden (see _open_page_entry): the view
            # stays where it was and focus goes straight back.
            try:
                if (target is not None and target.isVisible()
                        and target.isEnabled()):
                    target.setFocus(Qt.FocusReason.OtherFocusReason)
                else:
                    self.setFocus(Qt.FocusReason.OtherFocusReason)
            except RuntimeError:
                self.setFocus(Qt.FocusReason.OtherFocusReason)
        try:
            entry.hide()
        except RuntimeError:
            return
        if commit and text.isdigit():
            self._jump_to_page_number(int(text))

    def _current_page_number(self) -> int:
        if self._view_mode in self.PAGED_MODES:
            return self._current_page + 1
        return self._dominant_page() + 1

    def _jump_to_page_number(self, number: int):
        """Go to page *number* (1-based, clamped): the view holding it,
        or the top of that page."""
        total = len(self._images)
        if not total:
            return
        page = max(0, min(total - 1, number - 1))
        if self._view_mode in self.PAGED_MODES:
            self._jump_to_view(rl.view_index(self._views, page))
        else:
            self._jump_to_page(page)

    # ── Autosave and direction of travel ──────────────────────────────

    def _note_position_change(self):
        """The position changed by the reader's doing: save it within
        AUTOSAVE_MS of the first unsaved change. A throttle, not a
        debounce: the timer is not restarted while it runs, so steady
        reading still saves."""
        if (self._read_marked or not self._images or self._autosave_closed
                or self._autosave_timer.isActive()):
            return
        self._autosave_timer.start()

    def _autosave(self):
        """Timer slot. save_reading_position only marks state dirty (the
        app's flush writes it) and already writes nothing for a read or
        empty chapter or a restore still waiting."""
        if self._autosave_closed or self._read_marked or not self._images:
            return
        self.save_reading_position()
        self._autosave_base = self._strip_place()

    def _stop_autosave(self):
        self._autosave_timer.stop()

    def _strip_place(self):
        """(anchor page, scroll value) in continuous, else None."""
        if (self._view_mode != "continuous" or self._scroll is None
                or not self._page_offsets):
            return None
        try:
            value = self._scroll.verticalScrollBar().value()
        except RuntimeError:
            return None
        anchor = rl.capture_anchor(self._page_offsets, self._page_heights,
                                   value)
        return (anchor.page, value)

    def _note_strip_move(self, value: int, by_user: bool):
        """Continuous scroll: the user's move starts the autosave once
        the anchor page changed or the view is a screen away from the
        last save (or our own last move); our own moves set that base."""
        place = self._strip_place()
        if place is None:
            return
        base = self._autosave_base
        if not by_user or base is None:
            self._autosave_base = place
            return
        if (place[0] != base[0]
                or abs(value - base[1]) >= max(1, self._viewport_height())):
            self._note_position_change()

    def _note_travel(self, delta: int):
        """The direction of the last move, for the page prefetch."""
        if delta:
            self._travel = 1 if delta > 0 else -1

    def _note_strip_travel(self):
        """Continuous: travel follows the dominant page rising or falling;
        a scroll inside one page does not flip it."""
        if self._scroll is None or not self._page_offsets:
            return
        page = self._dominant_page()
        self._note_travel(page - self._travel_page)
        self._travel_page = page

    def _reset_seek_state(self):
        """A chapter load: forward travel, no press in progress, the
        field closed and no autosave pending."""
        self._close_page_entry(commit=False, restore_focus=False)
        self._seek_token = None
        self._travel = 1
        self._travel_page = 0
        self._autosave_base = None
        self._stop_autosave()
