"""Icon, IconButton, StatusDot and Badge in a Qt Quick engine."""

from __future__ import annotations

import pytest

HEADER = "import QtQuick\nimport MeManga.Controls\n"


def _make(make_item, body: str):
    return make_item(HEADER + body)


def _hex(color, alpha=False):
    from PySide6.QtGui import QColor

    fmt = QColor.NameFormat.HexArgb if alpha else QColor.NameFormat.HexRgb
    return color.name(fmt).lower()


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _icon_image(make_item, named_items, body):
    icon = _make(make_item, body)
    return icon, _one(named_items, icon, "iconImage")


def _expected_source(image, name, colour):
    return f"image://icon/{name}/{colour}/{image.property('px')}"


def test_icon_loads_and_names_its_image(quick_window, make_item, named_items, assert_quiet):
    icon, image = _icon_image(make_item, named_items, 'Icon { name: "check" }')
    px = image.property("px")
    assert px == round(16 * (image.property("dpr")))
    assert image.property("source").toString() == _expected_source(image, "check", "c2bcab")
    # Loaded: the provider's image has the requested pixel size.
    size = image.property("sourceSize")
    assert (size.width(), size.height()) == (px, px)
    assert (icon.property("width"), icon.property("height")) == (16, 16)
    assert_quiet(quick_window)


def test_icon_follows_the_theme(quick_window, make_item, named_items, assert_quiet):
    _icon, image = _icon_image(make_item, named_items, 'Icon { name: "check" }')
    quick_window.services.appearance.setTheme("light")
    assert image.property("source").toString() == _expected_source(image, "check", "514e45")
    assert_quiet(quick_window)


def test_empty_icon_name_requests_nothing(quick_window, make_item, named_items, assert_quiet):
    _icon, image = _icon_image(make_item, named_items, "Icon {}")
    assert image.property("source").isEmpty()
    assert_quiet(quick_window)


@pytest.mark.parametrize("body, size, radius", [
    ('IconButton { label: "Back"; glyph: "chevron-left" }', (34, 28), 7),
    ('IconButton { label: "Retry"; glyph: "retry"; shape: "round" }', (34, 34), 17),
    ('IconButton { label: "Alerts"; glyph: "bell"; shape: "round"; diameter: 30 }', (30, 30), 15),
])
def test_icon_button_default_and_round_sizes(quick_window, make_item, named_items, assert_quiet,
                                             body, size, radius):
    button = _make(make_item, body)
    assert (button.property("width"), button.property("height")) == size
    fill = _one(named_items, button, "buttonFill")
    assert fill.property("radius") == pytest.approx(radius)
    assert_quiet(quick_window)


def test_icon_button_states(quick_window, make_item, named_items, assert_quiet):
    resting = _make(make_item, 'IconButton { label: "a"; glyph: "plus" }')
    assert _one(named_items, resting, "buttonFill").property("color").alpha() == 0
    assert _hex(_one(named_items, resting, "buttonGlyph").property("color")) == "#c2bcab"

    sunk = _make(make_item, 'IconButton { label: "b"; glyph: "plus"; fill: "sunk2" }')
    assert _hex(_one(named_items, sunk, "buttonFill").property("color")) == "#2c2720"

    selected = _make(make_item, 'IconButton { label: "c"; glyph: "plus"; selected: true }')
    assert _hex(_one(named_items, selected, "buttonFill").property("color")) == "#39332a"
    assert _hex(_one(named_items, selected, "buttonGlyph").property("color")) == "#a3c985"

    disabled = _make(make_item, 'IconButton { label: "d"; glyph: "plus"; enabled: false }')
    assert disabled.property("opacity") == pytest.approx(0.45)
    assert_quiet(quick_window)


CLICKER = 'IconButton { label: "Go"; glyph: "check"; property int clicks: 0; onClicked: clicks++ }'


def _centre(item):
    from PySide6.QtCore import QPointF

    point = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    return point.toPoint()


def _focus(quick_window, item):
    from PySide6.QtCore import QCoreApplication

    quick_window.window.requestActivate()
    QCoreApplication.processEvents()
    item.forceActiveFocus()
    QCoreApplication.processEvents()


