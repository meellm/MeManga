"""Choices and password fields as an assistive tool reads them. Once a
tool runs, Qt's buttons write their own `checked` and `checkable` over
the declared accessible state, so each choice control is checkable
itself and its own `checked` follows the owner's choice. Qt hides a
password field's name, so its label leads the description. Each state is
read with the tool started before the control is built and after."""

from __future__ import annotations

import pytest

from .test_library_shelf import _accessible, _activate, _click, _key

HEADER = """import QtQuick
import MeManga.Controls
import MeManga.Dialogs
import MeManga.Pages
import MeManga.Shell
import MeManga.Theme
"""

# Reads the declared role (an enum) in QML.
ROLE_PROBE = HEADER + """Item {
    property Item target: null
    property string expected: ""
    readonly property var roles: ({ Button: Accessible.Button, CheckBox: Accessible.CheckBox,
                                    PageTab: Accessible.PageTab,
                                    RadioButton: Accessible.RadioButton })
    readonly property bool roleOk: target !== null && target.Accessible.role === roles[expected]
}
"""

# name: (QML, the options' object name (a trailing "_": its start), the
# option's property that marks the chosen one or the states in order,
# the declared role). No owner applies a pick.
CASES = {
    "chip": ("""Row {
    Chip { objectName: "option"; text: "Reading"; selected: true }
    Chip { objectName: "option"; text: "Done" }
}""", "option", "selected", "Button"),
    "status pill": ("""Row {
    StatusPill { objectName: "option"; text: "Reading" }
    StatusPill { objectName: "option"; text: "Done"; selected: true }
}""", "option", "selected", "RadioButton"),
    "segment": ("""Segmented {
    label: "View"
    value: "list"
    model: [{ value: "grid", label: "Grid" }, { value: "list", label: "List" }]
}""", "segment", "selected", "RadioButton"),
    "tab": ("""TabBar { pal: Theme.palette; current: "search" }""", "tab", "selected", "PageTab"),
    "theme card": ("""Row {
    ThemeCard { pal: Theme.palette; name: "light" }
    ThemeCard { pal: Theme.palette; name: "dark" }
}""", "themeCard_", "current", "RadioButton"),
    "editor choice": ("""EditorChoices {
    objectName: "choices"
    pal: Theme.palette
    name: "Follow"
    choices: [{ text: "Yes", value: "yes", current: false },
              { text: "No", value: "no", current: true }]
}""", "choices_", (False, True), "RadioButton"),
    "language row": ("""Column {
    LanguageRow { objectName: "option"; label: "English"; ticked: true }
    LanguageRow { objectName: "option"; label: "French" }
}""", "option", "ticked", "CheckBox"),
    "radio menu row": ("""Column {
    width: 248
    MenuItem { objectName: "option"; text: "Title"; radio: true; chosen: true }
    MenuItem { objectName: "option"; text: "Last read"; radio: true }
}""", "option", "chosen", "RadioButton"),
    "toggle menu row": ("""Column {
    width: 248
    MenuItem { objectName: "option"; text: "First page alone"; withToggle: true }
    MenuItem { objectName: "option"; text: "Auto-advance"; withToggle: true; chosen: true }
}""", "option", "chosen", "CheckBox"),
}

TOGGLE_ROW = HEADER + """Item {
    id: holder

    property bool on: false
    property int clicks: 0

    width: 248
    height: 40

    MenuItem {
        objectName: "row"
        text: "First page alone"
        withToggle: true
        chosen: holder.on
        onClicked: holder.clicks++
        onTriggered: holder.on = !holder.on
    }
}"""


def _options(root, name):
    from .conftest import visual_descendants

    if name.endswith("_"):
        return [c for c in visual_descendants(root) if c.objectName().startswith(name)]
    return [c for c in visual_descendants(root) if c.objectName() == name]


def _build(make_item, start, qml, tool_first):
    if tool_first:
        start()
    item = make_item(HEADER + qml)
    if not tool_first:
        start()
    return item


def _states(options):
    return [(_accessible(o).property("checked"), o.property("checked")) for o in options]


@pytest.mark.parametrize("tool_first", [True, False], ids=["tool first", "control first"])
@pytest.mark.parametrize("case", list(CASES))
def test_a_choice_reports_checkable_and_its_state(quick_window, make_item, assistive_tool,
                                                  assert_quiet, case, tool_first):
    qml, name, chosen, role = CASES[case]
    root = _build(make_item, assistive_tool, qml, tool_first)
    options = _options(root, name)
    expected = ([o.property(chosen) for o in options] if isinstance(chosen, str)
                else list(chosen))
    assert len(options) == len(expected) >= 2
    assert True in expected and False in expected
    probe = make_item(ROLE_PROBE)
    probe.setProperty("expected", role)
    for option, state in zip(options, expected):
        a11y = _accessible(option)
        assert (a11y.property("checkable"), a11y.property("checked")) == (True, state)
        probe.setProperty("target", option)
        assert probe.property("roleOk") is True, option.objectName()
    assert_quiet(quick_window)


