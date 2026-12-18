pragma ComponentBehavior: Bound
// The body of every layout: the continuous strip (pages one under the
// other) or a paged view (one page, or a two-page spread, in a content
// area at least as large as the view). Only the pages the window keeps
// are items (App.reader.window); the content size comes from the
// view-model. The view reports its size and every move on both axes; the
// view-model asks it for a place when a layout, a turn or a resize must
// hold or set the reading position. An axis only scrolls when its content
// is larger than the view. It does not flick: the reader moves it (the
// wheel, a drag and the keys, through the view-model), and so do the
// scroll bars, which show while it moves. In the strip the chapter's end
// panel is content too, 32 px under the last page; its height is room the
// view-model adds to the content.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Flickable {
    id: root

    required property ReaderViewModel vm
    required property Scheme pal
    // The page's key item: focus goes there when a Retry hides.
    required property Item keyTarget

    // The content is larger than the view on either axis (something to
    // pan).
    readonly property bool overflow: contentWidth > width || contentHeight > height
    // Moved in the last 700 ms (the scroll bars show).
    property bool movedX: false
    property bool movedY: false

    // Set once the strip is complete and the change that made it has
    // settled. Its first size arrives while the Loader is still creating
    // it, before the Connections below listen: a report then would lay out
    // and ask for the saved place unheard. And the page it is made in can
    // still be changing size in the same pass (the title bar hides when
    // the reader opens): a first layout then would fit the pages to a body
    // 54 px short and fit them again after the resize pause.
    property bool ready: false

    function report() {
        if (!ready)
            return
        root.vm.viewport(width, height, Screen.devicePixelRatio > 0 ? Screen.devicePixelRatio : 1)
    }

    objectName: "readerStrip"
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    flickableDirection: Flickable.AutoFlickIfNeeded
    pixelAligned: true
    interactive: false
    contentWidth: vm.contentWidth
    contentHeight: vm.contentHeight
    activeFocusOnTab: false

    onWidthChanged: report()
    onHeightChanged: report()
    Component.onCompleted: Qt.callLater(root.start)

    function start() {
        ready = true
        report()
    }
    Screen.onDevicePixelRatioChanged: report()
    onContentXChanged: {
        movedX = true
        quietX.restart()
        vm.scrolled(contentX, contentY)
    }
    onContentYChanged: {
        movedY = true
        quietY.restart()
        vm.scrolled(contentX, contentY)
    }

    Timer {
        id: quietX

        interval: 700
        onTriggered: root.movedX = false
    }
    Timer {
        id: quietY

        interval: 700
        onTriggered: root.movedY = false
    }

    Connections {
        target: root.vm

        function onPlaceRequested(x, y) {
            root.contentX = Math.max(0, Math.min(x, Math.max(0, root.contentWidth - root.width)))
            root.contentY = Math.max(0, Math.min(y, Math.max(0, root.contentHeight - root.height)))
        }
    }

    Repeater {
        model: root.vm.window
        // A page item goes away (a turn, another chapter, a far scroll)
        // while its Retry has the focus: Qt would leave the focus on
        // nothing, so the page takes it first (ReaderFocusKeeper covers
        // the other ways a focused Retry is unloaded).
        onItemRemoved: (index, item) => {
            for (let at = root.Window.activeFocusItem; at; at = at.parent) {
                if (at === item) {
                    root.keyTarget.forceActiveFocus(Qt.OtherFocusReason)
                    return
                }
            }
        }

        delegate: ReaderPageItem {
            pal: root.pal
            vm: root.vm
            keyTarget: root.keyTarget
        }
    }

    // After the pages: the tab order reaches its buttons after the
    // pages' Retry buttons.
    ChapterPanel {
        id: endPanel

        function report() {
            root.vm.panelHeight(visible ? height : 0)
        }

        objectName: "endPanelStrip"
        x: Math.round((root.contentWidth - width) / 2)
        y: root.vm.stripEnd + 32
        visible: root.vm.endPanel && !root.vm.paged
        vm: root.vm
        pal: root.pal
        keyTarget: root.keyTarget
        available: root.width
        onHeightChanged: report()
        onVisibleChanged: report()
        Component.onCompleted: report()
        onRevealed: (y, height) => root.vm.reveal(endPanel.y + y, height)
    }

    T.ScrollBar.vertical: ScrollBar {
        pal: root.pal
        active: hovered || pressed || root.movedY
    }

    T.ScrollBar.horizontal: ScrollBar {
        pal: root.pal
        active: hovered || pressed || root.movedX
    }
}
