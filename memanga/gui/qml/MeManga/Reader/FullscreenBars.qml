// What only QML knows about fullscreen's floating bars. `pinned`: a bar
// is in use (focus in a bar, the View menu open, the page field open, the
// slider held, the pointer over a shown bar); reported to the view-model,
// which decides `barsShown`. `coveredTop` / `coveredBottom`: the page
// control with focus lies under that bar, which is then withheld (unless
// pinned). `topOn` / `bottomOn`: whether each bar is shown (always while
// windowed). The pointer over the page is reported in fullscreen only.
// Size 0, nothing drawn.
import QtQuick
import MeManga.Backend

Item {
    id: root

    required property ReaderViewModel vm
    required property Item page
    required property ReaderTopBar topBar
    required property ReaderBottomBar bottomBar
    required property Item body
    required property Item keyTarget

    readonly property Item focusItem: Window.activeFocusItem
    readonly property bool fullscreen: root.vm.fullscreen
    readonly property bool pinned: root.within(root.focusItem, root.topBar)
                                   || root.within(root.focusItem, root.bottomBar)
                                   || root.topBar.menuOpen || root.bottomBar.entryOpen
                                   || root.bottomBar.seekPressed
                                   || (root.topOn && topHover.hovered)
                                   || (root.bottomOn && bottomHover.hovered)
    property bool coveredTop: false
    property bool coveredBottom: false
    readonly property bool topOn: !root.fullscreen || (root.vm.barsShown && !root.coveredTop)
    readonly property bool bottomOn: !root.fullscreen
                                     || (root.vm.barsShown && !root.coveredBottom)
    // A page control (not the page itself) has focus.
    readonly property bool pageControl: root.focusItem !== null
                                        && root.focusItem !== root.keyTarget
                                        && root.within(root.focusItem, root.body)

    function within(item: Item, ancestor: Item): bool {
        for (let at = item; at; at = at.parent) {
            if (at === ancestor)
                return true
        }
        return false
    }

    // The bars over the focused page control, its box grown by 2 px.
    function cover() {
        let top = false
        let bottom = false
        const item = root.focusItem
        if (root.fullscreen && !root.pinned && root.pageControl) {
            const box = item.mapToItem(root.page, 0, 0, item.width, item.height)
            top = box.y - 2 < root.topBar.height
            bottom = box.y + box.height + 2 > root.page.height - root.bottomBar.height
        }
        root.coveredTop = top
        root.coveredBottom = bottom
    }

    function report() {
        if (root.fullscreen)
            root.vm.fullscreenPointer(pointer.point.position.x, pointer.point.position.y,
                                      pointer.hovered, root.page.height)
    }

    width: 0
    height: 0

    onPinnedChanged: {
        root.vm.barsPinned(root.pinned)
        root.cover()
    }
    onFullscreenChanged: {
        root.vm.barsPinned(root.pinned)
        root.cover()
    }
    onFocusItemChanged: root.cover()
    Component.onCompleted: root.vm.barsPinned(root.pinned)

    Connections {
        target: root.page

        function onHeightChanged() {
            root.cover()
        }
    }

    // The focused control scrolls with the strip.
    Timer {
        interval: 100
        repeat: true
        running: root.fullscreen && root.pageControl
        onTriggered: root.cover()
    }

    HoverHandler {
        id: topHover

        parent: root.topBar
    }

    HoverHandler {
        id: bottomHover

        parent: root.bottomBar
    }

    HoverHandler {
        id: pointer

        parent: root.page
        enabled: root.fullscreen
        onPointChanged: root.report()
        onHoveredChanged: root.report()
    }
}