@pytest.mark.parametrize("case", ["chip", "segment", "radio menu row"])
def test_a_pick_the_owner_ignores_changes_no_state(qtbot, quick_window, make_item,
                                                   assistive_tool, assert_quiet, case):
    from PySide6.QtCore import Qt

    qml, name, _chosen, _role = CASES[case]
    root = _build(make_item, assistive_tool, qml, True)
    _activate(qtbot, quick_window)
    options = _options(root, name)
    before = _states(options)
    chosen = options[before.index((True, True))]
    other = options[before.index((False, False))]
    _click(quick_window, chosen)
    assert _states(options) == before
    _click(quick_window, other)
    assert _states(options) == before
    chosen.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Space)
    assert _states(options) == before
    assert_quiet(quick_window)


def test_a_pick_the_owner_applies_moves_the_state(qtbot, quick_window, make_item,
                                                  assistive_tool, assert_quiet):
    qml = CASES["segment"][0].replace('    value: "list"\n',
                                      '    value: "list"\n    onPicked: v => value = v\n')
    root = _build(make_item, assistive_tool, qml, True)
    _activate(qtbot, quick_window)
    grid, listed = _options(root, "segment")
    assert _states([grid, listed]) == [(False, False), (True, True)]
    _click(quick_window, grid)
    assert root.property("value") == "grid"
    assert _states([grid, listed]) == [(True, True), (False, False)]
    assert_quiet(quick_window)


@pytest.mark.parametrize("key_name", ["Key_Return", "Key_Space"])
def test_a_key_on_a_toggle_row_flips_its_setting_once(qtbot, quick_window, make_item,
                                                      named_items, assistive_tool,
                                                      assert_quiet, key_name):
    from PySide6.QtCore import Qt

    assistive_tool()
    holder = make_item(TOGGLE_ROW)
    _activate(qtbot, quick_window)
    (row,) = named_items(holder, "row")
    for clicks, on in ((1, True), (2, False)):
        row.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        _key(quick_window, getattr(Qt.Key, key_name))
        assert (holder.property("clicks"), holder.property("on")) == (clicks, on)
        assert _states([row]) == [(on, on)]
    assert_quiet(quick_window)


@pytest.mark.parametrize("tool_first", [True, False], ids=["tool first", "field first"])
@pytest.mark.parametrize("label, extra, expected", [
    ("App password", 'details: "From your mail provider"; echoMode: TextInput.Password',
     "App password. From your mail provider"),
    ("App password", 'placeholderText: "Hidden"; details: ""; echoMode: TextInput.Password',
     "App password"),
    ("AniList token or address", "echoMode: TextInput.Password", "AniList token or address"),
    ("App password", 'placeholderText: "Hidden"; echoMode: TextInput.PasswordEchoOnEdit',
     "App password. Hidden"),
], ids=["details", "no details", "no placeholder", "echo on edit"])
def test_a_password_field_leads_its_description_with_its_label(
        qtbot, quick_window, make_item, assistive_tool, assert_quiet, label, extra, expected,
        tool_first):
    qml = 'TextField {\n    label: "%s"\n    %s\n}' % (label, extra)
    field = _build(make_item, assistive_tool, qml, tool_first)
    a11y = _accessible(field)
    qtbot.waitUntil(lambda: a11y.property("description") == expected, timeout=2000)
    field.setProperty("text", "typed-secret")
    qtbot.wait(50)
    assert a11y.property("description") == expected
    assert_quiet(quick_window)


@pytest.mark.parametrize("tool_first", [True, False], ids=["tool first", "field first"])
def test_a_plain_field_keeps_its_name_and_placeholder(qtbot, quick_window, make_item,
                                                      assistive_tool, assert_quiet,
                                                      tool_first):
    qml = 'TextField { label: "Filter"; placeholderText: "Filter titles" }'
    field = _build(make_item, assistive_tool, qml, tool_first)
    a11y = _accessible(field)
    qtbot.wait(50)
    assert (a11y.property("name"), a11y.property("description")) == ("Filter", "Filter titles")
    assert_quiet(quick_window)
