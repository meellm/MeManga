"""PillButton, LinkButton, the focus ring and tooltips (IconButton too)."""

from __future__ import annotations

import pytest

HEADER = "import QtQuick\nimport MeManga.Controls\n"

# Probes read inside the control: Python only reads primitives.
PILL_PROBES = """
    property color fillColor: background.color
    property color ink: contentItem.children[1].color
    property real h: height
    property real w: width
    property real r: background.radius
    property int clicks: 0
    onClicked: clicks++
"""


def _make(make_item, body: str):
    return make_item(HEADER + body)


def _hex(color, alpha=False):
    from PySide6.QtGui import QColor

    fmt = QColor.NameFormat.HexArgb if alpha else QColor.NameFormat.HexRgb
    return color.name(fmt).lower()


def _pill(make_item, attributes: str):
    return _make(make_item, "PillButton { " + attributes + "\n" + PILL_PROBES + "}")


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _centre(item):
    from PySide6.QtCore import QPointF

    point = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    return point.toPoint()


def _click(quick_window, item):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, _centre(item))


def _ring(named_items, item):
    (ring,) = named_items(item, "focusRing")
    return ring


@pytest.mark.parametrize("variant, fill, ink", [
    ("primary", "#ffa3c985", "#12170b"),
    ("ink", "#fff1ecdf", "#15130f"),
    ("quiet", "#ff2c2720", "#f1ecdf"),
    ("surface", "#ff231f19", "#f1ecdf"),
    ("danger", "#ffe08377", "#12170b"),
    ("dangerSoft", "#21e08377", "#e08377"),
])
def test_pill_variants_use_their_tokens(quick_window, make_item, assert_quiet, variant, fill, ink):
    pill = _pill(make_item, f'text: "Save"; variant: "{variant}"')
    assert _hex(pill.property("fillColor"), alpha=True) == fill
    assert _hex(pill.property("ink")) == ink
    assert_quiet(quick_window)


def test_primary_pill_follows_the_theme(quick_window, make_item, assert_quiet):
    pill = _pill(make_item, 'text: "Save"; variant: "primary"')
    quick_window.services.appearance.setTheme("light")
    assert _hex(pill.property("fillColor")) == "#3e6a2e"
    assert _hex(pill.property("ink")) == "#ffffff"
    assert_quiet(quick_window)


def test_pill_sizes_grow(quick_window, make_item, assert_quiet):
    heights = [_pill(make_item, f'text: "Save"; size: "{s}"').property("h") for s in "sml"]
    assert heights[0] < heights[1] < heights[2]
    assert 30 <= heights[1] <= 36
    assert_quiet(quick_window)


def test_pill_is_a_full_pill(quick_window, make_item, assert_quiet):
    pill = _pill(make_item, 'text: "Save"')
    assert pill.property("r") == pytest.approx(pill.property("h") / 2)
    assert_quiet(quick_window)


