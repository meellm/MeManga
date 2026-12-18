// Gives the keys back to the reader's key item when the control that had
// them was unloaded: a page's Retry goes with its page item, with its
// failure box (the row is reused by a page that loaded) or with the whole
// strip (another chapter is opening). Qt then leaves the keys on the
// Loader that held it, which handles none.
import QtQuick

Item {
    id: root

    required property Item page
    required property Item keyTarget

    function park() {
        const item = root.Window.activeFocusItem
        if (!(item instanceof Loader))
            return
        for (let above = item.parent; above; above = above.parent) {
            if (above === root.page) {
                root.keyTarget.forceActiveFocus(Qt.OtherFocusReason)
                return
            }
        }
    }

    Connections {
        target: root.Window.window

        function onActiveFocusItemChanged() {
            Qt.callLater(root.park)
        }
    }
}
