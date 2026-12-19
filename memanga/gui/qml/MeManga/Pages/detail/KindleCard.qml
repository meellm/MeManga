// Whether this series' downloads are emailed to Kindle. Without Kindle
// delivery set up, the switch is off and disabled and a link leads to
// Settings → Kindle. The switch shows the saved choice only.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    required property DetailViewModel vm
    readonly property bool available: vm.kindle.available === true

    objectName: "kindleCard"
    fill: "sunk"
    radius: 20
    implicitHeight: (available ? note.y + note.height : setUp.y + setUp.height) + 16

    Item {
        id: header

        x: 18
        y: 16
        width: Math.max(0, root.width - 36)
        height: Math.max(heading.height, toggle.height)

        Label {
            id: heading

            objectName: "kindleHeading"
            anchors.verticalCenter: parent.verticalCenter
            // Wraps rather than cutting the heading (12 px from the control).
            width: Math.max(0, parent.width - toggle.width - 12)
            pal: root.pal
            font: Theme.sans(14, Font.DemiBold)
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            text: qsTr("Send to Kindle")
        }

        Toggle {
            id: toggle

            objectName: "kindleToggle"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            label: qsTr("Send to Kindle")
            checked: root.vm.kindle.on === true
            enabled: root.available
            // The user's change is a request: the switch follows the saved
            // value again afterwards.
            onToggled: {
                root.vm.setKindle(checked)
                checked = Qt.binding(() => root.vm.kindle.on === true)
            }
        }
    }

    Label {
        id: note

        objectName: "kindleNote"
        x: 18
        y: header.y + header.height + 8
        width: header.width
        visible: root.available
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        text: qsTr("Each download is emailed as EPUB.")
    }

    LinkButton {
        id: setUp

        objectName: "kindleSetUp"
        x: 18
        y: header.y + header.height + 8
        visible: !root.available
        pal: root.pal
        px: 12.5
        text: qsTr("Set up Kindle delivery")
        onClicked: root.vm.openKindleSettings()
    }
}