def test_pill_click_space_return(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    pill = _pill(make_item, 'text: "Save"')
    _click(quick_window, pill)
    assert pill.property("clicks") == 1
    _activate(qtbot, quick_window)
    pill.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert pill.property("activeFocus") is True
    for expected, key in enumerate((Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter), 2):
        QTest.keyClick(quick_window.window, key)
        assert pill.property("clicks") == expected, key
    assert_quiet(quick_window)


def test_disabled_pill_does_not_click(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    pill = _pill(make_item, 'text: "Save"; enabled: false')
    _click(quick_window, pill)
    _activate(qtbot, quick_window)
    pill.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert pill.property("activeFocus") is False
    for key in (Qt.Key.Key_Space, Qt.Key.Key_Return):
        QTest.keyClick(quick_window.window, key)
    assert pill.property("clicks") == 0
    assert pill.property("opacity") == pytest.approx(0.45)
    assert_quiet(quick_window)


def test_pill_with_glyph_is_wider(quick_window, make_item, assert_quiet):
    plain = _pill(make_item, 'text: "Add"')
    with_glyph = _pill(make_item, 'text: "Add"; glyph: "plus"')
    assert with_glyph.property("w") > plain.property("w")
    assert_quiet(quick_window)


def test_link_button_tone_and_click(quick_window, make_item, assert_quiet):
    link = _make(make_item, """LinkButton {
        text: "Check now"
        tone: "red"
        property color ink: contentItem.color
        property int clicks: 0
        onClicked: clicks++
    }""")
    assert _hex(link.property("ink")) == "#e08377"
    _click(quick_window, link)
    assert link.property("clicks") == 1
    default = _make(make_item, 'LinkButton { text: "Show all"; property color ink: contentItem.color }')
    assert _hex(default.property("ink")) == "#a3c985"
    assert_quiet(quick_window)


CONTROLS = [
    'PillButton { text: "Save" }',
    'LinkButton { text: "Show all" }',
    'IconButton { label: "Next"; glyph: "chevron-right" }',
]


@pytest.mark.parametrize("body", CONTROLS, ids=["pill", "link", "icon"])
def test_focus_ring_shows_for_tab_focus_only(qtbot, quick_window, make_item, named_items,
                                             assert_quiet, body):
    from PySide6.QtCore import Qt

    control = _make(make_item, body)
    other = _make(make_item, 'PillButton { text: "Other" }')
    ring = _ring(named_items, control)
    assert ring.property("visible") is False
    _activate(qtbot, quick_window)
    control.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert ring.property("visible") is True
    other.forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    assert ring.property("visible") is False
    control.forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    assert control.property("activeFocus") is True
    assert ring.property("visible") is False
    assert _ring(named_items, other).property("visible") is False
    assert_quiet(quick_window)


@pytest.mark.parametrize("body", CONTROLS, ids=["pill", "link", "icon"])
def test_focus_ring_does_not_change_the_control_size(qtbot, quick_window, make_item, named_items,
                                                     assert_quiet, body):
    from PySide6.QtCore import Qt

    control = _make(make_item, body)
    before = (control.property("width"), control.property("height"))
    _activate(qtbot, quick_window)
    control.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert _ring(named_items, control).property("visible") is True
    assert (control.property("width"), control.property("height")) == before
    ring = _ring(named_items, control)
    assert ring.property("width") == pytest.approx(before[0] + 8)
    assert_quiet(quick_window)


def test_tooltip_object_exists_only_for_the_focused_or_hovered_control(
        qtbot, quick_window, make_item, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    button = _make(make_item, 'IconButton { label: "Next page"; glyph: "chevron-right" }')
    other = _make(make_item, 'PillButton { text: "Other" }')
    (loader,) = named_items(button, "toolTipLoader")
    assert loader.property("active") is False
    assert loader.property("item") is None
    _activate(qtbot, quick_window)
    button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert loader.property("active") is True
    qtbot.waitUntil(lambda: loader.property("item") is not None, timeout=2000)
    assert loader.property("item").property("tipText") == "Next page"
    other.forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    assert loader.property("active") is False
    (other_loader,) = named_items(other, "toolTipLoader")
    assert other_loader.property("active") is False  # no toolTip text
    assert_quiet(quick_window)


def test_a_long_word_wraps_inside_the_tooltip(qtbot, quick_window, make_item, assert_quiet):
    word = "x" * 200  # a path or an error code: no space to break at
    holder = _make(make_item, f"""Item {{
        id: holder
        width: 100; height: 30
        property bool shown: false
        readonly property real labelWidth: tip.contentItem.width
        readonly property real textWidth: tip.contentItem.contentWidth
        readonly property int lines: tip.contentItem.lineCount
        Tooltip {{ id: tip; text: "{word}"; visible: holder.shown }}
    }}""")
    holder.setProperty("shown", True)  # opened once in the window, as the loader does
    qtbot.waitUntil(lambda: holder.property("lines") > 1, timeout=2000)
    assert 0 < holder.property("labelWidth") <= 320
    assert holder.property("textWidth") <= holder.property("labelWidth") + 0.5
    assert_quiet(quick_window)


def test_buttons_are_named_for_assistive_tech(quick_window, make_item, assert_quiet):
    probes = """
        property string accessibleName: Accessible.name
        property bool isButton: Accessible.role === Accessible.Button
    """
    for body in ('PillButton { text: "Save settings"', 'LinkButton { text: "Save settings"'):
        control = _make(make_item, body + probes + "}")
        assert control.property("accessibleName") == "Save settings"
        assert control.property("isButton") is True
    assert_quiet(quick_window)


# ── PillButton overrides (the library's cards and tools) ────────────

PILL_MORE_PROBES = """
    property color sunkColor: pal.sunk
    property color sunk2Color: pal.sunk2
    property color surfaceColor: pal.surface
    property color accentColor: pal.accent
    property color accentInkColor: pal.accentInk
    property int textPx: contentItem.children[1].font.pixelSize
    property real textSpacing: contentItem.children[1].font.letterSpacing
    property int textWeight: contentItem.children[1].font.weight
    property real contentHeight: contentItem.implicitHeight
    property real fillOpacity: background.opacity
"""


def _pill_more(make_item, attributes: str):
    return _make(make_item, "PillButton { " + attributes + "\n" + PILL_PROBES
                 + PILL_MORE_PROBES + "}")


@pytest.mark.parametrize("fill, probe", [("sunk", "sunkColor"), ("sunk2", "sunk2Color"),
                                         ("surface", "surfaceColor")])
def test_pill_fill_override(quick_window, make_item, assert_quiet, fill, probe):
    pill = _pill_more(make_item, f'text: "Sort"; variant: "quiet"; fill: "{fill}"')
    assert _hex(pill.property("fillColor"), alpha=True) == _hex(pill.property(probe), alpha=True)
    assert_quiet(quick_window)


def test_pill_padding_and_font_overrides(quick_window, make_item, assert_quiet):
    pill = _pill_more(make_item, 'text: "Get"; size: "s"; vertPadding: 6; sidePadding: 13')
    assert (pill.property("topPadding"), pill.property("bottomPadding")) == (6, 6)
    assert (pill.property("leftPadding"), pill.property("rightPadding")) == (13, 13)
    assert pill.property("textPx") == 12  # 12.5: 12 px stretched
    second = _pill_more(make_item, 'text: "Chapters"; size: "l"; sidePadding: 18; '
                                   'weight: Font.Medium')
    assert (second.property("topPadding"), second.property("leftPadding")) == (11, 18)
    assert second.property("textWeight") == 500
    assert second.property("textPx") == 14
    third = _pill_more(make_item, 'text: "Add manga"; px: 13.5; vertPadding: 9; '
                                  'sidePadding: 18')
    assert third.property("textPx") == 13
    # QFont keeps the spacing in 1/64 steps.
    assert third.property("textSpacing") == pytest.approx(100 * 13.5 / 13, abs=1 / 64)
    assert third.property("textWeight") == 600
    assert third.property("h") == pytest.approx(9 + third.property("contentHeight") + 9)
    assert_quiet(quick_window)


def test_pill_hover_variant(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtTest import QTest

    pill = _pill_more(make_item, 'x: 300; y: 300; text: "Get"; variant: "surface"; '
                                 'hoverVariant: "primary"')
    assert _hex(pill.property("fillColor")) == _hex(pill.property("surfaceColor"))
    QTest.mouseMove(quick_window.window, _centre(pill))
    qtbot.waitUntil(lambda: pill.property("hovered") is True, timeout=2000)
    assert _hex(pill.property("fillColor")) == _hex(pill.property("accentColor"))
    assert _hex(pill.property("ink")) == _hex(pill.property("accentInkColor"))
    assert pill.property("fillOpacity") == 1
    assert_quiet(quick_window)


def test_pill_trailing_glyph(quick_window, make_item, named_items, assert_quiet):
    plain = _pill(make_item, 'text: "Sort: Title"')
    pill = _pill(make_item, 'text: "Sort: Title"; trailingGlyph: "chevron-down"')
    (glyph,) = named_items(pill, "buttonTrailingGlyph")
    (text,) = named_items(pill, "buttonText")
    assert glyph.property("visible") is True
    assert (glyph.property("width"), glyph.property("height")) == (12, 12)
    assert glyph.property("x") == pytest.approx(text.property("x") + text.property("width") + 6)
    assert pill.property("w") == pytest.approx(plain.property("w") + 6 + 12)
    (none,) = named_items(plain, "buttonTrailingGlyph")
    assert none.property("visible") is False
    assert_quiet(quick_window)


def test_link_button_glyph_weight_and_hover_tone(qtbot, quick_window, make_item, named_items,
                                                 assert_quiet):
    from PySide6.QtTest import QTest

    plain = _make(make_item, 'LinkButton { text: "Library"; px: 13; weight: Font.Medium }')
    link = _make(make_item, """LinkButton {
        x: 300; y: 300
        text: "Library"; px: 13; glyph: "chevron-left"; weight: Font.Medium
        tone: "ink2"; hoverTone: "ink"
        property color ink: contentItem.color
        property real textOpacity: contentItem.opacity
        property color ink2Color: pal.ink2
        property color inkColor: pal.ink
    }""")
    (glyph,) = named_items(link, "buttonGlyph")
    (text,) = named_items(link, "buttonText")
    assert glyph.property("visible") is True
    assert (glyph.property("width"), glyph.property("height")) == (12, 12)
    assert text.property("leftPadding") == 12 + 6
    assert text.property("font").weight() == 500
    assert link.property("width") == pytest.approx(plain.property("width") + 18, abs=1)
    assert _hex(link.property("ink")) == _hex(link.property("ink2Color"))
    QTest.mouseMove(quick_window.window, _centre(link))
    qtbot.waitUntil(lambda: link.property("hovered") is True, timeout=2000)
    # The hover tone replaces the fade.
    assert _hex(link.property("ink")) == _hex(link.property("inkColor"))
    assert link.property("textOpacity") == 1
    (none,) = named_items(plain, "buttonGlyph")
    assert none.property("visible") is False
    assert_quiet(quick_window)
