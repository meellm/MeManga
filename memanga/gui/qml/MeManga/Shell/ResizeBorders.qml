// The window's resize borders while MeManga draws its own frame: 6 px
// along each edge and 12 x 12 at each corner, invisible, over the pages
// and under the dialogs. A press lets the system resize the window from
// that edge or corner; each shows its resize cursor. Absent while the
// window is maximised or fullscreen, and with the system frame.
import QtQuick
import MeManga.Backend

Item {
    id: root

    required property WindowChrome chrome
    readonly property int edge: 6
    readonly property int corner: 12

    function resize(edges: int) {
        root.chrome.startResize(edges)
    }

    objectName: "resizeBorders"
    anchors.fill: parent
    visible: root.chrome.frameless && !root.chrome.maximized && !root.chrome.fullscreen

    MouseArea {
        objectName: "resize_top"
        x: root.corner
        width: root.width - 2 * root.corner
        height: root.edge
        cursorShape: Qt.SizeVerCursor
        onPressed: root.resize(Qt.TopEdge)
    }

    MouseArea {
        objectName: "resize_bottom"
        x: root.corner
        y: root.height - root.edge
        width: root.width - 2 * root.corner
        height: root.edge
        cursorShape: Qt.SizeVerCursor
        onPressed: root.resize(Qt.BottomEdge)
    }

    MouseArea {
        objectName: "resize_left"
        y: root.corner
        width: root.edge
        height: root.height - 2 * root.corner
        cursorShape: Qt.SizeHorCursor
        onPressed: root.resize(Qt.LeftEdge)
    }

    MouseArea {
        objectName: "resize_right"
        x: root.width - root.edge
        y: root.corner
        width: root.edge
        height: root.height - 2 * root.corner
        cursorShape: Qt.SizeHorCursor
        onPressed: root.resize(Qt.RightEdge)
    }

    MouseArea {
        objectName: "resize_topLeft"
        width: root.corner
        height: root.corner
        cursorShape: Qt.SizeFDiagCursor
        onPressed: root.resize(Qt.TopEdge | Qt.LeftEdge)
    }

    MouseArea {
        objectName: "resize_topRight"
        x: root.width - root.corner
        width: root.corner
        height: root.corner
        cursorShape: Qt.SizeBDiagCursor
        onPressed: root.resize(Qt.TopEdge | Qt.RightEdge)
    }

    MouseArea {
        objectName: "resize_bottomLeft"
        y: root.height - root.corner
        width: root.corner
        height: root.corner
        cursorShape: Qt.SizeBDiagCursor
        onPressed: root.resize(Qt.BottomEdge | Qt.LeftEdge)
    }

    MouseArea {
        objectName: "resize_bottomRight"
        x: root.width - root.corner
        y: root.height - root.corner
        width: root.corner
        height: root.corner
        cursorShape: Qt.SizeFDiagCursor
        onPressed: root.resize(Qt.BottomEdge | Qt.RightEdge)
    }
}
