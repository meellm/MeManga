"""The Theme singleton: both colour sets hold the designed tokens, the
window follows the theme choice, and the metrics and motion values are
the designed ones."""

from __future__ import annotations

import math

import pytest

# token: (light, dark), as #RRGGBB or #AARRGGBB.
TOKENS = {
    "bg": ("#F4F0E5", "#15130F"),
    "surface": ("#FFFEFA", "#231F19"),
    "sunk": ("#EAE5D6", "#1C1915"),
    "sunk2": ("#EEEADD", "#2C2720"),
    "line": ("#D8D1BE", "#39332A"),
    "off": ("#C6BFAB", "#4B4438"),
    "ink": ("#1A1810", "#F1ECDF"),
    "ink2": ("#514E45", "#C2BCAB"),
    "ink3": ("#67635A", "#A59E8B"),
    "accent": ("#3E6A2E", "#A3C985"),
    "accentInk": ("#FFFFFF", "#12170B"),
    "accentSoft": ("#1F3E6A2E", "#24A3C985"),
    "lilac": ("#62548F", "#BDAEE0"),
    "lilacSoft": ("#1F62548F", "#24BDAEE0"),
    "teal": ("#246876", "#91C8D6"),
    "tealSoft": ("#1F246876", "#2491C8D6"),
    "amber": ("#7A4E12", "#E0AD68"),
    "amberSoft": ("#1F7A4E12", "#24E0AD68"),
    "red": ("#A23F35", "#E08377"),
    "redSoft": ("#1AA23F35", "#21E08377"),
    "pg1": ("#DDD6C4", "#2B261F"),
    "pg2": ("#D6CEBB", "#262119"),
    "readerBg": ("#E6E0D0", "#0E0C09"),
    "scrim": ("#8018170F", "#8018170F"),
    "closeHover": ("#C42B1C", "#C42B1C"),
    "thumb": ("#FFFFFF", "#FFFFFF"),
    "selection": ("#3E6A2E", "#A3C985"),
    "selectionInk": ("#FFFFFF", "#12170B"),
}

# Typed as QtObject: Python has no converter for QML-defined types such as
# Scheme, so every QML object handed to Python goes through a QtObject
# property.
THEME_SNIPPET = """
import QtQuick
import MeManga.Theme
QtObject {
    property QtObject t: Theme
    property QtObject light: Theme.lightPalette
    property QtObject dark: Theme.darkPalette
}
"""

METRICS_SNIPPET = """
import QtQuick
import MeManga.Theme
QtObject {
    property QtObject m: Metrics
    property real pad400: Metrics.pagePadX(400)
    property real pad1000: Metrics.pagePadX(1000)
    property real pad2000: Metrics.pagePadX(2000)
    property real hairline15: Metrics.hairline(1.5)
    property real clamped: Metrics.clamp(1, 5, 3)
}
"""

METRICS = {
    "titleBarHeight": 54, "titleBarPadLeft": 20, "titleBarGap": 22,
    "windowWidth": 1100, "windowHeight": 750,
    "windowMinWidth": 900, "windowMinHeight": 600,
    "pageMaxWidth": 1280, "pagePadTop": 14, "pagePadBottom": 56, "wheelStep": 60,
    "radiusCardL": 24, "radiusCardM": 20, "radiusCardS": 16,
    "radiusField": 14, "radiusCover": 12, "radiusDialog": 28, "radiusPill": 999,
}


def _argb(value: str) -> str:
    value = value.lower()
    return "#ff" + value[1:] if len(value) == 7 else value


def _theme(quick_window, snippet):
    return snippet(quick_window.engine, THEME_SNIPPET).property("t")


def _check_scheme(quick_window, snippet, dark: bool) -> None:
    from PySide6.QtGui import QColor

    scheme = snippet(quick_window.engine, THEME_SNIPPET).property("dark" if dark else "light")
    for token, values in TOKENS.items():
        color = scheme.property(token)
        assert color.name(QColor.NameFormat.HexArgb).lower() == _argb(values[dark]), token


def test_scheme_values_light(quick_window, snippet):
    _check_scheme(quick_window, snippet, dark=False)


def test_scheme_values_dark(quick_window, snippet):
    _check_scheme(quick_window, snippet, dark=True)


def test_palette_follows_the_theme(quick_window):
    appearance = quick_window.services.appearance
    appearance.setTheme("light")
    assert quick_window.window.color().name().lower() == "#f4f0e5"
    appearance.setTheme("dark")
    assert quick_window.window.color().name().lower() == "#15130f"


def test_theme_choice_is_stored(quick_window):
    quick_window.services.appearance.setTheme("light")
    assert quick_window.services.settings.value("theme") == "light"


def test_metrics_values(quick_window, snippet):
    obj = snippet(quick_window.engine, METRICS_SNIPPET)
    metrics = obj.property("m")
    for name, value in METRICS.items():
        assert metrics.property(name) == value, name
    assert obj.property("pad400") == pytest.approx(16)
    assert obj.property("pad1000") == pytest.approx(30)
    assert obj.property("pad2000") == pytest.approx(36)
    assert abs(obj.property("hairline15") - 2 / 1.5) < 1e-9
    assert obj.property("clamped") == 3
    assert metrics.property("pageStepFactor") == pytest.approx(0.85)


