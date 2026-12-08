pragma ComponentBehavior: Bound
// The series' status as a row of pills (a radio group). Left and Right
// move between the pills; Tab leaves after the last one. The pills are
// built once per count, so a refresh keeps the focused pill.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Flow {
    id: root

    required property Scheme pal
    property var pills: [] // DetailViewModel.statusPills

    signal picked(string key)

    function focusPill(index) {
        const pill = repeater.itemAt(index)
        if (pill)
            pill.forceActiveFocus(Qt.TabFocusReason)
    }

    objectName: "statusPills"
    spacing: 6

    Accessible.role: Accessible.Grouping
    Accessible.name: qsTr("Status")

    Repeater {
        id: repeater

        model: root.pills.length

        StatusPill {
            required property int index
            readonly property var pill: root.pills[index] || ({})

            objectName: "statusPill_" + (pill.key || "")
            pal: root.pal
            text: pill.label || ""
            tone: pill.tone || "accent"
            selected: pill.selected === true
            onClicked: root.picked(pill.key || "")
            Keys.onLeftPressed: root.focusPill(index - 1)
            Keys.onRightPressed: root.focusPill(index + 1)
        }
    }
}
