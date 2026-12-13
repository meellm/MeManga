// How new chapters arrive: Auto or Manual, with what the mode does next.
// The control shows the saved mode only: a pick the save did not confirm
// goes back.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    required property DetailViewModel vm

    objectName: "modeCard"
    fill: "sunk"
    radius: 20
    implicitHeight: hint.y + hint.height + 16

    Item {
        id: header

        x: 18
        y: 16
        width: Math.max(0, root.width - 36)
        height: Math.max(heading.height, modes.height)

        Label {
            id: heading

            objectName: "modeHeading"
            anchors.verticalCenter: parent.verticalCenter
            // Wraps rather than cutting the heading (12 px from the control).
            width: Math.max(0, parent.width - modes.width - 12)
            pal: root.pal
            font: Theme.sans(14, Font.DemiBold)
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            text: qsTr("New chapters")
        }

        Segmented {
            id: modes

            objectName: "modeSegmented"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            label: qsTr("New chapters")
            compact: true
            pill: true
            track: "sunk2"
            segmentPadH: 13
            segmentPadV: 5
            model: root.vm.modeChoices
            value: root.vm.mode
            onPicked: v => root.vm.setMode(v)
        }
    }

    Label {
        id: hint

        objectName: "modeHint"
        x: 18
        y: header.y + header.height + 8
        width: header.width
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        text: root.vm.modeHint
    }
}
