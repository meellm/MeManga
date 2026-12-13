// One source picked for a series found by name: "Primary" (accent, with
// its dot) or "Backup", the source's site and why it was picked. While
// the sources are being picked, the two lines are shimmering bars.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    property Scheme pal: Theme.palette
    property bool primary: true
    property bool busy: false
    property string source: ""
    property string reason: ""

    spacing: 3

    Accessible.role: Accessible.StaticText
    Accessible.name: root.busy ? qsTr("%1: picking").arg(heading.text)
                               : qsTr("%1: %2, %3").arg(heading.text).arg(root.source)
                                                    .arg(root.reason)

    Row {
        spacing: 7

        Rectangle {
            visible: root.primary
            anchors.verticalCenter: parent.verticalCenter
            width: 6
            height: 6
            radius: 3
            color: root.pal.accent
        }

        Label {
            id: heading

            pal: root.pal
            tone: root.primary ? "accent" : "ink2"
            font: Theme.sans(11.5, Font.DemiBold)
            text: root.primary ? qsTr("Primary") : qsTr("Backup")
            Accessible.ignored: true
        }
    }

    Mono {
        objectName: "sourceSite"
        width: parent.width
        visible: !root.busy
        pal: root.pal
        tone: "ink"
        px: 13.5
        weight: Font.Medium
        elide: Text.ElideRight
        text: root.source
        Accessible.ignored: true
    }

    Label {
        objectName: "sourceReason"
        width: parent.width
        visible: !root.busy
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12)
        wrapMode: Text.WordWrap
        text: root.reason
        Accessible.ignored: true
    }

    Column {
        objectName: "sourceShimmer"
        width: parent.width
        visible: root.busy
        spacing: 6
        topPadding: 2

        SequentialAnimation on opacity {
            running: root.busy && Theme.motion
            loops: Animation.Infinite
            alwaysRunToEnd: false

            NumberAnimation { from: 1; to: 0.45; duration: 650; easing.type: Easing.InOutQuad }
            NumberAnimation { from: 0.45; to: 1; duration: 650; easing.type: Easing.InOutQuad }
        }

        Rectangle {
            width: parent.width * 0.6
            height: 12
            radius: 6
            color: root.pal.sunk2
        }

        Rectangle {
            width: parent.width * 0.85
            height: 10
            radius: 5
            color: root.pal.sunk
        }
    }
}
