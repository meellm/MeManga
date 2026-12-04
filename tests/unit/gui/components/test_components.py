"""Smoke + behavior tests for every component widget in
memanga/gui/components/. Each test verifies the widget builds without
exceptions and exposes a sensible API; deeper interactions are tested
in dedicated files.
"""

from __future__ import annotations

import pytest


# ─────────────────────────────────────────────────────────────────────────
# BrandMark
# ─────────────────────────────────────────────────────────────────────────


class TestBrandMark:
    def test_constructs_with_default_size(self, theme):
        from memanga.gui.components.brand_mark import BrandMark
        b = BrandMark(size=34)
        assert b.size().width() == 34
        assert b.size().height() == 34

    def test_small_variant(self, theme):
        from memanga.gui.components.brand_mark import BrandMark
        b = BrandMark(size=18)
        assert b.size().width() == 18

    def test_repaints_on_theme_change(self, qapp, theme):
        from memanga.gui.components.brand_mark import BrandMark
        b = BrandMark(size=34)
        # The paint method reads tokens fresh; flip theme + verify no crash.
        theme.set_theme("light", qapp)
        b.update()
        theme.set_theme("dark", qapp)
        b.update()

    def test_paints_the_app_artwork(self, theme):
        from PySide6.QtCore import QSize
        from memanga.gui import _load_app_icon
        from memanga.gui.components.brand_mark import BrandMark
        b = BrandMark(size=34)
        ratio = b.devicePixelRatioF()
        painted = b.grab().toImage()
        expected = _load_app_icon().pixmap(QSize(34, 34), ratio).toImage()
        # Points inside the rounded corners, across the artwork.
        for x, y in ((8, 17), (17, 8), (17, 17), (26, 17), (17, 26)):
            px, py = int(x * ratio), int(y * ratio)
            got = painted.pixelColor(px, py)
            want = expected.pixelColor(px, py)
            assert abs(got.red() - want.red()) <= 16
            assert abs(got.green() - want.green()) <= 16
            assert abs(got.blue() - want.blue()) <= 16


# ─────────────────────────────────────────────────────────────────────────
# Sidebar
# ─────────────────────────────────────────────────────────────────────────


