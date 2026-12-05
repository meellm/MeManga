"""
Reader chrome: the toolbar, the credit line, the body slot and the
bottom progress bar of ReaderPage, built once and then only updated per
chapter, plus the View options menu and the short on-screen notice (HUD).
"""

import html
from typing import Optional

from PySide6.QtCore import (QEvent, QObject, QPoint, QRect, QSize, Qt,
                            QTimer)
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from .. import theme as T
from . import reader_layout as rl

# Fixed slots of the toolbar's number labels: the widest text they show
# (three-digit pages), so a page turn, a zoom step or a chapter change
# never moves the controls beside them.
ZOOM_SLOT_TEXT = "000%"
PAGE_SLOT_DIGITS = 3

# Toolbar spacing: side margins and the gap before each item. The title
# is the only flexible part. The zoom label and the page indicator have
# no padding and no gaps beside them: the icon buttons' own room around
# their glyphs separates them. Sized so the bar fits the reader at the
# app's narrowest window (900 px less the sidebar).
BAR_MARGIN = 12
GAP_AFTER_BACK = 4
GAP_BEFORE_PREV = 4
GAP_BEFORE_NEXT = 6
GAP_BEFORE_LAYOUTS = 8
GAP_BETWEEN_LAYOUTS = 4
GAP_BEFORE_VIEW = 8
GAP_BEFORE_ZOOM = 8
GAP_BEFORE_FULLSCREEN = 8

# Keys a focused toolbar control passes on to the reader: the reading
# keys. Tab, Shift+Tab and Space stay the control's own; Return and
# Enter activate it (_ToolbarKeys).
READING_ARROWS = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up,
                  Qt.Key.Key_Down)
ACTIVATE_KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter)


class _ToolbarKeys(QObject):
    """Key filter on the reader's toolbar controls.

    A focused button would take the arrow keys to move focus to a
    neighbour (and, in an exclusive group, check it). Here the arrows
    always read: they go to the reader's own key handling and focus stays
    where it is. Return and keypad Enter activate the focused control
    like Space does (a plain button ignores them outside a dialog), and
    open the View options menu. Every other key is left alone: Tab and
    Space stay the control's, and keys the control ignores reach the
    reader through the parent chain."""

    def __init__(self, reader):
        super().__init__(reader)
        self._reader = reader

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.KeyPress:
            return False
        key = event.key()
        if key in READING_ARROWS:
            self._reader.keyPressEvent(event)
            return True
        if key in ACTIVATE_KEYS:
            if not event.isAutoRepeat() and obj.isEnabled():
                if isinstance(obj, QToolButton) and obj.menu() is not None:
                    obj.showMenu()
                else:
                    obj.click()
            return True
        return False


class _HudPlacer(QObject):
    """Resize filter on the body slot, the notice's parent: a notice on
    screen keeps its place at the bottom centre when the body changes
    size (fullscreen entered or left, which the window manager may apply
    after the notice was shown; the window resized). Moves the notice
    only; its text and duration stay. Never consumes the event."""

    def __init__(self, reader):
        super().__init__(reader)
        self._reader = reader

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self._reader._follow_hud()
        return False

# View options menu: (option, section title, [(value, item text)]).
# The Fit items carry their reader key as hint text after a tab; they
# are not menu shortcuts, so the reader's key handling stays the only
# handler.
DIRECTION_ITEMS = (("rtl", "Right to left"), ("ltr", "Left to right"))
FIT_ITEMS = (("page", "Page\tB"), ("width", "Width\tW"),
             ("height", "Height\tH"), ("original", "Original\tO"))
STRIP_WIDTH_ITEMS = (("narrow", "Narrow"), ("medium", "Medium"),
                     ("wide", "Wide"), ("window", "Window"))
PAGE_GAP_ITEMS = (("none", "None"), ("small", "Small"))

DIRECTION_NAMES = dict(DIRECTION_ITEMS)


