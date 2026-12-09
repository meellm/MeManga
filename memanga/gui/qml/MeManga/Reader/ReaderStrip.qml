pragma ComponentBehavior: Bound
// The body of every layout: the continuous strip (pages one under the
// other) or a paged view (one page, or a two-page spread, in a content
// area at least as large as the view). Only the pages the window keeps
// are items (App.reader.window); the content size comes from the
// view-model. The view reports its size and every move on both axes; the
// view-model asks it for a place when a layout, a turn or a resize must
// hold or set the reading position. An axis only scrolls when its content
// is larger than the view. The plain wheel, drag and scroll bars move it
// (the reader's own rules come in a later slice).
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
    onContentXChanged: vm.scrolled(contentX, contentY)
    onContentYChanged: vm.scrolled(contentX, contentY)

    Connections {
        target: root.vm

        function onPlaceRequested(x, y) {
            root.contentX = Math.max(0, Math.min(x, Math.max(0, root.contentWidth - root.width)))
            root.contentY = Math.max(0, Math.min(y, Math.max(0, root.contentHeight - root.height)))
        }
    }

    Repeater {
        model: root.vm.window

        delegate: ReaderPageItem {
            pal: root.pal
            vm: root.vm
            keyTarget: root.keyTarget
        }
    }

    T.ScrollBar.vertical: ScrollBar {
        pal: root.pal
    }

    T.ScrollBar.horizontal: ScrollBar {
        pal: root.pal
    }
}
