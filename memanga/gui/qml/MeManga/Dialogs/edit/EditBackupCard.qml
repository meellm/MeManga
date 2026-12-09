pragma ComponentBehavior: Bound
// The backup source of "Edit series": a toggle and, while it is on, the
// backup address with its note and "Find a source…", and the days of
// failures before the backup takes over, with "Swap with primary" at the
// row's end (under the words when the row is too narrow).
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property Scheme pal
    required property EditSeriesViewModel vm
    readonly property alias address: address
    readonly property alias toggle: toggle

    signal findRequested(Item link)

    objectName: "editBackupCard"
    implicitHeight: column.implicitHeight + 28
    height: implicitHeight
    radius: 18
    color: pal.sunk

    Column {
        id: column

        x: 16
        y: 14
        width: root.width - 32
        spacing: 12

        Item {
            width: parent.width
            height: Math.max(heading.implicitHeight, toggle.height)

            Column {
                id: heading

                width: parent.width - toggle.width - 12
                anchors.verticalCenter: parent.verticalCenter
                spacing: 2

                Label {
                    width: parent.width
                    pal: root.pal
                    font: Theme.sans(14, Font.DemiBold)
                    text: qsTr("Backup source")
                    Accessible.ignored: true
                }

                Label {
                    width: parent.width
                    pal: root.pal
                    tone: "ink3"
                    font: Theme.sans(12.5)
                    wrapMode: Text.WordWrap
                    text: qsTr("Used when the primary source keeps failing.")
                    Accessible.ignored: true
                }
            }

            Toggle {
                id: toggle

                objectName: "editBackupToggle"
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                label: qsTr("Backup source")
                checked: root.vm.backupOn
                Accessible.description: qsTr("Used when the primary source keeps failing.")
                onToggled: {
                    root.vm.setBackupOn(toggle.checked)
                    toggle.checked = Qt.binding(() => root.vm.backupOn)
                }
            }
        }

        Column {
            objectName: "editBackupFields"
            width: parent.width
            visible: root.vm.backupOn
            spacing: 9

            SourceField {
                id: address

                width: parent.width
                pal: root.pal
                compact: true
                label: qsTr("Backup source address")
                fieldName: "editBackup"
                noteName: "editBackupNote"
                linkName: "editBackupFind"
                startText: root.vm.backup
                note: root.vm.backupNote
                tone: root.vm.backupTone
                onEdited: text => root.vm.setBackup(text)
                onFindRequested: link => root.findRequested(link)
            }

            Flow {
                objectName: "editDelayRow"
                width: parent.width
                spacing: 8

                Label {
                    id: delayBefore

                    height: delay.height
                    verticalAlignment: Text.AlignVCenter
                    pal: root.pal
                    tone: "ink2"
                    font: Theme.sans(13)
                    text: qsTr("Switch to the backup after")
                    Accessible.ignored: true
                }

                NumberField {
                    id: delay

                    objectName: "editDelay"
                    width: 48
                    pal: root.pal
                    label: qsTr("Days of failures before switching to the backup")
                    fill: "surface"
                    cornerRadius: 10
                    leftPadding: 4
                    rightPadding: 4
                    font: Theme.mono(13)
                    from: 0
                    to: 99
                    value: root.vm.delay
                    onEdited: days => root.vm.setDelay(days)
                }

                Label {
                    id: delayAfter

                    height: delay.height
                    verticalAlignment: Text.AlignVCenter
                    pal: root.pal
                    tone: "ink2"
                    font: Theme.sans(13)
                    text: qsTr("days of failures")
                    Accessible.ignored: true
                }

                // Pushes the link to the row's end; nothing when it wraps.
                Item {
                    width: Math.max(0, parent.width - delayBefore.implicitWidth - delay.width
                                       - delayAfter.implicitWidth - swapBox.width - 4 * 8)
                    height: 1
                    visible: swapBox.visible
                }

                Item {
                    id: swapBox

                    width: swapLink.implicitWidth
                    height: delay.height
                    visible: root.vm.canSwap

                    LinkButton {
                        id: swapLink

                        objectName: "editSwap"
                        anchors.verticalCenter: parent.verticalCenter
                        pal: root.pal
                        px: 13
                        weight: Font.DemiBold
                        text: qsTr("Swap with primary")
                        Accessible.name: qsTr("Swap the backup with the primary source")
                        onClicked: root.vm.swap()
                    }
                }
            }
        }
    }
}
