pragma ComponentBehavior: Bound
// A popup menu: rounded surface panel with a shadow, kept inside the
// window. Up / Down come from the base type (it skips disabled rows and
// sections); Home / End are added here. Open it with openAt() only: the
// menu's height comes from its rows, so it has its final size when
// popup() returns, and a row made current then scrolls nothing.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.Menu {
    id: root

    property Scheme pal: Theme.palette

    // The first (step 1) or last (step -1) row that can take the highlight.
    function edgeIndex(step) {
        const count = root.count
        for (let i = step > 0 ? 0 : count - 1; i >= 0 && i < count; i += step) {
            const item = root.itemAt(i)
            if (item && item.enabled && item.activeFocusOnTab)
                return i
        }
        return -1
    }
    // Height of the rows, from the rows themselves (not the list's estimate).
    readonly property real rowsHeight: {
        let total = 0
        for (let i = 0; i < root.count; ++i) {
            const item = root.itemAt(i)
            if (item && item.visible)
                total += item.implicitHeight
        }
        return total
    }

    // The only way a menu is opened. `index` is the row to make current
    // (an opening from the keyboard), or -1.
    function openAt(anchor, x, y, index) {
        root.popup(anchor, x, y)
        list.forceLayout()
        root.forceActiveFocus(Qt.PopupFocusReason)
        if (index >= 0 && root.itemAt(index)) {
            root.currentIndex = index
            root.itemAt(index).forceActiveFocus(Qt.TabFocusReason)
        }
    }
    function highlightEdge(step) {
        const index = edgeIndex(step)
        if (index < 0)
            return
        root.currentIndex = index
        root.itemAt(index).forceActiveFocus(step > 0 ? Qt.TabFocusReason : Qt.BacktabFocusReason)
    }

    popupType: T.Popup.Item
    implicitWidth: 264
    // At most the window height less 32; longer menus scroll.
    implicitHeight: Math.min(rowsHeight + topPadding + bottomPadding,
                             T.Overlay.overlay ? T.Overlay.overlay.height - 32 : Infinity)
    padding: 8
    margins: 8
    overlap: 0
    closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside
    focus: true

    delegate: MenuItem {
        pal: root.pal
    }

    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.durFast }
    }

    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.durFast }
    }

    background: Item {
        implicitWidth: 264

        Repeater {
            model: root.pal.shadowLayers("menu")

            Shadow {
                required property var modelData

                width: parent ? parent.width : 0
                height: parent ? parent.height : 0
                radius: 16
                blur: modelData.blur
                spread: modelData.spread
                offsetY: modelData.y
                shadowColor: modelData.color
            }
        }

        Rectangle {
            objectName: "menuPanel"
            anchors.fill: parent
            radius: 16
            color: root.pal.surface
            border.color: root.pal.line
            border.width: 1
        }
    }

    contentItem: ListView {
        id: list

        objectName: "menuList"
        implicitHeight: root.rowsHeight
        model: root.contentModel
        currentIndex: root.currentIndex
        // No automatic scroll: only a menu taller than the window scrolls,
        // and it jumps to the current row.
        highlightFollowsCurrentItem: false
        highlightMoveDuration: 0
        interactive: root.rowsHeight > height + 0.5
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        keyNavigationEnabled: false

        onCurrentIndexChanged: {
            if (interactive && currentIndex >= 0)
                positionViewAtIndex(currentIndex, ListView.Contain)
        }

        Keys.onPressed: event => {
            if (event.key === Qt.Key_Home)
                root.highlightEdge(1)
            else if (event.key === Qt.Key_End)
                root.highlightEdge(-1)
            else
                return
            event.accepted = true
        }

        T.ScrollBar.vertical: ScrollBar {
            pal: root.pal
        }
    }
}