class TestSidebar:
    def test_constructs(self, qapp, theme, app_window):
        # Sidebar lives inside MeMangaApp.
        assert app_window._sidebar is not None

    def test_has_all_nav_buttons(self, app_window):
        for key in ("library", "downloads", "search", "notifications",
                    "sources", "settings"):
            assert key in app_window._sidebar._buttons

    def test_set_active_marks_button(self, app_window):
        app_window._sidebar.set_active("library")
        assert app_window._sidebar._buttons["library"].property("active") == "true"
        assert app_window._sidebar._buttons["downloads"].property("active") != "true"

    def test_detail_highlights_library(self, app_window):
        # Sub-views of library should keep library highlighted.
        app_window._sidebar.set_active("detail")
        assert app_window._sidebar._buttons["library"].property("active") == "true"

    def test_set_count_zero_clears_badge_text(self, app_window):
        """Regression: set_count(0) used to leave the badge label text
        as the previous number ("1") even though the widget was hidden.
        set_active() then re-derived the count from that stale text and
        resurrected the badge after Mark all read."""
        btn = app_window._sidebar._buttons["notifications"]
        btn.set_count(5)
        assert btn._badge.text() == "5"
        btn.set_count(0)
        assert btn._badge.text() == ""
        # Switching active page must not bring the badge back.
        app_window._sidebar.set_active("library")
        # _refresh_badges uses live state — should still be hidden.
        assert btn._badge.isHidden() or btn._badge.text() == ""

    @staticmethod
    def _spy(sidebar, monkeypatch):
        """Per button: icon refreshes, and style polishes issued by
        set_active itself (set_count polishes its own button and badge,
        so buttons without a badge show set_active's work alone); and
        each badge refresh."""
        seen = {"icon": [], "polish": [], "badges": 0}
        for name, btn in sidebar._buttons.items():
            real_icon = btn._refresh_icon
            monkeypatch.setattr(
                btn, "_refresh_icon",
                lambda n=name, real=real_icon: (seen["icon"].append(n),
                                                real())[1])
            style = btn.style()

            class Style:
                def __init__(self, n, real):
                    self._n, self._real = n, real

                def polish(self, widget):
                    seen["polish"].append(self._n)
                    return self._real.polish(widget)

                def unpolish(self, widget):
                    return self._real.unpolish(widget)
            monkeypatch.setattr(btn, "style",
                                lambda s=Style(name, style): s)
        real_badges = sidebar._refresh_badges

        def badges():
            seen["badges"] += 1
            return real_badges()
        monkeypatch.setattr(sidebar, "_refresh_badges", badges)
        return seen

    @pytest.mark.parametrize("again", ["library", "detail", "reader"])
    def test_selecting_the_same_highlight_again_restyles_nothing(
            self, app_window, monkeypatch, again):
        sidebar = app_window._sidebar
        sidebar.set_active("library")
        before = {n: b.property("active") for n, b in sidebar._buttons.items()}
        seen = self._spy(sidebar, monkeypatch)
        sidebar.set_active(again)  # Library stays the highlight
        assert seen["icon"] == []
        # No badge on Search or Settings: any polish there would be
        # set_active's own.
        assert "search" not in seen["polish"]
        assert "settings" not in seen["polish"]
        assert {n: b.property("active")
                for n, b in sidebar._buttons.items()} == before
        # The badges are re-derived from live state every time.
        assert seen["badges"] == 1
        assert sidebar._active == again

    def test_changing_the_highlight_restyles_the_two_buttons(
            self, app_window, monkeypatch, theme):
        from memanga.gui.components import sidebar as sidebar_module
        sidebar = app_window._sidebar
        app_window.config.set("manga", [{"title": "A"}, {"title": "B"}])
        sidebar.set_active("library")
        seen = self._spy(sidebar, monkeypatch)
        colours = []
        real_icon = sidebar_module.icon
        monkeypatch.setattr(
            sidebar_module, "icon",
            lambda name, color, size=18: (colours.append((name, color)),
                                          real_icon(name, color,
                                                    size=size))[1])
        sidebar.set_active("settings")
        assert sorted(seen["icon"]) == ["library", "settings"]
        assert seen["polish"].count("settings") == 1
        assert "search" not in seen["polish"]
        assert sidebar._buttons["settings"].property("active") == "true"
        assert sidebar._buttons["library"].property("active") == "false"
        tokens = theme.tokens()
        accent, idle = tokens["accent.primary"], tokens["text.t_2"]
        by_icon = dict(colours)
        assert by_icon[sidebar._buttons["settings"]._icon_name] == accent
        assert by_icon[sidebar._buttons["library"]._icon_name] == idle
        assert seen["badges"] == 1
        # The library badge follows its button out of the active style.
        library = sidebar._buttons["library"]
        assert library._badge.text() == "2"
        assert library._badge.property("role") == "badge_count"

    def test_badge_style_follows_the_highlight_on_a_repeat(
            self, app_window):
        sidebar = app_window._sidebar
        library = sidebar._buttons["library"]
        sidebar.set_active("library")
        app_window.config.set("manga", [{"title": "A"}, {"title": "B"},
                                        {"title": "C"}])
        sidebar.set_active("reader")  # same highlight, badges refreshed
        assert library._badge.text() == "3"
        assert library._badge.property("role") == "badge_count_active"

    def test_a_theme_switch_after_a_repeat_recolours_by_the_highlight(
            self, app_window, qapp, theme, monkeypatch):
        from memanga.gui.components import sidebar as sidebar_module
        sidebar = app_window._sidebar
        sidebar.set_active("library")
        sidebar.set_active("detail")  # skipped: nothing changes

        def shows(btn, colour):
            """The button's icon has the pixels of its icon in colour."""
            want = sidebar_module.icon(btn._icon_name, colour, size=18)
            return (btn.icon().pixmap(18, 18).toImage()
                    == want.pixmap(18, 18).toImage())

        theme.set_theme("light", qapp)
        try:
            tokens = theme.tokens()
            assert tokens["accent.primary"] != tokens["text.t_2"]
            for name, btn in sidebar._buttons.items():
                if not btn._icon_name:
                    continue
                want = (tokens["accent.primary"] if name == "library"
                        else tokens["text.t_2"])
                assert shows(btn, want), name
            assert sidebar._buttons["library"].property("active") == "true"
        finally:
            theme.set_theme("dark", qapp)


