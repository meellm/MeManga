"""PillButton, LinkButton, the focus ring and tooltips (IconButton too)."""

from __future__ import annotations

import pytest

HEADER = "import QtQuick\nimport MeManga.Controls\n"

# Probes read inside the control: Python only reads primitives.
PILL_PROBES = """
    property color fill: background.color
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
    assert _hex(pill.property("fill"), alpha=True) == fill
    assert _hex(pill.property("ink")) == ink
    assert_quiet(quick_window)


def test_primary_pill_follows_the_theme(quick_window, make_item, assert_quiet):
    pill = _pill(make_item, 'text: "Save"; variant: "primary"')
    quick_window.services.appearance.setTheme("light")
    assert _hex(pill.property("fill")) == "#3e6a2e"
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
