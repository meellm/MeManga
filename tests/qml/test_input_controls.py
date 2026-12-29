"""TextField, NumberField, Slider and ScrollBar."""

from __future__ import annotations

import pytest

HEADER = "import QtQuick\nimport QtQuick.Templates as T\nimport MeManga.Controls\n"

# Dark theme tokens (the default in tests).
INK, INK3, ACCENT, ACCENT_INK = "#f1ecdf", "#a59e8b", "#a3c985", "#12170b"
SUNK, SUNK2, SURFACE = "#1c1915", "#2c2720", "#231f19"

# The fill rectangle's border, read inside QML (grouped properties do not
# convert to Python).
FILL_PROBE = """
    property real fillBorder: {
        const c = background.children
        for (let i = 0; i < c.length; ++i)
            if (c[i].objectName === "fieldFill")
                return c[i].border.width
        return -1
    }
"""


def _make(make_item, body: str):
    return make_item(HEADER + body)


def _hex(color):
    from PySide6.QtGui import QColor

    return color.name(QColor.NameFormat.HexRgb).lower()


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _point(item, x, y):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(x, y)).toPoint()


def _click_at(quick_window, item, x, y):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, _point(item, x, y))


def _click(quick_window, item):
    _click_at(quick_window, item, item.property("width") / 2, item.property("height") / 2)


def _key(quick_window, key):
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key)