# ─────────────────────────────────────────────────────────────────────────
# MangaCard + ContinueCard
# ─────────────────────────────────────────────────────────────────────────


class TestMangaCard:
    def test_constructs(self, theme, sample_manga):
        from PySide6.QtGui import QPixmap
        from memanga.gui.components.manga_card import MangaCard
        c = MangaCard(None, manga=sample_manga, cover_image=QPixmap(),
                      new_count=0, read_count=0, total_count=0)
        assert c.size().width() > 0

    def test_sub_text_shows_read_when_total_known(self, sample_manga):
        from memanga.gui.components.manga_card import MangaCard
        t = MangaCard._sub_text(sample_manga, new_count=0,
                                 read_count=5, total_count=10)
        assert "5/10" in t

    def test_sub_text_appends_new_count(self, sample_manga):
        from memanga.gui.components.manga_card import MangaCard
        t = MangaCard._sub_text(sample_manga, new_count=3,
                                 read_count=5, total_count=10)
        assert "+3" in t

    def test_update_cover_does_not_crash(self, theme, sample_manga):
        from PySide6.QtGui import QPixmap
        from memanga.gui.components.manga_card import MangaCard
        c = MangaCard(None, manga=sample_manga, cover_image=None,
                      new_count=0)
        c.update_cover(QPixmap())


class TestContinueCard:
    def test_constructs(self, theme, sample_manga):
        from PySide6.QtGui import QPixmap
        from memanga.gui.components.continue_card import ContinueCard
        c = ContinueCard(None, manga=sample_manga, cover_pixmap=QPixmap(),
                         last_chapter="5", progress_pct=42.0,
                         on_click=lambda *a: None)
        assert c.height() > 0

    def test_click_invokes_callback(self, theme, sample_manga, qtbot):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QPixmap, QMouseEvent
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtWidgets import QApplication
        from memanga.gui.components.continue_card import ContinueCard
        captured = []
        c = ContinueCard(None, manga=sample_manga, cover_pixmap=QPixmap(),
                         last_chapter="1", progress_pct=10,
                         on_click=lambda m: captured.append(m))
        # Synthesize a press event.
        ev = QMouseEvent(QMouseEvent.Type.MouseButtonPress,
                         QPointF(10, 10), QPointF(10, 10),
                         Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier)
        c.mousePressEvent(ev)
        assert captured == [sample_manga]


# ─────────────────────────────────────────────────────────────────────────
# Status / Mode dropdowns
# ─────────────────────────────────────────────────────────────────────────


class TestStatusDropdown:
    def test_constructs(self, theme):
        from memanga.gui.components.status_dropdown import StatusDropdown
        d = StatusDropdown(initial="reading")
        assert d.value() == "reading"

    def test_set_value_updates(self, theme):
        from memanga.gui.components.status_dropdown import StatusDropdown
        d = StatusDropdown(initial="reading")
        d.set_value("completed")
        assert d.value() == "completed"

    def test_emits_value_changed(self, theme, qtbot):
        from memanga.gui.components.status_dropdown import StatusDropdown
        d = StatusDropdown(initial="reading")
        with qtbot.waitSignal(d.value_changed, timeout=1000) as blocker:
            d._set_value("completed", emit=True)
        assert blocker.args == ["completed"]


class TestModeDropdown:
    def test_constructs(self, theme):
        from memanga.gui.components.mode_dropdown import ModeDropdown
        d = ModeDropdown(initial="auto")
        assert d.value() == "auto"

    def test_set_value(self, theme):
        from memanga.gui.components.mode_dropdown import ModeDropdown
        d = ModeDropdown(initial="auto")
        d.set_value("manual")
        assert d.value() == "manual"

    def test_unknown_value_rejected(self, theme):
        from memanga.gui.components.mode_dropdown import ModeDropdown
        d = ModeDropdown(initial="auto")
        d.set_value("bogus")
        assert d.value() == "auto"


