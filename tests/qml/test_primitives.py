"""The text and card primitives of MeManga.Controls."""

from __future__ import annotations

import pytest

HEADER = "import QtQuick\nimport MeManga.Controls\n"

DARK_INK = "#f1ecdf"


def _make(make_item, body: str):
    return make_item(HEADER + body)


def _hex(color, alpha=False):
    from PySide6.QtGui import QColor

    fmt = QColor.NameFormat.HexArgb if alpha else QColor.NameFormat.HexRgb
    return color.name(fmt).lower()


def test_label_defaults(quick_window, make_item, assert_quiet):
    label = _make(make_item, """Label {
        text: "x"
        property bool plain: textFormat === Text.PlainText
        property bool elidesRight: elide === Text.ElideRight
        property bool staticText: Accessible.role === Accessible.StaticText
    }""")
    assert label.property("font").family() == "Geist"
    assert _hex(label.property("color")) == DARK_INK
    assert label.property("plain") is True
    assert label.property("elidesRight") is True
    assert label.property("staticText") is True
    assert_quiet(quick_window)


def test_label_never_interprets_markup(quick_window, make_item, assert_quiet):
    markup = _make(make_item, """Label {
        text: "<b>x</b>"
        property bool plain: textFormat === Text.PlainText
    }""")
    plain = _make(make_item, 'Label { text: "x" }')
    assert markup.property("plain") is True
    assert markup.property("implicitWidth") > plain.property("implicitWidth")
    assert_quiet(quick_window)


def test_label_tones_follow_the_theme(quick_window, make_item, assert_quiet):
    accent = _make(make_item, 'Label { text: "x"; tone: "accent" }')
    unknown = _make(make_item, 'Label { text: "x"; tone: "no-such-tone" }')
    assert _hex(accent.property("color")) == "#a3c985"
    assert _hex(unknown.property("color")) == DARK_INK
    quick_window.services.appearance.setTheme("light")
    assert _hex(accent.property("color")) == "#3e6a2e"
    assert _hex(unknown.property("color")) == "#1a1810"
    assert_quiet(quick_window)


def test_heading_is_serif_and_a_heading_for_assistive_tech(quick_window, make_item,
                                                          assert_quiet):
    heading = _make(make_item, """Heading {
        text: "Title"
        px: 26
        property bool isHeading: Accessible.role === Accessible.Heading
    }""")
    font = heading.property("font")
    assert font.family() == "Instrument Serif"
    pt_per_px = quick_window.services.appearance.ptPerPx
    assert abs(font.pointSizeF() / pt_per_px - 26) < 0.01
    assert heading.property("isHeading") is True
    assert_quiet(quick_window)


def test_mono_uses_the_mono_family_and_ink3(quick_window, make_item, assert_quiet):
    mono = _make(make_item, 'Mono { text: "12 MB" }')
    font = mono.property("font")
    assert font.family() == "Geist Mono"
    pt_per_px = quick_window.services.appearance.ptPerPx
    assert abs(font.pointSizeF() / pt_per_px - 12) < 0.01
    assert _hex(mono.property("color")) == "#a59e8b"
    assert_quiet(quick_window)


def test_hairline_is_one_device_pixel(quick_window, make_item, assert_quiet):
    line = _make(make_item, """Hairline {
        width: 100
        property real ratio: Screen.devicePixelRatio
    }""")
    thickness = line.property("thickness")
    ratio = line.property("ratio") or 1
    device = thickness * ratio
    assert abs(device - round(device)) < 1e-6 and round(device) >= 1
    assert line.property("height") == pytest.approx(thickness)
    assert _hex(line.property("color")) == "#39332a"
    quiet = _make(make_item, 'Hairline { width: 100; tone: "sunk2" }')
    assert _hex(quiet.property("color")) == "#2c2720"
    vertical = _make(make_item, "Hairline { height: 40; vertical: true }")
    assert vertical.property("width") == pytest.approx(thickness)
    assert vertical.property("height") == 40
    assert_quiet(quick_window)


@pytest.mark.parametrize("fill, colour", [
    ("surface", "#231f19"), ("sunk", "#1c1915"), ("sunk2", "#2c2720"), ("bg", "#15130f"),
])
def test_card_fill_and_radius(quick_window, make_item, named_items, assert_quiet, fill, colour):
    card = _make(make_item, f'Card {{ width: 200; height: 100; fill: "{fill}" }}')
    (fill_item,) = named_items(card, "cardFill")
    assert _hex(fill_item.property("color")) == colour
    assert card.property("radius") == 24
    assert fill_item.property("radius") == 24
    assert_quiet(quick_window)


def test_card_content_goes_into_the_padded_body(quick_window, make_item, named_items,
                                                 assert_quiet):
    card = _make(make_item, """Card {
        padding: 10
        Item { objectName: "child"; width: 30; height: 20 }
    }""")
    (child,) = named_items(card, "child")
    body = child.parentItem()
    assert body is not None and body.objectName() == ""
    assert (body.property("x"), body.property("y")) == (10, 10)
    assert (card.property("implicitWidth"), card.property("implicitHeight")) == (50, 40)
    assert_quiet(quick_window)


def test_card_light_has_two_shadow_layers_dark_has_the_highlight(quick_window, make_item,
                                                                 named_items, assert_quiet):
    dark = _make(make_item, "Card { width: 300; height: 200 }")
    assert named_items(dark, "shadowImage") == []
    (highlight,) = named_items(dark, "cardHighlight")
    assert highlight.property("visible") is True
    assert _hex(highlight.property("color"), alpha=True) == "#0affffff"

    quick_window.services.appearance.setTheme("light")
    light = _make(make_item, "Card { width: 300; height: 200 }")
    assert len(named_items(light, "shadowImage")) == 2
    (highlight,) = named_items(light, "cardHighlight")
    assert highlight.property("visible") is False
    assert_quiet(quick_window)


def test_sunk_card_has_no_shadow(quick_window, make_item, named_items, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    card = _make(make_item, 'Card { width: 300; height: 200; fill: "sunk" }')
    assert named_items(card, "shadowImage") == []
    (highlight,) = named_items(card, "cardHighlight")
    assert highlight.property("visible") is False
    assert_quiet(quick_window)


def test_wordmark_still_matches_the_shell_tests(quick_window, find, assert_quiet):
    brand = find(quick_window.window, "brand")
    assert brand.metaObject().className().startswith("Heading")
    assert brand.property("text") == "MeManga"
    font = brand.property("font")
    assert font.family() == "Instrument Serif"
    pt_per_px = quick_window.services.appearance.ptPerPx
    assert abs(font.pointSizeF() / pt_per_px - 24) < 0.01
    # QFont stores letter spacing in 1/64 px steps (-0.3 -> -19/64).
    assert abs(font.letterSpacing() - (-0.3)) <= 1 / 64
    assert brand.property("x") == 20
    assert_quiet(quick_window)
