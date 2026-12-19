pragma ComponentBehavior: Bound
// A read-only list of plain lines in the tracker dialog (what is raised,
// sent, noted or the results): 13.5 px ink lines, line height 1.45,
// wrapping, 6 px apart, on a sunk box (radius 14, padding 10 / 12). At
// most six rows high; beyond that it scrolls. One Tab stop: Up, Down,
// Page Up, Page Down, Home and End scroll it.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property Scheme pal
    property var lines: []
    property string heading: ""
    readonly property real rowHeight: Math.ceil(metrics.height * 1.45)
    readonly property real maxHeight: 6 * rowHeight + 5 * list.spacing

    function scrollBy(delta) {
        const most = Math.max(0, list.contentHeight - list.height)
        list.contentY = Math.max(0, Math.min(most, list.contentY + delta))
    }

    visible: lines.length > 0
    width: parent ? parent.width : 0
    height: list.height + 20
    radius: 14
    color: pal.sunk
    activeFocusOnTab: true

    Accessible.role: Accessible.List
    Accessible.name: root.heading

    Keys.onUpPressed: root.scrollBy(-root.rowHeight)
    Keys.onDownPressed: root.scrollBy(root.rowHeight)
    Keys.onPressed: event => {
        if (event.key === Qt.Key_PageUp)
            root.scrollBy(-list.height)
        else if (event.key === Qt.Key_PageDown)
            root.scrollBy(list.height)
        else if (event.key === Qt.Key_Home)
            root.scrollBy(-list.contentHeight)
        else if (event.key === Qt.Key_End)
            root.scrollBy(list.contentHeight)
        else
            return
        event.accepted = true
    }

    FontMetrics {
        id: metrics

        font: Theme.sans(13.5)
    }

    ListView {
        id: list

        objectName: "lineListView"
        x: 12
        y: 10
        width: parent.width - 24
        height: Math.min(contentHeight, root.maxHeight)
        spacing: 6
        clip: true
        interactive: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        model: root.lines

        ScrollBar.vertical: ScrollBar {
            pal: root.pal
        }

        delegate: Label {
            required property string modelData

            width: ListView.view ? ListView.view.width : 0
            pal: root.pal
            tone: "ink"
            font: Theme.sans(13.5)
            lineHeight: 1.45
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            textFormat: Text.PlainText
            text: modelData
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        }
    }

    FocusRing {
        pal: root.pal
        active: root.activeFocus
        cornerRadius: root.radius
    }
}
