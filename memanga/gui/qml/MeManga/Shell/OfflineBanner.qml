// The strip under the title bar while the network is down. Text only: the
// monitor probes again by itself, and the status line checks on a click.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property bool shown: false

    readonly property real columnWidth: Math.min(width, Metrics.pageMaxWidth)
    readonly property real padX: Metrics.pagePadX(columnWidth)
    readonly property string headline: qsTr("You're offline.")
    readonly property string detail: qsTr("Checks and downloads are paused. Chapters on this device still open.")

    height: shown ? 14 + box.height + 2 : 0
    visible: shown
    clip: true

    Rectangle {
        id: box

        objectName: "offlineBox"
        x: (root.width - root.columnWidth) / 2 + root.padX
        y: 14
        width: root.columnWidth - 2 * root.padX
        height: Math.max(40, row.implicitHeight + 22)
        radius: 14
        color: root.pal.sunk

        Accessible.role: Accessible.AlertMessage
        Accessible.name: root.headline + " " + root.detail

        Row {
            id: row

            x: 18
            anchors.verticalCenter: parent.verticalCenter
            spacing: 12

            StatusDot {
                objectName: "offlineDot"
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                size: 7
                tone: "amber"
            }

            Label {
                id: headline

                objectName: "offlineHeadline"
                anchors.verticalCenter: parent.verticalCenter
                text: root.headline
                pal: root.pal
                font: Theme.sans(13.5, Font.DemiBold)
                color: root.pal.ink
                elide: Text.ElideNone
                Accessible.ignored: true
            }

            Label {
                objectName: "offlineDetail"
                anchors.verticalCenter: parent.verticalCenter
                // What is left before the box's right padding of 18.
                width: Math.max(0, Math.min(implicitWidth,
                                            box.width - 18 - (x + row.x)))
                text: root.detail
                pal: root.pal
                font: Theme.sans(13.5)
                color: root.pal.ink2
                elide: Text.ElideRight
                Accessible.ignored: true
            }
        }
    }
}
