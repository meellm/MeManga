// Keeps a grid's header still while the header changes height. The
// Sources page's header is the whole top of the page; it is laid out
// before its cards fill in and grows by some 200 px right after. A
// GridView keeps its tiles still then and moves the header up, so the
// page opened scrolled down. While the place shown is in the header, the
// header stays put instead; further down, the tiles do, as before.
import QtQuick

QtObject {
    id: root

    required property GridView view
    // The place shown, from the top of the header, and the header's
    // height when it was taken.
    property real place: 0
    property real header: 0

    function remember() {
        place = view.contentY - view.originY
        header = view.headerItem ? view.headerItem.height : 0
    }

    property Connections watch: Connections {
        target: root.view

        function onContentYChanged() {
            root.remember()
        }
        function onHeaderItemChanged() {
            root.remember()
        }
        // The header's new height is laid out by now.
        function onOriginYChanged() {
            const view = root.view
            if (root.place < root.header) {
                const end = Math.max(0, view.contentHeight - view.height)
                view.contentY = view.originY + Math.min(root.place, end)
            }
            root.remember()
        }
    }
}
