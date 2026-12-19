pragma ComponentBehavior: Bound
// The "New chapters" card beside the hero: up to four series with new
// chapters, each with a "Get" button, and "Download all N"; or "You are
// caught up" with the last check time and "Check now".
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    property var rows: [] // LibraryViewModel.newRows
    property int total: 0
    property string caughtUpText: ""
    readonly property int pad: 22
    readonly property int padBottom: 14
    readonly property int rowHeight: 1 + 9 + 48 + 9

    signal openClicked(string key)
    signal getClicked(string key)
    signal getAllClicked()
    signal checkClicked()

    fill: "sunk"
    radius: 24
    implicitHeight: list.y + list.height + padBottom

    Heading {
        id: heading

        objectName: "newHeading"
        x: root.pad
        y: root.pad
        pal: root.pal
        px: 26
        text: qsTr("New chapters")
    }

    LinkButton {
        objectName: "newDownloadAll"
        x: root.width - root.pad - width
        anchors.baseline: heading.baseline
        pal: root.pal
        px: 12.5
        tone: "accent"
        visible: root.total > 0
        enabled: !App.shell.offline
        text: qsTr("Download all %1").arg(root.total)
        Accessible.description: App.shell.offlineNote
        onClicked: root.getAllClicked()
    }

    Column {
        id: list

        x: root.pad
        y: heading.y + heading.height + 10
        width: Math.max(0, root.width - 2 * root.pad)

        Repeater {
            model: root.rows

            Item {
                id: row

                required property var modelData

                objectName: "newRow"
                width: list.width
                height: root.rowHeight

                Hairline {
                    width: parent.width
                    pal: root.pal
                }

                T.AbstractButton {
                    id: openButton

                    objectName: "newRowOpen"
                    y: 1 + 9
                    width: Math.max(0, get.x - 12)
                    height: 48
                    padding: 0
                    hoverEnabled: true
                    focusPolicy: Qt.StrongFocus

                    Accessible.role: Accessible.Button
                    Accessible.name: qsTr("Open %1").arg(row.modelData.title)

                    onClicked: root.openClicked(row.modelData.key)
                    Keys.onReturnPressed: openButton.clicked()
                    Keys.onEnterPressed: openButton.clicked()

                    contentItem: Item {
                        Cover {
                            objectName: "newRowCover"
                            width: 34
                            height: 48
                            radius: 7
                            shadow: false
                            pal: root.pal
                            covers: App.covers
                            coverKey: {
                                App.covers.revision // a cover that arrives changes the key
                                return App.covers.key(row.modelData.coverUrl)
                            }
                            hue: App.covers.hue(row.modelData.title)
                            letter: App.covers.letter(row.modelData.title)
                        }

                        Label {
                            id: rowTitle

                            objectName: "newRowTitle"
                            x: 34 + 12
                            y: (48 - height - 2 - rowText.height) / 2
                            width: Math.max(0, parent.width - x)
                            pal: root.pal
                            font: Theme.sans(14, Font.DemiBold)
                            text: row.modelData.title
                            Accessible.ignored: true
                        }

                        Label {
                            id: rowText

                            objectName: "newRowText"
                            x: rowTitle.x
                            y: rowTitle.y + rowTitle.height + 2
                            width: rowTitle.width
                            pal: root.pal
                            tone: "ink3"
                            font: Theme.sans(12)
                            text: row.modelData.text
                            Accessible.ignored: true
                        }
                    }

                    HoverHandler {
                        cursorShape: Qt.PointingHandCursor
                    }

                    FocusRing {
                        pal: root.pal
                        active: openButton.visualFocus
                        cornerRadius: 7
                    }
                }

                PillButton {
                    id: get

                    objectName: "newRowGet"
                    x: row.width - width
                    y: 1 + 9 + (48 - height) / 2
                    pal: root.pal
                    variant: "surface"
                    hoverVariant: "primary"
                    size: "s"
                    vertPadding: 6
                    sidePadding: 13
                    enabled: !App.shell.offline
                    text: qsTr("Get")
                    Accessible.name: qsTr("Get new chapters of %1").arg(row.modelData.title)
                    Accessible.description: App.shell.offlineNote
                    onClicked: root.getClicked(row.modelData.key)
                }
            }
        }

        Item {
            objectName: "newCaughtUp"
            width: list.width
            height: 1 + 9 + caughtTitle.height + 2 + caughtText.height + 10 + check.height
            visible: root.rows.length === 0

            Hairline {
                width: parent.width
                pal: root.pal
            }

            Label {
                id: caughtTitle

                objectName: "newCaughtUpTitle"
                y: 1 + 9
                width: parent.width
                pal: root.pal
                font: Theme.sans(14, Font.DemiBold)
                text: qsTr("You are caught up")
            }

            Label {
                id: caughtText

                objectName: "newCaughtUpText"
                y: caughtTitle.y + caughtTitle.height + 2
                width: parent.width
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12)
                text: root.caughtUpText
            }

            LinkButton {
                id: check

                objectName: "newCheckNow"
                y: caughtText.y + caughtText.height + 10
                pal: root.pal
                px: 12.5
                tone: "accent"
                enabled: !App.shell.offline
                text: qsTr("Check now")
                Accessible.description: App.shell.offlineNote
                onClicked: root.checkClicked()
            }
        }
    }
}
