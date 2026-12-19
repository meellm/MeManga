"""Toggle, CheckBox, RadioDot, Segmented, Chip, ProgressBar and the focus ring
gap."""

from __future__ import annotations

import pytest

from .conftest import reported_check

HEADER = "import QtQuick\nimport MeManga.Controls\n"

# Dark theme tokens (the default in tests).
OFF, ACCENT, THUMB = "#4b4438", "#a3c985", "#ffffff"
SURFACE, INK, INK2, INK3 = "#231f19", "#f1ecdf", "#c2bcab", "#a59e8b"
SUNK, SUNK2, BG = "#1c1915", "#2c2720", "#15130f"

SEGMENTS = """
    label: "Theme"
    model: [{ value: "a", label: "Alpha" }, { value: "b", label: "Beta" },
            { value: "c", label: "Gamma" }]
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


def _centre(item):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(item.property("width") / 2,
                                   item.property("height") / 2)).toPoint()


def _click(quick_window, item):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, _centre(item))


def _key(quick_window, key):
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key)


def _tab_focus(item):
    from PySide6.QtCore import Qt

    item.forceActiveFocus(Qt.FocusReason.TabFocusReason)


def _accessible(item):
    """The item's attached Accessible object (a child QObject of the item)."""
    for child in item.children():
        if child.metaObject().className().startswith("QQuickAccessibleAttached"):
            return child
    raise AssertionError("no Accessible attached object")


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


# ── Toggle ──────────────────────────────────────────────────────────

TOGGLE_PROBES = """
    property color trackColor: indicator.color
    property real thumbX: indicator.children[0].x
    property color thumbColor: indicator.children[0].color
    property int toggles: 0
    onToggled: toggles++
"""


def _toggle(make_item, extra=""):
    return _make(make_item, 'Toggle { label: "Auto-update"\n' + extra + TOGGLE_PROBES + "}")


def test_toggle_size_and_colours(qtbot, quick_window, make_item, assert_quiet):
    toggle = _toggle(make_item)
    assert (toggle.property("width"), toggle.property("height")) == (36, 22)
    assert _hex(toggle.property("trackColor")) == OFF
    assert toggle.property("thumbX") == pytest.approx(2)
    assert _hex(toggle.property("thumbColor")) == THUMB
    toggle.setProperty("checked", True)
    qtbot.waitUntil(lambda: toggle.property("thumbX") == pytest.approx(16), timeout=2000)
    qtbot.waitUntil(lambda: _hex(toggle.property("trackColor")) == ACCENT, timeout=2000)
    assert_quiet(quick_window)


def test_toggle_click_space_return_emit_toggled_once_each(qtbot, quick_window, make_item,
                                                          assert_quiet):
    from PySide6.QtCore import Qt

    toggle = _toggle(make_item)
    _click(quick_window, toggle)
    assert (toggle.property("toggles"), toggle.property("checked")) == (1, True)
    _activate(qtbot, quick_window)
    _tab_focus(toggle)
    assert toggle.property("activeFocus") is True
    expected_checked = True
    for count, key in enumerate((Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter), 2):
        _key(quick_window, key)
        expected_checked = not expected_checked
        assert toggle.property("toggles") == count, key
        assert toggle.property("checked") is expected_checked, key
    assert_quiet(quick_window)


def test_decorative_toggle_takes_no_focus_and_is_ignored(quick_window, make_item, assert_quiet):
    toggle = _toggle(make_item, """decorative: true; enabled: false
        property bool takesFocus: focusPolicy !== Qt.NoFocus
        property bool a11yIgnored: Accessible.ignored
    """)
    assert toggle.property("takesFocus") is False
    assert toggle.property("activeFocusOnTab") is False
    assert toggle.property("a11yIgnored") is True
    assert toggle.property("opacity") == pytest.approx(1)
    assert_quiet(quick_window)


def test_toggle_is_named_and_reports_checked(quick_window, make_item, assert_quiet):
    toggle = _toggle(make_item, """checked: true
        property bool isCheckBox: Accessible.role === Accessible.CheckBox
    """)
    a11y = _accessible(toggle)
    assert a11y.property("name") == "Auto-update"
    assert a11y.property("checkable") is True
    assert a11y.property("checked") is True
    assert toggle.property("isCheckBox") is True
    assert_quiet(quick_window)


# ── CheckBox ────────────────────────────────────────────────────────

