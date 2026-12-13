// The base of every settings row (prototype .row): 14 px above and below,
// a 1 px sunk2 line under it; the label (14 px Medium) with its hint and
// the reason a save was refused at the left, taking the rest (at least
// 220 wide); the controls at the right, 16 px apart, vertically centred.
// When they do not fit the controls go 8 px under the texts, left-aligned.
// A dependent row (`child`) is indented 22 px and binds `shown` to its
// parent's value in the draft; a row that is not shown takes no height,
// and a section whose rows are all not shown is hidden.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property string label
    property string hint: ""
    property string settingKey: "" // the draft key; "" for rows without one
    property bool child: false
    property bool shown: true
    readonly property SettingsViewModel vm: App.settings
    property string error: settingKey !== "" && vm !== null ? (vm.errors[settingKey] || "") : ""
    property Item control: null // what takes the focus for this row
    default property alias controls: trailing.data
    property alias hintItems: hintExtra.data // items placed after the hint text
    readonly property real indent: child ? 22 : 0
    readonly property real available: Math.max(0, width - indent)
    // The controls' width when they have room (a field's set width, not
    // its shrunk one), so wrapping never depends on the shrinking.
    property real preferredControlsWidth: trailing.implicitWidth
    readonly property bool wraps: 220 + 16 + preferredControlsWidth > available
    // The width the controls may take (a field shrinks to it).
    readonly property real controlsRoom: wraps ? available : Math.max(0, available - 236)

    objectName: "settingRow"
    visible: shown
    implicitHeight: 14 + inner.height + 14 + 1
    height: implicitHeight

    Item {
        id: inner

        x: root.indent
        y: 14
        width: root.available
        height: root.wraps ? texts.height + (trailing.implicitWidth > 0 ? 8 + trailing.height : 0)
                           : Math.max(texts.height, trailing.height)

        // First in the tree: Tab reaches the row's controls before the
        // links under its hint.
        Row {
            id: trailing

            objectName: "settingControls"
            x: root.wraps ? 0 : inner.width - width
            y: root.wraps ? texts.height + 8 : (inner.height - height) / 2
            spacing: 16
        }

        Column {
            id: texts

            objectName: "settingTexts"
            y: root.wraps ? 0 : (inner.height - height) / 2
            width: root.wraps ? inner.width : Math.max(220, inner.width - 16 - trailing.implicitWidth)

            Label {
                objectName: "settingLabel"
                width: parent.width
                pal: root.pal
                font: Theme.sans(14, Font.Medium)
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                text: root.label
                Accessible.ignored: true
            }

            Item {
                width: 1
                height: 3
                visible: root.hint !== "" || hintExtra.children.length > 0
            }

            Label {
                objectName: "settingHint"
                visible: root.hint !== ""
                width: parent.width
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12.5)
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                text: root.hint
                Accessible.ignored: true
            }

            Column {
                id: hintExtra

                width: parent.width
                visible: children.length > 0
            }

            Item {
                width: 1
                height: 3
                visible: root.error !== ""
            }

            Label {
                objectName: "settingError"
                visible: root.error !== ""
                width: parent.width
                pal: root.pal
                tone: "red"
                font: Theme.sans(12.5)
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                text: root.error
                Accessible.role: Accessible.AlertMessage
            }
        }
    }

    Rectangle {
        objectName: "settingLine"
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: root.pal.sunk2
    }
}
