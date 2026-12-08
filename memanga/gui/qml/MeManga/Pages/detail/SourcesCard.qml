// Where the series' chapters come from: the primary source with its
// health, then the backup with the rule for when it takes over.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    property var sources: ({}) // DetailViewModel.sources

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

        Label {
            objectName: "sourcesHeading"
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12, Font.DemiBold)
            text: qsTr("Sources")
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

            Label {
                width: parent.width
                pal: root.pal
                tone: "ink2"
                font: Theme.sans(11.5, Font.DemiBold)
                text: qsTr("Backup")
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

        Label {
            objectName: "noBackup"
            width: parent.width
            visible: root.sources.hasBackup !== true
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12.5)
            text: qsTr("No backup source.")
        }
    }
}
