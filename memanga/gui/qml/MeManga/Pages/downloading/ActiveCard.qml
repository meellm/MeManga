pragma ComponentBehavior: Bound
// The card of active downloads: a row per chapter being downloaded, just
// saved or failed, "No active downloads" when there is none, then the
// "Up next" and per-source lines. Radius 24, 8 / 22 padding.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    required property DownloadsViewModel vm
    readonly property int rowCount: vm ? vm.rows.count : 0

    radius: 24
    height: body.height + 16

    Column {
        id: body

        x: 22
        y: 8
        width: Math.max(0, root.width - 44)

        Repeater {
            objectName: "downloadsRows"
            model: root.vm ? root.vm.rows : null

            DownloadRow {
                width: body.width
                pal: root.pal
                vm: root.vm
                last: index === root.rowCount - 1 && !lines.shown
            }
        }

        Item {
            objectName: "downloadsEmptyBox"
            visible: root.rowCount === 0
            width: body.width
            height: empty.implicitHeight + 52

            Label {
                id: empty

                objectName: "downloadsEmpty"
                anchors.centerIn: parent
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(14)
                text: qsTr("No active downloads")
            }
        }

        QueueLines {
            id: lines

            width: body.width
            pal: root.pal
            vm: root.vm
            separated: root.rowCount > 0
        }
    }
}