# Plain objects for the wheel events: phase, pixelDelta, angleDelta.
WHEEL_SNIPPET = """
import QtQuick
import MeManga.Theme
QtObject {
    function event(phase, px, py, ax, ay) {
        return {phase: phase, pixelDelta: Qt.point(px, py), angleDelta: Qt.point(ax, ay)}
    }
    property real mouse: Metrics.wheelDistance(event(Qt.NoScrollPhase, 0, -15, 0, -120))
    property real mouseUp: Metrics.wheelDistance(event(Qt.NoScrollPhase, 0, 15, 0, 120))
    property real notch: Metrics.wheelDistance(event(Qt.NoScrollPhase, 0, 0, 0, -120))
    property real pad: Metrics.wheelDistance(event(Qt.ScrollUpdate, 0, -37, 0, -296))
    property real padBegin: Metrics.wheelDistance(event(Qt.ScrollBegin, 0, -5, 0, -60))
    property real pixelsOnly: Metrics.wheelDistance(event(Qt.NoScrollPhase, 0, -12, 0, 0))
    property real mouseX: Metrics.wheelPixels(event(Qt.NoScrollPhase, 15, -15, 120, -120)).x
    property real mouseY: Metrics.wheelPixels(event(Qt.NoScrollPhase, 15, -15, 120, -120)).y
    property real padX: Metrics.wheelPixels(event(Qt.ScrollUpdate, 9, -4, 108, -48)).x
    property real padY: Metrics.wheelPixels(event(Qt.ScrollUpdate, 9, -4, 108, -48)).y
}
"""


def test_a_wheel_without_a_phase_scrolls_by_notches(quick_window, snippet):
    obj = snippet(quick_window.engine, WHEEL_SNIPPET)
    # A wheel's 15 px are ignored: one notch is wheelStep.
    assert obj.property("mouse") == pytest.approx(60)
    assert obj.property("mouseUp") == pytest.approx(-60)
    assert obj.property("notch") == pytest.approx(60)
    # A touchpad gesture's pixels are distances, also in multiples of 120.
    assert obj.property("pad") == pytest.approx(37)
    assert obj.property("padBegin") == pytest.approx(5)
    # No angle at all: the pixels are all there is.
    assert obj.property("pixelsOnly") == pytest.approx(12)
    assert (obj.property("mouseX"), obj.property("mouseY")) == (0, 0)
    assert (obj.property("padX"), obj.property("padY")) == (9, -4)


def test_motion_off_sets_zero_durations(quick_window, snippet):
    assert _theme(quick_window, snippet).property("durFast") == 0


# role: (px, family). Qt draws fonts at whole pixel sizes, so the
# fractional roles (13.5 px) catch a size that loses its fraction.
FONT_ROLES = {
    "brand": (24, "Instrument Serif"), "tab": (13.5, "Geist"), "body": (14, "Geist"),
    "bodyStrong": (14, "Geist"), "label": (14, "Geist"), "button": (13, "Geist"),
    "small": (12.5, "Geist"), "caption": (12, "Geist"), "micro": (11.5, "Geist"),
    "monoSmall": (12, "Geist Mono"), "monoBadge": (10, "Geist Mono"),
    "h1": (30, "Instrument Serif"), "h2": (26, "Instrument Serif"),
    "dialogTitle": (34, "Instrument Serif"),
}


def _advance_px(font):
    """The size a font's advances follow: its pixel size, stretched by a
    percentage letter spacing."""
    from PySide6.QtGui import QFont

    stretch = font.letterSpacing()
    if font.letterSpacingType() == QFont.SpacingType.PercentageSpacing and stretch:
        return font.pixelSize() * stretch / 100
    return font.pixelSize()


def test_font_roles_keep_fractional_sizes(quick_window, snippet):
    theme = _theme(quick_window, snippet)
    for role, (px, family) in FONT_ROLES.items():
        font = theme.property(role)
        assert font.family() == family, role
        assert font.pixelSize() == math.floor(px), role
        # QFont stores the spacing in 1/64 steps.
        assert _advance_px(font) == pytest.approx(px, abs=0.01), role


WIDTH_SNIPPET = """
import QtQuick
import MeManga.Theme
Item {
    property real w13: a.implicitWidth
    property real w135: b.implicitWidth
    property real w14: c.implicitWidth
    Text { id: a; text: "Downloads Sources Settings"; font: Theme.sans(13, Font.Medium) }
    Text { id: b; text: "Downloads Sources Settings"; font: Theme.sans(13.5, Font.Medium) }
    Text { id: c; text: "Downloads Sources Settings"; font: Theme.sans(14, Font.Medium) }
}
"""

HINTING_SNIPPET = """
import QtQuick
import MeManga.Theme
QtObject {
    property int tab: Theme.tab.hintingPreference
    property int brand: Theme.brand.hintingPreference
    property int monoSmall: Theme.monoSmall.hintingPreference
}
"""


def test_fractional_sizes_change_text_width(quick_window, snippet, assert_quiet):
    # Qt draws 13.5 px text with the 13 px font; its advance percentage
    # puts the width halfway between 13 and 14 px (unhinted advances).
    item = snippet(quick_window.engine, WIDTH_SNIPPET)
    w13, w135, w14 = (item.property(name) for name in ("w13", "w135", "w14"))
    assert w13 < w135 < w14, (w13, w135, w14)
    assert w135 == pytest.approx((w13 + w14) / 2, abs=1.0), (w13, w135, w14)
    assert_quiet(quick_window)


def test_fonts_use_vertical_hinting_only(quick_window, snippet, assert_quiet):
    from PySide6.QtGui import QFont

    fonts = snippet(quick_window.engine, HINTING_SNIPPET)
    expected = QFont.HintingPreference.PreferVerticalHinting.value
    for role in ("tab", "brand", "monoSmall"):
        assert fonts.property(role) == expected, role
    assert_quiet(quick_window)