# ─────────────────────────────────────────────────────────────────────────
# ThemePicker
# ─────────────────────────────────────────────────────────────────────────


class TestThemePicker:
    def test_constructs(self, qapp, theme):
        from memanga.gui.components.theme_picker import ThemePicker
        p = ThemePicker()
        assert "dark" in p._cards and "light" in p._cards

    def test_clicking_card_switches_theme(self, qapp, theme):
        from memanga.gui.components.theme_picker import ThemePicker
        p = ThemePicker()
        p._on_pick("light")
        assert theme.current_theme() == "light"
        p._on_pick("dark")
        assert theme.current_theme() == "dark"

    def test_check_mark_takes_the_new_accent(self, qapp, theme):
        # It kept the accent of the theme the card was built in.
        from memanga.gui.components.theme_picker import ThemePicker
        p = ThemePicker()
        theme.set_theme("light")  # subscribers only; no app restyle needed
        sheet = p._cards["light"]._check.styleSheet()
        assert theme.tokens()["accent.primary"] in sheet
        assert theme.tokens()["accent.on_primary"] in sheet

    def test_cards_stack_when_two_do_not_fit(self, qapp, theme):
        # Live finding: the Light card was cut off at the right edge of
        # the Settings pane. Narrower than two cards, they stack.
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        from memanga.gui.components.theme_picker import ThemePicker
        # Inside a host, as in Settings: a window would take the
        # two-card minimum from its own layout.
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        p = ThemePicker()
        layout.addWidget(p)
        host.show()
        both = p._side_by_side_width()
        assert p.minimumSizeHint().width() < both
        host.resize(both - 40, 700)
        qapp.processEvents()
        assert p.is_stacked()
        dark, light = p._cards["dark"], p._cards["light"]
        assert light.geometry().top() > dark.geometry().bottom()
        assert light.geometry().right() < p.width()
        host.resize(both + 40, 700)
        qapp.processEvents()
        assert not p.is_stacked()
        assert dark.geometry().top() == light.geometry().top()
        host.close()


# ─────────────────────────────────────────────────────────────────────────
# Modal base class
# ─────────────────────────────────────────────────────────────────────────


class TestModalDialog:
    def test_constructs_with_title(self, qapp, theme):
        from memanga.gui.components.modal import ModalDialog
        m = ModalDialog(None, title="Test")
        assert m.panel.width() == 520

    def test_small_width(self, qapp, theme):
        from memanga.gui.components.modal import ModalDialog
        m = ModalDialog(None, title="T", width=440)
        assert m.panel.width() == 440

    def test_esc_closes(self, qapp, theme, qtbot):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QKeyEvent
        from memanga.gui.components.modal import ModalDialog
        m = ModalDialog(None, title="T")
        # Esc → reject
        ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape,
                       Qt.KeyboardModifier.NoModifier)
        m.keyPressEvent(ev)


class TestDownloadFromModal:
    def test_constructs(self, qapp, theme, sample_manga):
        from memanga.gui.components.download_from_modal import DownloadFromModal
        captured = []
        m = DownloadFromModal(None, sample_manga,
                              on_confirm=lambda *a: captured.append(a))
        # Default chapter input value
        assert m._chapter_input.text() == "1"

    def test_invalid_chapter_does_not_call_callback(self, qapp, theme,
                                                     sample_manga):
        from memanga.gui.components.download_from_modal import DownloadFromModal
        captured = []
        m = DownloadFromModal(None, sample_manga,
                              on_confirm=lambda *a: captured.append(a))
        m._chapter_input.setText("not-a-number")
        m._do_confirm()
        assert captured == []


