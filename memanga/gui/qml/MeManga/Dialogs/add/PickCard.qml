pragma ComponentBehavior: Bound
// The series picked by name (App.addManga.name.pick): its cover, title and
// meta with "Change", then the sources picked for it, primary and backup,
// each with why. While they are being picked the source lines shimmer.
// "Choose the sources myself" goes on in "Paste a link" with the pick.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    required property AddByNameViewModel name
    // The card values: title, metaText, coverUrl, hue, letter, primary,
    // primaryReason, backup, backupReason, hasBackup.
    readonly property var pick: name.pick
    readonly property bool picking: name.state === "picking"

    signal changeClicked()
    signal chooseClicked()

    objectName: "addPickCard"
    radius: 20
    padding: 0
    height: body.implicitHeight + 28

    Accessible.role: Accessible.Grouping
    Accessible.name: qsTr("Picked: %1").arg(root.pick.title)

    Column {
        id: body

        x: 16
        y: 14
        width: root.width - 32
        spacing: 12

        Item {
            width: parent.width
            height: 58

            Cover {
                id: cover

                objectName: "pickCover"
                width: 40
                height: 58
                radius: 7
                shadow: false
                pal: root.pal
                covers: App.covers
                coverKey: {
                    App.covers.revision // a cover that arrives changes the key
                    return root.pick.coverUrl ? App.covers.key(root.pick.coverUrl) : ""
                }
                hue: root.pick.hue || 0
                letter: root.pick.letter || 0
            }

            Column {
                x: cover.width + 12
                width: Math.max(0, change.x - 12 - x)
                anchors.verticalCenter: parent.verticalCenter
                spacing: 3

                Label {
                    objectName: "pickTitle"
                    width: parent.width
                    pal: root.pal
                    font: Theme.sans(16, Font.DemiBold)
                    elide: Text.ElideRight
                    text: root.pick.title || ""
                }

                Label {
                    objectName: "pickMeta"
                    width: parent.width
                    pal: root.pal
                    tone: "ink3"
                    font: Theme.sans(12.5)
                    elide: Text.ElideRight
                    text: root.pick.metaText || ""
                }
            }

            LinkButton {
                id: change

                objectName: "pickChange"
                x: parent.width - width
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                px: 12.5
                text: qsTr("Change")
                Accessible.name: qsTr("Change the series")
                onClicked: root.changeClicked()
            }
        }

        Hairline {
            width: parent.width
            pal: root.pal
            tone: "sunk2"
        }

        Label {
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12, Font.DemiBold)
            text: qsTr("Picked for you")
        }

        Grid {
            id: grid

            readonly property real columnWidth: columns === 2 ? (width - columnSpacing) / 2 : width

            objectName: "pickSources"
            width: parent.width
            columns: width >= 2 * 190 + columnSpacing ? 2 : 1
            columnSpacing: 18
            rowSpacing: 12

            SourceBlock {
                objectName: "pickPrimary"
                width: grid.columnWidth
                pal: root.pal
                primary: true
                busy: root.picking
                source: root.pick.primary || ""
                reason: root.pick.primaryReason || ""
            }

            SourceBlock {
                objectName: "pickBackup"
                width: grid.columnWidth
                visible: root.picking || root.pick.hasBackup === true
                pal: root.pal
                primary: false
                busy: root.picking
                source: root.pick.backup || ""
                reason: root.pick.backupReason || ""
            }
        }

        LinkButton {
            objectName: "pickChooseMyself"
            visible: !root.picking
            pal: root.pal
            px: 12.5
            text: qsTr("Choose the sources myself")
            onClicked: root.chooseClicked()
        }
    }
}
