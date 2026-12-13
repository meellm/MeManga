// One result of "Find a source" (a delegate of its results: title,
// source and url are the model's roles): the title, then the source and
// the address. The list is the Tab stop, so a row takes no focus of its own;
// a click, or Enter or Space on the current row, chooses it.
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

T.AbstractButton {
    id: root

    property Scheme pal: Theme.palette
    required property string title
    required property string source
    required property string url
    property bool current: false

    implicitHeight: 52
    topPadding: 8
    bottomPadding: 8
    leftPadding: 12
    rightPadding: 12
    hoverEnabled: true
    focusPolicy: Qt.NoFocus

    Accessible.role: Accessible.Button
    Accessible.name: qsTr("%1, %2").arg(root.title).arg(root.source)
    Accessible.description: root.url

    background: Rectangle {
        objectName: "foundRowFill"
        radius: 12
        color: root.hovered || root.current ? root.pal.sunk : "transparent"
    }

    contentItem: Column {
        spacing: 2

        Label {
            objectName: "foundTitle"
            width: parent.width
            pal: root.pal
            font: Theme.sans(14, Font.DemiBold)
            elide: Text.ElideRight
            text: root.title
        }

        Row {
            width: parent.width
            spacing: 6

            Mono {
                id: sourceText

                objectName: "foundSource"
                pal: root.pal
                tone: "ink3"
                px: 12
                text: root.source
            }

            Mono {
                objectName: "foundUrl"
                width: Math.max(0, parent.width - sourceText.width - parent.spacing)
                pal: root.pal
                tone: "ink3"
                px: 12
                elide: Text.ElideMiddle
                text: root.url
            }
        }
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }
}
