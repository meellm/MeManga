// One notification, radius 14, tinted while it was unread on this visit:
// the mark in its kind's colour (30 x 30, radius 8), the title over the
// message (at most three lines, plain text) and, for an error that says
// more, the "Details" link; the time at the right on the title's line.
// At least 62 px high, 12 px above and below the text.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property Scheme pal
    required property NotificationsViewModel vm
    required property string rowKey
    required property string titleText
    required property string message
    required property string glyph
    required property string markText
    required property string tone
    required property string timeText
    required property bool unread
    required property bool hasDetails
    required property string a11yName
    // The notification's kind: the Details link speaks of an error only
    // on an error row.
    property string kind: ""

    objectName: "notificationRow"
    height: Math.max(62, texts.height + 24)
    radius: 14
    color: unread ? pal.sunk : "transparent"

    Accessible.role: Accessible.ListItem
    Accessible.name: a11yName

    Rectangle {
        objectName: "notificationMark"
        x: 12
        y: texts.y
        width: 30
        height: 30
        radius: 8
        color: root.pal.soft(root.tone)

        Icon {
            objectName: "notificationGlyph"
            visible: root.glyph !== ""
            anchors.centerIn: parent
            pal: root.pal
            name: root.glyph
            tone: root.tone
            size: 14
        }

        Label {
            objectName: "notificationMarkText"
            visible: root.markText !== ""
            anchors.centerIn: parent
            pal: root.pal
            tone: root.tone
            font: Theme.sans(14, Font.DemiBold)
            text: root.markText
            Accessible.ignored: true
        }
    }

    Column {
        id: texts

        objectName: "notificationText"
        x: 56
        y: 12
        width: Math.max(0, time.x - 14 - x)

        Label {
            id: title

            objectName: "notificationTitle"
            width: parent.width
            pal: root.pal
            font: Theme.sans(14, Font.DemiBold)
            elide: Text.ElideRight
            maximumLineCount: 1
            text: root.titleText
            Accessible.ignored: true
        }

        Item {
            width: 1
            height: 3
        }

        Label {
            objectName: "notificationMessage"
            width: parent.width
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(13)
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            maximumLineCount: 3
            elide: Text.ElideRight
            text: root.message
            Accessible.ignored: true
        }

        Item {
            width: 1
            height: 4
            visible: details.visible
        }

        LinkButton {
            id: details

            objectName: "notificationDetails"
            visible: root.hasDetails
            pal: root.pal
            px: 12.5
            weight: Font.DemiBold
            text: qsTr("Details")
            toolTip: root.kind === "error" ? qsTr("Show the full error") : qsTr("Show the full text")
            Accessible.name: root.kind === "error" ? qsTr("Show full error details")
                                                   : qsTr("Show full details")
            Accessible.description: root.message
            onClicked: root.vm.showDetails(root.rowKey)
        }
    }

    Mono {
        id: time

        objectName: "notificationTime"
        x: root.width - 12 - width
        y: texts.y + (title.height - height) / 2
        width: 44
        horizontalAlignment: Text.AlignRight
        pal: root.pal
        px: 12
        text: root.timeText
        Accessible.ignored: true
    }
}
