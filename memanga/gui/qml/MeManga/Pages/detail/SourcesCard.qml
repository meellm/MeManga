// Where the series' chapters come from: the primary source with its
// health, then the backup with the rule for when it takes over. "Change"
// and "Add one" ask for the "Edit series" dialog; "Make primary" (on the
// backup's label line) swaps the two sources.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    property var sources: ({}) // DetailViewModel.sources
    readonly property alias changeLink: changeLink
    readonly property alias addBackupLink: addBackupLink
    readonly property alias makePrimaryLink: makePrimaryLink

    signal changeRequested()
    signal addBackupRequested()
    signal makePrimaryRequested()

    objectName: "sourcesCard"
    fill: "sunk"
    radius: 20
    implicitHeight: 16 + column.height + 16
    height: implicitHeight

    Accessible.role: Accessible.Grouping
    Accessible.name: qsTr("Sources")

    Column {
        id: column

        x: 18
        y: 16
        width: Math.max(0, root.width - 36)
        spacing: 12

        Item {
            width: parent.width
            height: Math.max(heading.implicitHeight, changeLink.implicitHeight)

            Label {
                id: heading

                objectName: "sourcesHeading"
                width: parent.width - changeLink.width - 8
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12, Font.DemiBold)
                text: qsTr("Sources")
            }

            LinkButton {
                id: changeLink

                objectName: "sourcesChange"
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                px: 12
                weight: Font.DemiBold
                text: qsTr("Change")
                Accessible.name: qsTr("Change sources")
                onClicked: root.changeRequested()
            }
        }

        Column {
            width: parent.width
            spacing: 3

            Item {
                width: parent.width
                height: primaryLabel.height

                StatusDot {
                    anchors.verticalCenter: parent.verticalCenter
                    pal: root.pal
                    size: 6
                    tone: "accent"
                }

                Label {
                    id: primaryLabel

                    x: 6 + 7
                    width: parent.width - x
                    pal: root.pal
                    tone: "accent"
                    font: Theme.sans(11.5, Font.DemiBold)
                    text: qsTr("Primary")
                }
            }

            Mono {
                objectName: "primaryDomain"
                width: parent.width
                pal: root.pal
                tone: "ink"
                px: 13.5
                weight: Font.Medium
                elide: Text.ElideMiddle
                text: root.sources.primary || ""
            }

            Label {
                objectName: "primaryHealth"
                width: parent.width
                pal: root.pal
                tone: root.sources.primaryTone || "ink3"
                font: Theme.sans(12)
                wrapMode: Text.Wrap
                text: root.sources.primaryHealth || ""
            }
        }

        Hairline {
            width: parent.width
            pal: root.pal
        }

        Column {
            objectName: "backupBlock"
            width: parent.width
            spacing: 3
            visible: root.sources.hasBackup === true

            Item {
                width: parent.width
                height: Math.max(backupLabel.implicitHeight,
                                 makePrimaryLink.visible ? makePrimaryLink.implicitHeight : 0)

                Label {
                    id: backupLabel

                    objectName: "backupLabel"
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - (makePrimaryLink.visible ? makePrimaryLink.width + 8 : 0)
                    pal: root.pal
                    tone: "ink2"
                    font: Theme.sans(11.5, Font.DemiBold)
                    text: qsTr("Backup")
                }

                LinkButton {
                    id: makePrimaryLink

                    objectName: "sourcesMakePrimary"
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    visible: root.sources.canSwap === true
                    pal: root.pal
                    px: 12
                    weight: Font.DemiBold
                    text: qsTr("Make primary")
                    Accessible.name: qsTr("Make the backup the primary source")
                    onClicked: root.makePrimaryRequested()
                }
            }

            Mono {
                objectName: "backupDomain"
                width: parent.width
                pal: root.pal
                tone: "ink"
                px: 13.5
                weight: Font.Medium
                elide: Text.ElideMiddle
                text: root.sources.backup || ""
            }

            Label {
                objectName: "backupLine"
                width: parent.width
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12)
                wrapMode: Text.Wrap
                lineHeightMode: Text.FixedHeight
                lineHeight: 17
                text: root.sources.backupLine || ""
            }
        }

        Flow {
            width: parent.width
            visible: root.sources.hasBackup !== true
            spacing: 4

            Label {
                objectName: "noBackup"
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12.5)
                text: qsTr("No backup source.")
            }

            LinkButton {
                id: addBackupLink

                objectName: "sourcesAddBackup"
                topPadding: 0
                bottomPadding: 0
                pal: root.pal
                px: 12.5
                weight: Font.DemiBold
                text: qsTr("Add one")
                Accessible.name: qsTr("Add a backup source")
                onClicked: root.addBackupRequested()
            }
        }
    }
}