class TestRemoveMangaModal:
    def test_defaults_keep_history_and_cancel_is_default(self, qapp, theme):
        from memanga.gui.components.remove_manga_modal import RemoveMangaModal
        captured = []
        m = RemoveMangaModal(None, "T", on_confirm=captured.append)
        assert m._purge_check.isChecked() is False
        assert "kept" in m._effects.text()
        assert "Downloaded files stay" in m._effects.text()
        assert m.cancel_btn.isDefault() and not m.remove_btn.isDefault()
        m._do_confirm()
        assert captured == [False]

    def test_checkbox_updates_text_and_result(self, qapp, theme):
        from memanga.gui.components.remove_manga_modal import RemoveMangaModal
        captured = []
        m = RemoveMangaModal(None, "T", on_confirm=captured.append)
        m._purge_check.setChecked(True)
        # Only what is saved under this title is deleted (issue #392).
        assert "history saved under 'T' are deleted" in m._effects.text()
        assert "can't be undone" in m._effects.text()
        assert "Downloaded files stay" in m._effects.text()
        m._do_confirm()
        assert captured == [True]

    def test_checkbox_label_fits_the_modal(self, qapp, theme):
        # A QCheckBox label never wraps, so it must fit the body width.
        from memanga.gui.components.remove_manga_modal import RemoveMangaModal
        m = RemoveMangaModal(None, "T", on_confirm=None)
        margins = m.body_layout.contentsMargins()
        available = m.panel.width() - margins.left() - margins.right()
        assert m._purge_check.sizeHint().width() <= available

    @pytest.mark.parametrize("length", [13, 72, 160])
    def test_long_title_text_is_not_clipped_after_ticking(self, qapp, theme,
                                                         length):
        # Live check: from about 71 characters the ticked text was cut off
        # and the files line hidden, because the panel did not regrow.
        from memanga.gui.components.remove_manga_modal import RemoveMangaModal
        title = ("Long manga title " * 10)[:length]
        m = RemoveMangaModal(None, title, on_confirm=None)
        m.show()
        qapp.processEvents()
        try:
            label = m._effects
            # Ticked, then unticked again: the panel must fit at once,
            # without waiting for further event-loop passes.
            for checked in (True, False):
                m._purge_check.setChecked(checked)
                assert label.text().endswith(
                    "Downloaded files stay in your download folder.")
                assert label.height() >= label.heightForWidth(label.width())
                bottom = label.mapTo(m.panel, label.rect().bottomLeft()).y()
                assert bottom <= m.panel.height()
        finally:
            m.close()

    def test_title_markup_is_shown_literally(self, qapp, theme):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        from memanga.gui.components.remove_manga_modal import RemoveMangaModal
        m = RemoveMangaModal(None, "<b>T</b>", on_confirm=None)
        q = next(w for w in m.findChildren(QLabel)
                 if w.text().startswith("Remove '"))
        assert q.textFormat() == Qt.TextFormat.PlainText
        assert "<b>T</b>" in q.text()


# ─────────────────────────────────────────────────────────────────────────
# Toast — fire-and-forget popup
# ─────────────────────────────────────────────────────────────────────────


class TestToast:
    def test_constructs(self, qapp, theme):
        from memanga.gui.components.toast import Toast
        from PySide6.QtWidgets import QWidget
        parent = QWidget()
        t = Toast(parent, "hello", kind="info")
        assert t is not None


# ─────────────────────────────────────────────────────────────────────────
# SearchResultRow
# ─────────────────────────────────────────────────────────────────────────


class TestSearchResultRow:
    def test_constructs_with_add_button(self, qapp, theme):
        from memanga.gui.components.search_result import SearchResultRow
        r = SearchResultRow(None, result={"title": "Blue Lock",
                                            "url": "https://x/m",
                                            "source": "mangadex.org"},
                              on_add=lambda _: None)
        assert hasattr(r, "_add_btn")
        # Chapter chip starts hidden so 0-chapter sources aren't loud.
        assert r._count_chip.isHidden()

    def test_set_chapter_count_shows_chip(self, qapp, theme):
        from memanga.gui.components.search_result import SearchResultRow
        r = SearchResultRow(None, result={"title": "X", "url": "u",
                                            "source": "s"}, on_add=None)
        r.set_chapter_count(47)
        assert not r._count_chip.isHidden()
        assert "47" in r._count_chip.text()

    def test_zero_chapters_stays_hidden(self, qapp, theme):
        """User explicitly asked: if found chapters is 0, don't show
        the chip — they want to immediately see which sources are
        out-of-date / don't have the manga."""
        from memanga.gui.components.search_result import SearchResultRow
        r = SearchResultRow(None, result={"title": "X", "url": "u",
                                            "source": "s"}, on_add=None)
        r.set_chapter_count(0)
        assert r._count_chip.isHidden()

    def test_failed_lookup_stays_hidden(self, qapp, theme):
        from memanga.gui.components.search_result import SearchResultRow
        r = SearchResultRow(None, result={"title": "X", "url": "u",
                                            "source": "s"}, on_add=None)
        r.set_chapter_count(-1)
        assert r._count_chip.isHidden()

    def test_clicking_add_invokes_callback_with_result(self, qapp, theme):
        from memanga.gui.components.search_result import SearchResultRow
        captured = []
        result = {"title": "T", "url": "u", "source": "s"}
        r = SearchResultRow(None, result=result, on_add=lambda x: captured.append(x))
        r._add_btn.click()
        assert captured == [result]


