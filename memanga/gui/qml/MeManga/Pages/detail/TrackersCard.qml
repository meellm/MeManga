pragma ComponentBehavior: Bound
// The series' trackers (App.trackers.links.rows): AniList and
// MyAnimeList, always both, each with its name, a one-line state and one
// button, "Link" or "Manage", which asks for the tracker dialog. The
// row's accessible description is the full stored line and state.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    property var rows: [] // TrackerLinksFlow.rows

    signal openRequested(Item opener, string provider)

    objectName: "detailTrackers"
    fill: "sunk"
    radius: 20
    // From the column, never from the parent: no binding loop in the side
    // column.
    implicitHeight: 16 + column.height + 16
    height: implicitHeight

    Accessible.role: Accessible.Grouping
    Accessible.name: qsTr("Trackers")

    Column {
        id: column

        x: 18
        y: 16
        width: Math.max(0, root.width - 36)
        spacing: 12

        Label {
            objectName: "trackersHeading"
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12, Font.DemiBold)
            text: qsTr("Trackers")
            Accessible.ignored: true
        }

        Column {
            width: parent.width
            spacing: 10

            Repeater {
                // By count: a row keeps its button (and the focus on it)
                // when its state changes.
                model: root.rows.length

                Item {
                    id: row

                    required property int index
                    readonly property var entry: root.rows[index] ?? ({})

                    objectName: "trackerRow_" + (row.entry.provider ?? "")
                    width: parent.width
                    height: Math.max(words.height, button.height)

                    Accessible.role: Accessible.Grouping
                    Accessible.name: row.entry.name ?? ""
                    Accessible.description: row.entry.description ?? ""

                    Column {
                        id: words

                        width: Math.max(0, row.width - button.width - 10)
                        anchors.verticalCenter: parent.verticalCenter

                        Label {
                            width: parent.width
                            pal: root.pal
                            font: Theme.sans(13.5, Font.DemiBold)
                            text: row.entry.name ?? ""
                            Accessible.ignored: true
                        }

                        Label {
                            objectName: "trackerSub"
                            width: parent.width
                            topPadding: 2
                            pal: root.pal
                            tone: "ink3"
                            font: Theme.sans(12)
                            wrapMode: Text.Wrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                            text: row.entry.sub ?? ""
                            Accessible.ignored: true
                        }
                    }

                    PillButton {
                        id: button

                        objectName: "trackerOpen_" + (row.entry.provider ?? "")
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        pal: root.pal
                        fill: "surface"
                        hoverVariant: "primary"
                        px: 12.5
                        weight: Font.Medium
                        sidePadding: 12
                        vertPadding: 5
                        text: row.entry.button ?? ""
                        Accessible.name: row.entry.buttonName ?? ""
                        Accessible.description: row.entry.description ?? ""
                        onClicked: root.openRequested(button, row.entry.provider ?? "")
                    }
                }
            }
        }
    }
}
