pragma ComponentBehavior: Bound
// The Downloads page (App.downloads), 920 px wide at most: the heading
// with the status line under it and, while there is work, "Pause all" and
// "Cancel all" (only failed rows left: "Clear failed") at the right; then
// one card with a row per chapter being downloaded, the "Up next" line and
// a line per source that asked to wait; then the history (its header 36
// px under the card, the rows 6 px under the header). Tab: the header
// buttons, each row's cancel, each Resume link, then the history's
// filter, buttons, rows and "Show all".
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property alias scroller: scroller
    readonly property Item initialFocusItem: null
    readonly property DownloadsViewModel vm: App.downloads
    readonly property DownloadHistoryViewModel history: vm ? vm.history : null
    // CSS clamp(40px, 5.6vw, 60px) and line-height 1.
    readonly property real headingPx: Math.max(40, Math.min(60, 0.056 * Window.width))

    objectName: "page_downloads"

    Connections {
        target: root.vm

        function onEmptied() {
            if (root.visible)
                root.Accessible.announce(qsTr("No active downloads"))
        }
    }

    PageScroller {
        id: scroller

        objectName: "pageScroller"
        anchors.fill: parent
        pal: root.pal
        maxWidth: 920
        spacing: 0

        Item {
            width: 1
            height: 22
        }

        // The heading and status line at the left, the buttons at the
        // right, bottom-aligned; the buttons go under them when narrow.
        Item {
            id: header

            readonly property real actionsWidth: actions.visible ? actions.implicitWidth : 0
            readonly property real actionsHeight: actions.visible ? actions.implicitHeight : 0
            readonly property bool wraps: actions.visible
                                          && Math.max(heading.implicitWidth, status.implicitWidth)
                                             + 10 + actionsWidth > width
            objectName: "downloadsHeader"
            width: parent ? parent.width : 0
            height: wraps ? titleColumn.height + 10 + actionsHeight
                          : Math.max(titleColumn.height, actionsHeight)

            Column {
                id: titleColumn

                width: header.wraps || !actions.visible
                       ? header.width : Math.max(0, header.width - header.actionsWidth - 10)
                y: header.wraps ? 0 : header.height - height
                spacing: 10

                // One line as high as the font size; the glyphs may reach outside.
                Item {
                    width: parent.width
                    height: Math.round(root.headingPx)

                    Heading {
                        id: heading

                        objectName: "downloadsHeading"
                        y: (parent.height - height) / 2
                        width: parent.width
                        pal: root.pal
                        px: root.headingPx
                        spacing: -1
                        text: qsTr("Downloads")
                    }
                }

                Label {
                    id: status

                    objectName: "downloadsStatus"
                    width: parent.width
                    pal: root.pal
                    tone: "ink2"
                    font: Theme.sans(14)
                    text: root.vm ? root.vm.statusLine : ""
                }
            }

            HeaderActions {
                id: actions

                objectName: "downloadsActions"
                x: header.wraps ? 0 : header.width - width
                y: header.height - height
                pal: root.pal
                vm: root.vm
            }
        }

        Item {
            width: 1
            height: 26
        }

        ActiveCard {
            objectName: "downloadsCard"
            width: parent ? parent.width : 0
            pal: root.pal
            vm: root.vm
        }

        Item {
            width: 1
            height: 36
        }

        HistoryHeader {
            objectName: "historyHeader"
            width: parent ? parent.width : 0
            pal: root.pal
            history: root.history
        }

        Item {
            width: 1
            height: 6
        }

        HistoryList {
            objectName: "historyList"
            width: parent ? parent.width : 0
            pal: root.pal
            history: root.history
        }
    }
}