# ─────────────────────────────────────────────────────────────────────────
# Asset icons
# ─────────────────────────────────────────────────────────────────────────


class TestIcons:
    def test_known_icon_returns_qicon(self):
        from memanga.gui.assets.icons import icon
        i = icon("library", "#ffffff", size=16)
        assert not i.isNull()

    def test_unknown_icon_returns_empty(self):
        from memanga.gui.assets.icons import icon
        i = icon("not-a-real-icon", "#ffffff", size=16)
        assert i.isNull()

    @pytest.mark.parametrize("name", [
        "library", "download", "search", "sources", "notifications",
        "settings", "plus", "refresh", "chevron_down", "x_close",
        "folder", "check", "trash", "bell", "view_single", "view_dual",
        "book_open", "check_circle", "download_tray", "external",
    ])
    def test_all_documented_icons_render(self, name):
        from memanga.gui.assets.icons import icon
        i = icon(name, "#666666", size=24)
        assert not i.isNull(), f"{name} failed to render"


# ─────────────────────────────────────────────────────────────────────────
# JumpSlider
# ─────────────────────────────────────────────────────────────────────────


class TestJumpSlider:
    """Regression for #46: clicking the groove of a short-range slider
    page-stepped (default pageStep=10) straight to the minimum or
    maximum instead of the clicked position."""

    def _make(self, theme, qtbot):
        from memanga.gui.components.slider import JumpSlider
        s = JumpSlider()
        s.setMinimum(1)
        s.setMaximum(8)
        s.resize(280, 24)
        qtbot.addWidget(s)
        s.show()
        return s

    def _click_at(self, slider, x):
        from PySide6.QtCore import Qt, QPointF
        from PySide6.QtGui import QMouseEvent
        pos = QPointF(x, slider.height() / 2)
        for etype in (QMouseEvent.Type.MouseButtonPress,
                      QMouseEvent.Type.MouseButtonRelease):
            ev = QMouseEvent(etype, pos, pos,
                             Qt.MouseButton.LeftButton,
                             Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier)
            if etype == QMouseEvent.Type.MouseButtonPress:
                slider.mousePressEvent(ev)
            else:
                slider.mouseReleaseEvent(ev)

    def test_page_step_is_one(self, theme, qtbot):
        s = self._make(theme, qtbot)
        assert s.pageStep() == 1

    def test_click_center_sets_middle_value(self, theme, qtbot):
        s = self._make(theme, qtbot)
        s.setValue(1)
        self._click_at(s, s.width() / 2)
        assert s.value() in (4, 5), (
            f"center click gave {s.value()}, expected mid-range"
        )

    def test_click_does_not_saturate_to_extremes(self, theme, qtbot):
        s = self._make(theme, qtbot)
        s.setValue(4)
        # Click ~3/4 of the way along the groove: a stock QSlider would
        # page-step (by 10) and slam to the maximum.
        self._click_at(s, s.width() * 0.75)
        assert s.value() not in (1, 8), (
            f"groove click saturated to {s.value()}"
        )
        assert s.value() > 4

    def test_click_left_quarter_lowers_value(self, theme, qtbot):
        s = self._make(theme, qtbot)
        s.setValue(8)
        self._click_at(s, s.width() * 0.25)
        assert 1 < s.value() < 4

    def test_click_at_ends_reaches_extremes(self, theme, qtbot):
        s = self._make(theme, qtbot)
        s.setValue(4)
        self._click_at(s, 1)
        assert s.value() == 1
        self._click_at(s, s.width() - 1)
        assert s.value() == 8


