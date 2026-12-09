pragma ComponentBehavior: Bound
// "Add backup source": a toggle and, while it is on, the backup address
// and the fallback delay in days, with what is wrong with the address
// under them. The address takes the room the delay leaves (at least 220
// px), else a line of its own.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property Scheme pal
    required property AddMangaViewModel vm

    objectName: "addBackupCard"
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
                    text: qsTr("Add backup source")
                    Accessible.ignored: true
                }

                Label {
                    width: parent.width
                    pal: root.pal
                    tone: "ink3"
                    font: Theme.sans(12.5)
                    wrapMode: Text.WordWrap
                    text: qsTr("Fallback if the primary source is unreachable.")
                    Accessible.ignored: true
                }
            }

            Toggle {
                id: toggle

                objectName: "addBackupToggle"
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                label: qsTr("Add backup source")
                checked: root.vm.backupOn
                Accessible.description: qsTr("Fallback if the primary source is unreachable.")
                onToggled: {
                    root.vm.setBackupOn(toggle.checked)
                    toggle.checked = Qt.binding(() => root.vm.backupOn)
                }
            }
        }

        Column {
            objectName: "addBackupFields"
            width: parent.width
            visible: root.vm.backupOn
            spacing: 6

            Flow {
                id: flow

                width: parent.width
                spacing: 10

                TextField {
                    id: backupField

                    objectName: "addBackupUrl"
                    width: flow.width - flow.spacing - delayRow.width >= 220
                           ? flow.width - flow.spacing - delayRow.width : flow.width
                    pal: root.pal
                    label: qsTr("Backup source URL")
                    shape: "field"
                    size: "m"
                    fill: "surface"
                    cornerRadius: 12
                    topPadding: 11
                    bottomPadding: 11
                    leftPadding: 14
                    rightPadding: 14
                    font: Theme.mono(13)
                    placeholderText: "https://…"
                    inputMethodHints: Qt.ImhUrlCharactersOnly | Qt.ImhNoAutoUppercase
                    Component.onCompleted: text = root.vm.backupUrl
                    onTextEdited: root.vm.setBackupUrl(text)
                }

                Row {
                    id: delayRow

                    height: delayField.height
                    spacing: 8

                    Label {
                        anchors.verticalCenter: parent.verticalCenter
                        pal: root.pal
                        tone: "ink2"
                        font: Theme.sans(12.5)
                        text: qsTr("Fallback delay (days)")
                        Accessible.ignored: true
                    }

                    NumberField {
                        id: delayField

                        objectName: "addDelay"
                        width: 52
                        pal: root.pal
                        label: qsTr("Fallback delay (days)")
                        size: "m"
                        fill: "surface"
                        cornerRadius: 12
                        topPadding: 11
                        bottomPadding: 11
                        leftPadding: 6
                        rightPadding: 6
                        font: Theme.mono(13)
                        from: 0
                        to: 99
                        value: root.vm.delay
                        onEdited: days => root.vm.setDelay(days)
                    }
                }
            }

            Label {
                objectName: "addBackupProblem"
                width: parent.width
                visible: text !== ""
                pal: root.pal
                tone: "red"
                font: Theme.sans(12.5)
                wrapMode: Text.WordWrap
                text: root.vm.backupProblem
            }
        }
    }
}
