pragma ComponentBehavior: Bound
// The continuous strip: the open chapter's pages, one under the other.
// Only the pages of the kept range are items (App.reader.window); the
// content size comes from the view-model. The strip reports its size and
// every scroll; the view-model asks it to scroll when a new layout must
// hold the reading position. The plain wheel, drag and scroll bar scroll
// it (the reader's own rules come in a later slice).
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

    function report() {
        root.vm.viewport(width, height, Screen.devicePixelRatio > 0 ? Screen.devicePixelRatio : 1)
    }

    objectName: "readerStrip"
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    flickableDirection: Flickable.VerticalFlick
    pixelAligned: true
    contentWidth: vm.contentWidth
    contentHeight: vm.contentHeight
    activeFocusOnTab: false

    onWidthChanged: report()
    onHeightChanged: report()
    Component.onCompleted: report()
    Screen.onDevicePixelRatioChanged: report()
    onContentYChanged: vm.scrolled(contentY)

    Connections {
        target: root.vm

        function onScrollRequested(y) {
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
}