def test_icon_button_click_space_return_enter(quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = quick_window.window
    button = _make(make_item, CLICKER)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _centre(button))
    assert button.property("clicks") == 1

    _focus(quick_window, button)
    assert button.property("activeFocus") is True
    for expected, key in enumerate((Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter), 2):
        QTest.keyClick(window, key)
        assert button.property("clicks") == expected, key
    assert_quiet(quick_window)


def test_disabled_icon_button_does_not_click(quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = quick_window.window
    button = _make(make_item, CLICKER.replace("clicks: 0;", "clicks: 0; enabled: false;"))
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _centre(button))
    _focus(quick_window, button)
    assert button.property("activeFocus") is False
    for key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
        QTest.keyClick(window, key)
    assert button.property("clicks") == 0
    assert_quiet(quick_window)


def test_icon_button_is_named_for_assistive_tech(quick_window, make_item, assert_quiet):
    button = _make(make_item, """IconButton {
        label: "Next page"
        glyph: "chevron-right"
        property string accessibleName: Accessible.name
        property bool isButton: Accessible.role === Accessible.Button
    }""")
    assert button.property("accessibleName") == "Next page"
    assert button.property("isButton") is True
    assert_quiet(quick_window)


def test_icon_button_without_a_label_is_a_component_error(quick_window):
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent

    from memanga.gui.quick import launch

    component = QQmlComponent(quick_window.engine)
    component.setData((HEADER + 'IconButton { glyph: "plus" }').encode("utf-8"),
                      QUrl.fromLocalFile(str(launch.qml_dir() / "TestItem.qml")))
    assert component.create() is None
    assert any("label" in error.toString() for error in component.errors())


def test_status_dot_size_and_tone(quick_window, make_item, assert_quiet):
    dot = _make(make_item, 'StatusDot { tone: "teal"; size: 9 }')
    assert (dot.property("width"), dot.property("height")) == (9, 9)
    assert dot.property("radius") == pytest.approx(4.5)
    assert _hex(dot.property("color")) == "#91c8d6"
    default = _make(make_item, "StatusDot {}")
    assert default.property("width") == 6
    assert _hex(default.property("color")) == "#a3c985"
    assert_quiet(quick_window)


def test_badge_soft(quick_window, make_item, named_items, assert_quiet):
    badge = _make(make_item, 'Badge { text: "3" }')
    assert badge.property("height") == 16
    assert badge.property("width") >= 16
    assert _hex(_one(named_items, badge, "badgeFill").property("color"), alpha=True) == "#24a3c985"
    text = _one(named_items, badge, "badgeText")
    assert _hex(text.property("color")) == "#a3c985"
    assert text.property("font").family() == "Geist Mono"
    assert _one(named_items, badge, "badgeRing").property("visible") is False
    assert_quiet(quick_window)


def test_badge_solid_with_ring(quick_window, make_item, named_items, assert_quiet):
    badge = _make(make_item, 'Badge { text: "3"; variant: "solid"; ring: true }')
    width, height = badge.property("width"), badge.property("height")
    assert height == 22
    assert width >= 22
    assert _hex(_one(named_items, badge, "badgeFill").property("color")) == "#a3c985"
    assert _hex(_one(named_items, badge, "badgeText").property("color")) == "#12170b"
    ring = _one(named_items, badge, "badgeRing")
    assert ring.property("visible") is True
    assert ring.property("width") == pytest.approx(width + 6)
    assert ring.property("height") == pytest.approx(height + 6)
    assert _hex(ring.property("color")) == "#15130f"
    assert_quiet(quick_window)


def test_badge_grows_with_its_text(quick_window, make_item, assert_quiet):
    short = _make(make_item, 'Badge { text: "3" }')
    long = _make(make_item, 'Badge { text: "128" }')
    assert long.property("width") > short.property("width")
    assert_quiet(quick_window)


def test_empty_badge_is_hidden(quick_window, make_item, assert_quiet):
    badge = _make(make_item, "Badge {}")
    assert badge.property("visible") is False
    assert_quiet(quick_window)
