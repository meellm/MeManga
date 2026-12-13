pragma ComponentBehavior: Bound
// One series found by name (a delegate of App.addManga.name.matches): the
// cover, the title over "{n} chapters · found on {m} sources", and "›".
// A series already in the library is dimmed, says so and cannot be
// picked. The list is the Tab stop, so a row takes no focus of its own; a
// click, or Enter on the current row, picks it.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

T.AbstractButton {
    id: root

    property Scheme pal: Theme.palette
    required property string title
    required property string metaText
    required property bool inLibrary
    required property string coverUrl
    required property int hue
    required property int letter
    property bool current: false

    implicitHeight: 62
    topPadding: 8
    bottomPadding: 8
    leftPadding: 10
    rightPadding: 10
    hoverEnabled: !inLibrary
    enabled: !inLibrary
    focusPolicy: Qt.NoFocus

    Accessible.role: Accessible.Button
    Accessible.name: qsTr("%1, %2").arg(root.title).arg(root.metaText)

    background: Rectangle {
        objectName: "matchRowFill"
        radius: 14
        color: !root.inLibrary && (root.hovered || root.current) ? root.pal.sunk : "transparent"
    }

    contentItem: Item {
        Cover {
            id: cover

            objectName: "matchCover"
            width: 32
            height: 46
            radius: 6
            shadow: false
            pal: root.pal
            covers: App.covers
            coverKey: {
                App.covers.revision // a cover that arrives changes the key
                return root.coverUrl !== "" ? App.covers.key(root.coverUrl) : ""
            }
            hue: root.hue
            letter: root.letter
            opacity: root.inLibrary ? 0.6 : 1
        }

        Column {
            x: cover.width + 12
            width: Math.max(0, arrow.x - 12 - x)
            anchors.verticalCenter: parent.verticalCenter
            spacing: 2

            Label {
                objectName: "matchTitle"
                width: parent.width
                pal: root.pal
                tone: root.inLibrary ? "ink3" : "ink"
                font: Theme.sans(14.5, Font.DemiBold)
                elide: Text.ElideRight
                text: root.title
            }

            Label {
                objectName: "matchMeta"
                width: parent.width
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12)
                elide: Text.ElideRight
                text: root.metaText
            }
        }

        Label {
            id: arrow

            x: parent.width - width
            anchors.verticalCenter: parent.verticalCenter
            visible: !root.inLibrary
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(18)
            text: "›"
            Accessible.ignored: true
        }
    }

    HoverHandler {
        enabled: !root.inLibrary
        cursorShape: Qt.PointingHandCursor
    }
}
