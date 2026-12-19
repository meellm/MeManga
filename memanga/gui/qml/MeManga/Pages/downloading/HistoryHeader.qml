// The history's header: "History" and the All / Failed switch at the
// left; "Retry n failed" (while failed records exist) and "Open folder"
// at the right, all vertically centred. Too narrow for one line: the two
// buttons go to a second line 10 px below, left-aligned.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property DownloadHistoryViewModel history
    readonly property real leftWidth: heading.implicitWidth + 14 + filter.implicitWidth
    readonly property real rightWidth: (retry.visible ? retry.implicitWidth + 14 : 0)
                                       + openFolder.implicitWidth
    readonly property bool wraps: leftWidth + 14 + rightWidth > width
    readonly property real lineHeight: Math.max(heading.height, filter.height)
    readonly property real buttonsHeight: Math.max(retry.visible ? retry.height : 0,
                                                   openFolder.height)

    implicitHeight: wraps ? lineHeight + 10 + buttonsHeight : Math.max(lineHeight, buttonsHeight)
    height: implicitHeight

    Heading {
        id: heading

        objectName: "historyHeading"
        y: (root.lineHeight - height) / 2 + (root.wraps ? 0 : (root.height - root.lineHeight) / 2)
        pal: root.pal
        px: 30
        text: qsTr("History")
    }

    Segmented {
        id: filter

        objectName: "historyFilter"
        x: heading.implicitWidth + 14
        y: (root.lineHeight - height) / 2 + (root.wraps ? 0 : (root.height - root.lineHeight) / 2)
        pal: root.pal
        label: qsTr("Show")
        compact: true
        pill: true
        track: "sunk"
        segmentPadH: 13
        segmentPadV: 5
        model: root.history ? root.history.filters : []
        value: root.history ? root.history.filter : ""
        onPicked: value => root.history.setFilter(value)
    }

    Item {
        id: buttons

        x: root.wraps ? 0 : root.width - root.rightWidth
        y: root.wraps ? root.lineHeight + 10 : (root.height - root.buttonsHeight) / 2
        width: root.rightWidth
        height: root.buttonsHeight

        PillButton {
            id: retry

            objectName: "historyRetry"
            y: (buttons.height - height) / 2
            visible: root.history !== null && root.history.failedCount > 0
            enabled: root.history !== null && !root.history.retryBusy
            pal: root.pal
            variant: "dangerSoft"
            glyph: "retry"
            px: 13
            sidePadding: 14
            vertPadding: 7
            text: root.history ? root.history.retryLabel : ""
            onClicked: root.history.retryFailed()
        }

        PillButton {
            id: openFolder

            objectName: "historyOpenFolder"
            x: buttons.width - width
            y: (buttons.height - height) / 2
            pal: root.pal
            fill: "sunk2"
            px: 13
            weight: Font.Medium
            sidePadding: 14
            vertPadding: 7
            text: qsTr("Open folder")
            onClicked: root.history.openFolder()
        }
    }
}
