pragma ComponentBehavior: Bound
// A popup menu: rounded surface panel with a shadow, kept inside the
// window. Up / Down come from the base type (it skips disabled rows and
// sections); Home / End are added here.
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
    implicitHeight: Math.min(contentItem.implicitHeight + topPadding + bottomPadding,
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
        objectName: "menuList"
        implicitHeight: contentHeight
        model: root.contentModel
        currentIndex: root.currentIndex
        interactive: contentHeight > height
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        keyNavigationEnabled: false

        // A menu that fits is never scrolled. A row made current right after
        // popup() (an opening from the keyboard) scrolls the list to it
        // before the list's first layout, while it is still short; without
        // this the menu would open with its first rows scrolled away.
        function settle() {
            if (contentHeight <= height && contentY !== originY)
                contentY = originY
        }
        onHeightChanged: settle()
        onContentHeightChanged: settle()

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