def _checkbox(make_item, extra=""):
    return _make(make_item, """CheckBox {
        text: "Also delete the downloaded files"
        property int toggles: 0
        onToggled: toggles++
        """ + extra + "}")


def test_checkbox_indicator_and_label(quick_window, make_item, named_items, assert_quiet):
    box = _checkbox(make_item)
    indicator = _one(named_items, box, "checkBox")
    assert (indicator.property("width"), indicator.property("height")) == (16, 16)
    assert indicator.property("radius") == pytest.approx(5)
    assert _one(named_items, box, "checkTick").property("visible") is False
    assert _one(named_items, box, "checkLabel").property("text") == "Also delete the downloaded files"
    box.setProperty("checked", True)
    assert _hex(indicator.property("color")) == ACCENT
    assert _one(named_items, box, "checkTick").property("visible") is True
    assert _accessible(box).property("name") == "Also delete the downloaded files"
    assert_quiet(quick_window)


def test_checkbox_toggles_by_click_and_keys(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt

    box = _checkbox(make_item)
    _click(quick_window, box)
    assert (box.property("toggles"), box.property("checked")) == (1, True)
    _activate(qtbot, quick_window)
    _tab_focus(box)
    _key(quick_window, Qt.Key.Key_Space)
    _key(quick_window, Qt.Key.Key_Return)
    assert (box.property("toggles"), box.property("checked")) == (3, True)
    assert_quiet(quick_window)


# ── RadioDot ────────────────────────────────────────────────────────

def test_radio_dot_states(quick_window, make_item, assert_quiet):
    dot = _make(make_item, """RadioDot {
        property color ringColor: children[0].border.color
        property bool dotShown: children[1].visible
    }""")
    assert (dot.property("width"), dot.property("height")) == (14, 14)
    assert _hex(dot.property("ringColor")) == INK3
    assert dot.property("dotShown") is False
    dot.setProperty("checked", True)
    assert _hex(dot.property("ringColor")) == ACCENT
    assert dot.property("dotShown") is True
    assert_quiet(quick_window)


# ── Segmented ───────────────────────────────────────────────────────

def _segmented(make_item, extra="", owner=True, value="a"):
    apply = ("onPicked: v => { picks++; value = v }" if owner
             else "onPicked: v => { picks++; lastPick = v }")
    return _make(make_item, "Segmented {" + SEGMENTS + f"""
        value: "{value}"
        property int picks: 0
        property string lastPick: ""
        """ + apply + "\n" + extra + "}")


def _segments(named_items, control):
    return named_items(control, "segment")


def test_segmented_shows_the_selected_segment(quick_window, make_item, named_items, assert_quiet):
    control = _segmented(make_item)
    segments = _segments(named_items, control)
    assert [s.property("text") for s in segments] == ["Alpha", "Beta", "Gamma"]
    fills = [_hex(_one(named_items, s, "segmentFill").property("color")) for s in segments]
    inks = [_hex(_one(named_items, s, "segmentText").property("color")) for s in segments]
    assert fills[0] == SURFACE
    assert inks == [INK, INK2, INK2]
    assert _hex(_one(named_items, control, "segTrack").property("color")) == SUNK
    assert_quiet(quick_window)


def test_segmented_click_emits_picked_and_does_not_change_value_itself(
        quick_window, make_item, named_items, assert_quiet):
    control = _segmented(make_item, owner=False)
    segments = _segments(named_items, control)
    _click(quick_window, segments[2])
    assert (control.property("picks"), control.property("lastPick")) == (1, "c")
    assert control.property("value") == "a"
    _click(quick_window, segments[0])  # already selected
    assert control.property("picks") == 1
    assert_quiet(quick_window)


def test_segmented_is_one_tab_stop(quick_window, make_item, named_items, assert_quiet):
    control = _segmented(make_item, value="b")
    segments = _segments(named_items, control)
    assert [s.property("activeFocusOnTab") for s in segments] == [False, True, False]
    assert control.property("activeFocusOnTab") is False
    nothing = _segmented(make_item, value="")
    assert [s.property("activeFocusOnTab") for s in _segments(named_items, nothing)] == [
        True, False, False]
    assert_quiet(quick_window)


def test_segmented_arrows_pick_neighbours_without_wrapping(qtbot, quick_window, make_item,
                                                           named_items, assert_quiet):
    from PySide6.QtCore import Qt

    control = _segmented(make_item)
    _activate(qtbot, quick_window)
    _tab_focus(_segments(named_items, control)[0])
    for _ in range(3):
        _key(quick_window, Qt.Key.Key_Right)
    assert control.property("value") == "c"
    assert control.property("picks") == 2  # no wrap: the third Right does nothing
    _key(quick_window, Qt.Key.Key_Left)
    assert control.property("value") == "b"
    _key(quick_window, Qt.Key.Key_Home)
    assert control.property("value") == "a"
    _key(quick_window, Qt.Key.Key_Up)
    assert control.property("value") == "a"
    _key(quick_window, Qt.Key.Key_End)
    assert control.property("value") == "c"
    _key(quick_window, Qt.Key.Key_Down)
    assert control.property("value") == "c"
    assert_quiet(quick_window)


def test_segmented_focus_follows_the_selection(qtbot, quick_window, make_item, named_items,
                                               assert_quiet):
    from PySide6.QtCore import Qt

    control = _segmented(make_item)
    segments = _segments(named_items, control)
    _activate(qtbot, quick_window)
    _tab_focus(segments[0])
    _key(quick_window, Qt.Key.Key_Right)
    assert segments[1].property("activeFocus") is True
    assert segments[1].property("visualFocus") is True
    assert _one(named_items, segments[1], "focusRing").property("visible") is True
    assert _one(named_items, segments[0], "focusRing").property("visible") is False
    assert_quiet(quick_window)


def test_segmented_tab_and_backtab_leave_after_an_outside_value(
        qtbot, quick_window, make_item, named_items, assert_quiet):
    # A value outside the model while a segment keeps the focus makes the
    # first segment a stop too; Tab and Backtab still leave the group.
    from PySide6.QtCore import Qt

    control = _segmented(make_item, value="b")
    segments = _segments(named_items, control)
    _activate(qtbot, quick_window)
    for key in (Qt.Key.Key_Backtab, Qt.Key.Key_Tab):
        _tab_focus(segments[1])
        control.setProperty("value", "none")
        assert segments[1].property("activeFocus") is True
        assert [s.property("activeFocusOnTab") for s in segments] == [True, True, False]
        _key(quick_window, key)
        assert quick_window.window.activeFocusItem() is not None, key
        assert not any(s.property("activeFocus") for s in segments), key
        control.setProperty("value", "b")
    assert_quiet(quick_window)


def test_segmented_tab_with_shift_leaves_backward(qtbot, quick_window, make_item, named_items,
                                                  assert_quiet):
    # Some virtual and remote keyboards send Shift+Tab as Tab with Shift,
    # not as Backtab: it leaves backward all the same.
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    column = _make(make_item, "Column {\n"
                   'Item { objectName: "before"; width: 10; height: 10; activeFocusOnTab: true }\n'
                   "Segmented {" + SEGMENTS + 'value: "b" }\n'
                   'Item { objectName: "after"; width: 10; height: 10; activeFocusOnTab: true }\n'
                   "}")
    segments = _segments(named_items, column)
    _activate(qtbot, quick_window)
    for modifier, name in ((Qt.KeyboardModifier.ShiftModifier, "before"),
                           (Qt.KeyboardModifier.NoModifier, "after")):
        _tab_focus(segments[1])
        QTest.keyClick(quick_window.window, Qt.Key.Key_Tab, modifier)
        assert quick_window.window.activeFocusItem().objectName() == name, modifier
    assert_quiet(quick_window)


def test_segmented_compact_is_smaller(quick_window, make_item, assert_quiet):
    regular = _segmented(make_item)
    compact = _segmented(make_item, "compact: true")
    assert compact.property("height") < regular.property("height")
    assert compact.property("width") < regular.property("width")
    assert_quiet(quick_window)


def test_segmented_fill_shares_the_width(quick_window, make_item, named_items, assert_quiet):
    control = _segmented(make_item, "fill: true; width: 300")
    widths = [s.property("width") for s in _segments(named_items, control)]
    assert widths[0] == pytest.approx(widths[1]) == pytest.approx(widths[2])
    assert sum(widths) + 2 * 2 == pytest.approx(300 - 2 * 3)
    assert_quiet(quick_window)


def test_segmented_wraps_when_narrower_and_takes_a_track_padding(
        quick_window, make_item, named_items, assert_quiet):
    one_line = _segmented(make_item, "trackPadding: 4")
    natural = one_line.property("naturalWidth")
    assert one_line.property("width") == pytest.approx(natural + 2 * 4)
    first, *_rest, last = _segments(named_items, one_line)
    assert last.property("y") == pytest.approx(first.property("y"))
    narrow = _segmented(make_item, f"wrap: true; width: {natural / 2 + 6}")
    segments = _segments(named_items, narrow)
    assert segments[-1].property("y") > segments[0].property("y")
    assert narrow.property("height") > one_line.property("height")
    assert narrow.property("implicitWidth") == pytest.approx(natural + 2 * 3)
    wide = _segmented(make_item, f"wrap: true; width: {natural + 7}")
    segments = _segments(named_items, wide)
    assert segments[-1].property("y") == pytest.approx(segments[0].property("y"))
    assert_quiet(quick_window)


def test_segmented_pill_radius(quick_window, make_item, named_items, assert_quiet):
    control = _segmented(make_item, "pill: true")
    track = _one(named_items, control, "segTrack")
    assert track.property("radius") == pytest.approx(track.property("height") / 2)
    for segment in _segments(named_items, control):
        fill = _one(named_items, segment, "segmentFill")
        assert fill.property("radius") == pytest.approx(fill.property("height") / 2)
    square = _segmented(make_item)
    assert _one(named_items, square, "segTrack").property("radius") == pytest.approx(14)
    assert_quiet(quick_window)


def test_segment_names_and_checked_state_for_assistive_tech(quick_window, make_item, named_items,
                                                            accessibility, assert_quiet):
    accessibility.start()
    control = _segmented(make_item, value="b")
    assert _accessible(control).property("name") == "Theme"
    states = [(_accessible(s).property("name"), reported_check(s))
              for s in _segments(named_items, control)]
    assert states == [("Alpha", (True, False)), ("Beta", (True, True)), ("Gamma", (True, False))]
    assert_quiet(quick_window)


GLYPH_SEGMENTS = """Segmented {
    label: "View"
    compact: true
    pill: true
    value: "grid"
    currentDescription: "Current view"
    model: [{ value: "grid", label: "Grid view", glyph: "grid" },
            { value: "list", label: "List view", glyph: "list" }]
}"""


def test_glyph_segments_show_icons_named_by_their_labels(quick_window, make_item, named_items,
                                                         assert_quiet):
    control = _make(make_item, GLYPH_SEGMENTS)
    segments = _segments(named_items, control)
    for segment in segments:
        glyph = _one(named_items, segment, "segmentGlyph")
        assert glyph.property("visible") is True
        assert (glyph.property("width"), glyph.property("height")) == (14, 14)
        assert _one(named_items, segment, "segmentText").property("visible") is False
        assert segment.property("implicitWidth") == 14 + 12 + 12
    assert [_hex(_one(named_items, s, "segmentGlyph").property("color")) for s in segments] == [
        INK, INK2]
    states = [(_accessible(s).property("name"), _accessible(s).property("description"))
              for s in segments]
    assert states == [("Grid view", "Current view"), ("List view", "")]
    assert_quiet(quick_window)


def test_text_segments_have_no_glyph(quick_window, make_item, named_items, assert_quiet):
    control = _segmented(make_item)
    for segment in _segments(named_items, control):
        assert _one(named_items, segment, "segmentGlyph").property("visible") is False
        assert _one(named_items, segment, "segmentText").property("visible") is True
    assert_quiet(quick_window)


@pytest.mark.parametrize("extra, side, top", [
    ("", 14, 9),
    ("compact: true", 12, 6),
    ("segmentPadH: 13; segmentPadV: 5", 13, 5),
    ("compact: true; segmentPadH: 6; segmentPadV: 5", 6, 5),
])
def test_segment_paddings(quick_window, make_item, named_items, assert_quiet, extra, side, top):
    control = _segmented(make_item, extra)
    for segment in _segments(named_items, control):
        assert (segment.property("leftPadding"), segment.property("rightPadding")) == (side, side)
        assert (segment.property("topPadding"), segment.property("bottomPadding")) == (top, top)
        text = _one(named_items, segment, "segmentText")
        assert segment.property("implicitWidth") == pytest.approx(
            text.property("implicitWidth") + 2 * side)
    assert_quiet(quick_window)


# ── Chip ────────────────────────────────────────────────────────────

def _chip(make_item, extra=""):
    return _make(make_item, """Chip {
        text: "Reading"
        property int clicks: 0
        onClicked: clicks++
        """ + extra + "}")


def test_chip_selected_and_resting_colours(quick_window, make_item, named_items, assert_quiet):
    chip = _chip(make_item)
    assert _hex(_one(named_items, chip, "chipFill").property("color")) == SUNK
    assert _hex(_one(named_items, chip, "chipText").property("color")) == INK2
    chip.setProperty("selected", True)
    assert _hex(_one(named_items, chip, "chipFill").property("color")) == INK
    assert _hex(_one(named_items, chip, "chipText").property("color")) == BG
    fill = _one(named_items, chip, "chipFill")
    assert fill.property("radius") == pytest.approx(fill.property("height") / 2)
    assert_quiet(quick_window)


def test_chip_count_is_optional(quick_window, make_item, named_items, assert_quiet):
    plain = _chip(make_item)
    counted = _chip(make_item, 'count: "12"')
    assert _one(named_items, plain, "chipCount").property("visible") is False
    count = _one(named_items, counted, "chipCount")
    assert count.property("visible") is True
    assert count.property("text") == "12"
    assert _hex(count.property("color")) == INK3
    assert counted.property("width") > plain.property("width")
    assert_quiet(quick_window)


def test_chip_click_and_keys(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt

    chip = _chip(make_item)
    _click(quick_window, chip)
    _activate(qtbot, quick_window)
    _tab_focus(chip)
    for key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
        _key(quick_window, key)
    assert chip.property("clicks") == 4
    assert chip.property("selected") is False  # the owner decides
    assert_quiet(quick_window)


def test_chip_accessible_name_uses_the_given_name(quick_window, make_item, accessibility,
                                                  assert_quiet):
    chip = _chip(make_item, 'count: "12"; a11yName: "Reading, 12 series"; selected: true')
    accessibility.start()
    a11y = _accessible(chip)
    assert a11y.property("name") == "Reading, 12 series"
    assert reported_check(chip) == (True, True)
    assert _accessible(_chip(make_item)).property("name") == "Reading"
    assert_quiet(quick_window)


def _alpha(color):
    return color.alphaF()


def test_flat_chip_paddings_and_spacing(quick_window, make_item, named_items, assert_quiet):
    flat = _chip(make_item, 'flat: true; count: "3"')
    plain = _chip(make_item, 'count: "3"')
    paddings = ("topPadding", "bottomPadding", "leftPadding", "rightPadding")
    assert [flat.property(p) for p in paddings] == [6, 6, 12, 12]
    assert [plain.property(p) for p in paddings] == [7, 7, 14, 14]
    text = _one(named_items, flat, "chipText")
    count = _one(named_items, flat, "chipCount")
    assert count.property("x") - (text.property("x") + text.property("width")) == pytest.approx(4)
    assert flat.property("height") == pytest.approx(text.property("height") + 12)
    assert_quiet(quick_window)


def test_flat_chip_fills(qtbot, quick_window, make_item, named_items, assert_quiet):
    from PySide6.QtTest import QTest

    chip = _chip(make_item, "flat: true; x: 40; y: 40")
    fill = _one(named_items, chip, "chipFill")
    assert _alpha(fill.property("color")) == 0
    QTest.mouseMove(quick_window.window, _centre(chip))
    qtbot.waitUntil(lambda: chip.property("hovered"), timeout=2000)
    assert _hex(fill.property("color")) == SUNK
    assert _alpha(fill.property("color")) == 1
    chip.setProperty("selected", True)
    assert _hex(fill.property("color")) == INK
    assert_quiet(quick_window)


def test_flat_chip_text_weights_colours_and_count_opacity(quick_window, make_item, named_items,
                                                          assert_quiet):
    from PySide6.QtGui import QFont

    chip = _chip(make_item, 'flat: true; count: "12"')
    text = _one(named_items, chip, "chipText")
    count = _one(named_items, chip, "chipCount")
    assert text.property("font").weight() == QFont.Weight.Normal
    assert text.property("font").pixelSize() == 13
    assert _hex(text.property("color")) == INK2
    assert _hex(count.property("color")) == INK3
    assert count.property("opacity") == pytest.approx(1)
    assert count.property("font").pixelSize() == 13
    chip.setProperty("selected", True)
    assert text.property("font").weight() == QFont.Weight.DemiBold
    assert _hex(text.property("color")) == BG
    assert _hex(count.property("color")) == BG
    assert count.property("opacity") == pytest.approx(0.65)
    assert_quiet(quick_window)


def _contrast(a, b):
    """The WCAG 2.2 contrast ratio of two (red, green, blue) colours, 0 to 1."""
    def luminance(rgb):
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("dark", ["true", "false"])
def test_flat_chip_count_is_readable_at_rest_and_hovered(quick_window, make_item, named_items,
                                                         assert_quiet, dark):
    chip = _make(make_item, """import MeManga.Theme
    Chip {
        text: "Reading"; count: "12"; flat: true
        pal: Scheme { dark: """ + dark + """ }
        property color restFill: pal.bg
        property color hoveredFill: pal.sunk
    }""")
    count = _one(named_items, chip, "chipCount")
    ink, opacity = count.property("color").getRgbF()[:3], count.property("opacity")
    for name in ("restFill", "hoveredFill"):
        behind = chip.property(name).getRgbF()[:3]
        shown = [opacity * i + (1 - opacity) * b for i, b in zip(ink, behind)]
        assert _contrast(shown, behind) >= 4.5, name
    assert_quiet(quick_window)


def test_plain_chip_keeps_its_weights(quick_window, make_item, named_items, assert_quiet):
    from PySide6.QtGui import QFont

    chip = _chip(make_item, 'count: "12"')
    assert _one(named_items, chip, "chipText").property("font").weight() == QFont.Weight.Medium
    assert _one(named_items, chip, "chipCount").property("opacity") == pytest.approx(1)
    assert_quiet(quick_window)


# ── ProgressBar ─────────────────────────────────────────────────────

def _bar(make_item, extra=""):
    return _make(make_item, "ProgressBar { width: 200\n" + extra + "}")


@pytest.mark.parametrize("value, width", [(0, 0), (0.25, 50), (1, 200), (1.5, 200), (-1, 0)])
def test_progress_fill_width_follows_value(quick_window, make_item, named_items, assert_quiet,
                                           value, width):
    bar = _bar(make_item, f"value: {value}")
    assert _one(named_items, bar, "barFill").property("width") == pytest.approx(width)
    assert_quiet(quick_window)


def test_progress_second_segment_follows_the_first_and_never_overflows(
        quick_window, make_item, named_items, assert_quiet):
    bar = _bar(make_item, "value: 0.25; secondValue: 0.25")
    second = _one(named_items, bar, "barSecond")
    assert second.property("visible") is True
    end = second.property("x") + second.property("width")
    assert end == pytest.approx(100)
    assert second.property("x") <= 50
    bar.setProperty("secondValue", 0.9)
    assert second.property("x") + second.property("width") == pytest.approx(200)
    bar.setProperty("secondValue", 0)
    assert second.property("visible") is False
    assert_quiet(quick_window)


@pytest.mark.parametrize("thickness", [3, 5, 8])
def test_progress_thickness_and_radius(quick_window, make_item, named_items, assert_quiet,
                                       thickness):
    bar = _bar(make_item, f"value: 0.5; thickness: {thickness}")
    assert bar.property("height") == pytest.approx(thickness)
    for name in ("barTrack", "barFill"):
        assert _one(named_items, bar, name).property("radius") == pytest.approx(thickness / 2)
    assert _hex(_one(named_items, bar, "barTrack").property("color")) == SUNK2
    assert _hex(_one(named_items, bar, "barFill").property("color")) == ACCENT
    assert_quiet(quick_window)


def test_progress_bar_is_named_only_with_a_label(quick_window, make_item, assert_quiet):
    probes = "property bool a11yIgnored: Accessible.ignored\n"
    assert _bar(make_item, probes).property("a11yIgnored") is True
    named = _bar(make_item, probes + 'label: "Chapter 4 progress"')
    assert named.property("a11yIgnored") is False
    assert _accessible(named).property("name") == "Chapter 4 progress"
    assert_quiet(quick_window)


# ── FocusRing ───────────────────────────────────────────────────────

def test_focus_ring_gap_property(quick_window, make_item, named_items, assert_quiet):
    holder = _make(make_item, """Item {
        width: 40; height: 20
        FocusRing { objectName: "wide"; active: true; gap: 5; cornerRadius: 3 }
        FocusRing { objectName: "plain"; active: true; cornerRadius: 3 }
    }""")
    wide = _one(named_items, holder, "wide")
    plain = _one(named_items, holder, "plain")
    assert wide.property("width") == pytest.approx(40 + 2 * 7)
    assert wide.property("radius") == pytest.approx(3 + 5 + 2)
    assert plain.property("width") == pytest.approx(40 + 2 * 4)
    assert plain.property("radius") == pytest.approx(3 + 2 + 2)
    assert_quiet(quick_window)