def _type(quick_window, text):
    """Types ``text`` (lower-case letters, digits, "-") into the focused item.

    PySide 6.8 binds QTest.keyClicks for widgets only; keyClick on a window
    with a Qt.Key sends the key's character as the event text.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    for char in text:
        assert char.isdigit() or char == "-" or "a" <= char <= "z", char
        QTest.keyClick(quick_window.window, Qt.Key(ord(char.upper())))


def _focus(item, reason=None):
    from PySide6.QtCore import Qt

    item.forceActiveFocus(reason or Qt.FocusReason.TabFocusReason)


def _accessible(item):
    for child in item.children():
        if child.metaObject().className().startswith("QQuickAccessibleAttached"):
            return child
    raise AssertionError("no Accessible attached object")


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _wheel(quick_window, item, dy):
    from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    pos = QPointF(_point(item, item.property("width") / 2, item.property("height") / 2))
    event = QWheelEvent(pos, quick_window.window.mapToGlobal(pos), QPoint(), QPoint(0, dy),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    QCoreApplication.sendEvent(quick_window.window, event)


# ── TextField ───────────────────────────────────────────────────────

def _field(make_item, extra=""):
    return _make(make_item, 'TextField { label: "Filter"\n' + FILL_PROBE + extra + "}")


@pytest.mark.parametrize("attributes, radius", [
    ('shape: "pill"; size: "s"', "half"),
    ('shape: "field"; size: "s"', 10),
    ('shape: "field"; size: "m"', 14),
    ('shape: "field"; size: "l"', 14),
])
def test_text_field_sizes_and_shapes(quick_window, make_item, assert_quiet, attributes, radius):
    field = _field(make_item, attributes)
    height = field.property("height")
    if radius == "half":
        assert 30 <= height <= 36
        assert field.property("radius") == pytest.approx(height / 2)
    else:
        assert field.property("radius") == pytest.approx(radius)
    assert_quiet(quick_window)


def test_text_field_large_is_taller_than_medium(quick_window, make_item, assert_quiet):
    medium = _field(make_item, 'size: "m"')
    large = _field(make_item, 'size: "l"')
    small = _field(make_item, 'size: "s"')
    assert small.property("height") < medium.property("height") < large.property("height")
    assert_quiet(quick_window)


@pytest.mark.parametrize("fill, token", [("sunk", SUNK), ("sunk2", SUNK2), ("surface", SURFACE)])
def test_text_field_fill_tokens_and_no_border(quick_window, make_item, named_items, assert_quiet,
                                              fill, token):
    field = _field(make_item, f'fill: "{fill}"')
    assert _hex(_one(named_items, field, "fieldFill").property("color")) == token
    assert field.property("fillBorder") == pytest.approx(0)
    assert_quiet(quick_window)


def test_text_field_mono_uses_the_mono_family(quick_window, make_item, assert_quiet):
    field = _field(make_item, "mono: true")
    assert field.property("font").family() == "Geist Mono"
    assert field.property("leftPadding") == pytest.approx(12)
    assert field.property("topPadding") == pytest.approx(8)
    assert _field(make_item).property("font").family() == "Geist"
    assert_quiet(quick_window)


def test_text_field_placeholder_and_text_colours(quick_window, make_item, assert_quiet):
    field = _field(make_item, 'placeholderText: "Filter titles"')
    assert _hex(field.property("color")) == INK
    assert _hex(field.property("placeholderTextColor")) == INK3
    assert _hex(field.property("selectionColor")) == ACCENT
    assert _hex(field.property("selectedTextColor")) == ACCENT_INK
    assert_quiet(quick_window)


def test_text_field_draws_its_placeholder(qtbot, quick_window, make_item, named_items,
                                          assert_quiet):
    from PySide6.QtCore import Qt

    field = _field(make_item, 'placeholderText: "Filter library…"; width: 200')
    placeholder = _one(named_items, field, "fieldPlaceholder")
    assert placeholder.property("text") == "Filter library…"
    assert placeholder.property("visible") is True
    assert placeholder.property("x") == pytest.approx(field.property("leftPadding"))
    assert placeholder.property("x") == pytest.approx(14)
    assert _hex(placeholder.property("color")) == INK3
    assert placeholder.property("font").pixelSize() == pytest.approx(
        field.property("font").pixelSize(), abs=0.51)
    _activate(qtbot, quick_window)
    _focus(field)
    assert placeholder.property("visible") is True  # also while focused and empty
    _type(quick_window, "ab")
    assert placeholder.property("visible") is False
    _key(quick_window, Qt.Key.Key_Backspace)
    _key(quick_window, Qt.Key.Key_Backspace)
    assert field.property("text") == ""
    assert placeholder.property("visible") is True
    assert_quiet(quick_window)


def test_text_field_placeholder_starts_after_a_glyph(quick_window, make_item, named_items,
                                                     assert_quiet):
    field = _field(make_item, 'placeholderText: "Search"; glyph: "search"')
    placeholder = _one(named_items, field, "fieldPlaceholder")
    glyph = _one(named_items, field, "fieldGlyph")
    assert placeholder.property("x") == pytest.approx(field.property("leftPadding"))
    assert placeholder.property("x") >= glyph.property("x") + glyph.property("width")
    assert_quiet(quick_window)


def test_text_field_ring_shows_for_any_focus_reason(qtbot, quick_window, make_item, named_items,
                                                    assert_quiet):
    from PySide6.QtCore import Qt

    field = _field(make_item)
    # The field's own ring (the clear button inside it has one too).
    (ring,) = [c for c in field.childItems() if c.objectName() == "focusRing"]
    assert ring.property("visible") is False
    _activate(qtbot, quick_window)
    _focus(field, Qt.FocusReason.MouseFocusReason)
    assert ring.property("visible") is True
    assert ring.property("width") == pytest.approx(field.property("width") + 2 * 3)
    assert_quiet(quick_window)


def test_clearable_field_shows_the_button_only_with_text(quick_window, make_item, named_items,
                                                         assert_quiet):
    field = _field(make_item, "clearable: true")
    clear = _one(named_items, field, "fieldClear")
    padding = field.property("rightPadding")
    assert clear.property("visible") is False
    field.setProperty("text", "one piece")
    assert clear.property("visible") is True
    assert field.property("rightPadding") == pytest.approx(padding + 24)
    plain = _field(make_item)
    plain.setProperty("text", "one piece")
    assert _one(named_items, plain, "fieldClear").property("visible") is False
    assert_quiet(quick_window)


def test_clear_button_and_escape_clear_the_text(qtbot, quick_window, make_item, named_items,
                                                assert_quiet):
    from PySide6.QtCore import Qt

    field = _field(make_item, 'clearable: true; text: "one piece"')
    _click(quick_window, _one(named_items, field, "fieldClear"))
    assert field.property("text") == ""
    assert field.property("activeFocus") is True
    field.setProperty("text", "berserk")
    _activate(qtbot, quick_window)
    _focus(field)
    _key(quick_window, Qt.Key.Key_Escape)
    assert field.property("text") == ""
    assert_quiet(quick_window)


def test_escape_is_not_swallowed_when_there_is_nothing_to_clear(qtbot, quick_window, make_item,
                                                                assert_quiet):
    from PySide6.QtCore import QObject, Qt

    holder = _make(make_item, """Item {
        width: 300; height: 40
        property int escapes: 0
        Keys.onEscapePressed: escapes++
        TextField { objectName: "field"; label: "Filter"; clearable: true }
    }""")
    field = holder.findChild(QObject, "field")
    _activate(qtbot, quick_window)
    _focus(field)
    _key(quick_window, Qt.Key.Key_Escape)
    assert holder.property("escapes") == 1
    field.setProperty("text", "x")
    _key(quick_window, Qt.Key.Key_Escape)
    assert holder.property("escapes") == 1
    assert field.property("text") == ""
    assert_quiet(quick_window)


def test_typing_changes_text(qtbot, quick_window, make_item, assert_quiet):
    field = _field(make_item)
    _activate(qtbot, quick_window)
    _focus(field)
    _type(quick_window, "vagabond")
    assert field.property("text") == "vagabond"
    assert_quiet(quick_window)


def test_text_field_is_named_for_assistive_tech(quick_window, make_item, assert_quiet):
    field = _field(make_item, 'placeholderText: "Filter titles"')
    a11y = _accessible(field)
    assert a11y.property("name") == "Filter"
    assert a11y.property("description") == "Filter titles"
    assert_quiet(quick_window)


# ── NumberField ─────────────────────────────────────────────────────

def _number(make_item, value=5, extra="", owner=False):
    apply = "value = v" if owner else ""
    return _make(make_item, f"""NumberField {{
        label: "Parallel downloads"
        value: {value}
        property int edits: 0
        property int last: -1
        onEdited: v => {{ edits++; last = v; {apply} }}
        {extra}
    }}""")


def _retype(qtbot, quick_window, field, text):
    _activate(qtbot, quick_window)
    _focus(field)
    field.setProperty("text", "")
    _type(quick_window, text)


def test_number_field_shows_value_and_accepts_digits_only(qtbot, quick_window, make_item,
                                                          assert_quiet):
    field = _number(make_item, 7)
    assert field.property("text") == "7"
    assert field.property("font").family() == "Geist Mono"
    _retype(qtbot, quick_window, field, "1a2-")
    assert field.property("text") == "12"
    assert_quiet(quick_window)


def test_number_field_reports_a_number_as_it_is_typed(qtbot, quick_window, make_item,
                                                      assert_quiet):
    from PySide6.QtCore import Qt

    field = _number(make_item, 5, owner=True)
    _retype(qtbot, quick_window, field, "12")
    assert (field.property("value"), field.property("text")) == (12, "12")
    _type(quick_window, "0")
    assert (field.property("value"), field.property("text")) == (99, "120")
    _key(quick_window, Qt.Key.Key_Return)
    assert (field.property("value"), field.property("text")) == (99, "99")
    assert_quiet(quick_window)


def test_an_emptied_number_field_goes_back_to_the_old_number(qtbot, quick_window, make_item,
                                                             assert_quiet):
    from PySide6.QtCore import Qt

    field = _number(make_item, 5, owner=True)
    _retype(qtbot, quick_window, field, "12")
    _key(quick_window, Qt.Key.Key_Backspace)
    assert (field.property("value"), field.property("text")) == (1, "1")
    _key(quick_window, Qt.Key.Key_Backspace)
    assert (field.property("value"), field.property("text")) == (5, "")
    field.setProperty("focus", False)
    assert (field.property("value"), field.property("text")) == (5, "5")
    assert_quiet(quick_window)


def test_number_field_commits_clamped_values_once(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt

    field = _number(make_item, 5)
    _retype(qtbot, quick_window, field, "250")
    assert field.property("text") == "250"
    typed = field.property("edits")
    _key(quick_window, Qt.Key.Key_Return)
    assert (field.property("edits"), field.property("last")) == (typed + 1, 99)
    quick_window.window.contentItem().forceActiveFocus()  # leave the field
    assert field.property("edits") == typed + 1
    assert field.property("text") == "5"  # the owner did not apply it
    assert_quiet(quick_window)


def test_number_field_restores_text_when_left_empty(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt

    field = _number(make_item, 5)
    _retype(qtbot, quick_window, field, "")
    _key(quick_window, Qt.Key.Key_Return)
    assert field.property("text") == "5"
    assert field.property("edits") == 0
    assert_quiet(quick_window)


def test_number_field_up_down_step_inside_the_range(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt

    field = _number(make_item, 98, owner=True)
    _activate(qtbot, quick_window)
    _focus(field)
    _key(quick_window, Qt.Key.Key_Up)
    assert (field.property("value"), field.property("text")) == (99, "99")
    _key(quick_window, Qt.Key.Key_Up)
    assert field.property("edits") == 1
    _key(quick_window, Qt.Key.Key_Down)
    assert (field.property("value"), field.property("text")) == (98, "98")
    low = _number(make_item, 0, owner=True)
    _focus(low)
    _key(quick_window, Qt.Key.Key_Down)
    assert (low.property("value"), low.property("edits")) == (0, 0)
    assert_quiet(quick_window)


def test_number_field_does_not_change_value_itself(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt

    field = _number(make_item, 5)
    _retype(qtbot, quick_window, field, "7")
    _key(quick_window, Qt.Key.Key_Return)
    assert field.property("last") == 7
    assert field.property("value") == 5
    _key(quick_window, Qt.Key.Key_Up)
    assert field.property("value") == 5
    assert field.property("last") == 6
    assert_quiet(quick_window)


# ── Slider ──────────────────────────────────────────────────────────

def _slider(make_item, extra=""):
    return _make(make_item, 'Slider { label: "Page"; width: 200\n' + extra + "}")


def test_slider_track_fill_and_thumb(quick_window, make_item, named_items, assert_quiet):
    slider = _slider(make_item, "value: 0.5")
    track = _one(named_items, slider, "sliderTrack")
    fill = _one(named_items, slider, "sliderFill")
    thumb = _one(named_items, slider, "sliderThumb")
    assert track.property("height") == pytest.approx(4)
    assert track.property("width") == pytest.approx(200)
    assert _hex(track.property("color")) == SUNK2
    assert _hex(fill.property("color")) == ACCENT
    assert fill.property("width") == pytest.approx(0.5 * 186 + 7)
    assert thumb.property("width") == pytest.approx(14)
    assert thumb.property("x") == pytest.approx(0.5 * 186)
    slider.setProperty("value", 0)
    assert fill.property("width") == pytest.approx(7)
    assert_quiet(quick_window)


def test_slider_press_on_the_track_jumps_there(quick_window, make_item, assert_quiet):
    slider = _slider(make_item)
    _click_at(quick_window, slider, 150, 10)
    assert slider.property("value") == pytest.approx(0.75, abs=0.05)
    assert_quiet(quick_window)


def test_slider_mirrored_runs_from_the_right(quick_window, make_item, named_items, assert_quiet):
    slider = _slider(make_item, "rtl: true; value: 0")
    thumb = _one(named_items, slider, "sliderThumb")
    fill = _one(named_items, slider, "sliderFill")
    assert thumb.property("x") == pytest.approx(186)
    assert fill.property("x") + fill.property("width") == pytest.approx(200)
    assert fill.property("width") == pytest.approx(7)
    assert_quiet(quick_window)


def test_slider_arrow_keys_step(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt

    slider = _slider(make_item, "value: 0.5")
    _activate(qtbot, quick_window)
    _focus(slider)
    _key(quick_window, Qt.Key.Key_Right)
    assert slider.property("value") == pytest.approx(0.6)
    _key(quick_window, Qt.Key.Key_Left)
    _key(quick_window, Qt.Key.Key_Left)
    assert slider.property("value") == pytest.approx(0.4)
    assert_quiet(quick_window)


def test_slider_ignores_the_wheel(quick_window, make_item, assert_quiet):
    slider = _slider(make_item, "value: 0.5")
    _wheel(quick_window, slider, 120)
    _wheel(quick_window, slider, -120)
    assert slider.property("value") == pytest.approx(0.5)
    assert_quiet(quick_window)


def test_slider_is_named_for_assistive_tech(quick_window, make_item, assert_quiet):
    assert _accessible(_slider(make_item)).property("name") == "Page"
    assert_quiet(quick_window)


# ── ScrollBar ───────────────────────────────────────────────────────

def _scrolled(make_item, content_height):
    return _make(make_item, f"""Flickable {{
        width: 100; height: 100
        contentWidth: 100; contentHeight: {content_height}
        T.ScrollBar.vertical: ScrollBar {{ objectName: "bar" }}
    }}""")


def test_scroll_bar_hidden_when_everything_fits_and_shown_when_not(qtbot, quick_window, make_item,
                                                                   named_items, assert_quiet):
    long = _scrolled(make_item, 500)
    bar = _one(named_items, long, "bar")
    qtbot.waitUntil(lambda: bar.property("visible") is True, timeout=2000)
    assert bar.property("size") == pytest.approx(0.2)
    short = _scrolled(make_item, 50)
    assert _one(named_items, short, "bar").property("visible") is False
    long.setProperty("contentHeight", 80)
    qtbot.waitUntil(lambda: bar.property("visible") is False, timeout=2000)
    assert_quiet(quick_window)


def test_scroll_bar_is_never_a_tab_stop(quick_window, make_item, named_items, assert_quiet):
    bar = _one(named_items, _scrolled(make_item, 500), "bar")
    assert bar.property("activeFocusOnTab") is False
    assert bar.property("width") == pytest.approx(10)  # 6 px thumb + padding, not hovered
    assert_quiet(quick_window)