def _slider_geometry(slider):
    """(groove start, centre offset of the handle, span, upside down,
    handle rect) along the slider's axis, as QSlider maps positions."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QStyle, QStyleOptionSlider
    opt = QStyleOptionSlider()
    slider.initStyleOption(opt)
    style = slider.style()
    groove = style.subControlRect(QStyle.ComplexControl.CC_Slider, opt,
                                  QStyle.SubControl.SC_SliderGroove, slider)
    handle = style.subControlRect(QStyle.ComplexControl.CC_Slider, opt,
                                  QStyle.SubControl.SC_SliderHandle, slider)
    if slider.orientation() == Qt.Orientation.Horizontal:
        return (groove.x(), handle.center().x() - handle.x(),
                groove.width() - handle.width(), opt.upsideDown, handle)
    return (groove.y(), handle.center().y() - handle.y(),
            groove.height() - handle.height(), opt.upsideDown, handle)


def _step_pos(slider, value):
    """Where the handle's centre sits for *value*, along the axis."""
    from PySide6.QtWidgets import QStyle
    start, centre, span, upside_down, _h = _slider_geometry(slider)
    return start + centre + QStyle.sliderPositionFromValue(
        slider.minimum(), slider.maximum(), value, span, upside_down)


def _value_at(slider, point):
    """The value QSlider gives a handle centred on *point* (its own
    forward mapping, as for a drag)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QStyle
    start, centre, span, upside_down, _h = _slider_geometry(slider)
    along = (point.x() if slider.orientation() == Qt.Orientation.Horizontal
             else point.y())
    return QStyle.sliderValueFromPosition(
        slider.minimum(), slider.maximum(), along - centre - start,
        max(1, span), upside_down)


def _point_between(slider, value, toward, fraction=0.4):
    """A point *fraction* of the way from *value*'s step towards
    *toward*'s: nearest to *value*, and off the handle wherever it is."""
    from PySide6.QtCore import QPoint, Qt
    a, b = _step_pos(slider, value), _step_pos(slider, toward)
    along = a + int((b - a) * fraction)  # truncated: stays nearer *value*
    if slider.orientation() == Qt.Orientation.Horizontal:
        return QPoint(along, slider.height() // 2)
    return QPoint(slider.width() // 2, along)


class TestJumpSliderPointer:
    """Real pointer presses between two steps: the handle snaps to the
    nearest step, which need not be under the pointer. The press must
    still be a handle press (sliderPressed, then sliderReleased), so a
    listener that acts on release sees every click."""

    def _make(self, theme, qtbot, maximum, orientation=None, inverted=False,
              size=(420, 24)):
        from PySide6.QtCore import Qt
        from memanga.gui.components.slider import JumpSlider
        s = JumpSlider(orientation or Qt.Orientation.Horizontal)
        s.setRange(0, maximum)
        s.setInvertedAppearance(inverted)
        s.resize(*size)
        qtbot.addWidget(s)
        s.show()
        qtbot.waitExposed(s)
        events = []
        s.sliderPressed.connect(lambda: events.append(
            ("pressed", s.sliderPosition())))
        s.sliderMoved.connect(lambda v: events.append(("moved", v)))
        s.sliderReleased.connect(lambda: events.append(
            ("released", s.sliderPosition())))
        return s, events

    @pytest.mark.parametrize("maximum, width, dense", [
        (3, 420, False),     # steps far apart
        (12, 480, False),    # wide enough for coarse steps with the
                             # styled 18 px handle
        (23, 900, False),    # wide enough that a between-step point is
                             # off the snapped handle
        (199, 420, True),    # steps ~2 px apart: finer than the handle
    ])
    def test_clicks_between_steps_press_and_release_the_handle(
            self, theme, qtbot, maximum, width, dense):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        s, events = self._make(theme, qtbot, maximum, size=(width, 24))
        for target in sorted({1, maximum // 3, maximum // 2, maximum - 1}):
            # The handle rests far from the point first, so the press is
            # on the groove, never a grab of the resting handle.
            s.setValue(maximum if target <= maximum // 2 else 0)
            point = _point_between(s, target, target + 1)
            resting = _slider_geometry(s)[4]
            assert not resting.contains(point)
            handle_len = resting.width()
            spacing = abs(_step_pos(s, target + 1) - _step_pos(s, target))
            expected = _value_at(s, point)
            if dense:
                # Several steps per handle width: the value is QSlider's
                # own mapping of the point, the intended step or its
                # neighbour.
                assert abs(expected - target) <= 1
            else:
                assert spacing > 2 * handle_len, "test needs coarse steps"
                assert expected == target
                # Off the handle even once it has snapped to the step:
                # the case that only moved the handle before.
                assert abs(point.x() - _step_pos(s, target)) > \
                    handle_len / 2
            events.clear()
            QTest.mouseClick(s, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, point)
            assert s.value() == expected
            assert events == [("pressed", expected), ("released", expected)]
            assert not s.isSliderDown()

    def test_the_same_spot_twice_is_two_presses(self, theme, qtbot):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        s, events = self._make(theme, qtbot, 12)
        point = _point_between(s, 4, 5)
        for _ in range(2):
            # Off the handle both times: resting at 0 first, then
            # snapped to step 4 (the repeated click that did nothing).
            assert not _slider_geometry(s)[4].contains(point)
            QTest.mouseClick(s, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, point)
        assert events == [("pressed", 4), ("released", 4),
                          ("pressed", 4), ("released", 4)]

    @pytest.mark.parametrize("inverted", [False, True])
    @pytest.mark.parametrize("vertical", [False, True])
    def test_inverted_and_vertical_map_like_a_drag(
            self, theme, qtbot, inverted, vertical):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        orientation = (Qt.Orientation.Vertical if vertical
                       else Qt.Orientation.Horizontal)
        size = (24, 420) if vertical else (420, 24)
        s, events = self._make(theme, qtbot, 12, orientation, inverted,
                               size)
        point = _point_between(s, 9, 10)
        assert not _slider_geometry(s)[4].contains(point)  # a groove press
        QTest.mouseClick(s, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, point)
        assert s.value() == 9
        assert events == [("pressed", 9), ("released", 9)]

    def test_held_press_waits_and_a_drag_continues_from_it(
            self, theme, qtbot):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        s, events = self._make(theme, qtbot, 12)
        start = _point_between(s, 3, 4)
        assert not _slider_geometry(s)[4].contains(start)  # a groove press
        QTest.mousePress(s, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, start)
        assert s.isSliderDown() and s.value() == 3
        qtbot.wait(700)  # past the slider's auto-repeat delay
        assert s.isSliderDown() and s.value() == 3
        assert events == [("pressed", 3)]
        QTest.mouseMove(s, _point_between(s, 8, 9))
        assert s.sliderPosition() == 8
        QTest.mouseRelease(s, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier,
                           _point_between(s, 8, 9))
        assert events[0] == ("pressed", 3)
        assert ("moved", 8) in events
        assert events[-1] == ("released", 8)
        assert [e for e in events if e[0] != "moved"] == [
            ("pressed", 3), ("released", 8)]
        assert s.value() == 8

    def test_a_click_on_the_handle_is_unchanged(self, theme, qtbot):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        s, events = self._make(theme, qtbot, 12)
        s.setValue(6)
        handle = _slider_geometry(s)[4]
        QTest.mouseClick(s, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, handle.center())
        assert s.value() == 6
        assert events == [("pressed", 6), ("released", 6)]


# ─────────────────────────────────────────────────────────────────────────
# WrappingLabel
# ─────────────────────────────────────────────────────────────────────────


class TestWrappingLabel:
    def test_size_hints_follow_wrapped_text_height(self, theme):
        from memanga.gui.components.wrapping_label import WrappingLabel
        label = WrappingLabel()
        label.resize(120, 20)
        label.setText("a long hint that has to wrap " * 6)
        tall = label.heightForWidth(120)
        assert tall > label.fontMetrics().height()
        assert label.wordWrap()
        assert label.sizeHint().height() == tall
        assert label.minimumSizeHint().height() == tall

        # A shorter status text shrinks the hint at the same width.
        label.setText("Done")
        assert label.sizeHint().height() == label.heightForWidth(120) < tall