class ReaderChromeMixin:
    """Persistent reader chrome, View options menu and HUD.

    Keyboard on the toolbar: Tab and Shift+Tab move between the ten
    controls, Space, Return and Enter activate the focused one (View
    options opens its menu), and every other key, the arrows included,
    is a reader key. Focus is never moved when the menu closes: it is
    back where it was (the View options button after a keyboard open,
    the page after a click).

    ReaderPage initialises ``_chrome`` (None until the first chapter
    opens) and provides the layout, zoom, option and chapter navigation
    methods the controls call (``_set_view_mode``, ``_set_option``,
    ``_use_as_default``, ``_reset_series``, ``_series_has_options``,
    ``_zoom_in``, ``_zoom_out``, ``_zoom_top``, ``_go_prev_chapter``,
    ``_go_next_chapter``, ``_navigation_neighbor``)."""

    HUD_MS = 2000
    # How often a notice that is on is placed again (focus, scroll).
    HUD_FOLLOW_MS = 100
    ICON_BUTTON_SIZE = (32, 28)
    ICON_SIZE = 16

    # ── Building ──────────────────────────────────────────────────────

    def _arm_chrome_prebuild(self):
        """Start the one-shot timer of _prebuild_chrome, unless the
        chrome exists or the prebuild is off (CHROME_PREBUILD_MS None)."""
        if self.CHROME_PREBUILD_MS is None or self._chrome is not None:
            return
        self._chrome_prebuild_timer.start(self.CHROME_PREBUILD_MS)

    def _prebuild_chrome(self):
        """Build the chrome ahead of the first chapter, through
        _ensure_chrome and nothing else: no chapter, body, index or
        decode request, state write or focus change. Waits again while
        the window is not on screen yet. A chapter open builds the chrome
        before it indexes, so one opening or opened leaves nothing to do."""
        if self._chrome is not None:
            return
        handle = self.window().windowHandle()
        if handle is None or not handle.isExposed():
            self._arm_chrome_prebuild()
            return
        self._ensure_chrome()

    def _ensure_chrome(self):
        """Build the chrome ahead (_prebuild_chrome) or the first time a
        chapter opens. Later chapters only replace the body inside
        ``_body_layout``."""
        if self._chrome is not None:
            return
        if not self.layout():
            page_layout = QVBoxLayout(self)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(0)

        chrome = QWidget()
        chrome_layout = QVBoxLayout(chrome)
        chrome_layout.setContentsMargins(0, 0, 0, 0)
        chrome_layout.setSpacing(0)

        # ── Top bar ──
        # One compact set of sizes at every window width: the controls
        # keep their size and the title gives way (it may vanish at the
        # narrowest window; its tooltip keeps the text).
        top = QFrame()
        top.setObjectName("readerTopBar")
        self._top_bar = top
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(BAR_MARGIN, 12, BAR_MARGIN, 12)
        top_layout.setSpacing(0)

        # Issue #396: the reader controls take focus from Tab only. A
        # click leaves focus on the page, so Space, arrows and the
        # other reader keys keep working instead of going to the
        # control just clicked.
        back_btn = QPushButton("‹ Back")
        back_btn.setProperty("variant", "ghost")
        back_btn.setProperty("size", "sm")
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        back_btn.clicked.connect(self._go_back_to_series)
        # Named for what it does (the arrow is decoration), with its key.
        back_btn.setAccessibleName("Back to series")
        back_btn.setToolTip("Back to series (Esc)")
        self._back_btn = back_btn
        top_layout.addWidget(back_btn)
        top_layout.addSpacing(GAP_AFTER_BACK)

        # The title takes the room left over and is the part that gets
        # cut on a narrow window, so the navigation and view controls
        # stay whole.
        self._title_label = QLabel()
        self._title_label.setTextFormat(Qt.TextFormat.RichText)
        self._title_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                        QSizePolicy.Policy.Preferred)
        self._title_label.setMinimumWidth(0)
        self._title_parts = ("", "")
        top_layout.addWidget(self._title_label, 1)

        # Prev and Next keep their room while hidden, so a button
        # appearing (a prefetched chapter finishing) never shifts the bar.
        top_layout.addSpacing(GAP_BEFORE_PREV)
        self._prev_btn = self._text_button("‹ Prev", self._go_prev_chapter)
        self._prev_btn.setAccessibleName("Previous chapter")
        self._prev_btn.setToolTip("Previous chapter (P)")
        top_layout.addWidget(self._prev_btn)
        # Issue #107: Next always exists (hidden without a successor) so
        # a prefetched chapter finishing mid-read can reveal it via
        # _refresh_next_controls. It resolves its target on click.
        top_layout.addSpacing(GAP_BEFORE_NEXT)
        self._next_btn = self._text_button("Next ›", self._go_next_chapter)
        self._next_btn.setAccessibleName("Next chapter")
        self._next_btn.setToolTip("Next chapter (N)")
        top_layout.addWidget(self._next_btn)

        # ── Layout toggle (issues #24, #32) ──
        # Three checkable buttons, exactly one checked, kept by
        # _refresh_mode_btns. Not an exclusive group: there, arrow keys
        # move focus and check (and so save) a layout, and only one of
        # the three is a Tab stop. Here each is a Tab stop, Space/Enter
        # choose, arrows read.
        top_layout.addSpacing(GAP_BEFORE_LAYOUTS)
        self._mode_btns = {}
        for index, (mode, icon_name, label, tip) in enumerate((
            ("continuous", "view_continuous", "Continuous scroll",
             "Continuous vertical scroll"),
            ("single", "view_single", "Single page", "Single page at a time"),
            ("double", "view_dual", "Two-page spread", "Two-page spreads"),
        )):
            btn = self._icon_button(label, tip)
            btn.setCheckable(True)
            btn.clicked.connect(
                lambda checked=False, m=mode: self._choose_layout(m))
            self._mode_btns[mode] = (btn, icon_name)
            if index:
                top_layout.addSpacing(GAP_BETWEEN_LAYOUTS)
            top_layout.addWidget(btn)

        # ── View options ──
        top_layout.addSpacing(GAP_BEFORE_VIEW)
        view_btn = QToolButton()
        view_btn.setFixedSize(*self.ICON_BUTTON_SIZE)
        view_btn.setIconSize(QSize(self.ICON_SIZE, self.ICON_SIZE))
        view_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        view_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        view_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        view_btn.setToolTip("View options")
        view_btn.setAccessibleName("View options")
        # No arrow: the icon says what the button is.
        view_btn.setStyleSheet(
            "QToolButton { padding: 0px; }"
            "QToolButton::menu-indicator { image: none; width: 0px; }")
        menu = QMenu(view_btn)
        menu.aboutToShow.connect(self._fill_view_menu)
        view_btn.setMenu(menu)
        self._view_btn = view_btn
        self._view_menu = menu
        self._view_menu_groups = []
        top_layout.addWidget(view_btn)

        # ── Zoom ──
        # The zoom label and the page indicator have fixed slots
        # (_fit_number_slots) and no gap beside them.
        top_layout.addSpacing(GAP_BEFORE_ZOOM)
        self._zoom_out_btn = self._icon_button("Zoom out", "Zoom out (−)")
        self._zoom_out_btn.clicked.connect(
            lambda checked=False: self._zoom_out())
        top_layout.addWidget(self._zoom_out_btn)
        self._zoom_label = QLabel("100%")
        self._zoom_label.setAccessibleName("Zoom")
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_layout.addWidget(self._zoom_label)
        self._zoom_in_btn = self._icon_button("Zoom in", "Zoom in (+)")
        self._zoom_in_btn.clicked.connect(
            lambda checked=False: self._zoom_in())
        top_layout.addWidget(self._zoom_in_btn)

        # ── Fullscreen (reader_fullscreen) ──
        # Checked by the state, never by the click alone; enabled
        # whenever the chrome exists, also for a chapter that cannot be
        # opened.
        top_layout.addSpacing(GAP_BEFORE_FULLSCREEN)
        self._fullscreen_btn = self._icon_button("Fullscreen",
                                                 "Fullscreen (F)")
        self._fullscreen_btn.setCheckable(True)
        self._fullscreen_btn.clicked.connect(
            lambda checked=False: self._toggle_fullscreen())
        top_layout.addWidget(self._fullscreen_btn)
        # The page count ('{cur} / {total}') is the page field in the
        # bottom bar (reader_seek).
        self._page_slot_digits = 0
        chrome_layout.addWidget(top)

        # ── Credit line (MangaDex chapters), hidden when not applicable ──
        self._credit_label = QLabel()
        self._credit_label.setTextFormat(Qt.TextFormat.PlainText)
        self._credit_label.setProperty("role", "hint")
        self._credit_label.setContentsMargins(24, 6, 24, 6)
        self._credit_label.setVisible(False)
        chrome_layout.addWidget(self._credit_label)

        # ── Body slot: the only part replaced per chapter ──
        slot = QWidget()
        self._body_slot = slot
        self._body_layout = QVBoxLayout(slot)
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        self._body_layout.setSpacing(0)
        chrome_layout.addWidget(slot, 1)

        # ── Bottom bar: seek slider, page field, percentage ──
        bottom = QFrame()
        bottom.setObjectName("readerBottomBar")
        self._bottom_bar = bottom
        pb_l = QHBoxLayout(bottom)
        pb_l.setContentsMargins(BAR_MARGIN, 10, BAR_MARGIN, 10)
        pb_l.setSpacing(12)
        self._build_seek_bar(bottom, pb_l)
        chrome_layout.addWidget(bottom)

        # ── HUD: one transient line over the bottom centre of the body ──
        hud = QLabel(slot)
        hud.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        hud.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        hud.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hud.hide()
        self._hud = hud
        self._hud_timer = QTimer(self)
        self._hud_timer.setSingleShot(True)
        self._hud_timer.setInterval(self.HUD_MS)
        self._hud_timer.timeout.connect(self._hide_hud)
        # Runs only while a notice is on (_show_hud to _hide_hud).
        self._hud_follow_timer = QTimer(self)
        self._hud_follow_timer.setInterval(self.HUD_FOLLOW_MS)
        self._hud_follow_timer.timeout.connect(self._follow_hud)
        self._hud_placer = _HudPlacer(self)
        slot.installEventFilter(self._hud_placer)

        # Tab order: Back, Prev, Next, the layouts, View options, zoom,
        # Fullscreen, then the page area (built later, so it follows).
        chain = [back_btn, self._prev_btn, self._next_btn,
                 *(btn for btn, _icon in self._mode_btns.values()),
                 view_btn, self._zoom_out_btn, self._zoom_in_btn,
                 self._fullscreen_btn]
        self.layout().addWidget(chrome)
        # In fullscreen the floating bars follow the chrome's size.
        chrome.installEventFilter(self._fs_placer)
        for first, second in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, second)
        # Arrows read and Return/Enter activate, whichever control has
        # focus (_ToolbarKeys).
        self._toolbar_keys = _ToolbarKeys(self)
        for control in chain:
            control.installEventFilter(self._toolbar_keys)
        # The page field's button follows the same key rule (Space,
        # Return and Enter open the field; arrows read).
        self._page_indicator.installEventFilter(self._toolbar_keys)
        self._toolbar_controls = chain
        self._chrome = chrome

        self._apply_chrome_theme()
        # A bound method, held weakly: the chrome follows theme switches
        # without being rebuilt.
        T.on_theme_change(self._apply_chrome_theme)

    def _text_button(self, text: str, slot) -> QPushButton:
        """Compact text button (the app's small size, which also keeps
        its size when the keyboard focus ring shows)."""
        btn = QPushButton(text)
        btn.setProperty("size", "sm")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        policy = btn.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        btn.setSizePolicy(policy)
        btn.clicked.connect(lambda checked=False: slot())
        btn.setVisible(False)
        return btn

    def _icon_button(self, name: str, tip: str) -> QPushButton:
        """Icon-only toolbar button (32×28, 16 px icon). The app's
        button padding would leave no room for the icon, so it is
        cleared here (the cause of the blank zoom buttons). Ghost, like
        the View options tool button beside them: no box, a background
        on hover."""
        btn = QPushButton()
        btn.setProperty("variant", "ghost")
        btn.setFixedSize(*self.ICON_BUTTON_SIZE)
        btn.setIconSize(QSize(self.ICON_SIZE, self.ICON_SIZE))
        btn.setStyleSheet("padding: 0px;")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn.setToolTip(tip)
        # Icon-only: the tooltip alone would end up as the description,
        # leaving no name (issue #394).
        btn.setAccessibleName(name)
        return btn

    def _go_back_to_series(self):
        if self._manga:
            self.app.show_page("detail", manga=self._manga)

    def _choose_layout(self, mode: str):
        """A layout button was activated (click, Space, Return or
        Enter). Activating the current layout changes nothing; the
        checked state is set again either way, as a click on a checkable
        button toggles it."""
        self._set_view_mode(mode)
        self._refresh_mode_btns()

    def _fit_number_slots(self, pages: int = 0):
        """Fixed widths for the zoom label, the page field and the
        percentage, from their widest text in their own font and padding:
        "000%", three-digit pages and "000%". A chapter of 1000 pages or
        more widens the page slot to its own widest text. The page
        number entry takes the page field's width, so opening it moves
        nothing."""
        if self._chrome is None:
            return
        digits = max(PAGE_SLOT_DIGITS, len(str(max(0, int(pages)))))
        page_text = f"{'0' * digits}–{'0' * digits} / {'0' * digits}"
        page_width = 0
        for label, template in ((self._zoom_label, ZOOM_SLOT_TEXT),
                                (self._page_indicator, page_text),
                                (self._progress_pct, ZOOM_SLOT_TEXT)):
            try:
                label.ensurePolished()
                shown = label.text()
                label.setMinimumWidth(0)
                label.setMaximumWidth(16777215)
                label.setText(template)
                width = label.sizeHint().width()
                label.setText(shown)
                label.setFixedWidth(width)
            except RuntimeError:
                return
            if label is self._page_indicator:
                page_width = width
        try:
            self._page_entry.setFixedWidth(page_width)
            self._page_field.setFixedWidth(page_width)
        except RuntimeError:
            return
        self._page_slot_digits = digits

    def _fit_page_slot(self, pages: int):
        """Per chapter: the page slot changes only for a chapter whose
        page count needs more digits than the slot has (1000 or more),
        or back again after one."""
        digits = max(PAGE_SLOT_DIGITS, len(str(max(0, int(pages)))))
        if digits != self._page_slot_digits:
            self._fit_number_slots(pages)

    # ── Theme ─────────────────────────────────────────────────────────

    def _apply_chrome_theme(self):
        """Colours and icons of the persistent chrome, for the current
        theme."""
        if self._chrome is None:
            return
        from ..assets.icons import icon as _ic
        tokens = T.tokens()
        try:
            # Scoped to the bars themselves: without a selector the
            # background and the one-sided border also applied to every
            # control and label inside (stray lines under the labels).
            self._top_bar.setStyleSheet(
                f"QFrame#readerTopBar {{"
                f" background-color: {tokens['surfaces.bg_1']};"
                f" border-bottom: 1px solid {tokens['surfaces.border']}; }}")
            self._bottom_bar.setStyleSheet(
                f"QFrame#readerBottomBar {{"
                f" background-color: {tokens['surfaces.bg_1']};"
                f" border-top: 1px solid {tokens['surfaces.border']}; }}")
            self._title_label.setStyleSheet("font-size: 13pt;")
            self._render_title()
            self._zoom_label.setStyleSheet(
                f"font-family: 'Geist Mono', monospace; font-size: 10pt;"
                f"color: {tokens['text.t_3']}; padding: 0px;")
            # The page field: a borderless button showing '12 / 40', and
            # the number entry that replaces it in place.
            self._page_indicator.setStyleSheet(
                f"font-family: 'Geist Mono', monospace; font-size: 11pt;"
                f"color: {tokens['text.t_2']}; padding: 2px 4px;")
            self._page_entry.setStyleSheet(
                f"font-family: 'Geist Mono', monospace; font-size: 11pt;"
                f"padding: 1px 4px;")
            self._progress_pct.setStyleSheet(
                f"font-family: 'Geist Mono', monospace; font-size: 10pt;"
                f"color: {tokens['text.t_3']};")
            self._fit_number_slots(len(self._images))
            self._hud.setStyleSheet(
                f"background-color: {tokens['surfaces.bg_2']};"
                f"color: {tokens['text.t_1']};"
                f"border: 1px solid {tokens['surfaces.border_strong']};"
                f"border-radius: 6px; padding: 6px 12px; font-size: 10pt;")
            color = tokens["text.t_2"]
            self._view_btn.setIcon(_ic("sliders", color, self.ICON_SIZE))
            self._zoom_out_btn.setIcon(_ic("minus", color, self.ICON_SIZE))
            self._zoom_in_btn.setIcon(_ic("plus", color, self.ICON_SIZE))
        except RuntimeError:
            return  # the reader is being torn down
        self._refresh_mode_btns()
        self._refresh_fullscreen_button()

    def _render_title(self):
        title, chapter = self._title_parts
        tokens = T.tokens()
        self._title_label.setText(
            f"<b style='color:{tokens['text.t_1']}'>{html.escape(title)}</b>"
            f"  <span style='color:{tokens['text.t_3']}'>·  Chapter "
            f"{html.escape(chapter)}</span>")
        self._title_label.setToolTip(f"{title} · Chapter {chapter}")

    # ── Per chapter ───────────────────────────────────────────────────

    def _update_chrome_for_chapter(self, title: str):
        """Title, Prev/Next and the reset indicators for the chapter
        being opened."""
        self._title_parts = (title, str(self._chapter))
        self._render_title()
        self._prev_btn.setVisible(
            self._navigation_neighbor(-1, title) is not None)
        self._next_btn.setVisible(
            self._navigation_neighbor(+1, title) is not None)
        self._refresh_mode_btns()
        self._hide_hud()
        self._show_progress_empty()
        self._show_zoom_label()

    def _set_credit(self, text: str):
        """The MangaDex credit line; an empty text hides it."""
        self._credit_label.setText(text)
        self._credit_label.setVisible(bool(text))

    def _set_view_controls_enabled(self, enabled: bool):
        """Layout, View options, zoom and the page field work only on a
        chapter with pages (the slider follows its range). Back, Prev
        and Next always work."""
        for btn, _icon in self._mode_btns.values():
            btn.setEnabled(enabled)
        self._view_btn.setEnabled(enabled)
        self._page_indicator.setEnabled(enabled)
        self._refresh_zoom_buttons()

    def _refresh_zoom_buttons(self):
        """Zoom out is off at the lowest rung, Zoom in at the highest one
        allowed now (the strip height limit included)."""
        if self._chrome is None:
            return
        usable = bool(self._images) and self._scroll is not None
        level = self._zoom_level
        if usable:
            top = self._zoom_top()
            can_out = abs(rl.zoom_step(level, -1, top) - level) > 1e-6
            can_in = abs(rl.zoom_step(level, +1, top) - level) > 1e-6
        else:
            can_out = can_in = False
        try:
            self._zoom_out_btn.setEnabled(can_out)
            self._zoom_in_btn.setEnabled(can_in)
        except RuntimeError:
            pass

    # ── View options menu ─────────────────────────────────────────────

    def _fill_view_menu(self):
        """Fill the menu for the current layout each time it opens: only
        the sections that apply, the current values checked. Filled on
        every open, so the headings take the current theme."""
        menu = self._view_menu
        menu.clear()
        for group in self._view_menu_groups:
            group.deleteLater()
        self._view_menu_groups = []
        if self._view_mode in self.PAGED_MODES:
            self._add_choice_section("Direction", "direction",
                                     DIRECTION_ITEMS)
            self._add_choice_section("Fit", "fit", FIT_ITEMS)
            if self._view_mode == "double":
                self._add_menu_heading("Spreads")
                alone = menu.addAction("First page alone")
                alone.setCheckable(True)
                alone.setChecked(bool(self._cover_alone))
                alone.triggered.connect(
                    lambda checked: self._set_option("cover_alone",
                                                     bool(checked)))
        else:
            self._add_choice_section("Strip width", "strip_width",
                                     STRIP_WIDTH_ITEMS)
            self._add_choice_section("Page gap", "page_gap", PAGE_GAP_ITEMS)
        menu.addSeparator()
        save = menu.addAction("Use as default for all series")
        save.triggered.connect(lambda _checked=False: self._use_as_default())
        reset = menu.addAction("Reset this series")
        reset.setEnabled(self._series_has_options())
        reset.triggered.connect(lambda _checked=False: self._reset_series())

    def _add_menu_heading(self, title: str):
        """A section title the menu cannot land on: a disabled widget
        action with a label. (The app styles QMenu, and a styled menu
        draws a section only as its separator line, never its text.) A
        separator goes before every heading but the first."""
        menu = self._view_menu
        if menu.actions():
            menu.addSeparator()
        tokens = T.tokens()
        label = QLabel(title)
        label.setTextFormat(Qt.TextFormat.PlainText)
        # Stated for :disabled too, so the disabled action does not grey
        # the heading out.
        label.setStyleSheet(
            f"QLabel, QLabel:disabled {{ color: {tokens['text.t_2']};"
            f" background: transparent; font-size: 9pt; font-weight: 600;"
            f" padding: 6px 14px 2px 14px; }}")
        heading = QWidgetAction(menu)
        heading.setDefaultWidget(label)
        heading.setText(title)
        heading.setEnabled(False)
        menu.addAction(heading)
        return heading

    def _add_choice_section(self, title: str, option: str, items):
        menu = self._view_menu
        self._add_menu_heading(title)
        group = QActionGroup(menu)
        group.setExclusive(True)
        self._view_menu_groups.append(group)
        current = getattr(self, "_" + option)
        for value, text in items:
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(value == current)
            action.setActionGroup(group)
            action.triggered.connect(
                lambda _checked=False, v=value: self._set_option(option, v))

    # ── HUD ───────────────────────────────────────────────────────────

    def _show_hud(self, text: str, ms: int = 0):
        """Show *text* over the bottom centre of the body for a moment
        (HUD_MS, or *ms*), above the end panel's visible part and never
        above the top margin. It never takes focus and lets the mouse
        through. A new notice is neither the arming's nor fullscreen's
        entry notice (each marks its own after this)."""
        self._hud_arming = False
        self._hud_fullscreen = False
        if self._chrome is None:
            return
        hud = self._hud
        try:
            hud.setText(text)
            hud.adjustSize()
            hud.raise_()
        except RuntimeError:
            return
        self._hud_timer.setInterval(ms or self.HUD_MS)
        self._hud_timer.start()
        # While the notice is on, it keeps clear of the focused page
        # control as that control or the page moves (_follow_hud).
        self._hud_follow_timer.start()
        self._place_hud()

    def _place_hud(self):
        """The notice's place for the body as it is now. Usually centred,
        its bottom _hud_inset() above the body's bottom, never above 12 px.
        If that would lie over the page control with keyboard focus (its
        ring included), directly above that control; if there is no room
        above it, the notice is not shown for now and comes back at the
        next placement with room. Its text, time and flags stay."""
        if self._chrome is None:
            return
        try:
            hud, slot = self._hud, self._body_slot
            x = max(0, (slot.width() - hud.width()) // 2)
            y = max(12, slot.height() - hud.height() - self._hud_inset())
            cover = self._page_focus_rect(slot)
            room = True
            if cover is not None and cover.intersects(
                    QRect(x, y, hud.width(), hud.height())):
                y = cover.top() - hud.height()
                room = y >= 12
            if room:
                hud.move(x, y)
            if hud.isHidden() == room:
                hud.setVisible(room)
        except RuntimeError:
            pass

    def _follow_hud(self):
        """While a notice is on: move it to its place for the body, the
        bars and the focused page control as they are now (the follow
        timer, a Tab, _HudPlacer, a bar change). A reader no longer on
        screen stops the following; the notice's own timer ends it."""
        if self._chrome is None:
            return
        try:
            if not self._hud_follow_timer.isActive():
                return
            if not self.isVisible():
                self._hud_follow_timer.stop()
                return
        except RuntimeError:
            return
        self._place_hud()

    def _page_focus_rect(self, within) -> Optional[QRect]:
        """Rectangle of the page-area control with keyboard focus, in
        *within*'s coordinates, grown by the room kept for its focus
        ring. None when focus is not on such a control."""
        scroll = self._scroll
        if scroll is None or self._chrome is None:
            return None
        try:
            focus = self.window().focusWidget()
            content = scroll.widget()
            if (focus is None or content is None
                    or not content.isAncestorOf(focus)
                    or not within.isAncestorOf(focus)
                    or not focus.isVisible()):
                return None
            clear = self.FS_FOCUS_CLEAR_PX
            return QRect(focus.mapTo(within, QPoint(0, 0)),
                         focus.size()).adjusted(-clear, -clear, clear,
                                                clear)
        except RuntimeError:
            return None

    def _hud_inset(self) -> int:
        """Room below the notice: 24 px from the body's bottom, plus the
        higher of the part of the end panel on screen (continuous) and
        the floating bottom bar while it is shown (fullscreen), measured
        whenever the notice is placed."""
        panel_term = bar_term = 0
        try:
            panel = self._end_panel
            slot = self._body_slot
            if (self._view_mode == "continuous" and panel is not None
                    and self._scroll is not None and panel.isVisible()):
                top = panel.mapTo(slot, QPoint(0, 0)).y()
                if top < slot.height():
                    panel_term = slot.height() - max(0, top)
            if (self._fullscreen and self._fs_bars_shown
                    and not self._bottom_bar.isHidden()):
                # A bottom bar withheld over a focused page control is
                # not on screen: nothing to clear.
                bar_term = self._bottom_bar.height()
        except RuntimeError:
            return 24
        return 24 + max(panel_term, bar_term)

    def _hide_hud(self):
        self._hud_arming = False
        self._hud_fullscreen = False
        if self._chrome is None:
            return
        self._hud_timer.stop()
        self._hud_follow_timer.stop()
        try:
            self._hud.hide()
        except RuntimeError:
            pass
